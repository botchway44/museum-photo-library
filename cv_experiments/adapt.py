"""Level-1 adapter on frozen face embeddings, plus the leakage-controlled evaluation around it.

Everything here is numpy only (torch is not installed; see docs/archive/ADAPTER.md for what it would add).
The face model itself is never touched: an adapter is a centring vector and a linear map
512 -> k followed by L2 normalisation, so any existing linking/eval code can use its output.

Protocol reused from linking.py (not reinvented): same-photograph / near-duplicate exclusion groups
(build_image_groups + same_photo_groups), person units (person_units: people who share an exclusion
group, or may be the same person, never straddle a split), seeded person-level splits (make_split),
leave-one-image-out retrieval (suggest) and pair distributions (pair_distributions).

Labels are WEAK filename leads. Alias merges are never used for labels (they use face similarity and
would be circular); alias pairs only keep possibly-same people on one side of a split.
"""
import hashlib
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from . import linking as L
from . import people as P

VERSION = "adapter-v1"
MIN_PERSONS = 15
MIN_QUERIES = 40


# ------------------------------------------------------------------ data context

def sha256_file(path):
    p = Path(path)
    if not p.exists():
        return None
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _read_ids(path):
    p = Path(path) if path else None
    if not p or not p.exists():
        return set()
    return {r["image_id"] for r in L.read_rows(p) if r.get("image_id")}


def build_context(manifest_rows, face_ids, face_images, dup_pairs=(), same_photo_rows=(), source_group_pairs=(),
                  alias_pairs=(), frozen_images=()):
    """Gallery, exclusion groups and person units from FILENAME leads with NO alias merging.

    frozen_images: pilot + blind image ids. Their whole exclusion groups are barred from training.
    Returns dict(face_group, gallery, image_labels, units, frozen_groups, frozen_images)."""
    _, leads = P.build_people_leads(manifest_rows, {}, {})  # aliases={}: labels never merged
    _, sp_pairs = L.same_photo_groups(list(same_photo_rows))
    groups = L.build_image_groups(manifest_rows, list(dup_pairs), list(source_group_pairs) + sp_pairs)
    face_group = [groups.get(im, im) for im in face_images]
    gallery, _ = L.build_gallery(face_ids, face_images, leads)
    image_labels = {im: l.person_key for im, l in leads.items() if l.kind == "single"}
    units = L.person_units(gallery, face_group, list(alias_pairs))
    frozen_images = set(frozen_images)
    frozen_groups = {groups[i] for i in frozen_images if i in groups}
    return dict(face_group=face_group, gallery=gallery, image_labels=image_labels, units=units,
                groups=groups, frozen_images=frozen_images, frozen_groups=frozen_groups)


def make_three_way_split(gallery, units, seed=0):
    """Person-disjoint train/validation/test. First make_split halves the unit-merged people
    (train | rest); the rest is halved again (validation | test). Units never straddle."""
    first = L.make_split(gallery, seed, units)
    rest = set(first["test"])
    gal2 = [g for g in gallery if g[1] in rest]
    second = L.make_split(gal2, seed + 1, units)
    out = dict(seed=seed, train=sorted(first["validation"]), validation=second["validation"], test=second["test"])
    assert_three_way(out, units)
    return out


def assert_three_way(split, units):
    parts = {k: set(split[k]) for k in ("train", "validation", "test")}
    for a in parts:
        for b in parts:
            if a < b:
                assert not (parts[a] & parts[b]), "person in both %s and %s" % (a, b)
    seen = {}
    for name, ppl in parts.items():
        for p in ppl:
            u = units.get(p, p)
            assert seen.setdefault(u, name) == name, "unit %s straddles %s and %s" % (u, seen[u], name)
    return True


