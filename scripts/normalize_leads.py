#!/usr/bin/env python
"""Task L1: normalise manifest name_lead -> data/private/people_leads.csv.
Usage: .venv/bin/python scripts/normalize_leads.py [--manifest ...] [--out ...]
"""
import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cv_experiments import people as P  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=str(ROOT / "data/private/manifest.csv"))
    ap.add_argument("--out", default=str(ROOT / "data/private/people_leads.csv"))
    ap.add_argument("--aliases", default=str(ROOT / "data/private/person_aliases.csv"),
                    help="curator-edited alias_key,canonical_key,note (optional)")
    a = ap.parse_args(argv)
    with open(a.manifest, newline="") as f:
        rows = list(csv.DictReader(f))
    people, leads = P.build_people_leads(rows, P.load_aliases(a.aliases))
    n_ident = sum(1 for r in rows if r["category"] == "identified" and r["name_lead"])
    P.write_people_csv(a.out, people)
    summ = P.summarize(people, n_none=n_ident - len(leads))
    images_per_kind = Counter(l.kind for l in leads.values())
    summ["images_per_kind"] = dict(images_per_kind)
    summ["n_lead_images"] = len(leads)
    cfg = dict(task="L2-normalize", manifest=a.manifest, aliases=a.aliases, n_aliases=len(P.load_aliases(a.aliases)), summary=summ)
    Path(a.out).with_suffix(".config.json").write_text(json.dumps(cfg, indent=2, sort_keys=True))
    print(json.dumps({k: v for k, v in summ.items() if k != "single_keys_in_2plus_images"}))
    print("single keys in 2+ images (%d):" % len(summ["single_keys_in_2plus_images"]))
    for k in summ["single_keys_in_2plus_images"]:
        print("  ", k)


if __name__ == "__main__":
    main()
