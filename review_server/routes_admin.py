"""Admin routes: users, progress, agreement, export, package import."""
from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import Field, StrictBool

from review_server import export, packages, repo, security, tasks
from review_server.db import tx
from review_server.deps import Auth, Model, admin, body, get_conn
from review_server.errors import ApiError
import sqlite3

router = APIRouter(prefix="/api/admin")


class NewUser(Model):
    username: str = Field(max_length=64)
    display_name: str = Field("", max_length=80)
    role: str = Field("reviewer", max_length=10)
    password: str | None = Field(None, max_length=security.MAX_PASSWORD_LEN)


class ResetIn(Model):
    password: str | None = Field(None, max_length=security.MAX_PASSWORD_LEN)


class DisableIn(Model):
    disabled: StrictBool = True


def _user_row(r):
    return {"id": r["id"], "username": r["username"], "display_name": r["display_name"], "role": r["role"],
            "must_change": bool(r["must_change"]), "disabled": bool(r["disabled"]), "created_at": r["created_at"],
            "last_login_at": r["last_login_at"], "n_decisions": r["n_decisions"]}


@router.get("/users")
def users(conn=Depends(get_conn), auth: Auth = Depends(admin)):
    return {"users": [_user_row(r) for r in repo.list_users(conn)]}


def create_user_checked(conn, settings, hasher, username, display_name, role, password, actor, ip):
    """Shared by the API and the CLI. Returns (user id, password used, generated?). Validates, hashes (argon2 can wait up to 15 s
    for a slot) and only THEN opens its own write transaction, so a slow hash never holds the SQLite write lock. Callers must
    not wrap this in a transaction."""
    username = security.normalize_username(username)
    if not security.USERNAME_RE.match(username):
        raise ApiError(422, "invalid_username", "Username must be 3-32 characters: a-z, 0-9, dot, dash, underscore.")
    if username.startswith(security.RESERVED_PREFIX):
        raise ApiError(422, "invalid_username", "The prefix 'deleted-' is reserved for removed accounts.")
    if role not in ("reviewer", "admin"):
        raise ApiError(422, "invalid_role", "Role must be reviewer or admin.")
    display_name = (display_name or "").strip() or username
    if re.search(r"[\x00-\x1f\x7f]", display_name):
        raise ApiError(422, "invalid_input", "Invalid display name.")
    generated = password is None
    pw = security.generate_password() if generated else password
    for _ in range(20 if generated else 0):  # a random password may by chance contain the (short) name: draw again
        if security.check_password_policy(pw, username, settings.min_password_len, display_name) is None:
            break
        pw = security.generate_password()
    err = security.check_password_policy(pw, username, settings.min_password_len, display_name)
    if err:
        raise ApiError(422, "weak_password", err)
    if repo.get_user_by_name(conn, username) is not None:  # cheap early refusal; the UNIQUE constraint below decides races
        raise ApiError(409, "username_taken", "That username already exists.")
    pw_hash = hasher.hash(pw)  # BEFORE the write transaction
    try:
        with tx(conn):
            uid = repo.create_user(conn, settings.clock, username, display_name, role, pw_hash, must_change=True)
            repo.audit(conn, settings.clock, actor, "user_create", {"username": username, "role": role}, ip)
    except sqlite3.IntegrityError:
        raise ApiError(409, "username_taken", "That username already exists.")
    return uid, pw, generated


@router.post("/users")
def create_user(request: Request, conn=Depends(get_conn), auth: Auth = Depends(admin), data: NewUser = Depends(body(NewUser, admin))):
    st = request.app.state
    uid, pw, generated = create_user_checked(conn, st.settings, st.hasher, data.username, data.display_name, data.role, data.password,
                                             auth.username, auth.ip)
    out = _user_row(next(r for r in repo.list_users(conn) if r["id"] == uid))
    if generated:
        out["initial_password"] = pw  # shown once; the user must change it at first login
    return out


def _target(conn, uid):
    u = repo.get_user(conn, uid)
    if u is None:
        raise ApiError(404)
    return u


@router.post("/users/{user_id}/reset-password")
def reset_password(request: Request, user_id: int, conn=Depends(get_conn), auth: Auth = Depends(admin),
                   data: ResetIn = Depends(body(ResetIn, admin))):
    st = request.app.state
    u = _target(conn, user_id)
    generated = data.password is None
    pw = security.generate_password() if generated else data.password
    for _ in range(20 if generated else 0):
        if security.check_password_policy(pw, u["username"], st.settings.min_password_len, u["display_name"]) is None:
            break
        pw = security.generate_password()
    err = security.check_password_policy(pw, u["username"], st.settings.min_password_len, u["display_name"])
    if err:
        raise ApiError(422, "weak_password", err)
    pw_hash = st.hasher.hash(pw)  # BEFORE the write transaction (a 15 s wait for an argon2 slot must not hold the write lock)
    with tx(conn):
        repo.set_password(conn, u["id"], pw_hash, True)
        repo.revoke_sessions(conn, u["id"])
        repo.audit(conn, st.settings.clock, auth.username, "password_reset", {"username": u["username"]}, auth.ip)
    out = {"ok": True, "user_id": u["id"], "must_change": True}
    if generated:
        out["initial_password"] = pw
    return out


