"""Detection scoring (task B2/B3): greedy one-to-one IoU matching, precision/recall, image-level bootstrap.

Annotation semantics (from the exported CSV, see cv_experiments/annotate.py):
  ground-truth faces = rows with status 'accepted' (model boxes accepted, possibly edited, and manual boxes)
  'unassessable'     = excluded from scoring: neither a miss if undetected nor a false detection if detected
  'rejected' / blank = not ground truth (a rejected model box therefore counts as a false detection)
Only images with image_decision == 'done' are scored. Boxes are [x, y, w, h] in EXIF-oriented pixels.
"""
from __future__ import annotations

import math
from collections import defaultdict

import numpy as np

WIDTH_BINS = (("<20px", 0, 20), ("20-39px", 20, 40), ("40-79px", 40, 80), (">=80px", 80, float("inf")))
IOU_THRESHOLD = 0.5


def iou(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    iw = min(ax + aw, bx + bw) - max(ax, bx)
    ih = min(ay + ah, by + bh) - max(ay, by)
    if iw <= 0 or ih <= 0:
        return 0.0
    inter = iw * ih
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def width_bin(w):
    for name, lo, hi in WIDTH_BINS:
        if lo <= w < hi:
            return name
    return WIDTH_BINS[0][0]


def match_image(preds, gts, ignores=(), ignore_pred_ids=(), thr=IOU_THRESHOLD):
    """preds: [(pred_id, box, score)]; gts: [box]; ignores: [box] (unassessable annotations).

    Greedy by descending score (ties: pred_id): each prediction takes the unmatched GT with the highest
    IoU if >= thr. Unmatched predictions that overlap an unassessable box (IoU >= thr) or whose id is in
    ignore_pred_ids are ignored; the rest are false detections.
    Returns dict(tp=[(pred_id, gt_index, iou)], fp=[pred_id], fn=[gt_index], ignored=[pred_id]).
    """
    order = sorted(preds, key=lambda p: (-p[2], p[0]))
    used, tp, rest = set(), [], []
    for pid, box, _ in order:
        best, best_i = 0.0, None
        for gi, g in enumerate(gts):
            if gi in used:
                continue
            v = iou(box, g)
            if v >= thr and v > best:
                best, best_i = v, gi
        if best_i is None:
            rest.append((pid, box))
        else:
            used.add(best_i)
            tp.append((pid, best_i, best))
    fp, ignored = [], []
    ign_used = set()
    for pid, box in rest:
        hit = pid in ignore_pred_ids
        if not hit:
            for ii, g in enumerate(ignores):
                if ii not in ign_used and iou(box, g) >= thr:
                    hit = True
                    ign_used.add(ii)
                    break
        (ignored if hit else fp).append(pid)
    return {"tp": tp, "fp": fp, "fn": [i for i in range(len(gts)) if i not in used], "ignored": ignored}


def load_image_annotations(rows):
    """rows (annotate.decode_rows) -> {image_id: {decision, gt:[box], ignore:[box], ignore_pred_ids:set, pending:int}}."""
    out = {}
    for r in rows:
        im = out.setdefault(r["image_id"], {"decision": "", "gt": [], "ignore": [], "ignore_pred_ids": set(), "pending": 0})
        if r["image_decision"]:
            im["decision"] = r["image_decision"]
        if not r["face_id"] or r["x"] is None:
            continue
        box = [r["x"], r["y"], r["w"], r["h"]]
        st = r["status"]
        if st == "accepted":
            im["gt"].append(box)
        elif st == "unassessable":
            im["ignore"].append(box)
            if r["source"] == "model" and r["model_face_id"]:
                im["ignore_pred_ids"].add(r["model_face_id"])
        elif st == "" and r["source"] == "model":
            im["pending"] += 1
    return out


def per_image_counts(ann, detections, category, thr=IOU_THRESHOLD):
    """Counts for one done image: overall and per width bin. detections: loaded detection JSON dict."""
    preds = [(f["face_id"], f["box"], f["score"]) for f in detections["faces"]]
    m = match_image(preds, ann["gt"], ann["ignore"], ann["ignore_pred_ids"], thr)
    pbox = {p[0]: p[1] for p in preds}
    bins = {b[0]: [0, 0, 0] for b in WIDTH_BINS}  # tp, fp, fn
    for pid, gi, _ in m["tp"]:
        bins[width_bin(ann["gt"][gi][2])][0] += 1
    for pid in m["fp"]:
        bins[width_bin(pbox[pid][2])][1] += 1
    for gi in m["fn"]:
        bins[width_bin(ann["gt"][gi][2])][2] += 1
    return {"category": category, "tp": len(m["tp"]), "fp": len(m["fp"]), "fn": len(m["fn"]),
            "ignored": len(m["ignored"]), "n_gt": len(ann["gt"]), "n_pred": len(preds),
            "n_unassessable": len(ann["ignore"]), "pending": ann["pending"], "bins": bins}


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else float("nan")
    r = tp / (tp + fn) if tp + fn else float("nan")
    return p, r


def bootstrap_prf(counts, n_boot=1000, seed=0):
    """counts: array [n_images, 3] of tp, fp, fn. Resample images with replacement.
    Returns (precision_ci, recall_ci) each (lo, hi) or (nan, nan)."""
    counts = np.asarray(counts, dtype=float).reshape(-1, 3)
    n = len(counts)
    if n == 0:
        return (math.nan, math.nan), (math.nan, math.nan)
    rng = np.random.RandomState(seed)
    idx = rng.randint(0, n, size=(n_boot, n))
    sums = counts[idx].sum(axis=1)  # [n_boot, 3]
    with np.errstate(invalid="ignore", divide="ignore"):
        p = sums[:, 0] / (sums[:, 0] + sums[:, 1])
        r = sums[:, 0] / (sums[:, 0] + sums[:, 2])

    def ci(v):
        v = v[~np.isnan(v)]
        return (float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))) if len(v) else (math.nan, math.nan)

    return ci(p), ci(r)


