#!/usr/bin/env python
"""Task A2: turn confirmed pairs into data/private/source_groups.csv (union-find).
Usage: .venv/bin/python scripts/pipeline/apply_dup_decisions.py [--decisions f1.csv f2.csv ...]
Rejected pairs are never merged; if confirmations chain a rejected pair into one
group the script stops with exit code 2 and writes nothing.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import duplicates as D  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=str(ROOT / "data/private/manifest.csv"))
    ap.add_argument("--decisions", nargs="+", default=[str(ROOT / "data/private/dup_decisions.csv")])
    ap.add_argument("--out", default=str(ROOT / "data/private/source_groups.csv"))
    a = ap.parse_args(argv)
    with open(a.manifest, newline="", encoding="utf-8") as f:
        ids = [r["image_id"] for r in csv.DictReader(f)]
    confirmed, rejected = D.read_decisions(a.decisions)
    groups, conflicts = D.source_groups(ids, confirmed, rejected)
    if conflicts:
        print("CONFLICT: rejected pairs would be merged transitively: %s" % conflicts, file=sys.stderr)
        return 2
    D.write_csv(a.out, ["image_id", "source_group_id"],
                [dict(image_id=i, source_group_id=groups[i]) for i in sorted(groups)])
    n_groups = len(set(groups.values()))
    cfg = dict(task="A2-apply", manifest=a.manifest, decisions=a.decisions, confirmed=len(confirmed),
               rejected=len(rejected), n_images=len(ids), n_groups=n_groups)
    Path(a.out).with_suffix(".config.json").write_text(json.dumps(cfg, indent=2, sort_keys=True))
    print(json.dumps(cfg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