@router.post("/users/{user_id}/disable")
def disable_user(request: Request, user_id: int, conn=Depends(get_conn), auth: Auth = Depends(admin),
                 data: DisableIn = Depends(body(DisableIn, admin))):
    u = _target(conn, user_id)
    if data.disabled and u["id"] == auth.uid:
        raise ApiError(409, "conflict", "You cannot disable your own account.")
    if data.disabled and u["role"] == "admin":
        n = conn.execute("SELECT COUNT(*) AS n FROM users WHERE role='admin' AND disabled=0 AND id<>?", (u["id"],)).fetchone()["n"]
        if n == 0:
            raise ApiError(409, "conflict", "Cannot disable the last admin.")
    with tx(conn):
        conn.execute("UPDATE users SET disabled=? WHERE id=?", (int(data.disabled), u["id"]))
        if data.disabled:
            repo.revoke_sessions(conn, u["id"])
        repo.audit(conn, request.app.state.settings.clock, auth.username, "user_disable" if data.disabled else "user_enable",
                   {"username": u["username"]}, auth.ip)
    return {"ok": True, "user_id": u["id"], "disabled": data.disabled}


@router.get("/progress")
def admin_progress(conn=Depends(get_conn), auth: Auth = Depends(admin)):
    pkg = repo.active_package(conn)
    if pkg is None:
        return {"package_id": None, "totals": {}, "users": []}
    pid = pkg["package_id"]
    totals = repo.package_counts(conn, pid)
    users = []
    for u in conn.execute("SELECT id, username, display_name, role, disabled, last_login_at FROM users ORDER BY username"):
        per = {t: {"total": totals.get(t, 0), "done": 0, "skipped": 0} for t in tasks.TASKS}
        for r in conn.execute("SELECT task, decision, COUNT(*) AS n FROM decisions WHERE user_id=? AND package_id=? AND " + repo.LIVE_DECISION + " GROUP BY task, decision", (u["id"], pid)):
            if r["task"] in per:
                per[r["task"]]["skipped" if r["decision"] == "skip" else "done"] += r["n"]
        users.append({"id": u["id"], "username": u["username"], "display_name": u["display_name"], "role": u["role"],
                      "disabled": bool(u["disabled"]), "last_login_at": u["last_login_at"], "tasks": per})
    return {"package_id": pid, "totals": {t: totals.get(t, 0) for t in tasks.TASKS}, "users": users}


@router.get("/agreement")
def admin_agreement(conn=Depends(get_conn), auth: Auth = Depends(admin)):
    return export.agreement_report(conn)


