"""Team review package (pure logic): item pools for the five review tasks.

Everything here is deterministic given the inputs and a seed. Nothing is ground truth:
suggestions are cosine similarities, names are filename leads. The reviewers' decisions
(collected through the page built by scripts/build_review_package.py) are what become
verified labels, via scripts/merge_reviews.py.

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


def workload_estimate(counts, sec_per_item=4.0):
    """minutes per task if one reviewer did every item at sec_per_item seconds each."""
    return {k: round(v * sec_per_item / 60.0, 1) for k, v in counts.items()}
