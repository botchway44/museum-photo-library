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
    """Shared by the API and the CLI. Returns (user id, password used, generated?)."""
    username = security.normalize_username(username)
    if not security.USERNAME_RE.match(username):
        raise ApiError(422, "invalid_username", "Username must be 3-32 characters: a-z, 0-9, dot, dash, underscore.")
    if role not in ("reviewer", "admin"):
        raise ApiError(422, "invalid_role", "Role must be reviewer or admin.")
    display_name = (display_name or "").strip() or username
    if re.search(r"[\x00-\x1f\x7f]", display_name):
        raise ApiError(422, "invalid_input", "Invalid display name.")
    generated = password is None
    pw = security.generate_password() if generated else password
    err = security.check_password_policy(pw, username, settings.min_password_len)
    if err:
        raise ApiError(422, "weak_password", err)
    try:
        uid = repo.create_user(conn, settings.clock, username, display_name, role, hasher.hash(pw), must_change=True)
    except sqlite3.IntegrityError:
        raise ApiError(409, "username_taken", "That username already exists.")
    repo.audit(conn, settings.clock, actor, "user_create", {"username": username, "role": role}, ip)
    return uid, pw, generated


@router.post("/users")
def create_user(request: Request, conn=Depends(get_conn), auth: Auth = Depends(admin), data: NewUser = Depends(body(NewUser, admin))):
    st = request.app.state
    with tx(conn):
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
    err = security.check_password_policy(pw, u["username"], st.settings.min_password_len)
    if err:
        raise ApiError(422, "weak_password", err)
    with tx(conn):
        repo.set_password(conn, u["id"], st.hasher.hash(pw), True)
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
        for r in conn.execute("SELECT task, decision, COUNT(*) AS n FROM decisions WHERE user_id=? AND package_id=? GROUP BY task, decision", (u["id"], pid)):
            if r["task"] in per:
                per[r["task"]]["skipped" if r["decision"] == "skip" else "done"] += r["n"]
        users.append({"id": u["id"], "username": u["username"], "display_name": u["display_name"], "role": u["role"],
                      "disabled": bool(u["disabled"]), "last_login_at": u["last_login_at"], "tasks": per})
    return {"package_id": pid, "totals": {t: totals.get(t, 0) for t in tasks.TASKS}, "users": users}


@router.get("/agreement")
def admin_agreement(conn=Depends(get_conn), auth: Auth = Depends(admin)):
    return export.agreement_report(conn)


@router.get("/export.csv")
def export_csv(request: Request, package_id: str | None = Query(None, max_length=40), conn=Depends(get_conn), auth: Auth = Depends(admin)):
    if package_id is not None and not packages.PKG_RE.match(package_id):
        raise ApiError(422, "invalid_input", "Invalid package_id.")
    recs = export.export_records(conn, package_id)
    repo.audit(conn, request.app.state.settings.clock, auth.username, "export", {"rows": len(recs), "package_id": package_id}, auth.ip)
    name = "review-export-%s.csv" % (package_id or (repo.active_package(conn) or {"package_id": "none"})["package_id"])
    return Response(export.to_csv(recs), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="%s"' % name, "Cache-Control": "no-store"})


@router.post("/package")
async def import_package(request: Request, force: int = Query(0, ge=0, le=1), auth: Auth = Depends(admin)):
    """Body: the package zip, either raw (Content-Type application/zip) or multipart/form-data with a 'file' field."""
    st = request.app.state
    ct = request.headers.get("content-type", "").split(";")[0].strip().lower()
    tmpdir = Path(tempfile.mkdtemp(prefix="pkg-", dir=st.settings.data_dir))
    try:
        path = tmpdir / "upload.zip"
        if ct == "multipart/form-data":
            form = await request.form(max_files=1, max_fields=5)
            up = form.get("file")
            if up is None or not hasattr(up, "read"):
                raise ApiError(422, "invalid_input", "Missing file field.")
            with open(path, "wb") as fh:
                shutil.copyfileobj(up.file, fh)
        elif ct in ("application/zip", "application/octet-stream", "application/x-zip-compressed"):
            with open(path, "wb") as fh:
                async for chunk in request.stream():
                    fh.write(chunk)
        else:
            raise ApiError(415)
        try:
            summary = await run_in_threadpool(packages.import_package, st.settings, path, auth.username, bool(force))
        except packages.PackageError as e:
            raise ApiError(e.status, e.code, e.message)
        return summary
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
