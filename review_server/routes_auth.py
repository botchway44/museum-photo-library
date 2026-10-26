"""Login, logout, me, change password."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from review_server import repo, security
from review_server.deps import Auth, Model, account, anonymous, body, client_ip, cookie_name, get_conn
from review_server.errors import ApiError

router = APIRouter()


class LoginIn(Model):
    username: str = Field(max_length=64)
    password: str = Field(max_length=security.MAX_PASSWORD_LEN)


class PasswordIn(Model):
    old: str = Field(max_length=security.MAX_PASSWORD_LEN)
    new: str = Field(max_length=security.MAX_PASSWORD_LEN)


def _new_session(request, conn, uid):
    s = request.app.state.settings
    now = s.clock()
    token, csrf = security.new_token(), security.new_csrf()
    repo.create_session(conn, security.token_hash(s.secret_key, token), uid, csrf, now, now + s.session_absolute_s,
                        client_ip(request), request.headers.get("user-agent", ""))
    return token, csrf


def _with_cookie(request, payload, token):
    s = request.app.state.settings
    resp = JSONResponse(payload)
    resp.set_cookie(cookie_name(s), token, max_age=s.session_absolute_s, path="/", httponly=True, secure=s.secure_cookies, samesite="strict")
    return resp


def _user_payload(u):
    return {"id": u["id"], "username": u["username"], "display_name": u["display_name"], "role": u["role"]}


def _busy(e: security.HasherBusy):
    return ApiError(e.status, headers={"Retry-After": str(e.retry_after)})


def _audit_locked(request, conn, s, key, ip, wait):
    lim = security.audit_limiter(request.app.state)
    if lim.allow(("locked", key), s.clock(), 1, s.audit_throttle_s):  # one row per account per window, not one per request
        repo.audit(conn, s.clock, key[:64], "login_locked", {"retry_after": wait}, ip)


@router.post("/api/login")
def login(request: Request, conn=Depends(get_conn), data: LoginIn = Depends(body(LoginIn, ctx=anonymous))):
    st = request.app.state
    s = st.settings
    now = s.clock()
    ip = client_ip(request)
    typed = security.normalize_username(data.username)
    row = repo.get_user_by_name(conn, typed)
    # An unknown username is never stored as typed (people type passwords there): hash prefix + length instead.
    key = typed if row is not None else security.unknown_key(s.secret_key, typed)
    wait = security.lockout_remaining(conn, s, key, ip, now)  # cheap read: refuse without queueing for an argon2 slot
    if wait:
        _audit_locked(request, conn, s, key, ip, wait)
        raise ApiError(429, headers={"Retry-After": str(wait)})
    try:
        with st.hasher.ip_slot(ip), st.hasher.slot():
            try:  # authoritative check + record the guess before it is evaluated, in one transaction
                attempt = security.begin_attempt(conn, s, key, ip, now)
            except security.Locked as e:
                _audit_locked(request, conn, s, key, ip, e.wait)
                raise ApiError(429, headers={"Retry-After": str(e.wait)})
            if row is not None:
                ok = st.hasher.verify(row["password_hash"], data.password) and not row["disabled"]
            else:
                st.hasher.verify_dummy(data.password)
                ok = False
            security.finish_attempt(conn, s, attempt, ip, ok)
            if ok and st.hasher.needs_rehash(row["password_hash"]):
                repo.set_password(conn, row["id"], st.hasher.hash(data.password), row["must_change"])
    except security.HasherBusy as e:
        raise _busy(e)
    if not ok:
        if security.audit_limiter(st).allow(("fail", ip), s.clock(), s.audit_fail_per_ip, s.audit_fail_window_s):
            repo.audit(conn, s.clock, key[:64], "login_failed", {}, ip)
        raise ApiError(401, "invalid_credentials", "Invalid username or password.")
    old = request.cookies.get(cookie_name(s))
    if old and len(old) <= 200:  # rotate: the presented session (if any) is replaced
        conn.execute("DELETE FROM sessions WHERE token_hash=?", (security.token_hash(s.secret_key, old),))
    token, csrf = _new_session(request, conn, row["id"])
    conn.execute("UPDATE users SET last_login_at=? WHERE id=?", (repo.iso(now), row["id"]))
    repo.audit(conn, s.clock, typed, "login", {}, ip)
    return _with_cookie(request, {"user": _user_payload(row), "csrf": csrf, "must_change": bool(row["must_change"])}, token)


@router.post("/api/logout")
def logout(request: Request, conn=Depends(get_conn)):
    """Always succeeds (200 + Clear-Site-Data + cookie deleted), also with no cookie, an expired/idle/disabled session or a
    rate-limited account: a person who is signing out must never be left with cached photos because of a 401/429. It does not use
    the `account` dependency, so it is exempt from the save rate limiter. POST only and the same-origin check (middleware) still
    apply; a LIVE session additionally needs its CSRF token (a forged logout from another page is refused with 403)."""
    st = request.app.state
    s = st.settings
    token = request.cookies.get(cookie_name(s))
    row = repo.session_by_hash(conn, security.token_hash(s.secret_key, token)) if token and len(token) <= 200 else None
    if row is not None:
        now = s.clock()
        live = now < row["expires_at"] and now - row["last_seen_at"] < s.session_idle_s and not row["disabled"]
        if live and not security.safe_equal(request.headers.get("x-csrf-token", ""), row["csrf"]):
            raise ApiError(403, "csrf_failed", "Missing or invalid CSRF token.")
        conn.execute("DELETE FROM sessions WHERE id=?", (row["sid"],))
        if live:
            repo.audit(conn, s.clock, row["username"], "logout", {}, client_ip(request))
    # Clear-Site-Data empties the browser's cached photos for this origin when someone signs out (honoured over https and on localhost).
    resp = JSONResponse({"ok": True}, headers={"Clear-Site-Data": '"cache"'})
    resp.delete_cookie(cookie_name(s), path="/", httponly=True, secure=s.secure_cookies, samesite="strict")
    return resp


@router.get("/api/me")
def me(conn=Depends(get_conn), auth: Auth = Depends(account)):
    pkg = repo.active_package(conn)
    return {"user": _user_payload(auth.user), "csrf": auth.csrf, "must_change": bool(auth.user["must_change"]),
            "package_id": pkg["package_id"] if pkg else None}


@router.post("/api/me/password")
def change_password(request: Request, conn=Depends(get_conn), auth: Auth = Depends(account),
                    data: PasswordIn = Depends(body(PasswordIn, ctx=account))):
    st = request.app.state
    s = st.settings
    now = s.clock()
    try:
        with st.hasher.ip_slot(auth.ip), st.hasher.slot():
            try:
                attempt = security.begin_attempt(conn, s, auth.username, auth.ip, now)
            except security.Locked as e:
                raise ApiError(429, headers={"Retry-After": str(e.wait)})
            good = st.hasher.verify(auth.user["password_hash"], data.old)
            security.finish_attempt(conn, s, attempt, auth.ip, good)
    except security.HasherBusy as e:
        raise _busy(e)
    if not good:
        repo.audit(conn, s.clock, auth.username, "password_change_failed", {}, auth.ip)
        raise ApiError(403, "invalid_credentials", "Current password is incorrect.")
    err = security.check_password_policy(data.new, auth.username, s.min_password_len, auth.user.get("display_name", ""))
    if err is None and data.new == data.old:
        err = "New password must differ from the old one."
    if err:
        raise ApiError(422, "weak_password", err)
    repo.set_password(conn, auth.uid, st.hasher.hash(data.new), False)
    repo.revoke_sessions(conn, auth.uid)  # all, then rotate into a fresh session below
    token, csrf = _new_session(request, conn, auth.uid)
    repo.audit(conn, s.clock, auth.username, "password_changed", {}, auth.ip)
    return _with_cookie(request, {"ok": True, "csrf": csrf}, token)
