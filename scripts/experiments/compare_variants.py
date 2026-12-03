"""Compare detection variants with the baseline WITHOUT annotations (task B4).

Writes docs/results/detection_variants.md (aggregate numbers only; candidate counts, not accuracy), a JSON copy
under var/outputs/detections_variants/_comparison.json, and per variant a seeded sample of 'new faces only found by
this variant' as contact sheets + a blank verdict CSV template under var/outputs/variant_review/<variant>/
(images and per-face rows stay in var/, never in docs/).

Usage: .venv/bin/python scripts/experiments/compare_variants.py [--variants tiles up2x ...] [--sample-n 40] [--seed 0]
"""
import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import detect, variant_compare as vc  # noqa: E402


def main(argv=None):
    d = ROOT / "data" / "private"
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--manifest", default=d / "manifest.csv")
    ap.add_argument("--pilot", default=d / "pilot_v1_frozen.csv")
    ap.add_argument("--baseline-dir", default=ROOT / "var" / "outputs" / "detections")
    ap.add_argument("--variants-dir", default=ROOT / "var" / "outputs" / "detections_variants")
    ap.add_argument("--variants", nargs="*", default=None, help="default: every variant dir with a _config.json")
    ap.add_argument("--root", default=ROOT, help="base for relative manifest image paths")
    ap.add_argument("--review-dir", default=ROOT / "var" / "outputs" / "variant_review")
    ap.add_argument("--out", default=ROOT / "docs" / "results" / "detection_variants.md")
    ap.add_argument("--sample-n", type=int, default=40)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--new-iou", type=float, default=vc.NEW_IOU)
    ap.add_argument("--no-sheets", action="store_true")
    a = ap.parse_args(argv)

    with open(a.manifest, newline="") as h:
        rows = list(csv.DictReader(h))
    ids = [r["image_id"] for r in rows]
    pilot_ids = []
    if Path(a.pilot).exists():
        with open(a.pilot, newline="") as h:
            pilot_ids = [r["image_id"] for r in csv.DictReader(h)]
    vdir = Path(a.variants_dir)
    names = a.variants or sorted(p.parent.name for p in vdir.glob("*/_config.json"))
    base = vc.load_dir(a.baseline_dir, ids)
    results, configs = {}, {}
    path_of = {r["image_id"]: r["path"] for r in rows}
    for v in names:
        cfgp = vdir / v / "_config.json"
        configs[v] = json.loads(cfgp.read_text())["variant"] if cfgp.exists() else {}
        res = vc.compare(rows, base, vc.load_dir(vdir / v, ids), pilot_ids, a.new_iou)
        results[v] = res
        sample = vc.sample_new_faces(res["new_faces"], a.sample_n, a.seed)
        rdir = Path(a.review_dir) / v
        vc.write_verdict_template(rdir / "verdicts_template.csv", v, sample)
        if not a.no_sheets and sample:
            vc.render_contact_sheets(sample, lambda i: detect.load_oriented_bgr(Path(a.root) / path_of[i]), rdir)
        print(f"{v}: compared {res['images_compared']} images, new {len(res['new_faces'])}, lost {len(res['lost_faces'])}, "
              f"sampled {len(sample)}", flush=True)
    text = vc.render_markdown(results, configs, a.new_iou)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    (vdir).mkdir(parents=True, exist_ok=True)
    (vdir / "_comparison.json").write_text(json.dumps({v: {k: r[k] for k in ("groups", "images_compared")} for v, r in results.items()},
                                                      indent=1))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
