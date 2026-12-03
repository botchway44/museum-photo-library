"""Annotation-free comparison of detection variants against the baseline (task B4).

Everything here is a COUNT OF CANDIDATES, not accuracy: no ground truth is used. 'New' faces are variant boxes that
overlap no baseline box at IoU >= new_iou (default 0.3); 'lost' faces are baseline boxes overlapped by no variant box
at IoU >= new_iou. Overlap is any-to-any, not one-to-one.
"""
from __future__ import annotations

import csv
import json
import random
from collections import defaultdict
from pathlib import Path

from .detscore import iou
from .pilot import size_bin

NEW_IOU = 0.3
HIGH_SCORE = 0.7
STAT_KEYS = ("images", "base_faces", "base_ge07", "var_faces", "var_ge07", "new", "new_ge07", "lost",
             "base_runtime_s", "var_runtime_s")


def image_stats(base_faces, var_faces, new_iou=NEW_IOU, high=HIGH_SCORE):
    """base_faces/var_faces: lists of {'box','score'}. Returns per-image counts and the new/lost face lists."""
    new = [f for f in var_faces if not any(iou(f["box"], b["box"]) >= new_iou for b in base_faces)]
    lost = [b for b in base_faces if not any(iou(b["box"], f["box"]) >= new_iou for f in var_faces)]
    return {"base_faces": len(base_faces), "base_ge07": sum(f["score"] >= high for f in base_faces),
            "var_faces": len(var_faces), "var_ge07": sum(f["score"] >= high for f in var_faces),
            "new": len(new), "new_ge07": sum(f["score"] >= high for f in new), "lost": len(lost)}, new, lost


def load_dir(det_dir, image_ids):
    """{image_id: record} for ids that have a JSON in det_dir."""
    out = {}
    for i in image_ids:
        p = Path(det_dir) / f"{i}.json"
        if p.exists():
            out[i] = json.loads(p.read_text())
    return out


def compare(manifest_rows, base, var, pilot_ids=(), new_iou=NEW_IOU):
    """manifest_rows: dicts with image_id, category, width, height. base/var: {image_id: record}.
    Only images present in BOTH directories are compared (a partial or failed run never inflates 'lost').
    Returns {'groups': {group_name: {stat: value}}, 'new_faces': [...], 'lost_faces': [...],
             'images_compared', 'images_missing_in_variant', 'images_missing_in_baseline'}."""
    meta = {r["image_id"]: r for r in manifest_rows}
    pilot = set(pilot_ids)
    groups = defaultdict(lambda: {k: 0 for k in STAT_KEYS})
    new_faces, lost_faces = [], []
    cmp_ids = sorted(i for i in var if i in base and i in meta)
    for iid in cmp_ids:
        m = meta[iid]
        st, new, lost = image_stats(base[iid]["faces"], var[iid]["faces"], new_iou)
        st["images"] = 1
        st["base_runtime_s"] = float(base[iid].get("runtime_s", 0.0))
        st["var_runtime_s"] = float(var[iid].get("runtime_s", 0.0))
        names = ["all", f"category: {m['category']}", f"size: {size_bin(m['width'], m['height'])}"]
        if iid in pilot:
            names += ["frozen pilot", f"pilot category: {m['category']}", f"pilot size: {size_bin(m['width'], m['height'])}"]
        for g in names:
            for k in STAT_KEYS:
                groups[g][k] += st[k]
        for f in new:
            new_faces.append({"image_id": iid, "face_id": f["face_id"], "box": f["box"], "score": f["score"],
                              "category": m["category"]})
        for f in lost:
            lost_faces.append({"image_id": iid, "face_id": f["face_id"], "box": f["box"], "score": f["score"],
                               "category": m["category"]})
    return {"groups": dict(groups), "new_faces": new_faces, "lost_faces": lost_faces,
            "images_compared": len(cmp_ids),
            "images_missing_in_variant": sum(1 for i in base if i in meta and i not in var),
            "images_missing_in_baseline": sum(1 for i in var if i in meta and i not in base)}


def sample_new_faces(new_faces, n=40, seed=0):
    """Seeded sample of new faces, order independent of input order."""
    pool = sorted(new_faces, key=lambda f: (f["image_id"], f["face_id"]))
    return random.Random(seed).sample(pool, min(n, len(pool)))


VERDICT_FIELDS = ["variant", "cell", "face_id", "image_id", "x", "y", "w", "h", "score", "verdict"]