def training_sets(ctx, split, face_images, verified_images=(), verified_persons=()):
    """Faces the adapter may learn from. Returns (labelled, pool, excluded) where
      labelled: [(face_index, person_key)] for TRAIN persons only,
      pool: face indexes allowed for unsupervised statistics (covariance),
      excluded: dict of reasons -> counts.
    Nothing from a validation/test person, a pilot/blind image (or its exclusion group), or a
    verified-label image (or group) is in either set."""
    fg = ctx["face_group"]
    train = set(split["train"])
    held = set(split["validation"]) | set(split["test"])
    bar_groups = set(ctx["frozen_groups"])
    groups = ctx["groups"]
    for im in verified_images:
        if im in groups:
            bar_groups.add(groups[im])
    held_groups = {fg[f] for f, p in ctx["gallery"] if p in held}
    held_images = {im for im, p in ctx["image_labels"].items() if p in held}
    held_groups |= {groups[im] for im in held_images if im in groups}
    vpers = set(verified_persons)
    ex = defaultdict(int)

    def barred(i, im):
        if im in ctx["frozen_images"] or fg[i] in ctx["frozen_groups"]:
            return "pilot_or_blind"
        if fg[i] in bar_groups:
            return "verified_group"
        if fg[i] in held_groups or im in held_images:
            return "held_out_person"
        return None

    labelled = []
    for f, p in ctx["gallery"]:
        if p not in train or p in vpers:
            ex["gallery_face_not_train_person"] += 1
            continue
        r = barred(f, face_images[f])
        if r:
            ex["gallery_face_" + r] += 1
            continue
        labelled.append((f, p))
    pool = []
    for i, im in enumerate(face_images):
        lab = ctx["image_labels"].get(im)
        if lab is not None and (lab not in train or lab in vpers):
            ex["pool_face_other_person_image"] += 1
            continue
        r = barred(i, im)
        if r:
            ex["pool_face_" + r] += 1
            continue
        pool.append(i)
    return labelled, pool, dict(ex)


# ------------------------------------------------------------------ the adapter

class Adapter:
    """x -> L2norm(((x - mean) @ W) * scale). W is [512, k]; k<=512."""

    def __init__(self, mean, W, scale=None, kind="identity", params=None):
        self.mean = np.asarray(mean, dtype=np.float64)
        self.W = np.asarray(W, dtype=np.float64)
        self.scale = None if scale is None else np.asarray(scale, dtype=np.float64)
        self.kind = kind
        self.params = dict(params or {})

    @staticmethod
    def identity(d=512):
        return Adapter(np.zeros(d), np.eye(d), kind="identity")

    def transform(self, x):
        z = (np.asarray(x, dtype=np.float64) - self.mean) @ self.W
        if self.scale is not None:
            z = z * self.scale
        n = np.linalg.norm(z, axis=1, keepdims=True)
        return (z / np.maximum(n, 1e-12)).astype(np.float32)

    def save(self, path):
        np.savez(path, mean=self.mean, W=self.W, scale=np.zeros(0) if self.scale is None else self.scale,
                 kind=np.array(self.kind), params=np.array(json.dumps(self.params, sort_keys=True)))

    @staticmethod
    def load(path):
        z = np.load(path, allow_pickle=False)
        sc = z["scale"]
        return Adapter(z["mean"], z["W"], None if sc.size == 0 else sc, str(z["kind"]), json.loads(str(z["params"])))


def _whitener(X, dims, shrink):
    """PCA whitening basis from X [n,d] (rows). Returns mean, T [d,r], eigenvalues (r)."""
    mean = X.mean(axis=0)
    Xc = X - mean
    n = len(Xc)
    # eigen-decomposition through the smaller Gram matrix when n < d (numerically exact, rank <= n-1)
    if n < Xc.shape[1]:
        G = Xc @ Xc.T / max(n - 1, 1)
        ev, U = np.linalg.eigh(G)
        order = np.argsort(-ev, kind="stable")
        ev, U = np.clip(ev[order], 0, None), U[:, order]
        keep = ev > 1e-12
        ev, U = ev[keep], U[:, keep]
        V = Xc.T @ U / np.sqrt(ev * max(n - 1, 1))
    else:
        C = Xc.T @ Xc / max(n - 1, 1)
        ev, V = np.linalg.eigh(C)
        order = np.argsort(-ev, kind="stable")
        ev, V = np.clip(ev[order], 0, None), V[:, order]
    r = int(min(dims, len(ev)))
    ev, V = ev[:r], V[:, :r]
    lam = shrink * float(ev.mean() if r else 1.0)
    T = V / np.sqrt(ev + lam)
    return mean, T, ev


