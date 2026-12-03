"""Run ONE detection variant over the manifest (task B4). One process per variant.

Usage: .venv/bin/python scripts/experiments/run_detection_variants.py --variant tiles [--limit N] [--ids-file pilot.csv]
Writes var/outputs/detections_variants/<variant>/ (per-image JSON, _config.json, embeddings.npy for non-baseline
faces, _summary.json). Never writes into var/outputs/detections/ or var/outputs/embeddings.npy.
"""
import argparse
import csv
import json
import sys
import time
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from cv_experiments import detect, detect_variants as dv  # noqa: E402


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--variant", required=True, choices=sorted(dv.VARIANTS))
    p.add_argument("--manifest", default=str(ROOT / "data" / "private" / "manifest.csv"))
    p.add_argument("--root", default=str(ROOT))
    p.add_argument("--baseline-dir", default=str(ROOT / "var" / "outputs" / "detections"))
    p.add_argument("--out-root", default=str(ROOT / "var" / "outputs" / "detections_variants"))
    p.add_argument("--ids-file", default=None, help="CSV with image_id column: restrict to these images (e.g. the pilot)")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--force", action="store_true")
    p.add_argument("--embeddings-all", action="store_true", help="embed baseline-duplicate faces too")
    p.add_argument("--nms-iou", type=float, default=None)
    p.add_argument("--tile-size", type=int, default=None)
    p.add_argument("--tile-overlap", type=float, default=None)
    p.add_argument("--tile-min-edge", type=int, default=None)
    p.add_argument("--dup-iou", type=float, default=None)
    a = p.parse_args(argv)

    cfg = dv.get_variant(a.variant, nms_iou=a.nms_iou, tile_size=a.tile_size, tile_overlap=a.tile_overlap,
                         tile_min_edge=a.tile_min_edge, dup_iou=a.dup_iou, embed_all=a.embeddings_all or None)
    with open(a.manifest, newline="") as h:
        rows = list(csv.DictReader(h))
    if a.ids_file:
        with open(a.ids_file, newline="") as h:
            keep = {r["image_id"] for r in csv.DictReader(h)}
        rows = [r for r in rows if r["image_id"] in keep]
    t0 = time.perf_counter()
    det = dv.InsightRawDetector()
    model_info = {"name": det.name, "sha256s": det.sha256s}
    versions = {}
    for pkg in ("insightface", "onnxruntime", "numpy", "Pillow"):
        try:
            versions[pkg] = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            versions[pkg] = None
    out_dir = Path(a.out_root) / cfg.name
    stats = dv.run_variant(rows, det, cfg, out_dir, a.baseline_dir, model_info, a.root, force=a.force,
                           limit=a.limit, log=lambda m: print(m, flush=True),
                           extra_config={"manifest": a.manifest, "ids_file": a.ids_file, "versions": versions,
                                         "providers": ["CPUExecutionProvider"], "images_requested": len(rows)})
    print(json.dumps(stats), f"total_wall_s={time.perf_counter() - t0:.1f}")


if __name__ == "__main__":
    main()
