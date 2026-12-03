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


MIN_ASSESSABLE_WIDTH = 20  # px; mirrors docs/results/annotation_policy.md decision 7


def _norm(v):
    return (v or "").strip().lower()


def load_image_annotations(rows, warnings=None):
    """rows (annotate.decode_rows) -> {image_id: {decision, skip_reason, gt:[box], ignore:[box], ignore_pred_ids:set, pending:int,
    model_accepted, model_accepted_unedited, model_accepted_edit_unknown, model_rejected, narrow_gt}}.
    status / decision / source / skip_reason are matched case-insensitively and trimmed; unknown values are reported
    through `warnings` (a list) instead of being silently treated as 'not ground truth'."""
    out = {}
    unknown = set()
    for r in rows:
        im = out.setdefault(r["image_id"], {"decision": "", "skip_reason": "", "gt": [], "ignore": [], "ignore_pred_ids": set(),
                                            "pending": 0, "model_accepted": 0, "model_accepted_unedited": 0,
                                            "model_accepted_edit_unknown": 0, "model_rejected": 0, "narrow_gt": 0})
        dec = _norm(r["image_decision"])
        if dec:
            if dec not in ("done", "skip"):
                unknown.add(f"image_decision {r['image_decision']!r}")
            im["decision"] = dec
        if _norm(r.get("skip_reason")):
            im["skip_reason"] = _norm(r["skip_reason"])
        if not r["face_id"] or r["x"] is None:
            continue
        box = [r["x"], r["y"], r["w"], r["h"]]
        st, src = _norm(r["status"]), _norm(r["source"])
        if st == "accepted":
            im["gt"].append(box)
            if box[2] < MIN_ASSESSABLE_WIDTH:
                im["narrow_gt"] += 1
            if src == "model":
                im["model_accepted"] += 1
                ed = str(r.get("edited", "")).strip()
                if ed == "0":
                    im["model_accepted_unedited"] += 1
                elif ed != "1":
                    im["model_accepted_edit_unknown"] += 1
        elif st == "unassessable":
            im["ignore"].append(box)
            if src == "model" and r["model_face_id"]:
                im["ignore_pred_ids"].add(r["model_face_id"])
        elif st == "rejected":
            if src == "model":
                im["model_rejected"] += 1
        elif st == "" and src == "model":
            im["pending"] += 1
        elif st != "":
            unknown.add(f"status {r['status']!r}")
    if warnings is not None:
        warnings.extend(f"unrecognised {u}: treated as not ground truth" for u in sorted(unknown))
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


def _pred_list(detections):
    return [(f["face_id"], f["box"], f["score"]) for f in detections["faces"]]


def blind_comparison(blind_ann, assist_ann, detections, thr=IOU_THRESHOLD):
    """Anchoring analysis for ONE image annotated blind (blind_ann) and later with model boxes (assist_ann or None).
    Returns counts (all integers):
      blind_gt, blind_found_model_missed  : blind faces; those no model box matches (IoU >= thr)
      assist_gt, assist_only, assist_only_model_boxed, assist_only_not_model : assisted-GT faces with no blind counterpart;
          of those, ones the model had boxed vs ones nobody had boxed before the assisted pass
      blind_only                          : blind faces absent from the assisted GT (dropped/rejected afterwards)
      truth, truth_model_missed, truth_model_missed_found_blind : union truth and the model misses inside it
    """
    preds = _pred_list(detections)
    B = blind_ann["gt"]
    mb = match_image(preds, B, blind_ann["ignore"], blind_ann["ignore_pred_ids"], thr)
    out = {"blind_gt": len(B), "blind_found_model_missed": len(mb["fn"]), "has_assist": assist_ann is not None,
           "assist_gt": 0, "assist_only": 0, "assist_only_model_boxed": 0, "assist_only_not_model": 0, "blind_only": 0,
           "truth": len(B), "truth_model_missed": len(mb["fn"]), "truth_model_missed_found_blind": len(mb["fn"])}
    if assist_ann is None:
        return out
    A = assist_ann["gt"]
    out["assist_gt"] = len(A)
    ma = match_image([(i, box, 1.0) for i, box in enumerate(A)], B, (), (), thr)  # assisted boxes vs blind boxes
    only = [i for i in ma["fp"]]
    out["assist_only"] = len(only)
    out["blind_only"] = len(ma["fn"])
    only_boxes = []
    for i in only:
        boxed = any(iou(A[i], p[1]) >= thr for p in preds)
        out["assist_only_model_boxed" if boxed else "assist_only_not_model"] += 1
        only_boxes.append(A[i])
    truth = list(B) + only_boxes
    mt = match_image(preds, truth, (), (), thr)
    out["truth"] = len(truth)
    out["truth_model_missed"] = len(mt["fn"])
    out["truth_model_missed_found_blind"] = sum(1 for gi in mt["fn"] if gi < len(B))
    return out


