#!/usr/bin/env python
"""Merge reviewer export files (CSV/JSON from the review page) found in a folder.

Writes (default into data/private/): review_decisions.csv, review_consensus.csv, verified_identities.csv,
person_aliases_confirmed.csv and same_photo_confirmed.csv (both SUGGESTIONS for you to copy by hand into
person_aliases.csv / dup decisions: this script never touches person_aliases.csv or dup_decisions.csv),
review_agreement.csv and review_notes.csv. Latest record per (reviewer, task, item) wins.
Usage: .venv/bin/python scripts/analysis/merge_reviews.py --in-dir <folder of exports> [--min-reviewers 2]
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import review_merge as RM  # noqa: E402


def print_report(rep, out=None):
    p = lambda *a: print(*a, file=out or sys.stdout)  # noqa: E731
    p("files read: %d (%s)" % (len(rep["files"]), ", ".join("%s:%d" % (f["file"], f["n"]) for f in rep["files"])))
    for n, e in rep["skipped_files"]:
        p("SKIPPED %s: %s" % (n, e))
    bad = sum(f["invalid"] for f in rep["files"])
    p("records: %d raw -> %d after keeping the latest per reviewer/item (%d older duplicates collapsed, %d invalid rows ignored)"
      % (rep["n_raw"], rep["n_records"], rep["n_collapsed"], bad))
    p("reviewers: %d" % len(rep["reviewers"]))
    if len(rep["package_ids"]) > 1:
        p("WARNING: records come from %d different package builds %s; item ids may not match" % (len(rep["package_ids"]), rep["package_ids"]))
    p("answers set aside because the reviewer opened 'details': %d" % rep["details_excluded"])
    for t, c in rep["status_counts"].items():
        p("consensus[%s]: %s" % (t, c or "no items"))
    p("verified identities written: %d  %s" % (rep["verified"], rep["verified_report"]))
    p("alias suggestions confirmed: %d; same-photograph suggestions confirmed: %d" % (rep["aliases_confirmed"], rep["same_photo_confirmed"]))
    p("agreement (reviewer pairs, overlapping items):")
    if not rep["agreement"]:
        p("  no reviewer pair with overlapping items")
    for r in rep["agreement"]:
        k = "kappa %.3f" % r["kappa"] if r["kappa"] is not None else "kappa -- (%s)" % r["note"]
        p("  %s vs %s [%s]: n=%d, agree %d (%.1f%%), %s" % (r["reviewer_a"], r["reviewer_b"], r["task"], r["n_overlap"], r["n_agree"], r["pct_agreement"], k))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-dir", required=True, help="folder with exported reviewer files (.csv/.json)")
    ap.add_argument("--out-dir", default=str(ROOT / "data/private"))
    ap.add_argument("--min-reviewers", type=int, default=2, help="reviewers needed before an item feeds verified/confirmed outputs")
    a = ap.parse_args(argv)
    rep = RM.merge_folder(a.in_dir, a.out_dir, a.min_reviewers)
    print_report(rep)
    (Path(a.out_dir) / "review_merge.config.json").write_text(json.dumps(dict(args=vars(a), n_records=rep["n_records"], reviewers=len(rep["reviewers"])), indent=1))
    return rep


if __name__ == "__main__":
    main()