def fit_pca_whiten(pool_emb, dims=128, shrink=0.1):
    """Unsupervised: centre, rotate to principal axes, divide by sqrt(variance + shrink*mean variance)."""
    mean, T, ev = _whitener(np.asarray(pool_emb, dtype=np.float64), dims, shrink)
    return Adapter(mean, T, kind="pca_whiten", params=dict(dims=int(dims), shrink=float(shrink), rank=int(T.shape[1])))


def person_deviations(X, labels, groups):
    """Within-person deviations from the person mean. One face per (person, exclusion group), so a
    duplicated photograph never contributes a zero-variance 'same person' sample. People with
    <2 distinct groups give nothing. Returns [m,d] (possibly empty)."""
    by = defaultdict(dict)
    for i, (p, g) in enumerate(zip(labels, groups)):
        by[p].setdefault(g, i)
    devs = []
    for p in sorted(by):
        idx = sorted(by[p].values())
        if len(idx) >= 2:
            M = X[idx]
            devs.append(M - M.mean(axis=0))
    return np.vstack(devs) if devs else np.zeros((0, X.shape[1]))


def fit_lda(pool_emb, lab_emb, lab_person, lab_group, dims=128, k=64, shrink=0.1, within_shrink=0.3, within_power=0.0):
    """Closed-form supervised projection (within-class covariance normalisation / LDA flavour).
    1. PCA-whiten with the pool's total covariance (shrunk).
    2. In that space take the within-person covariance Sw of the labelled faces (shrunk towards a
       scaled identity by within_shrink, because there are few same-person samples).
    3. Keep the k directions of LEAST within-person variance (largest between/within ratio, since
       total = between + within in the whitened space), optionally weighted by (Sw eig)^-power/2.
    With no usable same-person samples this falls back to PCA whitening."""
    mean, T, ev = _whitener(np.asarray(pool_emb, dtype=np.float64), dims, shrink)
    lab = np.asarray(lab_emb, dtype=np.float64)
    dev = person_deviations((lab - mean) @ T, list(lab_person), list(lab_group))
    r = T.shape[1]
    if len(dev) < 2:
        return Adapter(mean, T, kind="lda", params=dict(dims=int(dims), k=int(r), shrink=float(shrink), within_shrink=float(within_shrink),
                                                        within_power=float(within_power), n_within=int(len(dev)), fallback="pca_whiten"))
    Sw = dev.T @ dev / len(dev)
    Sw = (1 - within_shrink) * Sw + within_shrink * (np.trace(Sw) / r) * np.eye(r)
    w, U = np.linalg.eigh(Sw)  # ascending: least within-person variance first
    k = int(min(k, r))
    U, w = U[:, :k], np.clip(w[:k], 1e-9, None)
    scale = (w ** (-within_power / 2.0)) if within_power else None
    return Adapter(mean, T @ U, scale, kind="lda",
                   params=dict(dims=int(dims), k=k, shrink=float(shrink), within_shrink=float(within_shrink),
                               within_power=float(within_power), n_within=int(len(dev)), rank=int(r)))


# ------------------------------------------------------------------ evaluation

