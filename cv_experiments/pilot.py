"""Pilot selection (task A4): seeded, stratified, dedup-aware sample of images for annotation.

Strata cell = category x long-edge size bin x detected-face-count bin. The sample is built from
mandatory quotas first (zero-face images, images whose detections are all low score), then
round-robin over cells with >=1 detected face (cells visited in a seeded random order, repeated passes) until n images are
chosen. Within a cell, images with a repeated single-person lead are preferred. At most one image
per source group is selected. Filenames/leads are selection hints only, never ground truth.
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path

CATEGORIES = ("identified", "unidentified", "album")
SIZE_BINS = (("small", 0, 800), ("medium", 801, 1500), ("large", 1501, 10 ** 9))  # long edge, px
FACE_BINS = ("0", "1", "2-3", "4+")
DEFAULTS = {"n": 80, "seed": 0, "min_zero_face": 8, "min_low_score": 4, "low_score_max": 0.70,
            "lead_kind": "single", "lead_min_images": 2}


def size_bin(width, height):
    edge = max(int(width), int(height))
    for name, lo, hi in SIZE_BINS:
        if lo <= edge <= hi:
            return name
    return SIZE_BINS[0][0]


def face_bin(n):
    return "0" if n == 0 else "1" if n == 1 else "2-3" if n <= 3 else "4+"


class UnionFind:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def build_groups(image_ids, source_groups=None, pairs=()):
    """Return {image_id: group_id}. source_groups: {image_id: group_id} if available, else union pairs."""
    if source_groups:
        return {i: source_groups.get(i, i) for i in image_ids}
    uf = UnionFind()
    for i in image_ids:
        uf.find(i)
    for a, b in pairs:
        if a in uf.p and b in uf.p:
            uf.union(a, b)
    return {i: uf.find(i) for i in image_ids}


def lead_image_ids(leads_rows, kind="single", min_images=2):
    """Image ids belonging to a lead person of `kind` with >= min_images images."""
    out = set()
    for r in leads_rows:
        if r.get("kind") != kind:
            continue
        ids = json.loads(r["image_ids"]) if isinstance(r["image_ids"], str) else list(r["image_ids"])
        if len(set(ids)) >= min_images:
            out.update(ids)
    return out


def describe(rec, low_score_max):
    scores = rec["scores"]
    rec["n_faces"] = len(scores)
    rec["size_bin"] = size_bin(rec["width"], rec["height"])
    rec["face_bin"] = face_bin(len(scores))
    rec["low_only"] = bool(scores) and max(scores) < low_score_max
    rec["stratum"] = f'{rec["category"]}|{rec["size_bin"]}|faces{rec["face_bin"]}'
    return rec


def select_pilot(records, groups, lead_ids=(), n=80, seed=0, min_zero_face=8, min_low_score=4,
                 low_score_max=0.70):
    """records: [{image_id, category, width, height, scores:[...]}]. Returns [(image_id, stratum, reason)]."""
    rng = random.Random(seed)
    recs = [describe(dict(r), low_score_max) for r in sorted(records, key=lambda r: r["image_id"])]
    lead_ids = set(lead_ids)
    used_groups, chosen, reasons = set(), [], {}

    def take(rec, reason):
        g = groups.get(rec["image_id"], rec["image_id"])
        if g in used_groups or rec["image_id"] in reasons or len(chosen) >= n:
            return False
        used_groups.add(g)
        chosen.append(rec)
        reasons[rec["image_id"]] = reason
        return True

    def order(pool):
        pool = list(pool)
        rng.shuffle(pool)
        pool.sort(key=lambda r: r["image_id"] not in lead_ids)  # stable: leads first, shuffled inside
        return pool

    def spread(pool, quota, reason):
        """Take `quota` images from pool, rotating over categories for spread."""
        by_cat = {c: order([r for r in pool if r["category"] == c]) for c in CATEGORIES}
        got, progressed = 0, True
        while got < quota and progressed:
            progressed = False
            for c in CATEGORIES:
                while by_cat[c] and got < quota:
                    if take(by_cat[c].pop(0), reason):
                        got += 1
                        progressed = True
                        break
        return got

    spread([r for r in recs if r["n_faces"] == 0], min_zero_face, "zero_faces_detected")
    spread([r for r in recs if r["low_only"]], min_low_score, f"only_low_score_boxes(<{low_score_max})")

    cells = defaultdict(list)
    for r in recs:
        if r["n_faces"] > 0:  # zero-face images (~3% of the collection) come only from their quota
            cells[r["stratum"]].append(r)
    keys = sorted(cells)
    rng.shuffle(keys)
    cells = {k: order(cells[k]) for k in keys}
    while len(chosen) < n and any(cells.values()):
        for k in keys:
            while cells[k]:
                r = cells[k].pop(0)
                if take(r, "stratum_fill" + ("+repeated_lead" if r["image_id"] in lead_ids else "")):
                    break
            if len(chosen) >= n:
                break
    out = []
    for r in chosen:
        reason = reasons[r["image_id"]]
        if r["image_id"] in lead_ids and "repeated_lead" not in reason:
            reason += "+repeated_lead"
        out.append((r["image_id"], r["stratum"], reason))
    out.sort(key=lambda t: (t[1], t[0]))
    return out


def stratum_counts(rows):
    c = defaultdict(int)
    for _, stratum, _ in rows:
        c[stratum] += 1
    return dict(sorted(c.items()))


def write_pilot_csv(rows, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["image_id", "stratum", "reason"])
        w.writerows(rows)


def read_pilot_csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


# ---------- reproducibility: input fingerprints, freeze/check ----------
ADJACENT_KIND = "adjacent_exposure"
POLICY_LEGACY = "legacy_all_pairs"            # pilot v1: every same_photo_pairs row grouped images
POLICY_NO_ADJACENT = "excluded_unless_criterion_1_2"  # adjacent_exposure pairs ignored unless criterion 1/2


def same_photo_pair_list(rows, adjacent_policy=POLICY_NO_ADJACENT):
    """[(image_a, image_b)] used for grouping. Under POLICY_NO_ADJACENT a pair of kind 'adjacent_exposure'
    is dropped unless it is also a criterion-1/2 same-photo pair (chains of adjacent exposures otherwise
    merge unrelated images into one giant group)."""
    out = []
    for r in rows:
        if (adjacent_policy == POLICY_NO_ADJACENT and r.get("kind") == ADJACENT_KIND
                and str(r.get("criterion", "")).strip() not in ("1", "2")):
            continue
        out.append((r["image_a"], r["image_b"]))
    return out


def component_sizes(image_ids, pairs):
    """Sorted (descending) sizes of the connected components that pairs induce over image_ids."""
    g = build_groups(image_ids, None, pairs)
    c = defaultdict(int)
    for v in g.values():
        c[v] += 1
    return sorted(c.values(), reverse=True)


def sha_file(path):
    p = Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None


def sha_dir_manifest(path, pattern="*.json"):
    """Hash of a directory's manifest: sha256 of 'name<TAB>sha256(content)' lines for every matching file."""
    p = Path(path)
    if not p.is_dir():
        return None
    h = hashlib.sha256()
    n = 0
    for f in sorted(p.glob(pattern)):
        h.update(f"{f.name}\t{hashlib.sha256(f.read_bytes()).hexdigest()}\n".encode())
        n += 1
    return f"{h.hexdigest()}  ({n} files)"


def fingerprint_inputs(paths):
    """paths: {name: path}; directories are hashed as a manifest. -> {name: sha256 or None}"""
    return {k: (sha_dir_manifest(v) if Path(v).is_dir() else sha_file(v)) for k, v in sorted(paths.items())}


def compare_fingerprints(recorded, current):
    """-> list of human-readable drift lines (empty = identical)."""
    out = []
    for k in sorted(set(recorded) | set(current)):
        a, b = recorded.get(k), current.get(k)
        if k in recorded and a is None:
            if b is not None:
                out.append(f"{k}: recorded as missing, now present")
        elif k not in recorded:
            out.append(f"{k}: not recorded in config (current {str(b)[:16]})")
        elif a != b:
            out.append(f"{k}: CHANGED (recorded {str(a)[:16]}, now {str(b)[:16]})")
    return out