def sum_counts(items, keys):
    return {k: sum(int(i[k]) for i in items) for k in keys}


BLIND_KEYS = ("blind_gt", "blind_found_model_missed", "assist_gt", "assist_only", "assist_only_model_boxed",
              "assist_only_not_model", "blind_only", "truth", "truth_model_missed", "truth_model_missed_found_blind")


def skip_summary(ann, max_frac=0.10):
    """ann: load_image_annotations output -> counts of skipped images and reasons; frac = skipped / (done + skipped)."""
    done = sum(1 for v in ann.values() if v["decision"] == "done")
    skipped = [v for v in ann.values() if v["decision"] == "skip"]
    reasons = defaultdict(int)
    for v in skipped:
        reasons[v["skip_reason"] or "(no reason given)"] += 1
    frac = len(skipped) / (done + len(skipped)) if done + len(skipped) else 0.0
    return {"done": done, "skipped": len(skipped), "reasons": dict(sorted(reasons.items())), "fraction": frac,
            "warn": frac > max_frac, "max_frac": max_frac}


def accept_summary(ann_items):
    """Model boxes accepted vs accepted without edit, over per-image annotation dicts."""
    t = {"accepted": 0, "unedited": 0, "edit_unknown": 0, "rejected": 0}
    for v in ann_items:
        t["accepted"] += v["model_accepted"]
        t["unedited"] += v["model_accepted_unedited"]
        t["edit_unknown"] += v["model_accepted_edit_unknown"]
        t["rejected"] += v["model_rejected"]
    return t


def _pct(a, b):
    return "n/a" if not b else f"{100.0 * a / b:.1f}%"


def render_extras(ex):
    """Markdown for the anchoring / skip / accept sections. ex = dict built by scripts/analysis/score_annotations.py."""
    head = "| Group | Images | TP | False detections | Misses | Precision [95% CI] | Recall [95% CI] |\n|---|---|---|---|---|---|---|"
    L = ["", "## Anchoring check: all images vs blind subset", "",
         "Model-assisted annotation anchors the reviewer to the model's boxes, which inflates recall and precision. "
         "The blind subset was annotated before seeing any model box and is the unbiased reference.", "", head]
    for name, s in ex["groups"]:
        L.append(_row(name, s) if s else f"| {name} | 0 | - | - | - | n/a | n/a |")
    b = ex.get("blind")
    L += ["", "### Blind-first discovery (reported separately)", ""]
    if not b:
        L.append("- No blind annotations were provided; anchoring cannot be assessed.")
    else:
        L += [f"- Blind images scored: {b['images']} ({b['images_with_assist']} also reviewed with model boxes).",
              f"- Faces annotated blind: {b['blind_gt']}; of these the model missed {b['blind_found_model_missed']} "
              f"({_pct(b['blind_found_model_missed'], b['blind_gt'])}) - faces found blind but missed by the model.",
              (f"- Recall on model misses: {b['truth_model_missed_found_blind']} of {b['truth_model_missed']} faces the model missed "
               f"(in the blind-plus-assisted truth) were found blind ({_pct(b['truth_model_missed_found_blind'], b['truth_model_missed'])})."
               if b["images_with_assist"] else "- Recall on model misses: n/a (needs the assisted pass of the blind images to know which faces were only found with assist)."),
              f"- Faces found only with assist (no blind counterpart): {b['assist_only']}, of which the model had boxed {b['assist_only_model_boxed']} "
              f"and nobody had boxed {b['assist_only_not_model']}. Faces drawn blind but absent after assist: {b['blind_only']}."]
        if not b["images_with_assist"]:
            L.append("- No assisted pass of the blind images was provided, so the assist-only numbers above are zero by absence, not by measurement.")
    ac = ex["accept"]
    L += ["", "### Accepted without edit", ""]
    for name, t in ac:
        L.append(f"- {name}: {t['unedited']} of {t['accepted']} accepted model boxes were left unedited ({_pct(t['unedited'], t['accepted'])}); "
                 f"{t['rejected']} model boxes rejected" + (f"; {t['edit_unknown']} with no edited flag (old CSV)" if t['edit_unknown'] else "") + ".")
    sk = ex["skips"]
    L += ["", "## Skipped images", ""]
    for name, s in sk:
        reasons = ", ".join(f"{k}: {v}" for k, v in s["reasons"].items()) or "none"
        L.append(f"- {name}: {s['skipped']} skipped of {s['done'] + s['skipped']} finished ({100 * s['fraction']:.1f}%); reasons: {reasons}."
                 + (f" **WARNING: more than {int(100 * s['max_frac'])}% skipped; the scored sample may be biased toward easy images.**" if s["warn"] else ""))
    if ex["warnings"]:
        L += ["", "## Warnings", ""] + [f"- {w}" for w in ex["warnings"]]
    return "\n".join(L) + "\n"


