"""Retention and deletion: purge old operational rows, anonymise a departed user.

Purge removes only operational data (expired sessions, old login attempts, old audit rows). Reviewers' decisions and
comments are research data and are never purged. Anonymising a user keeps their decisions (so agreement statistics stay
valid) but removes the name: the account becomes `deleted-<id>`, so exports show that label instead of the person.
"""
from __future__ import annotations

from review_server import db, repo, security


def purge(conn, s, now, audit_days=None, sessions=False, dry_run=False):
    days = s.audit_retention_days if audit_days is None else int(audit_days)
    if days < 1:
        raise ValueError("audit retention must be at least 1 day")
    cutoff = repo.iso(now - days * 86400)
    out = {}
    with db.tx(conn):
        if sessions:
            q = "FROM sessions WHERE expires_at<=? OR last_seen_at<=?"
            args = (now, now - s.session_idle_s)
            out["sessions"] = conn.execute("SELECT COUNT(*) " + q, args).fetchone()[0]
            if not dry_run:
                conn.execute("DELETE " + q, args)
        out["audit_log"] = conn.execute("SELECT COUNT(*) FROM audit_log WHERE at<?", (cutoff,)).fetchone()[0]
        n_att = conn.execute("SELECT COUNT(*) FROM login_attempts WHERE (ok=0 AND at<?) OR (ok=1 AND at<?)",
                             (now - max(24 * 3600, s.lockout_window_s * 2), now - max(1, s.trusted_ip_days) * 86400)).fetchone()[0]
        out["login_attempts"] = n_att
        if not dry_run:
            conn.execute("DELETE FROM audit_log WHERE at<?", (cutoff,))
            security.prune_attempts(conn, s, now)
            repo.audit(conn, s.clock, "cli", "purge", {"audit_days": days, "sessions": bool(sessions), **out})
    return out


def anonymise_user(conn, s, username):
    """Returns the new label. Raises ValueError for an unknown user or the last active admin."""
    u = repo.get_user_by_name(conn, security.normalize_username(username))
    if u is None:
        raise ValueError("no such user")
    if u["role"] == "admin" and not u["disabled"]:
        n = conn.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND disabled=0 AND id<>?", (u["id"],)).fetchone()[0]
        if n == 0:
            raise ValueError("cannot delete the last active admin")
    old, new = u["username"], "deleted-%d" % u["id"]
    k = 1
    while conn.execute("SELECT 1 FROM users WHERE username=? AND id<>?", (new, u["id"])).fetchone() is not None:  # the prefix is reserved at
        k += 1                                                                                                    # creation; this covers old data
        new = "deleted-%d-%d" % (u["id"], k)
    with db.tx(conn):
        conn.execute("UPDATE users SET username=?, display_name='', disabled=1, must_change=1, password_hash='!deleted', last_login_at=NULL WHERE id=?",
                     (new, u["id"]))
        conn.execute("DELETE FROM sessions WHERE user_id=?", (u["id"],))
        conn.execute("DELETE FROM login_attempts WHERE username=?", (old,))
        conn.execute("UPDATE audit_log SET actor=?, ip=NULL WHERE actor=?", (new, old))
        conn.execute("UPDATE audit_log SET detail_json=REPLACE(detail_json, ?, ?) WHERE instr(detail_json, ?)>0",
                     ('"%s"' % old, '"%s"' % new, old))
        repo.audit(conn, s.clock, "cli", "user_deleted", {"id": u["id"], "label": new})
    return new
