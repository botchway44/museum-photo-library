"""Package info, task queues, items, decisions, progress, comments, browse, media."""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import Field, StrictBool

from review_server import annotate_store, photosearch, repo, tasks
from review_server.album_names import album_label, album_meta, meta_field, metas_field
from review_server.db import tx
from review_server.deps import Auth, Model, body, get_conn, reviewer
from review_server.errors import ApiError

router = APIRouter()
KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _package(conn):
    pkg = repo.active_package(conn)
    if pkg is None:
        raise ApiError(404, "no_package", "No review package has been imported.")
    return pkg


def _task(name):
    t = tasks.canonical_task(name)
    if t is None:
        raise ApiError(404)
    return t


def _clean(text, field, multiline=True):
    if _CTRL.search(text) or (not multiline and ("\n" in text or "\r" in text)):
        raise ApiError(422, "invalid_input", "Invalid characters in " + field + ".")
    return text


@router.get("/api/package")
def package_info(request: Request, conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    pkg = repo.active_package(conn)
    if pkg is None:
        return {"package_id": None, "counts": {}, "params": {}}
    counts = repo.package_counts(conn, pkg["package_id"])
    out = {t: counts.get(t, 0) for t in tasks.TASKS + ("image",)}
    n_ann = conn.execute("SELECT COUNT(*) AS n FROM annotate_images WHERE package_id=?", (pkg["package_id"],)).fetchone()["n"]
    if n_ann:
        out["annotate"] = n_ann
    n_nb = conn.execute("SELECT COUNT(DISTINCT face_id) AS n FROM neighbors WHERE package_id=?", (pkg["package_id"],)).fetchone()["n"]
    if n_nb:
        out["neighbors"] = n_nb      # faces with 'looks like' neighbours; absent in packages built without them
    res = {"package_id": pkg["package_id"], "built": pkg["built"], "seed": pkg["seed"], "counts": out, "params": json.loads(pkg["params_json"])}
    if photosearch.enabled(conn, request.app.state.settings):       # only present when the upload-a-photo search is on (the navigation shows its entry from this)
        res["features"] = {"photo_search": True}
    return res


@router.get("/api/tasks/{task}/queue")
def queue(task: str, conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    task = _task(task)
    pkg = _package(conn)
    return {"task": task, "package_id": pkg["package_id"], "item_ids": tasks.user_queue(conn, pkg["package_id"], task, auth.uid, auth.username),
            "decisions": repo.user_decisions(conn, auth.uid, pkg["package_id"], task)}


@router.get("/api/tasks/{task}/items/{item_id}")
def get_item(task: str, item_id: str, details: int = Query(0, ge=0, le=1), conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    task = _task(task)
    pkg = _package(conn)
    row = repo.get_item(conn, pkg["package_id"], task, item_id[:100])
    if row is None:
        raise ApiError(404)
    if details and task in tasks.DETAIL_FIELDS:
        now = repo.iso(auth.clock())
        with tx(conn):
            conn.execute("INSERT OR IGNORE INTO details_seen(user_id, package_id, task, item_id, at) VALUES (?,?,?,?,?)",
                         (auth.uid, pkg["package_id"], task, row["item_id"], now))
            conn.execute("UPDATE decisions SET details_used=1 WHERE user_id=? AND package_id=? AND task=? AND item_id=?",
                         (auth.uid, pkg["package_id"], task, row["item_id"]))
    return {"task": task, "item": tasks.public_payload(task, json.loads(row["payload_json"]), bool(details))}


class DecisionIn(Model):
    decision: str = Field(max_length=40)
    note: str = Field("", max_length=2000)
    details_used: StrictBool = False
    face_id: str = Field("", max_length=64)
    corrected_name: str = Field("", max_length=200)
    client_ts: str = Field("", max_length=40)


CLIENT_TS_RE = re.compile(r"^[0-9T:.+\-Z ]{0,40}\Z")


@router.put("/api/decisions/{task}/{item_id}")
def put_decision(task: str, item_id: str, conn=Depends(get_conn), auth: Auth = Depends(reviewer),
                 data: DecisionIn = Depends(body(DecisionIn))):
    task = _task(task)
    pkg = _package(conn)
    pid = pkg["package_id"]
    row = repo.get_item(conn, pid, task, item_id[:100])
    if row is None:
        raise ApiError(404)
    if data.decision not in tasks.DECISIONS[task]:
        raise ApiError(422, "invalid_decision", "Decision not allowed for this task.")
    _clean(data.note, "note")
    _clean(data.corrected_name, "corrected_name", multiline=False)
    if not CLIENT_TS_RE.match(data.client_ts):
        raise ApiError(422, "invalid_input", "Invalid client_ts.")
    if data.face_id:
        faces = set()
        if task == "label":
            img = repo.get_item(conn, pid, "image", json.loads(row["payload_json"]).get("id", row["item_id"]))
            if img is not None:
                faces = {f["id"] for f in json.loads(img["payload_json"]).get("faces", [])}
        if data.decision not in ("correct", "wrong") or data.face_id not in faces:
            raise ApiError(422, "invalid_input", "face_id is not valid here.")
    if data.corrected_name and not (task == "label" and data.decision == "wrong"):
        raise ApiError(422, "invalid_input", "corrected_name is only valid for a 'wrong' label decision.")
    now = repo.iso(auth.clock())
    with tx(conn):
        seen = conn.execute("SELECT 1 FROM details_seen WHERE user_id=? AND package_id=? AND task=? AND item_id=?",
                            (auth.uid, pid, task, row["item_id"])).fetchone()
        du = 1 if (seen or data.details_used) else 0
        vals = (auth.uid, pid, task, row["item_id"], data.decision, data.note, du, data.face_id, data.corrected_name, data.client_ts, now)
        conn.execute("""INSERT INTO decisions(user_id, package_id, task, item_id, decision, note, details_used, face_id, corrected_name, client_ts, updated_at)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(user_id, package_id, task, item_id) DO UPDATE SET decision=excluded.decision, note=excluded.note,
                        details_used=excluded.details_used, face_id=excluded.face_id, corrected_name=excluded.corrected_name,
                        client_ts=excluded.client_ts, updated_at=excluded.updated_at""", vals)
        conn.execute("""INSERT INTO decision_log(user_id, package_id, task, item_id, decision, note, details_used, face_id, corrected_name, client_ts, at, action)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,'set')""", vals)
    saved = repo.decision_public(conn.execute("SELECT * FROM decisions WHERE user_id=? AND package_id=? AND task=? AND item_id=?",
                                              (auth.uid, pid, task, row["item_id"])).fetchone())
    return {"task": task, "item_id": row["item_id"], **saved}


@router.delete("/api/decisions/{task}/{item_id}")
def delete_decision(task: str, item_id: str, conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    task = _task(task)
    pkg = _package(conn)
    pid = pkg["package_id"]
    now = repo.iso(auth.clock())
    if repo.get_item(conn, pid, task, item_id[:100]) is None:
        raise ApiError(404)      # a retired item (old file-name name check): its stored decisions are kept, but nothing about it can change any more
    with tx(conn):
        cur = conn.execute("SELECT * FROM decisions WHERE user_id=? AND package_id=? AND task=? AND item_id=?", (auth.uid, pid, task, item_id[:100])).fetchone()
        if cur is None:
            return {"ok": True, "removed": False}
        conn.execute("DELETE FROM decisions WHERE user_id=? AND package_id=? AND task=? AND item_id=?", (auth.uid, pid, task, cur["item_id"]))
        conn.execute("""INSERT INTO decision_log(user_id, package_id, task, item_id, decision, note, details_used, face_id, corrected_name, client_ts, at, action)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,'undo')""",
                     (auth.uid, pid, task, cur["item_id"], cur["decision"], cur["note"], cur["details_used"], cur["face_id"],
                      cur["corrected_name"], cur["client_ts"], now))
    return {"ok": True, "removed": True}


@router.get("/api/progress")
def progress(conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    pkg = repo.active_package(conn)
    out = {t: {"total": 0, "done": 0, "skipped": 0} for t in tasks.TASKS}
    if pkg is None:
        return {"package_id": None, "tasks": out, "comments": 0, "flags": 0}
    pid = pkg["package_id"]
    for t, n in repo.package_counts(conn, pid).items():
        if t in out:
            out[t]["total"] = n
    for r in conn.execute("SELECT task, decision, COUNT(*) AS n FROM decisions WHERE user_id=? AND package_id=? AND " + repo.LIVE_DECISION + " GROUP BY task, decision", (auth.uid, pid)):
        if r["task"] in out:
            out[r["task"]]["skipped" if r["decision"] == "skip" else "done"] += r["n"]
    c = conn.execute("SELECT SUM(comment<>'') AS c, SUM(flag) AS f FROM comments WHERE user_id=? AND package_id=?", (auth.uid, pid)).fetchone()
    return {"package_id": pid, "tasks": out, "comments": c["c"] or 0, "flags": c["f"] or 0}


# ---------------------------------------------------------------- comments (Browse tab)

class CommentIn(Model):
    comment: str = Field("", max_length=2000)
    flag: StrictBool = False
    flag_note: str = Field("", max_length=1000)
    flag_extra: str = Field("", max_length=100)


@router.get("/api/comments")
def list_comments(conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    pkg = repo.active_package(conn)
    out = {}
    if pkg:
        for r in conn.execute("SELECT * FROM comments WHERE user_id=? AND package_id=?", (auth.uid, pkg["package_id"])):
            out[r["image_id"]] = {"comment": r["comment"], "flag": bool(r["flag"]), "flag_note": r["flag_note"],
                                  "flag_extra": r["flag_extra"], "updated_at": r["updated_at"]}
    return {"comments": out}


@router.put("/api/comments/{image_id}")
def put_comment(image_id: str, conn=Depends(get_conn), auth: Auth = Depends(reviewer), data: CommentIn = Depends(body(CommentIn))):
    pkg = _package(conn)
    pid = pkg["package_id"]
    img = repo.get_item(conn, pid, "image", image_id[:100])
    if img is None:
        raise ApiError(404)
    for v, f in ((data.comment, "comment"), (data.flag_note, "flag_note"), (data.flag_extra, "flag_extra")):
        _clean(v, f)
    now = repo.iso(auth.clock())
    iid = img["item_id"]
    with tx(conn):
        if not data.comment and not data.flag:
            conn.execute("DELETE FROM comments WHERE user_id=? AND package_id=? AND image_id=?", (auth.uid, pid, iid))
        else:
            conn.execute("""INSERT INTO comments(user_id, package_id, image_id, comment, flag, flag_note, flag_extra, updated_at) VALUES (?,?,?,?,?,?,?,?)
                            ON CONFLICT(user_id, package_id, image_id) DO UPDATE SET comment=excluded.comment, flag=excluded.flag,
                            flag_note=excluded.flag_note, flag_extra=excluded.flag_extra, updated_at=excluded.updated_at""",
                         (auth.uid, pid, iid, data.comment, int(data.flag), data.flag_note, data.flag_extra, now))
        for t, dec, note, extra in (("comment", "comment", data.comment, ""), ("flag", "flag" if data.flag else "unflag", data.flag_note, data.flag_extra)):
            conn.execute("""INSERT INTO decision_log(user_id, package_id, task, item_id, decision, note, details_used, face_id, corrected_name, client_ts, at, action)
                            VALUES (?,?,?,?,?,?,0,'','',?,?,'set')""", (auth.uid, pid, t, iid, dec, note, extra, now))
    return {"image_id": iid, "comment": data.comment, "flag": data.flag, "flag_note": data.flag_note, "flag_extra": data.flag_extra, "updated_at": now}


# ---------------------------------------------------------------- browse

def _like(tokens):
    return ["%" + t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for t in tokens]


@router.get("/api/browse/images")
def browse_images(q: str = Query("", max_length=100), cat: str = Query("", max_length=20), offset: int = Query(0, ge=0, le=1000000),
                  limit: int = Query(60, ge=1, le=200), conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    pkg = _package(conn)
    where, params = ["package_id=?", "task='image'"], [pkg["package_id"]]
    for pat in _like(q.lower().split()[:8]):
        where.append("search LIKE ? ESCAPE '\\'")
        params.append(pat)
    if cat:
        where.append("json_extract(payload_json,'$.cat')=?")
        params.append(cat)
    w = " AND ".join(where)
    total = conn.execute("SELECT COUNT(*) AS n FROM items WHERE " + w, params).fetchone()["n"]
    rows = conn.execute("SELECT item_id, payload_json FROM items WHERE " + w +
                        " ORDER BY json_extract(payload_json,'$.file'), item_id LIMIT ? OFFSET ?", params + [limit, offset]).fetchall()
    items = []
    hidden = annotate_store.locked_blind_ids(conn, auth.uid, pkg["package_id"])
    for r in rows:
        p = json.loads(r["payload_json"])
        locked = r["item_id"] in hidden  # blind subset: no model output (not even the number of boxes) before the user's blind pass
        items.append({"id": r["item_id"], "file": p.get("file", ""), "cat": p.get("cat", ""), "lead": p.get("lead", ""), "album": p.get("album", ""), "album_label": album_label(p.get("album", "")), **meta_field(album_meta(p.get("album", ""))),
                      "w": p.get("w"), "h": p.get("h"), "n_faces": None if locked else len(p.get("faces", [])), "blind_locked": locked})
    return {"total": total, "offset": offset, "items": items}


@router.get("/api/browse/images/{image_id}")
def browse_image(image_id: str, conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    pkg = _package(conn)
    row = repo.get_item(conn, pkg["package_id"], "image", image_id[:100])
    if row is None:
        raise ApiError(404)
    # boxes, detector scores, per-face suggestions and 'looks like' chains are model output: one shared filter (annotate_store.redact_browse_image)
    img = annotate_store.redact_browse_image(json.loads(row["payload_json"]), annotate_store.locked_blind_ids(conn, auth.uid, pkg["package_id"]))
    return {"image": img}


# ---------------------------------------------------------------- media (id lookup only)

@router.get("/media/{kind}/{key}")
def media(request: Request, kind: str, key: str, conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    if kind not in ("thumb", "crop", "display", "caption") or not KEY_RE.match(key):
        raise ApiError(404)
    pkg = repo.active_package(conn)
    if kind == "caption" and (pkg is None or not annotate_store.caption_media_allowed(conn, auth.uid, pkg["package_id"], key)):
        raise ApiError(404)  # caption crops follow the blind rule (derived from the detection boxes); same answer as an unknown key
    row = conn.execute("SELECT path, content_type FROM media WHERE package_id=? AND kind=? AND key=?",
                       (pkg["package_id"], kind, key)).fetchone() if pkg else None
    if row is None:
        raise ApiError(404)
    root = (request.app.state.settings.data_dir / "media").resolve()
    path = (request.app.state.settings.data_dir / row["path"]).resolve()
    if root not in path.parents or not path.is_file():
        raise ApiError(404)
    # private: only the signed-in reviewer's own browser may keep a photo (never a shared cache such as a proxy). FileResponse adds
    # ETag/Last-Modified, so revalidation after max-age is cheap. Logout sends Clear-Site-Data (see routes_auth.logout).
    age = request.app.state.settings.media_max_age_s
    cache = f"private, max-age={age}" if age > 0 else "private, no-store"
    st = path.stat()
    etag = '"%x-%x"' % (st.st_mtime_ns, st.st_size)
    headers = {"Cache-Control": cache, "Vary": "Cookie", "ETag": etag}
    # Starlette's FileResponse does not answer conditional requests; do it here so revalidation sends no body.
    if etag in [t.strip() for t in request.headers.get("if-none-match", "").split(",")]:
        return Response(status_code=304, headers=headers)
    return FileResponse(path, media_type=row["content_type"], headers=headers)
