"""Person linking (task L1): gallery, distinct-person suggestions, face links, link graph,
weak-label evaluation. Everything here is a SUGGESTION from cosine similarity of L2-normalised
embeddings; nothing is a confirmed identity. Leads are filename text, not ground truth.
"""
from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

from cv_experiments import duplicates as D
from cv_experiments import people as P

# ---------------------------------------------------------------- basics

class UnionFind:
    def __init__(self, items=()):
        self.p = {}
        for i in items:
            self.p[i] = i

    def find(self, x):
        self.p.setdefault(x, x)
        r = x
        while self.p[r] != r:
            r = self.p[r]
        while self.p[x] != r:
            self.p[x], x = r, self.p[x]
        return r

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            if rb < ra:
                ra, rb = rb, ra
            self.p[rb] = ra  # deterministic: smaller id is root


def l2norm(x):
    x = np.asarray(x, dtype=np.float32)
    n = np.linalg.norm(x, axis=1, keepdims=True)
    return x / np.maximum(n, 1e-12)


def read_rows(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def load_faces(emb_path, index_csv):
    """Returns (face_ids, image_ids, emb[N,D]) aligned by embedding_index."""
    emb = l2norm(np.load(emb_path))
    rows = read_rows(index_csv)
    rows.sort(key=lambda r: int(r["embedding_index"]))
    ids = [int(r["embedding_index"]) for r in rows]
    if ids != list(range(len(rows))) or len(rows) != len(emb):
        raise ValueError("embeddings_index.csv does not align with embeddings.npy")
    return [r["face_id"] for r in rows], [r["image_id"] for r in rows], emb


def build_image_groups(manifest_rows, dup_pairs=(), group_pairs=(), max_stem_group=D.MAX_STEM_GROUP):
    """image_id -> group id. Same group = same source / near-duplicate candidate / shared
    descriptive filename stem (any alias) / extra pairs (e.g. same-photograph pairs).
    Stems use duplicates.normalise_stem (generic names such as 'image00022' and numbered
    series such as 'Album (1)'..'Album (45)' give distinct or empty keys) and stem groups
    larger than max_stem_group images are ignored as too generic."""
    uf = UnionFind(r["image_id"] for r in manifest_rows)
    by_stem = defaultdict(set)
    for r in manifest_rows:
        paths = [r["path"]]
        try:
            paths += list(json.loads(r.get("aliases") or "[]"))
        except ValueError:
            pass
        for p in paths:
            k = D.normalise_stem(p)
            if k:
                by_stem[k].add(r["image_id"])
    for ids in by_stem.values():
        if 1 < len(ids) <= max_stem_group:
            ids = sorted(ids)
            for x in ids[1:]:
                uf.union(ids[0], x)
    for a, b in list(dup_pairs) + list(group_pairs):
        uf.union(a, b)
    return {r["image_id"]: uf.find(r["image_id"]) for r in manifest_rows}


def read_dup_pairs(candidates_csv, decisions_csv=None):
    """Candidate pairs minus pairs the curator rejected. Optional files: missing -> []."""
    p = Path(candidates_csv)
    if not p.exists():
        return []
    rejected = set()
    if decisions_csv and Path(decisions_csv).exists():
        for r in read_rows(decisions_csv):
            if (r.get("decision") or "").strip() == "reject":
                rejected.add(frozenset((r["image_id_a"], r["image_id_b"])))
    out = []
    for r in read_rows(p):
        if frozenset((r["image_id_a"], r["image_id_b"])) not in rejected:
            out.append((r["image_id_a"], r["image_id_b"]))
    return out


def read_source_groups(path):
    """Optional source_groups.csv. Accepts (image_id, <something>group*) or pair columns."""
    p = Path(path)
    if not p.exists():
        return []
    rows = read_rows(p)
    if not rows:
        return []
    cols = rows[0].keys()
    pairs = []
    if "image_id_a" in cols and "image_id_b" in cols:
        return [(r["image_id_a"], r["image_id_b"]) for r in rows]
    gcol = next((c for c in cols if "group" in c.lower()), None)
    icol = "image_id" if "image_id" in cols else None
    if gcol and icol:
        byg = defaultdict(list)
        for r in rows:
            if r[gcol] not in ("", None):
                byg[r[gcol]].append(r[icol])
        for ids in byg.values():
            pairs += [(ids[0], x) for x in ids[1:]]
    return pairs

# ---------------------------------------------------------------- same photograph (crop-aware)

SAME_PHOTO_COS = 0.86
SAME_PHOTO_GEOM = 0.036
ADJACENT_COS = 0.70   # 'same sitting' sensitivity: adjacent exposures of one sitter (reporting only)
ADJACENT_GEOM = 0.12
# Second same-photograph criterion (reproductions / rescans / re-crops whose cosine is below 0.86):
# cosine >= REPRO_COS AND geometry <= REPRO_GEOM AND aspect ratios compatible AND independent
# evidence that the two files are the same print (filename-stem / accession match OR face-crop pHash).
# REPRO_GEOM is deliberately tighter than SAME_PHOTO_GEOM: low cosine is tolerated only when the
# landmark layout is almost identical, so unrelated pairs are not let in.
REPRO_COS = 0.60
REPRO_GEOM = 0.030
REPRO_ASPECT_MAX = 1.30   # max ratio between the two images' width/height
REPRO_PHASH_MAX = 10      # max Hamming distance (of 64 bits) between face-crop pHashes
REPRO_MIN_FACE = 32       # both face boxes at least this many px on their short side (tiny faces: landmark geometry is noise)
REPRO_STEM_MAX_FACES = 2  # a filename match counts only for images with <= this many faces (many photos of one school/group share a name)


def landmark_geometry(lm):
    """5 landmarks (x,y) -> geometry normalised by the eye line: origin at the eye midpoint,
    x axis along left-eye -> right-eye, unit = eye distance. Returns (5,2) or None."""
    lm = np.asarray(lm, dtype=np.float64)
    if lm.shape != (5, 2) or not np.isfinite(lm).all():
        return None
    d = lm[1] - lm[0]
    iod = float(np.hypot(*d))
    if iod < 1e-6:
        return None
    c, s = d / iod
    rot = np.array([[c, s], [-s, c]])  # rotates the eye line onto +x
    return ((lm - (lm[0] + lm[1]) / 2) @ rot.T) / iod


def geometry_diff(lm_a, lm_b):
    """Mean point distance (units of eye distance) between two normalised 5-point geometries;
    NaN when either is unusable. Two crops of one photograph give ~0; a different exposure of
    the same sitter differs by more (head turn, expression)."""
    ga, gb = landmark_geometry(lm_a), landmark_geometry(lm_b)
    if ga is None or gb is None:
        return float("nan")
    return float(np.linalg.norm(ga - gb, axis=1).mean())


def load_landmarks(det_dir, face_ids, face_images):
    """(N,5,2) landmarks aligned with the embedding index; NaN where unavailable."""
    out = np.full((len(face_ids), 5, 2), np.nan)
    cache = {}
    for i, (fid, im) in enumerate(zip(face_ids, face_images)):
        if im not in cache:
            p = Path(det_dir) / (im + ".json")
            cache[im] = {f["face_id"]: f.get("landmarks") for f in json.loads(p.read_text()).get("faces", [])} if p.exists() else {}
        lm = cache[im].get(fid)
        if lm is not None and np.asarray(lm).shape == (5, 2):
            out[i] = lm
    return out


def find_same_photo_pairs(emb, face_images, landmarks, cos_same=SAME_PHOTO_COS, geom_same=SAME_PHOTO_GEOM,
                          cos_adjacent=ADJACENT_COS, geom_adjacent=ADJACENT_GEOM, block=1024,
                          cos_repro=REPRO_COS, geom_repro=REPRO_GEOM, repro_check=None):
    """Face pairs from different images that look like the SAME PHOTOGRAPH (crops/rescans):
    criterion 1: cosine >= cos_same AND landmark geometry diff <= geom_same;
    criterion 2 (reproductions): cosine >= cos_repro AND geometry <= geom_repro AND
    repro_check(face_a, face_b) is true (aspect ratio compatible plus a filename/accession match
    or a small face-crop pHash distance; see ReproCheck). Without repro_check criterion 2 is off.
    Both give kind 'same_photo' (key 'criterion' = 1 or 2). Less strict 'adjacent_exposure'
    (cosine >= cos_adjacent, geometry <= geom_adjacent, not same_photo) is reporting-only.
    Returns dicts (face_a<face_b, image_a, image_b, cosine, geom_diff, kind, criterion), sorted by -cosine."""
    n = len(emb)
    imgs = np.array([{x: i for i, x in enumerate(dict.fromkeys(face_images))}[x] for x in face_images])
    low = min(cos_same, cos_adjacent) if repro_check is None else min(cos_same, cos_adjacent, cos_repro)
    out = []
    for s in range(0, n, block):
        S = emb[s:s + block] @ emb.T
        rows, cols = np.nonzero(S >= low)
        rows = rows + s
        keep = (rows < cols) & (imgs[rows] != imgs[cols])
        for a, b in zip(rows[keep], cols[keep]):
            c = float(emb[a] @ emb[b])
            g = geometry_diff(landmarks[a], landmarks[b])
            if not np.isfinite(g):
                continue
            crit = 0
            if c >= cos_same and g <= geom_same:
                kind, crit = "same_photo", 1
            elif repro_check is not None and c >= cos_repro and g <= geom_repro and repro_check(int(a), int(b)):
                kind, crit = "same_photo", 2
            elif c >= cos_adjacent and g <= geom_adjacent:
                kind = "adjacent_exposure"
            else:
                continue
            out.append(dict(face_a=int(a), face_b=int(b), image_a=face_images[a], image_b=face_images[b],
                            cosine=c, geom_diff=g, kind=kind, criterion=crit))
    out.sort(key=lambda r: (-r["cosine"], r["face_a"], r["face_b"]))
    return out


def name_keys(path):
    """(accession tokens, descriptive-name key) of one filename. The name key is the frozenset of
    alphabetic tokens (len>=3, no titles/generic words) of the normalised stem; it is only used
    when it has >= 2 tokens, so a bare surname never matches."""
    stem = D.normalise_stem(path)
    if not stem:
        return set(), None
    toks = stem.split()
    acc = {t for t in toks if t.startswith("acc:")}
    words = frozenset(t for t in toks if t.isalpha() and len(t) >= 3 and t not in P.TITLES
                      and not D._GENERIC.match(t))
    return acc, (words if len(words) >= 2 else None)


def stems_match(paths_a, paths_b):
    """True if any filename of A and any of B share an accession token or a descriptive name key."""
    ka = [name_keys(p) for p in paths_a]
    kb = [name_keys(p) for p in paths_b]
    for acc_a, nm_a in ka:
        for acc_b, nm_b in kb:
            if (acc_a & acc_b) or (nm_a is not None and nm_a == nm_b):
                return True
    return False


def face_crop_phash(path, box, margin=0.25, hash_size=8):
    """64-bit pHash (packed int) of the face crop (box [x,y,w,h] plus margin) on the EXIF-oriented
    grayscale image. None on failure."""
    try:
        import imagehash
        from PIL import Image, ImageOps
        im = ImageOps.exif_transpose(Image.open(path)).convert("L")
        x, y, w, h = box
        mx, my = w * margin, h * margin
        c = im.crop((int(max(0, x - mx)), int(max(0, y - my)), int(min(im.width, x + w + mx)), int(min(im.height, y + h + my))))
        return int(np.packbits(np.asarray(imagehash.phash(c, hash_size=hash_size).hash, dtype=bool).ravel()).view(">u8")[0])
    except Exception:
        return None


class ReproCheck:
    """Second-criterion evidence for a candidate face pair (callable on two face indexes):
      1. aspect ratios (width/height from the manifest) within aspect_max of each other, AND
      2. both face boxes have a short side >= min_face px, AND
      3. the two images share a filename-stem / accession match (stems_match; only when both images
         have <= stem_max_faces faces), OR their face-crop pHashes differ by <= phash_max bits
         (pHash computed lazily, only for pairs that already passed the cosine and geometry gates).
    Known limit: pHash cannot tell a reproduction from another exposure of the same sitting in a
    near-identical pose; such pairs get grouped too, which errs toward excluding near-neighbours
    (it can only lower the reported retrieval rates).
    face_images: image id per face; rows: manifest rows (path, aliases, width, height);
    face_boxes: [x,y,w,h] per face; hasher(path, box) -> packed int or None (injectable)."""

    def __init__(self, rows, face_images, face_boxes, root=".", aspect_max=REPRO_ASPECT_MAX,
                 phash_max=REPRO_PHASH_MAX, hasher=face_crop_phash, min_face=REPRO_MIN_FACE,
                 stem_max_faces=REPRO_STEM_MAX_FACES):
        self.rows = {r["image_id"]: r for r in rows}
        self.min_face, self.stem_max_faces = min_face, stem_max_faces
        self.n_faces = defaultdict(int)
        for im in face_images:
            self.n_faces[im] += 1
        self.face_images, self.boxes, self.root = face_images, face_boxes, Path(root)
        self.aspect_max, self.phash_max, self.hasher = aspect_max, phash_max, hasher
        self.cache = {}
        self.why = {}  # (face_a, face_b) -> 'stem' | 'phash'

    def _paths(self, r):
        try:
            al = list(json.loads(r.get("aliases") or "[]"))
        except ValueError:
            al = []
        return [r["path"]] + al

    def _aspect(self, r):
        try:
            return float(r["width"]) / float(r["height"])
        except (KeyError, ValueError, ZeroDivisionError, TypeError):
            return None

    def _hash(self, f):
        if f not in self.cache:
            box = self.boxes[f]
            self.cache[f] = None if box is None else self.hasher(self.root / self.rows[self.face_images[f]]["path"], box)
        return self.cache[f]

    def __call__(self, fa, fb):
        ra, rb = self.rows.get(self.face_images[fa]), self.rows.get(self.face_images[fb])
        if ra is None or rb is None:
            return False
        ar_a, ar_b = self._aspect(ra), self._aspect(rb)
        if ar_a is None or ar_b is None or max(ar_a / ar_b, ar_b / ar_a) > self.aspect_max:
            return False
        for f in (fa, fb):
            if self.boxes[f] is None or min(self.boxes[f][2:4]) < self.min_face:
                return False
        if (max(self.n_faces[self.face_images[fa]], self.n_faces[self.face_images[fb]]) <= self.stem_max_faces
                and stems_match(self._paths(ra), self._paths(rb))):
            self.why[(fa, fb)] = "stem"
            return True
        ha, hb = self._hash(fa), self._hash(fb)
        if ha is not None and hb is not None and bin(ha ^ hb).count("1") <= self.phash_max:
            self.why[(fa, fb)] = "phash"
            return True
        return False


def load_boxes(det_dir, face_ids, face_images):
    """Face boxes [x,y,w,h] aligned with the embedding index (None where unavailable)."""
    out = [None] * len(face_ids)
    cache = {}
    for i, (fid, im) in enumerate(zip(face_ids, face_images)):
        if im not in cache:
            p = Path(det_dir) / (im + ".json")
            cache[im] = {f["face_id"]: f.get("box") for f in json.loads(p.read_text()).get("faces", [])} if p.exists() else {}
        out[i] = cache[im].get(fid)
    return out


def same_photo_groups(pairs, kinds=("same_photo",)):
    """Union-find over the images of the pairs of the given kinds. Returns {image_id: root}
    for images that are in a multi-image group, and the list of image pairs."""
    uf = UnionFind()
    ip = []
    for r in pairs:
        if r["kind"] in kinds:
            uf.union(r["image_a"], r["image_b"])
            ip.append((r["image_a"], r["image_b"]))
    return {x: uf.find(x) for x in list(uf.p)}, ip


# ---------------------------------------------------------------- gallery

def build_gallery(face_ids, face_images, image_leads):
    """image_leads: image_id -> Lead (people.Lead). Gallery = faces of identified images with
    kind=single whose image has EXACTLY one detected face. Returns (gallery, image_level):
      gallery: list of (face_index, person_key)
      image_level: image_id -> person_key for single-kind images not assigned to a face
      (multi-face: lead applies to the image only; zero faces: nothing to label)."""
    per_image = defaultdict(list)
    for i, im in enumerate(face_images):
        per_image[im].append(i)
    gallery, image_level = [], {}
    for im, lead in image_leads.items():
        if lead.kind != "single":
            continue
        fs = per_image.get(im, [])
        if len(fs) == 1:
            gallery.append((fs[0], lead.person_key))
        else:
            image_level[im] = lead.person_key
    gallery.sort()
    return gallery, image_level

# ---------------------------------------------------------------- suggestions

def suggest(emb, face_group, gallery, k=5, chunk=256, queries=None):
    """Distinct-person top-k per query face using MAX similarity per person.

    emb: [N,D] L2-normalised. face_group: list/array of hashable group ids per face (faces in
    the same group as the query are excluded: same image, same source group, near-duplicate,
    same stem). gallery: list of (face_index, person_key). queries: face indexes (default all).
    Returns {face_index: [(person_key, score, supporting_face_index), ...]} best first.
    """
    n = len(emb)
    queries = list(range(n)) if queries is None else list(queries)
    out = {q: [] for q in queries}
    if not gallery or not queries:
        return out
    gallery = sorted(gallery, key=lambda t: (t[1], t[0]))
    g_face = np.array([g[0] for g in gallery])
    persons = [g[1] for g in gallery]
    uniq = []
    codes = []
    for p in persons:
        if not uniq or uniq[-1] != p:
            uniq.append(p)
        codes.append(len(uniq) - 1)
    codes = np.array(codes)
    starts = np.flatnonzero(np.r_[True, codes[1:] != codes[:-1]])
    ends = np.r_[starts[1:], len(codes)]
    gmat = emb[g_face]
    grp_ids = {}
    fgrp = np.array([grp_ids.setdefault(g, len(grp_ids)) for g in face_group])
    g_grp = fgrp[g_face]
    for s in range(0, len(queries), chunk):
        qi = np.array(queries[s:s + chunk])
        S = emb[qi] @ gmat.T
        S[fgrp[qi][:, None] == g_grp[None, :]] = -np.inf
        pm = np.maximum.reduceat(S, starts, axis=1)
        kk = min(k, pm.shape[1])
        top = np.argsort(-pm, axis=1, kind="stable")[:, :kk]
        for r, q in enumerate(qi):
            res = []
            for pc in top[r]:
                sc = pm[r, pc]
                if not np.isfinite(sc):
                    continue
                seg = S[r, starts[pc]:ends[pc]]
                sup = g_face[starts[pc] + int(np.argmax(seg))]
                res.append((uniq[pc], float(sc), int(sup)))
            out[int(q)] = res
    return out

# ---------------------------------------------------------------- links

def face_links(emb, face_images, face_group, threshold, block=1024, keep_same_group=False):
    """Pairs (a<b) with cosine >= threshold between faces in different images. Same-group
    pairs (near-duplicates etc.) are dropped unless keep_same_group (then flagged)."""
    n = len(emb)
    imgs = {x: i for i, x in enumerate(dict.fromkeys(face_images))}
    fi = np.array([imgs[x] for x in face_images])
    gs = {x: i for i, x in enumerate(dict.fromkeys(face_group))}
    fg = np.array([gs[x] for x in face_group])
    links = []
    for s in range(0, n, block):
        S = emb[s:s + block] @ emb.T
        rows, cols = np.nonzero(S >= threshold)
        rows = rows + s
        keep = (rows < cols) & (fi[rows] != fi[cols])
        for a, b, c in zip(rows[keep], cols[keep], S[rows[keep] - s, cols[keep]]):
            same = fg[a] == fg[b]
            if same and not keep_same_group:
                continue
            links.append((int(a), int(b), float(c), "same_group" if same else ""))
    links.sort(key=lambda t: (-t[2], t[0], t[1]))
    return links


def image_edges(links, face_images, max_faces=None):
    """Image-level edges: max cosine over face pairs. Returns {(ia, ib): score}.
    max_faces: only use links whose two images each contain <= max_faces detected faces
    (crowd photos otherwise bridge unrelated people into giant components)."""
    count = defaultdict(int)
    if max_faces is not None:
        for im in face_images:
            count[im] += 1
    best = {}
    for a, b, c, _ in links:
        if max_faces is not None and (count[face_images[a]] > max_faces or count[face_images[b]] > max_faces):
            continue
        ia, ib = sorted((face_images[a], face_images[b]))
        if (ia, ib) not in best or c > best[(ia, ib)]:
            best[(ia, ib)] = c
    return best


def face_edges(links, min_score=-1.0):
    """Face-level edges {(fa, fb): score} from links."""
    return {(a, b): c for a, b, c, _ in links if c >= min_score}


def components(edges, nodes=(), min_score=-1.0):
    """Union-find connected components over edges with score >= min_score.
    Returns {node: component_root}. Nodes with no edge are singletons."""
    uf = UnionFind(nodes)
    for (a, b), s in edges.items():
        if s >= min_score:
            uf.union(a, b)
    return {x: uf.find(x) for x in list(uf.p)}


def component_sizes(comp):
    cnt = defaultdict(int)
    for r in comp.values():
        cnt[r] += 1
    return sorted(cnt.values(), reverse=True)


def neighbourhood(edges, start, max_hops=2, min_score=-1.0):
    """Breadth-first 'looks like' chain from start. Returns {node: (hops, score_of_last_edge,
    via_node, weakest_edge_on_path)} excluding start; hop-limited so giant chains cannot form."""
    adj = defaultdict(list)
    for (a, b), s in edges.items():
        if s >= min_score:
            adj[a].append((b, s))
            adj[b].append((a, s))
    seen = {start: (0, 1.0, None, 1.0)}
    frontier = [start]
    for h in range(1, max_hops + 1):
        nxt = []
        for u in frontier:
            for v, s in sorted(adj[u], key=lambda t: (-t[1], t[0])):
                if v not in seen:
                    seen[v] = (h, s, u, min(s, seen[u][3]))
                    nxt.append(v)
        frontier = nxt
    seen.pop(start)
    return seen

# ---------------------------------------------------------------- evaluation (WEAK labels)

def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def cluster_bootstrap(values_by_cluster, n_boot=1000, seed=0):
    """values_by_cluster: list of (k_i, n_i). Resample clusters; returns 95% interval of sum k/sum n."""
    rng = np.random.default_rng(seed)
    arr = np.array(values_by_cluster, dtype=float)
    if len(arr) == 0:
        return (float("nan"), float("nan"))
    stats = []
    for _ in range(n_boot):
        idx = rng.integers(0, len(arr), len(arr))
        s = arr[idx].sum(axis=0)
        stats.append(s[0] / s[1] if s[1] else np.nan)
    return (float(np.nanpercentile(stats, 2.5)), float(np.nanpercentile(stats, 97.5)))


def pair_distributions(emb, gallery, face_group):
    """Cosines between gallery faces in different groups, split same-person / different-person."""
    idx = np.array([g[0] for g in gallery])
    per = np.array([g[1] for g in gallery])
    gmap = {}
    grp = np.array([gmap.setdefault(face_group[i], len(gmap)) for i in idx])
    S = emb[idx] @ emb[idx].T
    iu = np.triu_indices(len(idx), 1)
    ok = grp[iu[0]] != grp[iu[1]]
    a, b = iu[0][ok], iu[1][ok]
    same = per[a] == per[b]
    vals = S[a, b]
    return vals[same], vals[~same]


def threshold_at_far(diff_vals, far):
    if len(diff_vals) == 0:
        return float("nan")
    return float(np.quantile(diff_vals, 1.0 - far))


def person_units(gallery, face_group, alias_pairs=()):
    """Merge gallery people into 'person units' = connected components of
      (a) identical person_key (trivially one node),
      (b) alias_pairs [(key_a, key_b)] (possibly-same people: curator aliases AND unreviewed
          suggestions). Used ONLY to keep such people on one side of the split; labels and
          gallery keys are never changed,
      (c) people whose gallery faces share an exclusion group (same photograph / near-duplicate /
          same source): the same picture would sit in both halves otherwise.
    Returns {person_key: unit_id} (unit_id = smallest person_key of the unit)."""
    uf = UnionFind()
    people = sorted({p for _, p in gallery})
    for p in people:
        uf.find(p)
    for a, b in alias_pairs:  # keys absent from the gallery still link transitively
        uf.union(a, b)
    owner = {}
    for f, p in gallery:
        g = face_group[f]
        if g in owner:
            uf.union(owner[g], p)
        else:
            owner[g] = p
    roots = defaultdict(list)
    for p in people:
        roots[uf.find(p)].append(p)
    return {p: min(ms) for ms in roots.values() for p in ms}


def make_split(gallery, seed=0, units=None):
    """Seeded validation/test split of GALLERY PEOPLE (never of faces). With `units`
    ({person_key: unit_id}, see person_units) whole units are assigned to one half, so possibly-
    the-same people and people sharing a photograph never straddle the halves. Units containing
    a person with >=2 gallery faces (the only ones that can produce same-person pairs/queries)
    are placed first, each into the half that currently has fewer such people (ties alternate), so
    both halves get about the same number of them. Returns {'seed','validation','test','units'}
    where 'units' lists every unit that has more than one person."""
    n_faces = defaultdict(int)
    for _, p in gallery:
        n_faces[p] += 1
    unit_of = units or {}
    members = defaultdict(list)
    for p in sorted(n_faces):
        members[unit_of.get(p, p)].append(p)
    rng = np.random.default_rng(seed)
    keys = sorted(members)
    perm = [keys[i] for i in rng.permutation(len(keys))]
    n_multi = {u: sum(1 for p in members[u] if n_faces[p] >= 2) for u in keys}
    order = sorted(perm, key=lambda u: -(n_multi[u] > 0))  # stable: multi units first
    halves = ([], [])
    mcount = [0, 0]
    pcount = [0, 0]
    for u in order:
        if n_multi[u]:
            h = 0 if mcount[0] < mcount[1] else 1 if mcount[1] < mcount[0] else (pcount[0] > pcount[1])
        else:
            h = 0 if pcount[0] < pcount[1] else 1 if pcount[1] < pcount[0] else 0
        halves[int(h)].extend(members[u])
        mcount[int(h)] += n_multi[u]
        pcount[int(h)] += len(members[u])
    return dict(seed=seed, validation=sorted(halves[0]), test=sorted(halves[1]),
                units=[sorted(m) for u, m in sorted(members.items()) if len(m) > 1])


def assert_split_respects_units(split, units):
    """Raise AssertionError if a person unit has people in both halves, or a person is in both."""
    val, test = set(split["validation"]), set(split["test"])
    assert not (val & test), "person in both halves: %s" % sorted(val & test)
    by = defaultdict(set)
    for p in val | test:
        by[units.get(p, p)].add("V" if p in val else "T")
    bad = sorted(u for u, h in by.items() if len(h) > 1)
    assert not bad, "units straddle the halves: %s" % bad
    return True


def threshold_validated(emb, gallery, face_group, split, far=0.01):
    """Pick the cosine threshold at the target false-accept rate on VALIDATION people's pairs
    only, then report acceptance on TEST people's pairs (never used to choose it).
    Pairs are only formed inside one half, so halves never share a person."""
    out = {}
    val = set(split["validation"])
    test = set(split["test"])
    sv, dv = pair_distributions(emb, [g for g in gallery if g[1] in val], face_group)
    st, dt = pair_distributions(emb, [g for g in gallery if g[1] in test], face_group)
    thr = threshold_at_far(dv, far)
    def rate(v):
        return float((v >= thr).mean()) if len(v) and thr == thr else float("nan")
    out.update(far=far, value=thr,
               val_n_same=int(len(sv)), val_n_diff=int(len(dv)),
               val_far=rate(dv), val_tar=rate(sv),
               test_n_same=int(len(st)), test_n_diff=int(len(dt)),
               test_n_same_above=int((st >= thr).sum()) if thr == thr else 0,
               test_n_diff_above=int((dt >= thr).sum()) if thr == thr else 0,
               test_far=rate(dt), test_tar=rate(st))
    return out


def evaluate_weak(emb, face_images, face_group, gallery, image_labels, k=5, seed=0, far=0.01, split=None):
    """WEAK-label evaluation. Labels are filename leads; near-duplicates are not curator-confirmed.

    leave-one-image-out: every gallery face is a query; its group (same image/near-dups) is
    removed from the gallery; queries counted only if the true person still has >=1 other
    gallery face. Distractors = all other gallery people. With `split`, also reported per half.
    hide-the-lead: for every image with a single-kind lead whose person has >=2 labelled images:
      * single-face image: the face is the person's face; hit iff the person is in THAT face's
        suggestions (overlaps LOO by construction).
      * multi-face image: no face is labelled. Reported as 'any face' (person in the top-k of
        any face; optimistic, grows with face count) and 'best face' (only the face with the
        highest top-1 score is read). Neither is an accuracy; chance rises with faces.
    Threshold: chosen on validation people only (split) and reported on test people; without a
    split it is computed in-sample and flagged so.
    """
    sug = suggest(emb, face_group, gallery, k=k)
    n_by_person_faces = defaultdict(list)
    for f, p in gallery:
        n_by_person_faces[p].append(f)
    imgs_by_person = defaultdict(set)
    for im, p in image_labels.items():
        imgs_by_person[p].add(im)
    multi = {p for p, s in imgs_by_person.items() if len(s) >= 2}

    def remaining(p, group):
        return sum(1 for f in n_by_person_faces[p] if face_group[f] != group)

    loo = []  # (person, hit1, hitk)
    for f, p in gallery:
        if remaining(p, face_group[f]) < 1:
            continue
        res = [r[0] for r in sug[f]]
        loo.append((p, bool(res[:1] == [p]), p in res[:k]))
    out = {}
    out["_loo_rows"] = loo
    out["loo"] = _summ(loo, seed)
    out["loo"]["n_gallery_people"] = len(n_by_person_faces)
    out["loo"]["n_gallery_faces"] = len(gallery)
    if split:
        for half in ("validation", "test"):
            ppl = set(split[half])
            out["loo_" + half] = _summ([r for r in loo if r[0] in ppl], seed)

    faces_by_image = defaultdict(list)
    for i, im in enumerate(face_images):
        faces_by_image[im].append(i)
    hide = {"single": [], "multi_any": [], "multi_best": []}
    face_counts = []
    for im, p in image_labels.items():
        if p not in multi:
            continue
        fs = faces_by_image.get(im, [])
        if not fs:
            continue
        grp = face_group[fs[0]]
        if remaining(p, grp) < 1:
            continue
        sg = suggest(emb, face_group, gallery, k=k, queries=fs)
        if len(fs) == 1:
            r = [x[0] for x in sg[fs[0]]]
            hide["single"].append((p, r[:1] == [p], p in r))
            continue
        face_counts.append(len(fs))
        hide["multi_any"].append((p, any(sg[q][:1] and sg[q][0][0] == p for q in fs),
                                  any(p in [r[0] for r in sg[q]] for q in fs)))
        best = max(fs, key=lambda q: (sg[q][0][1] if sg[q] else -2.0, -q))
        rb = [x[0] for x in sg[best]]
        hide["multi_best"].append((p, rb[:1] == [p], p in rb))
    out["hide_single"] = _summ(hide["single"], seed)
    out["hide_multi_any"] = _summ(hide["multi_any"], seed)
    out["hide_multi_best"] = _summ(hide["multi_best"], seed)
    out["hide_multi_mean_faces"] = float(np.mean(face_counts)) if face_counts else float("nan")
    same, diff = pair_distributions(emb, gallery, face_group)
    out["pairs"] = dict(n_same=int(len(same)), n_diff=int(len(diff)),
                        same_mean=float(same.mean()) if len(same) else float("nan"),
                        diff_mean=float(diff.mean()) if len(diff) else float("nan"))
    if split:
        out["threshold"] = threshold_validated(emb, gallery, face_group, split, far)
        out["threshold"]["selected_on"] = "validation people only"
    else:
        thr = threshold_at_far(diff, far)
        out["threshold"] = dict(far=far, value=thr, selected_on="IN-SAMPLE (no split given)",
                                test_far=float((diff >= thr).mean()) if len(diff) else float("nan"),
                                test_tar=float((same >= thr).mean()) if len(same) else float("nan"),
                                test_n_same=int(len(same)), test_n_diff=int(len(diff)),
                                test_n_same_above=int((same >= thr).sum()) if len(same) else 0,
                                test_n_diff_above=int((diff >= thr).sum()) if len(diff) else 0)
    out["_same"], out["_diff"] = same, diff
    return out


# ---------------------------------------------------------------- label quality

def label_conflicts(emb, gallery, face_group, max_mean=0.35):
    """Keys whose gallery faces (different groups) look like different people: complete-linkage
    view (min pairwise cosine) plus mean intra-key cosine. Flags only; nothing is removed.
    Returns rows (key, n_faces, mean_cos, min_cos, max_cos) for keys with mean < max_mean."""
    by = defaultdict(list)
    for f, p in gallery:
        by[p].append(f)
    rows = []
    for p, fs in sorted(by.items()):
        vals = [float(emb[a] @ emb[b]) for i, a in enumerate(fs) for b in fs[i + 1:] if face_group[a] != face_group[b]]
        if vals and float(np.mean(vals)) < max_mean:
            rows.append((p, len(fs), float(np.mean(vals)), min(vals), max(vals)))
    return rows


def suggest_aliases(emb, gallery, face_group, min_cos=0.6):
    """Key pairs (a != b) that share a name token and have gallery faces in different groups with
    cosine >= min_cos. For human review only; never applied. Returns dicts sorted by -cosine."""
    by = defaultdict(list)
    for f, p in gallery:
        by[p].append(f)
    keys = sorted(by)
    toks = {p: {t for t in p.split() if len(t) >= 3} for p in keys}
    n_img = {p: len({face_group[f] for f in by[p]}) for p in keys}
    out = []
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            common = toks[a] & toks[b]
            if not common:
                continue
            S = emb[by[a]] @ emb[by[b]].T
            ok = np.array([[face_group[x] != face_group[y] for y in by[b]] for x in by[a]])
            if not ok.any():
                continue
            c = float(np.where(ok, S, -2).max())
            if c >= min_cos:
                keep, drop = sorted((a, b), key=lambda p: (-n_img[p], -len(p), p))[:2]
                out.append(dict(alias_key=drop, canonical_key=keep, cosine=c, shared_tokens=" ".join(sorted(common))))
    out.sort(key=lambda r: (-r["cosine"], r["alias_key"]))
    return out


def per_person_sensitivity(rows, cap=3, seed=0):
    """rows: (person, hit1, hitk) leave-one-image-out query outcomes. Returns
      per_person: [(person, n_queries, top1_hits, topk_hits)] sorted by -n_queries then name,
      leave_one_person_out: pooled top-1/top-k rate range (min, max) over dropping each person,
      without_largest: _summ of the rows without the person with most queries (ties: name),
      macro: mean of per-person top-1/top-k rates, with person bootstrap interval,
      capped: pooled rates where each person contributes at most `cap` queries (a person with n>cap
              queries is down-weighted by cap/n)."""
    byp = defaultdict(lambda: [0, 0, 0])
    for p, a, b in rows:
        byp[p][0] += 1
        byp[p][1] += int(a)
        byp[p][2] += int(b)
    per = sorted(((p, *v) for p, v in byp.items()), key=lambda t: (-t[1], t[0]))
    n = len(rows)
    out = dict(per_person=per, cap=cap)
    if not per:
        return out
    t1, tk = sum(t[2] for t in per), sum(t[3] for t in per)
    loo1 = [(t1 - t[2]) / (n - t[1]) for t in per if n - t[1] > 0]
    look = [(tk - t[3]) / (n - t[1]) for t in per if n - t[1] > 0]
    out["leave_one_person_out"] = dict(top1=(min(loo1), max(loo1)), topk=(min(look), max(look))) if loo1 else None
    big = per[0][0]
    out["largest_person_queries"] = per[0][1]
    out["without_largest"] = _summ([r for r in rows if r[0] != big], seed)
    r1 = np.array([t[2] / t[1] for t in per])
    rk = np.array([t[3] / t[1] for t in per])
    rng = np.random.default_rng(seed)
    idx = [rng.integers(0, len(per), len(per)) for _ in range(1000)]
    out["macro"] = dict(top1=float(r1.mean()), topk=float(rk.mean()),
                        top1_boot=(float(np.percentile([r1[i].mean() for i in idx], 2.5)), float(np.percentile([r1[i].mean() for i in idx], 97.5))),
                        topk_boot=(float(np.percentile([rk[i].mean() for i in idx], 2.5)), float(np.percentile([rk[i].mean() for i in idx], 97.5))))
    den = sum(min(t[1], cap) for t in per)
    out["capped"] = dict(top1=sum(t[2] * min(t[1], cap) / t[1] for t in per) / den,
                         topk=sum(t[3] * min(t[1], cap) / t[1] for t in per) / den, n_effective=den)
    return out


def _summ(rows, seed):
    n = len(rows)
    k1 = sum(r[1] for r in rows)
    k5 = sum(r[2] for r in rows)
    byp = defaultdict(lambda: [0, 0, 0])
    for p, a, b in rows:
        byp[p][0] += 1
        byp[p][1] += a
        byp[p][2] += b
    return dict(n_queries=n, n_people=len(byp), top1=k1, topk=k5,
                top1_rate=k1 / n if n else float("nan"), topk_rate=k5 / n if n else float("nan"),
                top1_wilson=wilson(k1, n), topk_wilson=wilson(k5, n),
                top1_boot=cluster_bootstrap([(v[1], v[0]) for v in byp.values()], seed=seed),
                topk_boot=cluster_bootstrap([(v[2], v[0]) for v in byp.values()], seed=seed))

# ---------------------------------------------------------------- IO

def write_csv(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def run_link_pipeline(emb, face_ids, face_images, manifest_rows, image_leads, dup_pairs=(),
                      group_pairs=(), threshold=0.4, k=5, keep_same_group=False, edge_max_faces=None):
    """Gallery -> suggestions -> face links -> image edges. Pure function over in-memory data."""
    groups = build_image_groups(manifest_rows, dup_pairs, group_pairs)
    face_group = [groups.get(im, im) for im in face_images]
    gallery, image_level = build_gallery(face_ids, face_images, image_leads)
    sug = suggest(emb, face_group, gallery, k=k)
    links = face_links(emb, face_images, face_group, threshold, keep_same_group=keep_same_group)
    edges = image_edges(links, face_images, edge_max_faces)
    return dict(groups=groups, face_group=face_group, gallery=gallery, image_level=image_level,
                suggestions=sug, links=links, edges=edges)
