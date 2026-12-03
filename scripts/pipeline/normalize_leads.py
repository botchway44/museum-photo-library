#!/usr/bin/env python
"""Task L1: normalise manifest name_lead -> data/private/people_leads.csv.
Usage: .venv/bin/python scripts/pipeline/normalize_leads.py [--manifest ...] [--out ...]
"""
import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import name_cleanup as NC  # noqa: E402
from cv_experiments import people as P  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=str(ROOT / "data/private/manifest.csv"))
    ap.add_argument("--out", default=str(ROOT / "data/private/people_leads.csv"))
    P.add_alias_args(ap, ROOT / "data/private")
    ap.add_argument("--name-cleanup", default=None, help="mapping.json from scripts/pipeline/name_cleanup.py (safe raw->clean name fixes); "
                    "write to a different --out, the manifest is not touched")
    ap.add_argument("--album-review", default=str(ROOT / "var/outputs/album_leads_review.csv"),
                    help="every album file -> lead -> kind, for eyeballing (git-ignored)")
    a = ap.parse_args(argv)
    with open(a.manifest, newline="") as f:
        rows = list(csv.DictReader(f))
    nc = NC.apply_to_rows(rows, NC.load_mapping(a.name_cleanup)) if a.name_cleanup else None
    mapping, status, skipped = P.alias_args_to_mapping(a)
    people, leads = P.build_people_leads(rows, mapping, status)
    n_ident = sum(1 for r in rows if r["category"] in ("identified", "album") and r["name_lead"])
    P.write_people_csv(a.out, people)
    summ = P.summarize(people, n_none=n_ident - len(leads))
    images_per_kind = Counter(l.kind for l in leads.values())
    summ["images_per_kind"] = dict(images_per_kind)
    summ["n_lead_images"] = len(leads)
    review = P.album_review_rows(rows, leads)
    Path(a.album_review).parent.mkdir(parents=True, exist_ok=True)
    with open(a.album_review, "w", newline="") as f:
        w = csv.DictWriter(f, P.REVIEW_COLUMNS)
        w.writeheader()
        w.writerows(review)
    summ["album_images_per_kind"] = dict(Counter(r["kind"] for r in review if r["name_lead"]))
    summ["album_lead_images_per_album_kind"] = {"%s | %s" % k: v for k, v in sorted(Counter((r["album"], r["kind"]) for r in review if r["name_lead"]).items())}
    summ["cross_folder_single_keys"] = P.cross_folder_keys(people)
    cfg = dict(task="L2-normalize", manifest=a.manifest, name_cleanup=a.name_cleanup, name_cleanup_report=nc, aliases=a.aliases, aliases_auto=bool(a.aliases_auto),
               aliases_auto_file=a.aliases_auto_file, aliases_confirmed=a.aliases_confirmed, aliases_rejected=a.aliases_rejected,
               n_aliases=len(mapping), n_aliases_by_status=dict(Counter(status.values())),
               n_alias_edges_skipped=len(skipped), summary=summ)
    Path(a.out).with_suffix(".config.json").write_text(json.dumps(cfg, indent=2, sort_keys=True))
    print(json.dumps({k: v for k, v in summ.items() if k != "single_keys_in_2plus_images"}, indent=1))
    print("single keys in 2+ images (%d):" % len(summ["single_keys_in_2plus_images"]))
    for k in summ["single_keys_in_2plus_images"]:
        print("  ", k)


if __name__ == "__main__":
    main()