def eval_system(emb, gallery, face_group, k=5):
    """Leave-one-image-out retrieval + pair separation on THIS gallery only (distractors = the
    other people in it). Same-photograph/near-duplicate exclusion via face_group. A query counts
    only if its person has another gallery face outside the query's group.
    Returns plain arrays so paired bootstraps can reuse them."""
    gallery = sorted(gallery)
    persons = sorted({p for _, p in gallery})
    pid = {p: i for i, p in enumerate(persons)}
    by_person = defaultdict(list)
    for f, p in gallery:
        by_person[p].append(f)
    queries = [f for f, p in gallery if any(face_group[g] != face_group[f] for g in by_person[p])]
    qpers = {f: p for f, p in gallery}
    sug = L.suggest(emb, face_group, gallery, k=k, queries=queries)
    qp, hit1, hitk = [], [], []
    for f in queries:
        res = [r[0] for r in sug[f]]
        qp.append(pid[qpers[f]])
        hit1.append(bool(res[:1] == [qpers[f]]))
        hitk.append(qpers[f] in res[:k])
    idx = np.array([g[0] for g in gallery])
    per = np.array([pid[g[1]] for g in gallery])
    gmap = {}
    grp = np.array([gmap.setdefault(face_group[i], len(gmap)) for i in idx])
    S = emb[idx] @ emb[idx].T
    iu = np.triu_indices(len(idx), 1)
    ok = grp[iu[0]] != grp[iu[1]]
    a, b = iu[0][ok], iu[1][ok]
    same = per[a] == per[b]
    return dict(n_people=len(persons), n_gallery_faces=len(gallery), q_person=np.array(qp, dtype=int),
                hit1=np.array(hit1, dtype=float), hitk=np.array(hitk, dtype=float), k=k,
                pair_a=per[a], pair_b=per[b], pair_score=S[a, b].astype(np.float64), pair_same=same)


def _wauc_tpr(score, same, wa, wb_pair, fprs):
    """Weighted AUC and TPR at each FPR. Pair weight = wa[pa]*wb[pb] for different-person pairs and
    wa[p] for same-person pairs (given as wb_pair already multiplied by caller)."""
    sm = same
    s_same, w_same = score[sm], wb_pair[sm]
    s_diff, w_diff = score[~sm], wb_pair[~sm]
    out = {}
    ws, wd = w_same.sum(), w_diff.sum()
    if ws <= 0 or wd <= 0:
        return dict(auc=float("nan"), **{"tpr@%g" % f: float("nan") for f in fprs})
    o = np.argsort(s_diff, kind="stable")
    ds, dw = s_diff[o], w_diff[o]
    cum = np.cumsum(dw)
    lo = np.searchsorted(ds, s_same, side="left")
    hi = np.searchsorted(ds, s_same, side="right")
    below = np.where(lo > 0, cum[np.maximum(lo - 1, 0)], 0.0)
    upto = np.where(hi > 0, cum[np.maximum(hi - 1, 0)], 0.0)
    auc = float((w_same * (below + 0.5 * (upto - below))).sum() / (ws * wd))
    out["auc"] = auc
    for f in fprs:
        i = int(np.searchsorted(cum, (1.0 - f) * wd - 1e-12, side="left"))
        thr = ds[min(i, len(ds) - 1)]
        out["tpr@%g" % f] = float((w_same * (s_same > thr)).sum() / ws)
    return out


def metrics(ev, w=None, fprs=(0.01, 0.05)):
    """Point or weighted metrics. w: per-person multiplicity (bootstrap), default ones."""
    n = ev["n_people"]
    w = np.ones(n) if w is None else w
    qw = w[ev["q_person"]]
    den = qw.sum()
    m = dict(top1=float((qw * ev["hit1"]).sum() / den) if den else float("nan"),
             topk=float((qw * ev["hitk"]).sum() / den) if den else float("nan"))
    pa, pb, same = ev["pair_a"], ev["pair_b"], ev["pair_same"]
    pw = np.where(same, w[pa], w[pa] * w[pb])
    m.update(_wauc_tpr(ev["pair_score"], same, w, pw, fprs))
    return m


def n_heldout(ev):
    return int(len(set(ev["q_person"].tolist()))), int(len(ev["q_person"]))


