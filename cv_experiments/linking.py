"""Person linking (task L1): gallery, distinct-person suggestions, face links, link graph,
weak-label evaluation. Everything here is a SUGGESTION from cosine similarity of L2-normalised
embeddings; nothing is a confirmed identity. Leads are filename text, not ground truth.
"""
from __future__ import annotations

import csv
import json
import math
import re
from collections import defaultdict
from pathlib import Path

import numpy as np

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


STEM_RES = re.compile(r"\s*\(\d+x\d+\)\s*$")


def stem_key(path: str) -> str:
    stem = Path(path).stem
    stem = STEM_RES.sub("", stem)
    stem = re.sub(r"\s*\(\d+\)\s*$", "", stem)
    return re.sub(r"[^a-z0-9]+", "", stem.lower())


def build_image_groups(manifest_rows, dup_pairs=(), group_pairs=()):
    """image_id -> group id. Same group = same source / near-duplicate candidate / same
    filename stem (any alias). Used to exclude trivially related photos from suggestions."""
    uf = UnionFind(r["image_id"] for r in manifest_rows)
    by_stem = defaultdict(list)
    for r in manifest_rows:
        paths = [r["path"]]
        try:
            paths += list(json.loads(r.get("aliases") or "[]"))
        except ValueError:
            pass
        for k in {stem_key(p) for p in paths}:
            if len(k) >= 4 and not re.fullmatch(r"\d+", k):
                by_stem[k].append(r["image_id"])
    for ids in by_stem.values():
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


def image_edges(links, face_images):
    """Image-level edges: max cosine over face pairs. Returns {(ia, ib): score}."""
    best = {}
    for a, b, c, _ in links:
        ia, ib = sorted((face_images[a], face_images[b]))
        if (ia, ib) not in best or c > best[(ia, ib)]:
            best[(ia, ib)] = c
    return best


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
    via_node)} excluding start; hop-limited so giant chains cannot form."""
    adj = defaultdict(list)
    for (a, b), s in edges.items():
        if s >= min_score:
            adj[a].append((b, s))
            adj[b].append((a, s))
    seen = {start: (0, 1.0, None)}
    frontier = [start]
    for h in range(1, max_hops + 1):
        nxt = []
        for u in frontier:
            for v, s in sorted(adj[u], key=lambda t: (-t[1], t[0])):
                if v not in seen:
                    seen[v] = (h, s, u)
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


def evaluate_weak(emb, face_images, face_group, gallery, image_labels, k=5, seed=0, far=0.01):
    """WEAK-label evaluation. Labels are filename leads; near-duplicates are not curator-confirmed.

    leave-one-image-out: every gallery face is a query; its group (same image/near-dups) is
    removed from the gallery; queries counted only if the true person still has >=1 other
    gallery face. Distractors = all other gallery people.
    hide-the-lead: for every (person, image) with person in >=2 labelled images (any images
    with a single-kind lead, including multi-face ones), the image's label is withheld and
    all its detected faces are queried; recovered if the person is in top-1/top-k of ANY face.
    image_labels: image_id -> person_key for all single-kind lead images.
    """
    sug = suggest(emb, face_group, gallery, k=k)
    g_person = {f: p for f, p in gallery}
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
    out["loo"] = _summ(loo, seed)
    out["loo"]["n_gallery_people"] = len(n_by_person_faces)
    out["loo"]["n_gallery_faces"] = len(gallery)

    faces_by_image = defaultdict(list)
    for i, im in enumerate(face_images):
        faces_by_image[im].append(i)
    hide = {"single_face": [], "multi_face": []}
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
        h1 = any(sg[q][:1] and sg[q][0][0] == p for q in fs)
        hk = any(p in [r[0] for r in sg[q]] for q in fs)
        hide["single_face" if len(fs) == 1 else "multi_face"].append((p, h1, hk))
    out["hide_single"] = _summ(hide["single_face"], seed)
    out["hide_multi"] = _summ(hide["multi_face"], seed)
    same, diff = pair_distributions(emb, gallery, face_group)
    out["pairs"] = dict(n_same=int(len(same)), n_diff=int(len(diff)),
                        same_mean=float(same.mean()) if len(same) else float("nan"),
                        diff_mean=float(diff.mean()) if len(diff) else float("nan"))
    thr = threshold_at_far(diff, far)
    out["threshold"] = dict(far=far, value=thr,
                            far_check=float((diff >= thr).mean()) if len(diff) else float("nan"),
                            n_diff_above=int((diff >= thr).sum()) if len(diff) else 0,
                            tar=float((same >= thr).mean()) if len(same) else float("nan"),
                            n_same_above=int((same >= thr).sum()) if len(same) else 0)
    out["_same"], out["_diff"] = same, diff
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
                      group_pairs=(), threshold=0.4, k=5, keep_same_group=False):
    """Gallery -> suggestions -> face links -> image edges. Pure function over in-memory data."""
    groups = build_image_groups(manifest_rows, dup_pairs, group_pairs)
    face_group = [groups.get(im, im) for im in face_images]
    gallery, image_level = build_gallery(face_ids, face_images, image_leads)
    sug = suggest(emb, face_group, gallery, k=k)
    links = face_links(emb, face_images, face_group, threshold, keep_same_group=keep_same_group)
    edges = image_edges(links, face_images)
    return dict(groups=groups, face_group=face_group, gallery=gallery, image_level=image_level,
                suggestions=sug, links=links, edges=edges)
