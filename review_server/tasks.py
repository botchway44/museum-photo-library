"""Task names, decision sets, queue ordering. Decision sets and the shuffle come from the offline implementation
(cv_experiments.review_merge.VALID / review_build.queue_order); parity with reviewlogic.js is unit-tested."""
from __future__ import annotations

import json

from cv_experiments import review_build as RB
from cv_experiments import review_merge as RM
from review_server.repo import LABEL_LIVE_ITEM

TASKS = ("pair", "label", "dup", "alias")  # decision tasks with a queue
TASK_ALIASES = {"same_person": "pair", "labels": "label", "dups": "dup", "aliases": "alias"}  # names used in docs/archive/WEBAPP_PLAN.md
DECISIONS = {t: tuple(sorted(RM.VALID[t])) for t in TASKS}
# fields of an item that are only returned with ?details=1 (and then logged as details_used)
DETAIL_FIELDS = {"pair": ("score", "prov", "rank", "bin", "sn"), "dup": ("score", "src")}
HIDDEN_ALWAYS = ("dbl", "pri")  # pri = optional "most informative first" rank the package builder may set (decides the shared core)
CORE_N = 20  # the first items every reviewer sees, in the same order (needed to measure agreement)
DATA_KEYS = {"pair": "pairs", "label": "labels", "dup": "dups", "alias": "aliases"}
REQUIRED = {"pair": ("fa", "fb", "ia", "ib"), "label": ("name",), "dup": ("a", "b"), "alias": ("a", "b", "ia", "ib")}


def canonical_task(name):
    name = TASK_ALIASES.get(name, name)
    return name if name in TASKS else None


def ordered_ids(items, username):
    """Offline-page order (same code as the offline build, kept for parity tests): items [(item_id, dbl)] -> ids in this reviewer's order.
    The hosted app uses reviewer_order() instead."""
    return [it["id"] for it in RB.queue_order([dict(id=i, dbl=int(d)) for i, d in items], username)]


def core_size(n):
    """Shared core: CORE_N items, but never more than half of a small pool, so the rest can still be shared out."""
    return min(CORE_N, max(1, n // 2)) if n else 0


def reviewer_order(items, username, others=None):
    """The hosted app's queue for one reviewer (deterministic given the same answers of the others).
    items: [(item_id, pri)] where pri is None or the package builder's most-informative-first rank. others: {item_id: number of OTHER
    reviewers with a real answer (not skip)}; None counts as nobody.
    1. The shared core comes first, in the same order for everybody: the core_size() items with the lowest pri (when the package gives
       one), else the lowest hash32('core|'+id). Everybody sees these first, so stopping anywhere still leaves overlap.
    2. Then the other items that nobody else has answered yet, then those somebody has answered; inside each group the order is this
       reviewer's own (hash of reviewer + item), so different reviewers are sent to different items and the pool gets covered."""
    others = others or {}
    rk = RB.reviewer_key(username)
    n_core = core_size(len(items))
    if any(p is not None for _, p in items):
        by = sorted(items, key=lambda t: (t[1] is None, t[1] if t[1] is not None else 0, t[0]))
    else:
        by = sorted(items, key=lambda t: (RB.hash32("core|" + t[0]), t[0]))
    core = [i for i, _ in by[:n_core]]
    cset = set(core)
    rest = sorted((i for i, _ in items if i not in cset), key=lambda i: (1 if others.get(i, 0) > 0 else 0, RB.hash32(rk + "|" + i), i))
    return core + rest


def user_queue(conn, pid, task, uid, username):
    """Queue (item ids) of one reviewer for one task of package pid: reviewer_order() with the coverage by the other reviewers."""
    rows = []
    for r in conn.execute("SELECT item_id, payload_json FROM items WHERE package_id=? AND task=? AND " + LABEL_LIVE_ITEM, (pid, task)):
        pri = None
        if '"pri"' in r["payload_json"]:
            v = loads(r["payload_json"]).get("pri")
            pri = v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        rows.append((r["item_id"], pri))
    others = {r["item_id"]: r["n"] for r in conn.execute(
        "SELECT item_id, COUNT(*) AS n FROM decisions WHERE package_id=? AND task=? AND user_id<>? AND decision<>'skip' GROUP BY item_id", (pid, task, uid))}
    return reviewer_order(rows, username, others)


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