def summarise(counts_list, n_boot=1000, seed=0):
    """counts_list: per-image dicts from per_image_counts (any subset) -> aggregate row."""
    arr = np.array([[c["tp"], c["fp"], c["fn"]] for c in counts_list], dtype=float).reshape(-1, 3)
    tp, fp, fn = (int(v) for v in arr.sum(axis=0)) if len(arr) else (0, 0, 0)
    p, r = prf(tp, fp, fn)
    pci, rci = bootstrap_prf(arr, n_boot, seed)
    return {"images": len(counts_list), "tp": tp, "fp": fp, "fn": fn, "precision": p, "recall": r,
            "precision_ci": pci, "recall_ci": rci}


def evaluate(per_image, n_boot=1000, seed=0):
    """per_image: list of per_image_counts dicts (done images only). Returns overall + by category + by width bin."""
    res = {"overall": summarise(per_image, n_boot, seed), "by_category": {}, "by_width": {}}
    cats = defaultdict(list)
    for c in per_image:
        cats[c["category"]].append(c)
    for k in sorted(cats):
        res["by_category"][k] = summarise(cats[k], n_boot, seed)
    for name, _, _ in WIDTH_BINS:
        sub = [{"tp": c["bins"][name][0], "fp": c["bins"][name][1], "fn": c["bins"][name][2]} for c in per_image]
        res["by_width"][name] = summarise(sub, n_boot, seed)
    res["ignored_predictions"] = sum(c["ignored"] for c in per_image)
    res["unassessable_faces"] = sum(c["n_unassessable"] for c in per_image)
    res["pending_model_boxes_in_done_images"] = sum(c["pending"] for c in per_image)
    res["ground_truth_faces"] = sum(c["n_gt"] for c in per_image)
    res["predicted_faces"] = sum(c["n_pred"] for c in per_image)
    return res


def _f(v):
    return "n/a" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.3f}"


def _row(name, s):
    return (f"| {name} | {s['images']} | {s['tp']} | {s['fp']} | {s['fn']} | {_f(s['precision'])} "
            f"[{_f(s['precision_ci'][0])}, {_f(s['precision_ci'][1])}] | {_f(s['recall'])} "
            f"[{_f(s['recall_ci'][0])}, {_f(s['recall_ci'][1])}] |")


def render_markdown(res, meta):
    head = "| Group | Images | TP | False detections | Misses | Precision [95% CI] | Recall [95% CI] |\n|---|---|---|---|---|---|---|"
    L = ["# Detection baseline (pilot)", "",
         "Aggregate numbers only; no image identifiers or names. Generated by `scripts/score_annotations.py`.", "",
         "## Setup", "",
         f"- Detector: {meta.get('model', 'unknown')} (det_size {meta.get('det_size', '?')}); matching: one-to-one greedy by descending score, IoU >= {meta.get('iou', IOU_THRESHOLD)}.",
         f"- Images scored: {res['overall']['images']} marked done (of {meta.get('n_annotated_images', '?')} present in the annotation CSV). Skipped/unfinished images excluded.",
         f"- Ground-truth faces: {res['ground_truth_faces']}; predicted faces on scored images: {res['predicted_faces']}.",
         f"- Unassessable faces excluded: {res['unassessable_faces']} (and {res['ignored_predictions']} unmatched predictions overlapping them ignored).",
         f"- Model boxes left pending in done images (counted as not ground truth): {res['pending_model_boxes_in_done_images']}.",
         f"- Bootstrap: {meta.get('n_boot', 1000)} image-level resamples, seed {meta.get('seed', 0)}, percentile 95% intervals.",
         "- Face-width bins use annotated width for matches and misses, predicted width for false detections; so per-bin precision and recall use different widths.",
         "- Pilot of tens of images: a workload target, not a statistically sufficient benchmark; intervals are wide and the sample is stratified, not representative of the collection.", "",
         "## Overall", "", head, _row("all", res["overall"]), "", "## By category", "", head]
    L += [_row(k, v) for k, v in res["by_category"].items()]
    L += ["", "## By face width", "", head]
    L += [_row(k, v) for k, v in res["by_width"].items()]
    return "\n".join(L) + "\n"
