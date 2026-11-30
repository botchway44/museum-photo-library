"""Thin repository layer. Every statement is parameterised; identifiers are never built from input."""
from __future__ import annotations

import json
from datetime import datetime, timezone


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % int((ts % 1) * 1000)


def audit(conn, clock, actor, action, detail=None, ip=None):
    conn.execute("INSERT INTO audit_log(at, actor, action, detail_json, ip) VALUES (?,?,?,?,?)",
                 (iso(clock()), actor or "-", action, json.dumps(detail or {}, sort_keys=True), ip))


# ---------------------------------------------------------------- users

def public_user(r):
    return {"id": r["id"], "username": r["username"], "display_name": r["display_name"], "role": r["role"]}


def get_user_by_name(conn, username):
    return conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()


def get_user(conn, uid):
    return conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()


def create_user(conn, clock, username, display_name, role, password_hash, must_change=True):
    cur = conn.execute("INSERT INTO users(username, display_name, role, password_hash, must_change, disabled, created_at) VALUES (?,?,?,?,?,0,?)",
                       (username, display_name, role, password_hash, int(must_change), iso(clock())))
    return cur.lastrowid


def set_password(conn, uid, password_hash, must_change):
    conn.execute("UPDATE users SET password_hash=?, must_change=? WHERE id=?", (password_hash, int(must_change), uid))


def revoke_sessions(conn, uid, except_id=None):
    if except_id is None:
        conn.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
    else:
        conn.execute("DELETE FROM sessions WHERE user_id=? AND id<>?", (uid, except_id))


def list_users(conn):
    return conn.execute("""SELECT u.id, u.username, u.display_name, u.role, u.must_change, u.disabled, u.created_at, u.last_login_at,
                           (SELECT COUNT(*) FROM decisions d WHERE d.user_id=u.id) AS n_decisions
                           FROM users u ORDER BY u.username""").fetchall()


# ---------------------------------------------------------------- sessions

def create_session(conn, th, uid, csrf, now, expires, ip, ua):
    conn.execute("INSERT INTO sessions(token_hash, user_id, csrf, created_at, last_seen_at, expires_at, ip, user_agent) VALUES (?,?,?,?,?,?,?,?)",
                 (th, uid, csrf, now, now, expires, (ip or "")[:64], (ua or "")[:200]))


def session_by_hash(conn, th):
    return conn.execute("""SELECT s.id AS sid, s.csrf, s.created_at, s.last_seen_at, s.expires_at, u.*
                           FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?""", (th,)).fetchone()


# ---------------------------------------------------------------- package

def active_package(conn):
    return conn.execute("SELECT * FROM packages WHERE active=1").fetchone()


# "Is the name right?" (task 'label') is asked ONLY for names read from the picture (a caption on the photograph: payload "source":"caption").
# A name from a file name was written on purpose by the museum and is accepted, never asked again. Old file-name label items (and the decisions
# on them) stay stored untouched and still export; they are simply not served: every live query goes through these two fragments.
LABEL_LIVE_ITEM = "(task<>'label' OR json_extract(payload_json,'$.source')='caption')"
LIVE_DECISION = ("(decisions.task<>'label' OR decisions.item_id IN (SELECT item_id FROM items WHERE items.package_id=decisions.package_id "
                 "AND items.task='label' AND json_extract(items.payload_json,'$.source')='caption'))")


def package_counts(conn, package_id):
    return {r["task"]: r["n"] for r in conn.execute("SELECT task, COUNT(*) AS n FROM items WHERE package_id=? AND " + LABEL_LIVE_ITEM + " GROUP BY task", (package_id,))}


def get_item(conn, package_id, task, item_id):
    return conn.execute("SELECT * FROM items WHERE package_id=? AND task=? AND item_id=? AND " + LABEL_LIVE_ITEM, (package_id, task, item_id)).fetchone()


def user_decisions(conn, uid, package_id, task):
    out = {}
    for r in conn.execute("SELECT * FROM decisions WHERE user_id=? AND package_id=? AND task=? AND " + LIVE_DECISION, (uid, package_id, task)):
        out[r["item_id"]] = decision_public(r)
    return out


def decision_public(r):
    return {"decision": r["decision"], "note": r["note"], "details_used": r["details_used"], "face_id": r["face_id"],
            "corrected_name": r["corrected_name"], "client_ts": r["client_ts"], "updated_at": r["updated_at"]}


# ---------------------------------------------------------------- admin switches (table app_settings, migration v8)

SETTING_KEYS = ("photo_search_enabled",)


def get_setting(conn, key, default=""):
    if key not in SETTING_KEYS:
        raise KeyError(key)
    r = conn.execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def set_setting(conn, clock, key, value, actor):
    if key not in SETTING_KEYS:
        raise KeyError(key)
    conn.execute("""INSERT INTO app_settings(key, value, updated_at, updated_by) VALUES (?,?,?,?)
                    ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at, updated_by=excluded.updated_by""",
                 (key, str(value), iso(clock()), actor or ""))
