#!/usr/bin/env python
"""Score detections against exported annotations (pilot). Writes docs/results/detection_baseline.md.

Refuses to write the report if fewer than --min-done images are marked done (numbers are still printed).
"""
import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cv_experiments import annotate, detscore  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("annotations", help="CSV exported from var/outputs/annotate/index.html")
    ap.add_argument("--detections", default=ROOT / "var" / "outputs" / "detections")
    ap.add_argument("--manifest", default=ROOT / "data" / "private" / "manifest.csv")
    ap.add_argument("--out", default=ROOT / "docs" / "results" / "detection_baseline.md")
    ap.add_argument("--min-done", type=int, default=20)
    ap.add_argument("--n-boot", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--iou", type=float, default=detscore.IOU_THRESHOLD)
    a = ap.parse_args(argv)

    ann = detscore.load_image_annotations(annotate.read_annotations(a.annotations))
    with open(a.manifest, newline="") as f:
        category = {r["image_id"]: r["category"] for r in csv.DictReader(f)}
    done = sorted(i for i, v in ann.items() if v["decision"] == "done")
    per_image, model, det_size = [], None, None
    for iid in done:
        det = json.loads((Path(a.detections) / f"{iid}.json").read_text())
        model, det_size = det["model"]["name"], det["det_size"]
        per_image.append(detscore.per_image_counts(ann[iid], det, category.get(iid, "unknown"), a.iou))
    res = detscore.evaluate(per_image, a.n_boot, a.seed)
    meta = {"model": model, "det_size": det_size, "iou": a.iou, "n_annotated_images": len(ann),
            "n_boot": a.n_boot, "seed": a.seed}
    text = detscore.render_markdown(res, meta)
    print(text)
    if len(done) < a.min_done:
        print(f"REFUSING to write report: only {len(done)} images marked done (< {a.min_done}).", file=sys.stderr)
        return 2
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
