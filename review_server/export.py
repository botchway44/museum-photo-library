"""Export CSV (identical columns to the offline page, consumed unchanged by scripts/analysis/merge_reviews.py) and agreement."""
from __future__ import annotations

import csv
import io
import json

from review_server import tasks
from review_server.repo import active_package
from cv_experiments import csvsafe
from cv_experiments import review_merge as RM

COLUMNS = RM.COLUMNS


def export_records(conn, package_id=None):
    """Latest decision per (user, task, item) plus comments/flags, as merge-format dicts. Reviewer = username."""
    if package_id is None:
        pkg = active_package(conn)
        if pkg is None:
            return []
        package_id = pkg["package_id"]
    payloads = {}
    for r in conn.execute("SELECT task, item_id, payload_json FROM items WHERE package_id=? AND task IN ('pair','label','dup','alias')", (package_id,)):
        payloads[(r["task"], r["item_id"])] = json.loads(r["payload_json"])
    out = []
    q = """SELECT d.*, u.username FROM decisions d JOIN users u ON u.id=d.user_id WHERE d.package_id=?
           ORDER BY u.username, d.task, d.item_id"""
    for r in conn.execute(q, (package_id,)):
        ra, rb, extra = tasks.export_refs(r["task"], payloads.get((r["task"], r["item_id"]), {}))
        out.append({"ts": r["updated_at"], "reviewer": r["username"], "task": r["task"], "item_id": r["item_id"], "decision": r["decision"],
                    "note": r["note"], "face_id": r["face_id"], "corrected_name": r["corrected_name"], "extra": extra,
                    "details_used": str(int(r["details_used"])), "ref_a": ra, "ref_b": rb, "package_id": package_id})
    for r in conn.execute("SELECT c.*, u.username FROM comments c JOIN users u ON u.id=c.user_id WHERE c.package_id=? ORDER BY u.username, c.image_id", (package_id,)):
        base = {"ts": r["updated_at"], "reviewer": r["username"], "item_id": r["image_id"], "face_id": "", "corrected_name": "",
                "details_used": "0", "ref_a": r["image_id"], "ref_b": "", "package_id": package_id}
        if r["comment"]:
            out.append(dict(base, task="comment", decision="comment", note=r["comment"], extra=""))
        if r["flag"]:
            out.append(dict(base, task="flag", decision="flag", note=r["flag_note"], extra=r["flag_extra"]))
    return out


def to_csv(records, safe=False) -> str:
    """Default: the unmodified machine format (byte-compatible with the offline export). safe=True: the Excel-safe variant
    (cv_experiments/csvsafe.py): first line `# excel_safe=1`, cells starting with = + - @ TAB CR LF (or a quote) get one leading
    quote; scripts/analysis/merge_reviews.py removes that quote again because of the header line."""
    buf = io.StringIO()
    if safe:
        buf.write(csvsafe.MARKER + "\n")
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(COLUMNS)
        for r in records:
            w.writerow(csvsafe.protect_row(r.get(c, "") for c in COLUMNS))
        return buf.getvalue()
    w = csv.DictWriter(buf, COLUMNS, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    w.writerows(records)
    return buf.getvalue()


def agreement_report(conn):
    """Same functions as scripts/analysis/merge_reviews.py, applied to the live decisions."""
    recs, _ = RM.dedupe_latest(export_records(conn))
    cons = RM.consensus(recs)
    status = {t: {} for t in RM.JUDGED_TASKS}
    for r in cons:
        status[r["task"]][r["status"]] = status[r["task"]].get(r["status"], 0) + 1
    return {"agreement": RM.agreement(recs), "status_counts": status, "n_records": len(recs)}
