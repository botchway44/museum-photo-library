"""Home page and team page data: read-only progress summaries, plus one tiny preference (first-visit tour dismissed).

GET  /api/overview     the signed-in person's OWN progress per task (counts and the id of the next unanswered item) and nothing else.
PUT  /api/me/prefs     {intro_done: bool}; the only writable preference.
GET  /api/admin/team   administrators only: per-reviewer counts, agreement summary, control-item results. Aggregate numbers and
                       usernames only: no photographs, item ids, notes, names typed by reviewers or boxes.

Nothing here reads model boxes or suggestions. The blind rule is unaffected: face-labelling progress is counts, plus the id of the
next image in the person's own list (the same ids GET /api/annotate/images already lists)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import StrictBool

from review_server import annotate_store as store
from review_server import export, repo, tasks
from review_server.db import tx
from review_server.deps import Auth, Model, admin, body, get_conn, reviewer

router = APIRouter()
admin_router = APIRouter(prefix="/api/admin")
PREF_KEYS = ("intro_done",)  # whitelist; values are "0" / "1"


# ---------------------------------------------------------------- shared helpers (own data only: callers pass the user id)

def task_progress(conn, uid, pid, totals):
    """{task: {total, done, skipped, answered, remaining}} for one user. `skipped` = answers 'skip'; `answered` = done + skipped."""
    out = {t: {"total": totals.get(t, 0), "done": 0, "skipped": 0} for t in tasks.TASKS}
    for r in conn.execute("SELECT task, decision, COUNT(*) AS n FROM decisions WHERE user_id=? AND package_id=? GROUP BY task, decision", (uid, pid)):
        if r["task"] in out:
            out[r["task"]]["skipped" if r["decision"] == "skip" else "done"] += r["n"]
    for v in out.values():
        v["answered"] = v["done"] + v["skipped"]
        v["remaining"] = max(0, v["total"] - v["answered"])
    return out


def _complete(row, status, unlocked):
    """Is this image finished for this person? A blind image they have not unlocked counts as finished once the blind pass is done or
    skipped (unlocking is optional); every other image needs its assisted pass done or skipped (same rule the annotate page uses to
    pick the image it opens on)."""
    iid = row["image_id"]
    st = status.get(iid, {})
    mode = "assisted" if (not row["blind"]) or iid in unlocked else "blind"
    return (st.get(mode) or {}).get("decision") in ("done", "skip")


def annotate_overview(conn, uid, pid):
    """None without a face-labelling section, else {sets: [{name, total, complete, remaining, next_image_id, blind, assisted}]}.
    Counts and the next image id only."""
    if store.meta_row(conn, pid) is None:
        return None
    statuses = store.image_statuses(conn, uid, pid)
    unlocked = store.unlocked_ids(conn, uid, pid)
    sets = []
    for name in store.SETS:
        rows = store.image_rows(conn, pid, name)
        if not rows:
            continue
        pc = store.progress_counts(rows, statuses, unlocked)
        nxt = None
        complete = 0
        for r in rows:
            if _complete(r, statuses, unlocked):
                complete += 1
            elif nxt is None:
                nxt = r["image_id"]
        sets.append({"name": name, "total": len(rows), "complete": complete, "remaining": len(rows) - complete, "next_image_id": nxt,
                     "blind": pc["blind"] if pc["blind"]["total"] else None, "assisted": pc["assisted"]})
    return {"sets": sets}


def last_activity(conn, uid, pid):
    """(iso time, task or 'annotate') of the person's most recent answer, or (None, None). Uses stored timestamps only."""
    best = (None, None)
    for sql in ("SELECT task AS t, MAX(updated_at) AS at FROM decisions WHERE user_id=? AND package_id=? GROUP BY task",
                "SELECT 'annotate' AS t, MAX(updated_at) AS at FROM annotations WHERE user_id=? AND package_id=?"):
        for r in conn.execute(sql, (uid, pid)):
            if r["at"] and (best[0] is None or r["at"] > best[0]):
                best = (r["at"], r["t"])
    return best


def _prefs(conn, uid):
    got = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM user_prefs WHERE user_id=?", (uid,))}
    return {"intro_done": got.get("intro_done") == "1"}


# ---------------------------------------------------------------- reviewer: own overview and prefs

