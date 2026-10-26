"""Task names, decision sets, queue ordering. Decision sets and the shuffle come from the offline implementation
(cv_experiments.review_merge.VALID / review_build.queue_order); parity with reviewlogic.js is unit-tested."""
from __future__ import annotations

import json

from cv_experiments import review_build as RB
from cv_experiments import review_merge as RM

TASKS = ("pair", "label", "dup", "alias")  # decision tasks with a queue
TASK_ALIASES = {"same_person": "pair", "labels": "label", "dups": "dup", "aliases": "alias"}  # names used in docs/WEBAPP_PLAN.md
DECISIONS = {t: tuple(sorted(RM.VALID[t])) for t in TASKS}
# fields of an item that are only returned with ?details=1 (and then logged as details_used)
DETAIL_FIELDS = {"pair": ("score", "prov", "rank", "bin", "sn"), "dup": ("score", "src")}
HIDDEN_ALWAYS = ("dbl",)
DATA_KEYS = {"pair": "pairs", "label": "labels", "dup": "dups", "alias": "aliases"}
REQUIRED = {"pair": ("fa", "fb", "ia", "ib"), "label": ("name",), "dup": ("a", "b"), "alias": ("a", "b", "ia", "ib")}


def canonical_task(name):
    name = TASK_ALIASES.get(name, name)
    return name if name in TASKS else None


def ordered_ids(items, username):
    """items: [(item_id, dbl)] -> item ids in this reviewer's order (same code as the offline build)."""
    return [it["id"] for it in RB.queue_order([dict(id=i, dbl=int(d)) for i, d in items], username)]


def public_payload(task, payload, details):
    out = {k: v for k, v in payload.items() if k not in HIDDEN_ALWAYS}
    if not details:
        for k in DETAIL_FIELDS.get(task, ()):
            out.pop(k, None)
    return out


def export_refs(task, payload):
    """(ref_a, ref_b, extra) columns of the export CSV, as the review page sets them."""
    if task == "pair":
        return payload.get("fa", ""), payload.get("fb", ""), ""
    if task == "label":
        return payload.get("id", ""), payload.get("key", ""), payload.get("kind", "")
    if task == "dup":
        return payload.get("a", ""), payload.get("b", ""), payload.get("src", "")
    if task == "alias":
        return payload.get("a", ""), payload.get("b", ""), ""
    return "", "", ""


def loads(s):
    return json.loads(s)
