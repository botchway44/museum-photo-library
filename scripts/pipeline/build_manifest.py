#!/usr/bin/env python
"""Build data/private/manifest.csv (task A1). Deterministic; reads originals only."""
import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

import PIL

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cv_experiments.manifest import COLUMNS, build  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", required=True, help="collection root folder")
    ap.add_argument("--out", default="data/private/manifest.csv")
    ap.add_argument("--base", default=None, help="paths are relative to this (default: parent of --root)")
    a = ap.parse_args(argv)
    root = Path(a.root)
    rows, errors = build(root, a.base)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    n_files = sum(len(json.loads(r["aliases"])) for r in rows)
    cfg = {"task": "A1", "root": str(a.root), "base": a.base, "out": str(a.out),
           "pillow": PIL.__version__, "rows": len(rows), "files": n_files,
           "undecodable": sorted(errors)}
    out.with_suffix(".config.json").write_text(json.dumps(cfg, indent=2, sort_keys=True) + "\n")
    print(f"rows={len(rows)} files={n_files} undecodable={len(errors)}")
    print("categories:", dict(Counter(r["category"] for r in rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
