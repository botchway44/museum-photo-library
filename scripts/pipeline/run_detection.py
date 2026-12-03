"""Run buffalo_l face detection + embeddings over data/private/manifest.csv (task B1).

Usage: .venv/bin/python scripts/pipeline/run_detection.py [--manifest M] [--out-dir D] [--det-size 640]
       [--max-edge N] [--no-overlays] [--force] [--limit N]
"""
import argparse
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from cv_experiments import detect  # noqa: E402


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", default=str(ROOT / "data" / "private" / "manifest.csv"))
    p.add_argument("--out-dir", default=str(ROOT / "var" / "outputs"))
    p.add_argument("--root", default=str(ROOT), help="Base for relative manifest paths")
    p.add_argument("--det-size", type=int, default=640)
    p.add_argument("--max-edge", type=int, default=None, help="Downscale longest edge before detection")
    p.add_argument("--overlays", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--force", action="store_true", help="Redo images that already have JSON")
    p.add_argument("--limit", type=int, default=None, help="debug subset; merged outputs go to <out-dir>/subset/")
    p.add_argument("--force-subset", action="store_true", help="with --limit: overwrite the full embeddings.npy/index anyway")
    args = p.parse_args()

    with open(args.manifest, newline="") as h:
        rows = list(csv.DictReader(h))
    start = time.perf_counter()
    detector = detect.InsightDetector(det_size=args.det_size)
    model_info = {"name": detector.name, "sha256s": detector.sha256s}
    out_dir = Path(args.out_dir)
    config = {"manifest": args.manifest, "det_size": args.det_size, "max_edge": args.max_edge,
              "providers": ["CPUExecutionProvider"], "model": model_info, "overlays": args.overlays,
              "images_in_manifest": len(rows)}
    (out_dir / "detections").mkdir(parents=True, exist_ok=True)
    (out_dir / "detections" / "_config.json").write_text(json.dumps(config, indent=1))

    stats = detect.run_detection(rows, detector, out_dir, args.det_size, args.max_edge, model_info,
                                 overlays=args.overlays, force=args.force, root=args.root, limit=args.limit, force_subset=args.force_subset,
                                 log=lambda m: print(m, flush=True))
    print(json.dumps(stats), f"runtime_s={time.perf_counter() - start:.1f}")


if __name__ == "__main__":
    main()
