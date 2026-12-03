"""Team review package (pure logic): item pools for the five review tasks.

Everything here is deterministic given the inputs and a seed. Nothing is ground truth:
suggestions are cosine similarities, names are filename leads. The reviewers' decisions
(collected through the page built by scripts/pipeline/build_review_package.py) are what become
verified labels, via scripts/analysis/merge_reviews.py.

Hashing contract shared with cv_experiments/js/reviewlogic.js (parity is unit-tested):
  hash32(s) = fmix32(fnv1a32(utf8(s))),  u = hash32 / 2**32
  reviewer key = lower-cased name with whitespace collapsed
  queue order = sort by u, where u = hash32('dbl|'+id) for doubly-reviewed items (same for
  every reviewer) and hash32(reviewer_key+'|'+id) for the others.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from collections import Counter, defaultdict

import numpy as np

from cv_experiments import linking as L
from cv_experiments import people as P

FORMAT = "museum-review-data-v1"
DEFAULTS = dict(
    seed=0, min_face_px=40, bin_edges=[0.20, 0.25, 0.30, 0.40],
    n_unid_top=240, n_unid_deep=60, n_ident_top=70, n_ident_deep=30,
    control_frac=0.20, control_low_max=0.10, dbl_frac=0.25, image_cap=3,
    n_adjacent=100, max_hops=2, min_score=0.4, weak_below=0.5, sug_k=5,
)
PAIR_KINDS = ("sug_unid", "sug_ident", "ctrl_low", "ctrl_name")


# ---------------------------------------------------------------- hashing / ordering

def fmix32(h):
    h &= 0xFFFFFFFF
    h ^= h >> 16
    h = (h * 0x85EBCA6B) & 0xFFFFFFFF
    h ^= h >> 13
    h = (h * 0xC2B2AE35) & 0xFFFFFFFF
    h ^= h >> 16
    return h


def fnv1a32(s):
    h = 0x811C9DC5
    for b in s.encode("utf-8"):
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


def hash32(s):
    return fmix32(fnv1a32(s))


def reviewer_key(name):
    return " ".join(str(name or "").strip().lower().split())


def order_key(item_id, dbl, rkey):
    return hash32(("dbl|" + item_id) if dbl else (rkey + "|" + item_id)) / 4294967296.0


def queue_order(items, reviewer):
    """items: dicts with 'id' and 'dbl'. Deterministic per reviewer name; doubly-reviewed items
    keep the same relative order for everybody and are spread uniformly through the queue."""
    rk = reviewer_key(reviewer)
    return sorted(items, key=lambda it: (order_key(it["id"], bool(it.get("dbl")), rk), it["id"]))


def stable_id(prefix, *parts):
    return prefix + hashlib.sha1("|".join(parts).encode()).hexdigest()[:10]


def pair_id(face_a, face_b):
    return stable_id("P", *sorted((face_a, face_b)))


def assign_dbl(ids, frac, seed, tag):
    """Exactly round(frac*N) ids (those with the smallest seeded hash) are 'doubly reviewed'."""
    ids = sorted(ids)
    ranked = sorted(ids, key=lambda i: (hash32("%s|%s|%s" % (seed, tag, i)), i))
    return set(ranked[:int(round(frac * len(ids)))])


def bin_label(score, edges):
    e = list(edges)
    if score < e[0]:
        return "<%.2f" % e[0]
    for lo, hi in zip(e, e[1:]):
        if lo <= score < hi:
            return "%.2f-%.2f" % (lo, hi)
    return ">=%.2f" % e[-1]


def bin_labels(edges):
    e = list(edges)
    return ["<%.2f" % e[0]] + ["%.2f-%.2f" % (a, b) for a, b in zip(e, e[1:])] + [">=%.2f" % e[-1]]


# ---------------------------------------------------------------- loading helpers

def load_detections(det_dir):
    from pathlib import Path
    out = {}
    for p in sorted(Path(det_dir).glob("*.json")):
        if p.name.startswith("_"):
            continue
        d = json.loads(p.read_text())
        out[d["image_id"]] = d.get("faces", [])
    return out


# ---------------------------------------------------------------- pair pool

class _Sampler:
    def __init__(self, rng, edges, cap):
        self.rng, self.edges, self.cap = rng, edges, cap
        self.used_pairs = set()
        self.img_use = Counter()

    def take(self, cands, n):
        """Stratified by score bin, then random within a bin. cands: dicts with fa,fb,ia,ib,score.
        Pairs already used and images over the per-image cap are skipped. Returns <= n items."""
        by_bin = defaultdict(list)
        for c in sorted(cands, key=lambda c: pair_id(c["fa"], c["fb"])):
            by_bin[bin_label(c["score"], self.edges)].append(c)
        for b in by_bin.values():
            self.rng.shuffle(b)
        order = [b for b in bin_labels(self.edges) if b in by_bin]
        chosen = []
        while len(chosen) < n and order:
            for b in list(order):
                if len(chosen) >= n:
                    break
                lst = by_bin[b]
                pick = None
                while lst:
                    c = lst.pop()
                    pid = pair_id(c["fa"], c["fb"])
                    if pid in self.used_pairs:
                        continue
                    if self.img_use[c["ia"]] >= self.cap or self.img_use[c["ib"]] >= self.cap:
                        continue
                    pick = c
                    break
                if pick is None:
                    order.remove(b)
                    continue
                self.used_pairs.add(pair_id(pick["fa"], pick["fb"]))
                self.img_use[pick["ia"]] += 1
                self.img_use[pick["ib"]] += 1
                chosen.append(pick)
        return chosen

    def claim(self, c):
        pid = pair_id(c["fa"], c["fb"])
        if pid in self.used_pairs or self.img_use[c["ia"]] >= self.cap or self.img_use[c["ib"]] >= self.cap:
            return False
        self.used_pairs.add(pid)
        self.img_use[c["ia"]] += 1
        self.img_use[c["ib"]] += 1
        return True


def build_pair_pool(face_ids, face_images, face_group, emb, face_width, face_cat, face_key,
                    suggestion_rows, alias_pairs=(), cfg=None):
    """Returns list of pair dicts (without dbl/orientation) for task 'Same person?'.

    face_* are aligned with emb rows. face_cat: category of the face's image. face_key: filename
    person_key for faces of single-face identified images with a 'single' lead, else None (used
    only for different-name controls). suggestion_rows: face_suggestions.csv rows.
    Never pairs two faces of the same image or of the same exclusion group (same photograph,
    near-duplicate, shared stem)."""
    c = dict(DEFAULTS)
    c.update(cfg or {})
    edges = c["bin_edges"]
    idx = {f: i for i, f in enumerate(face_ids)}
    rng = random.Random(c["seed"])
    smp = _Sampler(rng, edges, c["image_cap"])
    min_px = c["min_face_px"]

    def eligible(i, j):
        return (i != j and face_images[i] != face_images[j] and face_group[i] != face_group[j]
                and face_width[i] >= min_px and face_width[j] >= min_px)

    def cand(i, j, score=None):
        if score is None:
            score = float(emb[i] @ emb[j])
        return dict(fa=face_ids[i], fb=face_ids[j], ia=face_images[i], ib=face_images[j], score=score)

    pools = {"unid": {"top": [], "deep": []}, "ident": {"top": [], "deep": []}}
    for r in suggestion_rows:
        rk = int(r["rank"])
        if rk > 3:
            continue
        q, s = idx.get(r["face_id"]), idx.get(r.get("supporting_face_id", ""))
        if q is None or s is None or not eligible(q, s):
            continue
        kind = "ident" if face_cat[q] == "identified" else "unid"
        d = cand(q, s, float(r["score"]))
        d.update(rank=rk, sug_key=r["person_key"], own_key=face_key[q] or "")
        pools[kind]["top" if rk == 1 else "deep"].append(d)
    plan = [("sug_unid", pools["unid"]["top"], c["n_unid_top"]), ("sug_unid", pools["unid"]["deep"], c["n_unid_deep"]),
            ("sug_ident", pools["ident"]["top"], c["n_ident_top"]), ("sug_ident", pools["ident"]["deep"], c["n_ident_deep"])]
    real = []
    for prov, cands, n in plan:
        for d in smp.take(cands, n):
            d["prov"] = prov
            d["sn"] = int(bool(d.get("own_key")) and d["own_key"] == d.get("sug_key"))
            real.append(d)

    n_ctrl = int(round(len(real) * c["control_frac"] / (1.0 - c["control_frac"]))) if c["control_frac"] < 1 else 0
    n_low = (n_ctrl + 1) // 2
    n_name = n_ctrl - n_low
    elig = [i for i in range(len(face_ids)) if face_width[i] >= min_px]
    # different-name controls: faces carrying a filename name, different names, not alias-related
    alias_set = {frozenset(p) for p in alias_pairs}
    named = [i for i in elig if face_key[i]]
    name_ctrl = []
    attempts = 0
    while named and len(name_ctrl) < n_name and attempts < 200 * max(n_name, 1):
        attempts += 1
        i, j = rng.choice(named), rng.choice(named)
        if not eligible(i, j) or face_key[i] == face_key[j] or frozenset((face_key[i], face_key[j])) in alias_set:
            continue
        d = cand(i, j)
        if smp.claim(d):
            d.update(prov="ctrl_name", rank=0, sn=0)
            name_ctrl.append(d)
    n_low += n_name - len(name_ctrl)  # unavailable name controls are replaced by low-score controls
    low_ctrl = []
    attempts = 0
    while elig and len(low_ctrl) < n_low and attempts < 400 * max(n_low, 1):
        attempts += 1
        i, j = rng.choice(elig), rng.choice(elig)
        if not eligible(i, j):
            continue
        s = float(emb[i] @ emb[j])
        if s > c["control_low_max"]:
            continue
        d = cand(i, j, s)
        if smp.claim(d):
            d.update(prov="ctrl_low", rank=0, sn=0)
            low_ctrl.append(d)
    pool = real + name_ctrl + low_ctrl
    out = []
    for d in pool:
        pid = pair_id(d["fa"], d["fb"])
        a, b = d["fa"], d["fb"]
        ia, ib = d["ia"], d["ib"]
        if hash32("flip|" + pid) & 1:  # random side so the suggested face is not always on one side
            a, b, ia, ib = b, a, ib, ia
        out.append(dict(id=pid, fa=a, fb=b, ia=ia, ib=ib, prov=d["prov"], rank=int(d["rank"]),
                        score=round(float(d["score"]), 4), bin=bin_label(d["score"], edges), sn=int(d["sn"])))
    out.sort(key=lambda p: p["id"])
    dbl = assign_dbl([p["id"] for p in out], c["dbl_frac"], c["seed"], "pair")
    for p in out:
        p["dbl"] = int(p["id"] in dbl)
    return out


# ---------------------------------------------------------------- other tasks

def build_label_items(manifest_rows, faces_by_image, dbl_frac=0.25, seed=0, exclude=()):
    """One item per photo with a filename name: identified photos and album photos whose file name gave a lead.
    Album leads are normalised like build_people_leads does (long first-name lists become 'group' captions) and carry the
    album folder name (`album`) so the reviewer sees where the face comes from. `src` is the manifest category.
    Images in `exclude` (e.g. the blind annotation subset) are left out."""
    items = []
    skip = set(exclude)
    for r in manifest_rows:
        if r.get("category") not in ("identified", "album") or not r.get("name_lead") or r["image_id"] in skip:
            continue
        unc = int(r.get("name_lead_uncertain") or 0)
        lead = P.normalize_lead(r["name_lead"], unc)
        album = ""
        if r["category"] == "album":
            if lead.kind == "none":
                continue
            lead = P._album_adjust(lead, unc, r.get("album", ""))
            album = r.get("album", "") or ""
        it = dict(id=r["image_id"], name=r["name_lead"], key=lead.person_key, kind=lead.kind, unc=unc,
                  nf=len(faces_by_image.get(r["image_id"], [])), src=r["category"])
        if album:
            it["album"] = album
        items.append(it)
    items.sort(key=lambda x: x["id"])
    dbl = assign_dbl([x["id"] for x in items], dbl_frac, seed, "label")
    for x in items:
        x["dbl"] = int(x["id"] in dbl)
    return items


def add_album_context(pairs, dups, aliases, album_of):
    """Adds the album folder name next to faces/photos that come from an album. album_of(image_id) -> folder name or ''.
    Keys are only added when at least one side has an album: pairs/dups get aa/ab (album of side a/b), aliases get
    aa/ab as lists parallel to ia/ib. Mutates and returns the lists."""
    for p in pairs:
        a, b = album_of(p["ia"]), album_of(p["ib"])
        if a:
            p["aa"] = a
        if b:
            p["ab"] = b
    for d in dups:
        a, b = album_of(d["a"]), album_of(d["b"])
        if a:
            d["aa"] = a
        if b:
            d["ab"] = b
    for al in aliases:
        la, lb = [album_of(i) for i in al["ia"]], [album_of(i) for i in al["ib"]]
        if any(la):
            al["aa"] = la
        if any(lb):
            al["ab"] = lb
    return pairs, dups, aliases


def dup_id(a, b):
    return stable_id("D", *sorted((a, b)))


def build_dup_items(dup_candidates, dup_decisions, same_photo_rows, valid_images, n_adjacent=100,
                    dbl_frac=0.25, seed=0):
    """Image-pair items: duplicate candidates (not already decided by the curator), same-photograph
    pairs (collapsed from face pairs) and a seeded sample of adjacent-exposure pairs."""
    decided = set()
    for r in dup_decisions:
        if (r.get("decision") or "").strip() in ("confirm", "reject"):
            decided.add(frozenset((r["image_id_a"], r["image_id_b"])))
    pairs = {}  # frozenset -> dict

    def add(a, b, src, score, rank):
        if a == b or a not in valid_images or b not in valid_images:
            return
        k = frozenset((a, b))
        cur = pairs.get(k)
        if cur is None or rank < cur["_rank"]:
            x, y = sorted((a, b))
            pairs[k] = dict(id=dup_id(a, b), a=x, b=y, src=src, score=round(score, 4), _rank=rank)
    for r in dup_candidates:
        if frozenset((r["image_id_a"], r["image_id_b"])) in decided:
            continue
        add(r["image_id_a"], r["image_id_b"], "dup_candidate:" + r.get("reason", ""), -float(r.get("phash_dist") or 0), 0)
    adj = {}
    for r in same_photo_rows:
        cos = float(r.get("cosine") or 0)
        if r.get("kind") == "same_photo":
            add(r["image_a"], r["image_b"], "same_photo:c%s" % (r.get("criterion") or ""), cos, 1)
        elif r.get("kind") == "adjacent_exposure":
            k = frozenset((r["image_a"], r["image_b"]))
            if k not in adj or cos > adj[k][2]:
                adj[k] = (r["image_a"], r["image_b"], cos)
    taken = [v for k, v in sorted(adj.items(), key=lambda kv: sorted(kv[0])) if k not in pairs]
    rng = random.Random("%s|adjacent" % seed)
    rng.shuffle(taken)
    for a, b, cos in taken[:n_adjacent]:
        add(a, b, "adjacent_exposure", cos, 2)
    items = []
    for p in pairs.values():
        p.pop("_rank")
        items.append(p)
    items.sort(key=lambda x: x["id"])
    dbl = assign_dbl([x["id"] for x in items], dbl_frac, seed, "dup")
    for x in items:
        x["dbl"] = int(x["id"] in dbl)
    return items


def alias_id(alias_key, canonical_key):
    return stable_id("A", alias_key, canonical_key)


def build_alias_items(alias_rows, people_rows, max_photos=4, dbl_frac=0.25, seed=0, exclude=()):
    people = {r["person_key"]: r for r in people_rows}
    skip = set(exclude)

    def info(k):
        r = people.get(k)
        if not r:
            return k, []
        return r["display_name"], [i for i in sorted(json.loads(r["image_ids"])) if i not in skip][:max_photos]
    items = []
    for r in alias_rows:
        a, c = (r["alias_key"] or "").strip().lower(), (r["canonical_key"] or "").strip().lower()
        if not a or not c or a == c:
            continue
        na, ia = info(a)
        nc, ic = info(c)
        items.append(dict(id=alias_id(a, c), a=a, b=c, na=na, nb=nc, ia=ia, ib=ic))
    items.sort(key=lambda x: x["id"])
    dbl = assign_dbl([x["id"] for x in items], dbl_frac, seed, "alias")
    for x in items:
        x["dbl"] = int(x["id"] in dbl)
    return items


def workload_estimate(counts, sec_per_item=25.0):
    """minutes per task if one reviewer did every item at sec_per_item seconds each (25 s is the pace one person measured on the
    'Same person?' task: 11 answers in 5 minutes; it is a planning figure, the app measures each reviewer's own pace)."""
    return {k: round(v * sec_per_item / 60.0, 1) for k, v in counts.items()}


# ---------------------------------------------------------------- small first package (--pairs-limit and friends)

SMALL_FIRST_ASK = dict(pairs=50, labels=30, dups=20, aliases=12, groups=10)
# Held-out decision cutoff on cosine similarity: 0.277, chosen on validation people only (docs/results/poc_linking_report.md, section
# "Threshold"); on test people it accepted 30 of 33 same-person pairs and 37 of 7699 different-person pairs. Only ~33 same-person test
# pairs back it, so "near the cutoff" means "where the model's own score cannot settle the answer", nothing more.
HELD_OUT_CUTOFF = 0.277
SMALL_IMAGE_CAP = 2   # a photograph appears in at most this many selected pairs (more variety for a short ask)


def _take(order, n, used, image_cap):
    """Greedy: the first n pairs of `order` whose photographs are not over `image_cap` uses; `used` (Counter) is updated."""
    got = []
    for p in order:
        if len(got) >= n:
            break
        if used[p["ia"]] >= image_cap or used[p["ib"]] >= image_cap:
            continue
        used[p["ia"]] += 1
        used[p["ib"]] += 1
        got.append(p)
    return got


def select_small_pairs(pairs, limit, cutoff=HELD_OUT_CUTOFF, seed=0, strategy="informative", anchors=10, margin=0.10,
                       same_group=None, blocked_images=(), image_cap=SMALL_IMAGE_CAP):
    """About `limit` pairs for a first, short ask. Returns (selected pairs in review order, report).
    never included: pairs touching `blocked_images` (the blind subset) and pairs for which same_group(pair) is true (same photograph).
    strategy 'informative' = most informative first:
      * `anchors` clear positives (real suggestions scoring >= cutoff + margin) and `anchors` clear negatives (the deliberately unrelated
        low-score pairs, then different-name pairs), sampled with a seeded RNG, so the reviewers' answers calibrate the answer key;
      * the rest: real suggestions whose score is nearest the cutoff (uncertain: the model cannot settle them), nearest first.
      Review order (field `pri`, 1 = first): uncertain pairs nearest the cutoff first, with the anchors spread evenly through the list
      (positive and negative alternating), so that the shared core every reviewer sees first contains both kinds.
    strategy 'random' = a seeded random sample of the whole pool (no anchors; same exclusions).
    Deterministic given the inputs and the seed. Anchors fall short (and the report says so) when the pool has too few."""
    blocked = set(blocked_images)
    ok = [p for p in sorted(pairs, key=lambda p: p["id"]) if p["ia"] not in blocked and p["ib"] not in blocked and p["ia"] != p["ib"]
          and not (same_group and same_group(p))]
    removed = len(pairs) - len(ok)
    rep = dict(strategy=strategy, limit=limit, cutoff=cutoff, margin=margin, seed=seed, pool=len(pairs), excluded_blind_or_same_photograph=removed)
    used = Counter()
    if strategy == "random":
        order = sorted(ok, key=lambda p: (hash32("%s|small|random|%s" % (seed, p["id"])), p["id"]))
        sel = _take(order, limit, used, image_cap)
        out = [dict(p, pri=k + 1) for k, p in enumerate(sel)]
        rep.update(selected=len(out), anchors_positive=0, anchors_negative=0, uncertain=len(out))
        return out, rep
    if strategy != "informative":
        raise ValueError("unknown strategy %r" % (strategy,))
    n_anchor = min(anchors, limit // 5)
    real = [p for p in ok if p["prov"] in ("sug_unid", "sug_ident")]
    pos_pool = [p for p in real if p["score"] >= cutoff + margin]
    neg_pool = [p for p in ok if p["prov"] == "ctrl_low"] + [p for p in ok if p["prov"] == "ctrl_name"]
    rng = random.Random("%s|small|anchors" % seed)

    def sample(pool):
        pool = list(pool)
        rng.shuffle(pool)
        return pool
    pos = _take(sample(pos_pool), n_anchor, used, image_cap)
    neg = _take(sample([p for p in neg_pool if p["prov"] == "ctrl_low"]) + sample([p for p in neg_pool if p["prov"] == "ctrl_name"]), n_anchor, used, image_cap)
    chosen = {p["id"] for p in pos + neg}
    near = sorted((p for p in real if p["id"] not in chosen and p["score"] < cutoff + margin), key=lambda p: (abs(p["score"] - cutoff), p["id"]))
    unc = _take(near, limit - len(pos) - len(neg), used, image_cap)
    if len(unc) + len(pos) + len(neg) < limit:   # pool too thin under the photograph cap: top up from the pool, nearest first
        rest = [p for p in near if p not in unc]
        unc += _take(rest, limit - len(unc) - len(pos) - len(neg), used, 10 ** 6)
    anchors_in_order = []
    for k in range(max(len(pos), len(neg))):
        if k < len(pos):
            anchors_in_order.append(pos[k])
        if k < len(neg):
            anchors_in_order.append(neg[k])
    total = len(unc) + len(anchors_in_order)
    na, merged, ui, ai = len(anchors_in_order), [], 0, 0
    for slot in range(total):                     # an anchor takes the slot when the evenly spaced running quota steps up
        if ai < na and (ai < ((slot + 1) * na + total // 2) // total or ui >= len(unc)):
            merged.append(anchors_in_order[ai])
            ai += 1
        else:
            merged.append(unc[ui])
            ui += 1
    out = [dict(p, pri=k + 1) for k, p in enumerate(merged)]
    rep.update(selected=len(out), anchors_positive=len(pos), anchors_negative=len(neg), uncertain=len(unc),
               uncertain_score_min=round(min((p["score"] for p in unc), default=0.0), 4), uncertain_score_max=round(max((p["score"] for p in unc), default=0.0), 4),
               anchor_positive_score_min=round(min((p["score"] for p in pos), default=0.0), 4),
               anchor_negative_score_max=round(max((p["score"] for p in neg), default=0.0), 4),
               anchor_pool_positive=len(pos_pool), anchor_pool_negative=len(neg_pool),
               anchor_slots_in_first_20=sum(1 for p in merged[:20] if p in pos or p in neg),
               rule="anchors: %d clear positives (real suggestions with score >= cutoff %.3f + margin %.2f) and %d clear negatives (low-score controls, then different-name controls), "
                    "seeded; the rest: real suggestions nearest the cutoff first; anchors spread evenly through the order" % (len(pos), cutoff, margin, len(neg)))
    return out, rep


def select_small_items(items, limit, seed, tag, prefer=None, family=None):
    """Deterministic small sample of label / same-photograph / alias items for a first ask. prefer(item) -> smaller = earlier (tiers);
    family(item) -> a group name, groups are taken round robin (a mix of kinds). Within a tier the order is a seeded hash. Returns
    (items in id order, report)."""
    key = lambda it: ((prefer(it) if prefer else 0), hash32("%s|small|%s|%s" % (seed, tag, it["id"])), it["id"])  # noqa: E731
    ordered = sorted(items, key=key)
    if family:
        fam = {}
        for it in ordered:
            fam.setdefault(family(it), []).append(it)
        names = sorted(fam)
        ordered = []
        while any(fam[n] for n in names):
            for n in names:
                if fam[n]:
                    ordered.append(fam[n].pop(0))
    sel = ordered[:limit]
    return sorted(sel, key=lambda it: it["id"]), dict(limit=limit, pool=len(items), selected=len(sel), seed=seed)


def select_small_ids(ids, limit, seed, tag):
    """First `limit` of ids by a seeded hash (groups set for a first ask); returned in the original order."""
    keep = set(sorted(ids, key=lambda i: (hash32("%s|small|%s|%s" % (seed, tag, i)), i))[:limit])
    return [i for i in ids if i in keep]


# ---------------------------------------------------------------- 'looks like' neighbours (Browse, Photo page, Graph)

NEIGHBORS_FORMAT = "museum-neighbors-v1"
NEIGHBORS_K = 8


def build_neighbors(face_ids, face_images, face_group, emb, face_width=None, k=NEIGHBORS_K, min_face_px=0, blocked_images=()):
    """For every face, its `k` most similar faces from OTHER photographs, by cosine similarity (embeddings are L2-normalised).
    Returns {face_id: [(neighbour_face_id, cosine), ...]} best first; faces with no eligible neighbour are left out.
      * the same image and every face of the same same-photograph/near-duplicate group (`face_group`, the groups the pair tasks use) are
        never neighbours, so a copy of the photograph can not be 'the most similar face';
      * faces of `blocked_images` (the blind annotation subset) are neither a source nor a target: they are removed before anything is computed;
      * faces narrower than `min_face_px` (when face_width is given) are neither source nor target;
      * ties are broken by face id, so the result is deterministic. Only ids and cosines leave this function (never an embedding)."""
    blocked = set(blocked_images)
    keep = [i for i in range(len(face_ids)) if face_images[i] not in blocked and (face_width is None or float(face_width[i]) >= min_face_px)]
    if len(keep) < 2:
        return {}
    ids = [face_ids[i] for i in keep]
    imgs = [face_images[i] for i in keep]
    grp = [face_group[i] for i in keep]
    e = np.asarray(emb)[keep].astype(np.float64)
    sims = e @ e.T
    gcode = {}
    gv = np.array([gcode.setdefault(g, len(gcode)) for g in grp])
    sims[gv[:, None] == gv[None, :]] = -np.inf          # same group (includes the same image and the face itself)
    icode = {}
    iv = np.array([icode.setdefault(g, len(icode)) for g in imgs])
    sims[iv[:, None] == iv[None, :]] = -np.inf
    order = sorted(range(len(ids)), key=lambda j: ids[j])  # tie-break rank: by face id
    rank_of = np.empty(len(ids), dtype=np.int64)
    rank_of[order] = np.arange(len(ids))
    out = {}
    for s in range(len(ids)):
        row = sims[s]
        best = np.lexsort((rank_of, -row))[:k]           # best cosine first, then face id (exact ties are deterministic)
        best = [int(j) for j in best if np.isfinite(row[j])]
        if best:
            out[ids[s]] = [(ids[j], round(float(row[j]), 4)) for j in best]
    return out


def neighbors_section(neigh, k=NEIGHBORS_K, min_face_px=0):
    """JSON-ready neighbours file (neighbors.json): {format, k, min_face_px, faces: {face_id: [[neighbour, cosine], ...]}}."""
    return {"format": NEIGHBORS_FORMAT, "k": int(k), "min_face_px": int(min_face_px),
            "faces": {f: [[n, c] for n, c in v] for f, v in sorted(neigh.items())}}


def neighbors_bytes(section):
    return json.dumps(section, sort_keys=True, separators=(",", ":")).encode("utf-8")