def paired_bootstrap(ev_a, ev_b, n_boot=1000, seed=0, fprs=(0.01, 0.05)):
    """Person-level bootstrap on the SAME resampled persons for both systems. ev_a/ev_b must
    describe the same gallery (same people and faces). Returns point, ci for each system and for
    the difference (b - a)."""
    assert ev_a["n_people"] == ev_b["n_people"] and np.array_equal(ev_a["q_person"], ev_b["q_person"]), "systems differ in gallery/queries"
    n = ev_a["n_people"]
    rng = np.random.default_rng(seed)
    keys = None
    A, B = [], []
    for _ in range(n_boot):
        w = np.bincount(rng.integers(0, n, n), minlength=n).astype(np.float64)
        A.append(metrics(ev_a, w, fprs))
        B.append(metrics(ev_b, w, fprs))
    keys = list(A[0].keys())
    res = {}
    for key in keys:
        a = np.array([x[key] for x in A])
        b = np.array([x[key] for x in B])
        d = b - a
        def ci(v):
            v = v[~np.isnan(v)]
            return (float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))) if len(v) else (float("nan"), float("nan"))
        res[key] = dict(a=metrics(ev_a, None, fprs)[key], b=metrics(ev_b, None, fprs)[key], a_ci=ci(a), b_ci=ci(b), diff_ci=ci(d),
                        p_better=float(np.mean(d[~np.isnan(d)] > 0)) if np.any(~np.isnan(d)) else float("nan"))
        res[key]["diff"] = res[key]["b"] - res[key]["a"]
    return res


def reliability(ev):
    persons, queries = n_heldout(ev)
    flags = []
    if persons < MIN_PERSONS:
        flags.append("fewer than %d held-out persons" % MIN_PERSONS)
    if queries < MIN_QUERIES:
        flags.append("fewer than %d queries" % MIN_QUERIES)
    return dict(persons=persons, queries=queries, insufficient=bool(flags), why="; ".join(flags))


def read_verified_faces(path, face_ids):
    """verified_faces.csv (scripts/analysis/build_verified_labels.py) -> (gallery, skipped counts, image_ids, person_keys).
    Only model-independent verified evidence counts: status AND independent_status in verified /
    verified_by_source. Faces not in the embedding index (hand-drawn '@reviewer' boxes) are skipped."""
    good = ("verified", "verified_by_source")
    fidx = {f: i for i, f in enumerate(face_ids)}
    gal, skipped, images, persons = [], defaultdict(int), set(), set()
    for r in L.read_rows(path):
        if r.get("status") not in good:
            skipped["status_not_verified"] += 1
            continue
        if (r.get("independent_status") or "") not in good:
            skipped["not_model_independent"] += 1
            continue
        if r["face_id"] not in fidx:
            skipped["face_not_in_index"] += 1
            continue
        gal.append((fidx[r["face_id"]], r["person_key"]))
        images.add(r["image_id"])
        persons.add(r["person_key"])
    return sorted(gal), dict(skipped), images, persons


# ------------------------------------------------------------------ selection (validation persons only)

def candidate_grid(small=False):
    """Deterministic list of adapter configurations. small=True is for tests."""
    dims = (32,) if small else (64, 128, 256)
    ks = (16,) if small else (16, 32, 64, 128)
    shrinks = (0.1,) if small else (0.03, 0.3)
    wsh = (0.3,) if small else (0.1, 0.5, 0.9)
    wpow = (0.0,) if small else (0.0, 1.0)
    out = [dict(kind="pca_whiten", dims=d, shrink=s, pool="pool") for d in dims for s in shrinks]
    out += [dict(kind="pca_whiten", dims=d, shrink=s, pool="labelled_only") for d in dims for s in shrinks]
    for pool in ("pool", "labelled_only"):
        out += [dict(kind="lda", dims=d, k=k, shrink=s, within_shrink=ws, within_power=wp, pool=pool)
                for d in dims for k in ks if k <= d for s in shrinks for ws in wsh for wp in wpow]
    return out


def fit_candidate(cfg, emb, labelled, lab_groups, pool):
    lab_idx = [f for f, _ in labelled]
    lab_person = [p for _, p in labelled]
    pool_idx = sorted(set(pool) | set(lab_idx)) if cfg["pool"] == "pool" else sorted(set(lab_idx))
    pe = emb[pool_idx].astype(np.float64)
    if cfg["kind"] == "pca_whiten":
        return fit_pca_whiten(pe, cfg["dims"], cfg["shrink"])
    return fit_lda(pe, emb[lab_idx].astype(np.float64), lab_person, [lab_groups[f] for f in lab_idx],
                   cfg["dims"], cfg["k"], cfg["shrink"], cfg["within_shrink"], cfg["within_power"])


