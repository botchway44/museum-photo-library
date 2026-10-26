"""Helpers that write reviewer export files in the same format the page writes (CSV and JSON)."""
import csv
import json
from pathlib import Path

COLUMNS = ["ts", "reviewer", "task", "item_id", "decision", "note", "face_id", "corrected_name", "extra", "details_used", "ref_a", "ref_b", "package_id"]


def rec(reviewer, task, item, decision, ts="2026-01-01T00:00:00.000Z", **kw):
    r = {c: "" for c in COLUMNS}
    r.update(ts=ts, reviewer=reviewer, task=task, item_id=item, decision=decision, details_used="0", package_id="pk")
    r.update({k: str(v) for k, v in kw.items()})
    return r


def write_csv_export(path, recs):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, COLUMNS)
        w.writeheader()
        w.writerows(recs)


def write_json_export(path, recs, reviewer=None):
    Path(path).write_text(json.dumps(dict(format="museum-review-v1", package_id="pk", reviewer=reviewer or (recs[0]["reviewer"] if recs else ""),
                                          exported_at="x", decisions=recs, details_opened=[])))
