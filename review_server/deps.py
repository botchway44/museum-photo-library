"""Request dependencies: DB connection, session authentication, CSRF, roles, JSON body parsing."""
from __future__ import annotations

import json
from dataclasses import dataclass

from fastapi import Depends, Request
from pydantic import BaseModel, ValidationError

from review_server import db, repo, security
from review_server.errors import ApiError

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
TOUCH_EVERY_S = 30


@dataclass
class Auth:
    user: dict          # sqlite row as dict (includes password_hash; never serialised)
    session_id: int
    csrf: str
    ip: str
    clock: object

    @property
    def uid(self):
        return self.user["id"]

    @property
    def username(self):
        return self.user["username"]


def client_ip(request: Request) -> str:
    return (request.client.host if request.client else "unknown")[:64]


def cookie_name(settings) -> str:
    return "__Host-session" if settings.secure_cookies else "session"


def get_conn(request: Request):
    conn = db.connect(request.app.state.db_path)
    try:
        yield conn
    finally:
        conn.close()


def current(request: Request, conn=Depends(get_conn)) -> Auth:
    st = request.app.state
    token = request.cookies.get(cookie_name(st.settings))
    if not token or len(token) > 200:
        raise ApiError(401)
    row = repo.session_by_hash(conn, security.token_hash(st.settings.secret_key, token))
    if row is None:
        raise ApiError(401)
    now = st.settings.clock()
    if now >= row["expires_at"] or now - row["last_seen_at"] >= st.settings.session_idle_s or row["disabled"]:
        conn.execute("DELETE FROM sessions WHERE id=?", (row["sid"],))
        raise ApiError(401)
    if now - row["last_seen_at"] >= TOUCH_EVERY_S:
        conn.execute("UPDATE sessions SET last_seen_at=? WHERE id=?", (now, row["sid"]))
    d = {k: row[k] for k in row.keys() if k not in ("sid", "csrf", "created_at", "last_seen_at", "expires_at")}
    return Auth(d, row["sid"], row["csrf"], client_ip(request), st.settings.clock)


def anonymous():
    return None


def account(request: Request, auth: Auth = Depends(current)) -> Auth:
    """Any authenticated session, even one that still has to change its password. CSRF enforced."""
    if request.method in UNSAFE:
        if not security.safe_equal(request.headers.get("x-csrf-token", ""), auth.csrf):
            raise ApiError(403, "csrf_failed", "Missing or invalid CSRF token.")
        st = request.app.state
        try:
            cost = int(request.headers.get("content-length") or st.settings.json_limit_bytes)
        except ValueError:
            cost = st.settings.json_limit_bytes
        # package uploads are one request each; their size is limited separately
        wait = security.write_limiter(st).hit(auth.uid, st.settings.clock(), min(max(cost, 0), st.settings.json_limit_bytes))
        if wait:
            raise ApiError(429, "rate_limited", "You are saving too fast. Wait a moment and try again.", headers={"Retry-After": str(wait)})
    return auth


def reviewer(auth: Auth = Depends(account)) -> Auth:
    if auth.user["must_change"]:
        raise ApiError(403, "password_change_required", "You must change your password first.")
    return auth


def admin(auth: Auth = Depends(reviewer)) -> Auth:
    if auth.user["role"] != "admin":
        raise ApiError(403)
    return auth


def _no_constant(name):
    raise ValueError("NaN / Infinity are not valid JSON")


def body(model, ctx=reviewer):
    """Dependency factory: parse + validate a JSON body only after the route's auth dependency passed."""
    async def dep(request: Request, _auth=Depends(ctx)):
        ct = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if ct != "application/json":
            raise ApiError(415)
        raw = await request.body()
        try:
            data = json.loads(raw.decode("utf-8"), parse_constant=_no_constant) if raw else {}
            return model.model_validate(data)
        except (ValueError, UnicodeDecodeError, RecursionError) as e:  # RecursionError: deeply nested JSON
            if isinstance(e, ValidationError):
                fields = [{"loc": [str(x) for x in err.get("loc", ())][-3:], "type": str(err.get("type", ""))} for err in e.errors()][:10]
                raise ApiError(422, fields=fields)
            raise ApiError(422, message="Malformed JSON.")
    return dep


class Model(BaseModel):
    model_config = {"extra": "forbid", "str_strip_whitespace": False}