def write_verdict_template(path, variant, sample):
    """verdict column is left blank: fill with 'real' or 'not_real' (or 'unsure')."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with Path(path).open("w", newline="") as h:
        w = csv.DictWriter(h, fieldnames=VERDICT_FIELDS)
        w.writeheader()
        for k, f in enumerate(sample, 1):
            x, y, bw, bh = f["box"]
            w.writerow({"variant": variant, "cell": k, "face_id": f["face_id"], "image_id": f["image_id"],
                        "x": round(x, 1), "y": round(y, 1), "w": round(bw, 1), "h": round(bh, 1),
                        "score": round(f["score"], 4), "verdict": ""})


def render_contact_sheets(sample, image_loader, out_dir, cols=3, rows=5, crop_px=200, thumb_w=300):
    """image_loader(image_id) -> BGR array (EXIF oriented). One page = cols*rows cells; each cell = face crop (40%
    margin) + full-photo thumbnail with the box drawn, labelled with the cell number and score only (no file names).
    Returns the list of written page paths."""
    import cv2
    import numpy as np
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cell_w, cell_h, label_h = crop_px + thumb_w + 12, crop_px + 22, 22
    per_page = cols * rows
    pages = []
    cache = {}
    for pstart in range(0, len(sample), per_page):
        canvas = np.full((rows * cell_h, cols * cell_w, 3), 255, np.uint8)
        for j, f in enumerate(sample[pstart:pstart + per_page]):
            iid = f["image_id"]
            if iid not in cache:
                cache.clear()
                cache[iid] = image_loader(iid)
            img = cache[iid]
            H, W = img.shape[:2]
            x, y, bw, bh = f["box"]
            mx, my = 0.4 * bw, 0.4 * bh
            x0, y0 = max(0, int(x - mx)), max(0, int(y - my))
            x1, y1 = min(W, int(x + bw + mx)), min(H, int(y + bh + my))
            crop = img[y0:y1, x0:x1]
            if crop.size == 0:
                crop = np.zeros((8, 8, 3), np.uint8)
            s = crop_px / max(crop.shape[:2])
            crop = cv2.resize(crop, (max(1, round(crop.shape[1] * s)), max(1, round(crop.shape[0] * s))),
                              interpolation=cv2.INTER_CUBIC if s > 1 else cv2.INTER_AREA)
            ts = min(thumb_w / W, crop_px / H)
            thumb = cv2.resize(img, (max(1, round(W * ts)), max(1, round(H * ts))), interpolation=cv2.INTER_AREA)
            cv2.rectangle(thumb, (round(x * ts), round(y * ts)), (round((x + bw) * ts), round((y + bh) * ts)),
                          (0, 0, 255), 2)
            r, c = divmod(j, cols)
            ox, oy = c * cell_w, r * cell_h
            canvas[oy + label_h:oy + label_h + crop.shape[0], ox:ox + crop.shape[1]] = crop
            canvas[oy + label_h:oy + label_h + thumb.shape[0], ox + crop_px + 6:ox + crop_px + 6 + thumb.shape[1]] = thumb
            cv2.putText(canvas, f"#{pstart + j + 1}  score {f['score']:.2f}  w {bw:.0f}px", (ox + 2, oy + 15),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
        path = out_dir / f"contact_{pstart // per_page + 1:02d}.jpg"
        cv2.imwrite(str(path), canvas, [cv2.IMWRITE_JPEG_QUALITY, 88])
        pages.append(path)
    return pages


def _pct(a, b):
    return "n/a" if not b else f"{100.0 * a / b:.1f}%"


def _table(groups, names):
    L = ["| Group | Images | Baseline faces | Baseline >=0.7 | Variant faces | Variant >=0.7 | New (candidates) | New >=0.7 | Lost | Baseline s | Variant s |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for n in names:
        g = groups.get(n)
        if g:
            L.append(f"| {n} | {g['images']} | {g['base_faces']} | {g['base_ge07']} | {g['var_faces']} | {g['var_ge07']} | "
                     f"{g['new']} | {g['new_ge07']} | {g['lost']} | {g['base_runtime_s']:.0f} | {g['var_runtime_s']:.0f} |")
    return L


def render_markdown(results, configs, new_iou=NEW_IOU):
    """results: {variant: compare() output}; configs: {variant: VariantConfig dict}. Aggregate numbers only."""
    L = ["# Detection variants (B4): candidate counts, not accuracy", "",
         "**Not accuracy: no ground truth yet; new-face counts are candidates.** Nothing below says a variant finds "
         "more *real* faces: new faces may be false detections, and lost faces may have been false detections in the "
         "baseline. A variant is not promoted on these numbers; it needs scoring against annotations and the "
         "human verdicts in the review sheets (`var/outputs/variant_review/`). Generated by `scripts/experiments/compare_variants.py`; "
         "aggregate numbers only, no image identifiers.", "",
         f"Definitions: *new* = variant box overlapping no baseline box at IoU >= {new_iou}; *lost* = baseline box "
         f"overlapped by no variant box at IoU >= {new_iou} (any-to-any overlap). Only images present in both the baseline "
         "and the variant directory are compared. Runtimes are summed per-image wall times (CPU, one process at a time) "
         "and include embedding of non-baseline faces for the variants; baseline runtime is for the same images. "
         "Baseline = buffalo_l, det_size 640, whole image, threshold 0.5.", ""]
    cats = ["all", "frozen pilot"]
    for v in sorted(results):
        r, c = results[v], configs.get(v, {})
        L += [f"## {v}", "", f"- Change: {c.get('description', '')}", f"- Images compared: {r['images_compared']} "
              f"(missing in variant: {r['images_missing_in_variant']}, missing in baseline: {r['images_missing_in_baseline']})."]
        if c.get("note"):
            L.append(f"- Note: {c['note']}")
        g = r["groups"]
        if "all" in g:
            a = g["all"]
            L.append(f"- Net faces vs baseline: {a['var_faces'] - a['base_faces']:+d}; new candidates {a['new']} "
                     f"({_pct(a['new'], a['var_faces'])} of variant faces); lost {a['lost']} ({_pct(a['lost'], a['base_faces'])} of baseline faces); "
                     f"runtime {a['var_runtime_s'] / a['base_runtime_s']:.1f}x baseline." if a["base_runtime_s"] else "")
        L += ["", "### Whole collection and frozen pilot", ""] + _table(g, cats)
        L += ["", "### By category (whole collection)", ""] + _table(g, sorted(n for n in g if n.startswith("category: ")))
        L += ["", "### By image size, long edge (whole collection)", ""] + _table(g, sorted(n for n in g if n.startswith("size: ")))
        if any(n.startswith("pilot category") for n in g):
            L += ["", "### By category and size (frozen pilot)", ""] + _table(g, sorted(n for n in g if n.startswith("pilot ")))
        L.append("")
    return "\n".join(L) + "\n"