@router.get("/export.csv")
def export_csv(request: Request, package_id: str | None = Query(None, max_length=40), safe: int = Query(0, ge=0, le=1),
               conn=Depends(get_conn), auth: Auth = Depends(admin)):
    if package_id is not None and not packages.PKG_RE.match(package_id):
        raise ApiError(422, "invalid_input", "Invalid package_id.")
    recs = export.export_records(conn, package_id)
    repo.audit(conn, request.app.state.settings.clock, auth.username, "export", {"rows": len(recs), "package_id": package_id, "safe": bool(safe)}, auth.ip)
    name = "review-export-%s%s.csv" % (package_id or (repo.active_package(conn) or {"package_id": "none"})["package_id"], "-excel-safe" if safe else "")
    return Response(export.to_csv(recs, safe=bool(safe)), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="%s"' % name, "Cache-Control": "no-store"})


UPLOAD_FLUSH = 1024 * 1024
MAX_FORM_FIELD = 4096


def _multipart_parser():
    try:
        from python_multipart.multipart import MultipartParser, parse_options_header
    except ImportError:  # python-multipart < 0.0.13
        from multipart.multipart import MultipartParser, parse_options_header
    return MultipartParser, parse_options_header


class _Sink:
    """Receives upload bytes, buffers up to 1 MiB and appends them to the file on the data volume. Enforces the size limit on the
    bytes it sees (the middleware limits the request body as well)."""

    def __init__(self, path, limit):
        self.fh = open(path, "wb")
        self.limit, self.n, self.buf = limit, 0, bytearray()

    def add(self, data):
        self.n += len(data)
        if self.n > self.limit:
            raise ApiError(413)
        self.buf += data

    async def flush(self, force=False):
        if self.buf and (force or len(self.buf) >= UPLOAD_FLUSH):
            chunk, self.buf = bytes(self.buf), bytearray()
            await run_in_threadpool(self.fh.write, chunk)

    def close(self):
        self.fh.close()


async def _receive_raw(request, path, limit):
    sink = _Sink(path, limit)
    try:
        async for chunk in request.stream():
            sink.add(chunk)
            await sink.flush()
        await sink.flush(True)
    finally:
        sink.close()
    return sink.n


async def _receive_multipart(request, content_type, path, limit):
    """Streams the single `file` part straight to `path`. No UploadFile / SpooledTemporaryFile is created, so nothing is
    written to the system temp directory and the file is never held in memory or copied a second time."""
    MultipartParser, parse_options_header = _multipart_parser()
    _, params = parse_options_header(content_type.encode("latin-1", "replace"))
    boundary = params.get(b"boundary")
    if not boundary or len(boundary) > 200:
        raise ApiError(422, "invalid_input", "Malformed multipart body.")
    sink = _Sink(path, limit)
    st = {"hf": b"", "hv": b"", "headers": {}, "target": None, "files": 0, "fields": 0, "field_bytes": 0, "end": False}

    def on_part_begin():
        st.update(hf=b"", hv=b"", headers={}, target=None, field_bytes=0)

    def on_header_field(data, start, end):
        st["hf"] += data[start:end]

    def on_header_value(data, start, end):
        st["hv"] += data[start:end]

    def on_header_end():
        st["headers"][st["hf"].lower()] = st["hv"]
        st["hf"] = st["hv"] = b""

    def on_headers_finished():
        _, disp = parse_options_header(st["headers"].get(b"content-disposition", b""))
        if disp.get(b"name") == b"file" and b"filename" in disp:
            st["files"] += 1
            if st["files"] > 1:
                raise ApiError(422, "invalid_input", "Send exactly one file.")
            st["target"] = "file"
        else:
            st["fields"] += 1
            if st["fields"] > 5:
                raise ApiError(422, "invalid_input", "Too many form fields.")
            st["target"] = "field"

    def on_part_data(data, start, end):
        if st["target"] == "file":
            sink.add(data[start:end])
        else:
            st["field_bytes"] += end - start
            if st["field_bytes"] > MAX_FORM_FIELD:
                raise ApiError(422, "invalid_input", "A form field is too large.")

    def on_end():
        st["end"] = True

    parser = MultipartParser(boundary, {"on_part_begin": on_part_begin, "on_header_field": on_header_field, "on_header_value": on_header_value,
                                         "on_header_end": on_header_end, "on_headers_finished": on_headers_finished, "on_part_data": on_part_data,
                                         "on_end": on_end}, max_size=limit + 1024 * 1024)
    try:
        try:
            async for chunk in request.stream():
                parser.write(chunk)
                await sink.flush()
            parser.finalize()
        except ApiError:
            raise
        except Exception:  # MultipartParseError and friends
            raise ApiError(422, "invalid_input", "Malformed multipart body.")
        await sink.flush(True)
    finally:
        sink.close()
    if not st["end"] or st["files"] != 1:
        raise ApiError(422, "invalid_input", "Missing file field.")
    return sink.n


@router.post("/package")
async def import_package(request: Request, force: int = Query(0, ge=0, le=1), auth: Auth = Depends(admin)):
    """Body: the package zip, either raw (Content-Type application/zip) or multipart/form-data with a 'file' field.
    The upload is streamed to a temporary folder ON THE DATA VOLUME (never /tmp), the size limit is enforced while
    streaming, and the import then reads that file member by member (packages.import_package)."""
    st = request.app.state
    full_ct = request.headers.get("content-type", "")
    ct = full_ct.split(";")[0].strip().lower()
    if ct != "multipart/form-data" and ct not in ("application/zip", "application/octet-stream", "application/x-zip-compressed"):
        raise ApiError(415)
    data_dir = Path(st.settings.data_dir)
    tmpdir = Path(tempfile.mkdtemp(prefix="pkg-", dir=data_dir))
    try:
        path = tmpdir / "upload.zip"
        limit = st.settings.max_package_bytes
        if ct == "multipart/form-data":
            await _receive_multipart(request, full_ct, path, limit)
        else:
            await _receive_raw(request, path, limit)
        try:
            summary = await run_in_threadpool(packages.import_package, st.settings, path, auth.username, bool(force))
        except packages.PackageError as e:
            raise ApiError(e.status, e.code, e.message)
        return summary
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