def val_score(ev):
    """Selection criterion on validation persons: pair AUC (many pairs, stable), tie -> top-1."""
    m = metrics(ev)
    return (-1.0 if m["auc"] != m["auc"] else m["auc"], m["top1"] if m["top1"] == m["top1"] else -1.0)


def select_adapter(emb, ctx, split, labelled, pool, grid=None, k=5):
    """Fit every candidate on TRAIN persons only, score on VALIDATION persons only. Returns
    (best Adapter or None, cfg, table rows, baseline validation metrics). Test persons are never read."""
    grid = candidate_grid() if grid is None else grid
    val = set(split["validation"])
    vgal = [g for g in ctx["gallery"] if g[1] in val]
    fg = ctx["face_group"]
    base = eval_system(emb, vgal, fg, k)
    rows, best, best_key = [], None, None
    for cfg in grid:
        ad = fit_candidate(cfg, emb, labelled, fg, pool)
        ev = eval_system(ad.transform(emb), vgal, fg, k)
        m = metrics(ev)
        key = val_score(ev)
        rows.append(dict(cfg=cfg, auc=m["auc"], top1=m["top1"], topk=m["topk"]))
        if best_key is None or key > best_key:
            best, best_key, best_cfg = ad, key, cfg
    return best, (best_cfg if best is not None else None), rows, metrics(base), reliability(base)


# ------------------------------------------------------------------ loading (shared by train/eval scripts)

def load_project(manifest, embeddings, index, same_photo=None, dup_candidates=None, dup_decisions=None,
                 source_groups=None, alias_files=(), pilot=None, blind=None):
    """Read the real (or synthetic, in tests) files and build the leakage-aware context.
    Alias files are read ONLY to keep possibly-same people on one side of a split."""
    rows = L.read_rows(manifest)
    face_ids, face_images, emb = L.load_faces(embeddings, index)
    sp_rows = L.read_rows(same_photo) if same_photo and Path(same_photo).exists() else []
    dups = L.read_dup_pairs(dup_candidates, dup_decisions) if dup_candidates else []
    sgp = L.read_source_groups(source_groups) if source_groups else []
    existing = [p for p in alias_files if p and Path(p).exists()]
    apairs = P.load_alias_pairs(*existing) if existing else []
    frozen = _read_ids(pilot) | _read_ids(blind)
    ctx = build_context(rows, face_ids, face_images, dups, sp_rows, sgp, apairs, frozen)
    return dict(rows=rows, face_ids=face_ids, face_images=face_images, emb=emb, ctx=ctx)


def assert_no_leakage(ctx, split, labelled, pool, face_images, verified_images=(), verified_persons=()):
    """Hard checks, run before every training. Raises AssertionError on any violation:
    held-out persons' faces/images/groups, pilot/blind images/groups, verified images/groups/people
    are in neither the labelled set nor the unsupervised pool; and labels are filename keys (no alias)."""
    fg, groups = ctx["face_group"], ctx["groups"]
    held = set(split["validation"]) | set(split["test"])
    assert not (set(split["train"]) & held), "train overlaps held-out persons"
    assert_three_way(split, ctx["units"])
    held_groups = {fg[f] for f, p in ctx["gallery"] if p in held}
    held_images = {im for im, p in ctx["image_labels"].items() if p in held}
    held_groups |= {groups[im] for im in held_images if im in groups}
    bar = set(ctx["frozen_groups"]) | {groups[im] for im in verified_images if im in groups}
    for f, p in labelled:
        assert p in set(split["train"]), "labelled face of non-train person"
        assert p not in held and p not in set(verified_persons), "held-out/verified person in training"
    for i in [f for f, _ in labelled] + list(pool):
        im = face_images[i]
        assert im not in ctx["frozen_images"] and fg[i] not in ctx["frozen_groups"], "pilot/blind image or group in training"
        assert im not in set(verified_images) and fg[i] not in bar, "verified image or group in training"
        assert fg[i] not in held_groups and im not in held_images, "held-out person's image or group in training"
    return True