@router.get("/api/overview")
def overview(request: Request, conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    contact = request.app.state.settings.help_contact
    pkg = repo.active_package(conn)
    base = {"package_id": None, "contact": contact, "prefs": _prefs(conn, auth.uid), "last_task": None, "last_active_at": None,
            "tasks": {t: {"total": 0, "done": 0, "skipped": 0, "answered": 0, "remaining": 0, "next_item_id": None} for t in tasks.TASKS},
            "comments": 0, "flags": 0, "annotate": None}
    if pkg is None:
        return base
    pid = pkg["package_id"]
    totals = repo.package_counts(conn, pid)
    prog = task_progress(conn, auth.uid, pid, totals)
    answered = {(r["task"], r["item_id"]) for r in conn.execute("SELECT task, item_id FROM decisions WHERE user_id=? AND package_id=?", (auth.uid, pid))}
    for t in tasks.TASKS:
        nxt = None
        if prog[t]["remaining"]:
            rows = [(r["item_id"], r["dbl"]) for r in conn.execute("SELECT item_id, dbl FROM items WHERE package_id=? AND task=?", (pid, t))]
            nxt = next((i for i in tasks.ordered_ids(rows, auth.username) if (t, i) not in answered), None)  # the person's own queue order
        prog[t]["next_item_id"] = nxt
    c = conn.execute("SELECT SUM(comment<>'') AS c, SUM(flag) AS f FROM comments WHERE user_id=? AND package_id=?", (auth.uid, pid)).fetchone()
    at, last = last_activity(conn, auth.uid, pid)
    base.update(package_id=pid, tasks=prog, comments=c["c"] or 0, flags=c["f"] or 0, annotate=annotate_overview(conn, auth.uid, pid),
                last_task=last, last_active_at=at)
    return base


class PrefsIn(Model):
    intro_done: StrictBool


@router.put("/api/me/prefs")
def put_prefs(conn=Depends(get_conn), auth: Auth = Depends(reviewer), data: PrefsIn = Depends(body(PrefsIn))):
    now = repo.iso(auth.clock())
    with tx(conn):
        conn.execute("""INSERT INTO user_prefs(user_id, key, value, updated_at) VALUES (?,?,?,?)
                        ON CONFLICT(user_id, key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""",
                     (auth.uid, "intro_done", "1" if data.intro_done else "0", now))
    return {"prefs": _prefs(conn, auth.uid)}


# ---------------------------------------------------------------- admin: team summary

def _rate(k, n):
    return round(100.0 * k / n, 1) if n else None


def control_results(conn, pid):
    """Per reviewer: answers on 'control' faces (a deliberately weak first suggestion) and on ordinary faces, and how many of each were
    accepted. Same definition as scripts/score_suggestions.py (action == 'accepted'). Counts only; no face or image ids."""
    per = {}
    for r in conn.execute("""SELECT u.username, s.control, s.action, COUNT(*) AS n FROM annotation_suggest s JOIN users u ON u.id=s.user_id
                             WHERE s.package_id=? GROUP BY u.username, s.control, s.action""", (pid,)):
        d = per.setdefault(r["username"], {"control_n": 0, "control_accepted": 0, "regular_n": 0, "regular_accepted": 0})
        kind = "control" if r["control"] else "regular"
        d[kind + "_n"] += r["n"]
        if r["action"] == "accepted":
            d[kind + "_accepted"] += r["n"]
    tot = {"control_n": 0, "control_accepted": 0, "regular_n": 0, "regular_accepted": 0}
    for d in per.values():
        for k in tot:
            tot[k] += d[k]
    for d in list(per.values()) + [tot]:
        d["control_rate"] = _rate(d["control_accepted"], d["control_n"])
        d["regular_rate"] = _rate(d["regular_accepted"], d["regular_n"])
    return per, tot


def _last_active(conn, uid, pid):
    best = None
    for sql in ("SELECT MAX(updated_at) AS t FROM decisions WHERE user_id=? AND package_id=?", "SELECT MAX(updated_at) AS t FROM annotations WHERE user_id=? AND package_id=?",
                "SELECT MAX(updated_at) AS t FROM comments WHERE user_id=? AND package_id=?"):
        t = conn.execute(sql, (uid, pid)).fetchone()["t"]
        if t and (best is None or t > best):
            best = t
    return best


@admin_router.get("/team")
def team(conn=Depends(get_conn), auth: Auth = Depends(admin)):
    pkg = repo.active_package(conn)
    empty_t = {t: {"total": 0, "answers": 0, "reviewers": 0, "shared_items": 0} for t in tasks.TASKS}
    if pkg is None:
        return {"package_id": None, "tasks": empty_t, "users": [], "agreement": [], "controls": {"overall": None, "per_reviewer": {}}, "annotate": None}
    pid = pkg["package_id"]
    totals = repo.package_counts(conn, pid)
    summary = {t: {"total": totals.get(t, 0), "answers": 0, "reviewers": 0, "shared_items": 0} for t in tasks.TASKS}
    for r in conn.execute("SELECT task, COUNT(*) AS n, COUNT(DISTINCT user_id) AS u FROM decisions WHERE package_id=? GROUP BY task", (pid,)):
        if r["task"] in summary:
            summary[r["task"]].update(answers=r["n"], reviewers=r["u"])
    # items that two or more people answered with a real answer (not skip, details not opened: review_merge.is_judged): the only items on
    # which agreement can be measured
    for r in conn.execute("""SELECT task, COUNT(*) AS n FROM (SELECT task, item_id FROM decisions WHERE package_id=? AND decision<>'skip' AND details_used=0
                             GROUP BY task, item_id HAVING COUNT(*)>=2) GROUP BY task""", (pid,)):
        if r["task"] in summary:
            summary[r["task"]]["shared_items"] = r["n"]
    ctl_per, ctl_tot = control_results(conn, pid)
    has_ann = store.meta_row(conn, pid) is not None
    users = []
    for u in conn.execute("SELECT id, username, display_name, role, disabled, last_login_at FROM users ORDER BY username"):
        ann = annotate_overview(conn, u["id"], pid) if has_ann else None
        users.append({"username": u["username"], "display_name": u["display_name"], "role": u["role"], "disabled": bool(u["disabled"]),
                      "last_login_at": u["last_login_at"], "last_active_at": _last_active(conn, u["id"], pid),
                      "tasks": task_progress(conn, u["id"], pid, totals),
                      "annotate": [{k: s[k] for k in ("name", "total", "complete", "blind", "assisted")} for s in ann["sets"]] if ann else None,
                      "controls": ctl_per.get(u["username"], {"control_n": 0, "control_accepted": 0, "regular_n": 0, "regular_accepted": 0,
                                                              "control_rate": None, "regular_rate": None})})
    rep = export.agreement_report(conn)
    return {"package_id": pid, "tasks": summary, "users": users, "agreement": rep["agreement"],
            "controls": {"overall": ctl_tot, "per_reviewer": ctl_per}, "annotate": has_ann}