def _f(v):
    return "n/a" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.3f}"


def _row(name, s):
    return (f"| {name} | {s['images']} | {s['tp']} | {s['fp']} | {s['fn']} | {_f(s['precision'])} "
            f"[{_f(s['precision_ci'][0])}, {_f(s['precision_ci'][1])}] | {_f(s['recall'])} "
            f"[{_f(s['recall_ci'][0])}, {_f(s['recall_ci'][1])}] |")


def describe_detections_dir(det_dir):
    """Short label for a detections directory: the variant name recorded in its _config.json, else 'baseline'
    for a directory without one, or the directory name for an unreadable config."""
    import json
    from pathlib import Path
    cfg = Path(det_dir) / "_config.json"
    if not cfg.exists():
        return "unknown (no _config.json)"
    try:
        c = json.loads(cfg.read_text())
    except ValueError:
        return Path(det_dir).name
    v = c.get("variant")
    return f"variant {v['name']}" if isinstance(v, dict) and v.get("name") else "baseline"


def stale_detection_problem(det_dir, want_fingerprint, fingerprint_now_fn):
    """None if the detections in det_dir are the boxes the annotator saw, else a refusal message naming the
    directory actually being scored. fingerprint_now_fn(det_dir) computes the fingerprint (may raise FileNotFoundError)."""
    try:
        now = fingerprint_now_fn(det_dir)
    except FileNotFoundError as exc:
        return (f"cannot verify the detection fingerprint: {exc.filename or exc} is missing from {det_dir} "
                f"({describe_detections_dir(det_dir)}); the directory does not cover the annotated images")
    if now == want_fingerprint:
        return None
    return (f"the detections in {det_dir} ({describe_detections_dir(det_dir)}) differ from the boxes the annotator saw "
            f"(CSV fingerprint {want_fingerprint[:12]}..., this directory {now[:12]}...). The annotations were made against the "
            "baseline model boxes, so scoring any other detections against them mixes two box sets (and the accepted "
            "ground truth is anchored to the baseline boxes, which favours the baseline). Pass --force to score anyway; "
            "treat the result as an anchored comparison, not as accuracy.")


def render_markdown(res, meta):
    head = "| Group | Images | TP | False detections | Misses | Precision [95% CI] | Recall [95% CI] |\n|---|---|---|---|---|---|---|"
    L = [f"# Detection {meta.get('label', 'baseline')} (pilot)", "",
         "Aggregate numbers only; no image identifiers or names. Generated by `scripts/analysis/score_annotations.py`.", "",
         "## Setup", "",
         f"- Detections scored: `{meta.get('detections_dir', 'var/outputs/detections')}` ({meta.get('source', 'baseline')}).",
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
