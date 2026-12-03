"""Find similar faces from a photograph (upload-a-photo search). OFF by default; see review_server/photosearch.py and docs/reference/PHOTO_SEARCH.md.

GET  /api/photo-search          reviewers: what the page needs (limits, notice, whether the engine and the gallery are ready). 404 while off.
POST /api/photo-search          reviewers: ONE image as the raw request body (Content-Type image/* or application/octet-stream; its type is decided
                                from the bytes). Returns, for each face found, the nearest faces of the collection as 'looks closer to' proposals.
                                404 while off.
GET  /api/admin/photo-search    administrators: the switches, engine and gallery state (always answers)
PUT  /api/admin/photo-search    administrators: {enabled: true|false}; turning it on needs REVIEW_PHOTO_SEARCH=1 on the server (409 otherwise)

Rules that hold for every response here:
  * Off means 404 (same body as an unknown route) for the two reviewer routes, and the navigation has no entry (`features.photo_search` is
    only present in /api/package while on).
  * The upload is read into memory, decoded, searched and dropped. It is never written to disk or the database and nothing about it is logged
    except a face count and a match count in the audit line.
  * The blind annotation subset is excluded twice: the gallery file is built without it, and every search keeps only faces that the Browse
    index shows. Nothing says who anyone is: matches are 'looks closer to' proposals with a similarity score and file-name names (provisional).
  * A strict per-user limit (3 a minute, 12 an hour by default), one search at a time on the whole server (503 busy), size and pixel caps.
"""
from __future__ import annotations

import threading

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import StrictBool

from review_server import photosearch as PS
from review_server import repo
from review_server.db import tx
from review_server.deps import Auth, Model, admin, body, get_conn, reviewer
from review_server.errors import ApiError
from review_server.routes_explore import NAME_NOTE, SIMILAR_NOTE, _index, _package, _photo_summary, _r2

router = APIRouter()
admin_router = APIRouter(prefix="/api/admin")

_init_lock = threading.Lock()
RESULT_NOTE = ("These are the computer's proposals. 'Looks closer to' compares how faces look with a pretrained model; it does not say who anyone is, "
               "and two different people can score high. Names come from file names and are provisional.")


def _runtime(app):
    """(one-at-a-time lock, per-user limiter) kept on the app state, created once."""
    st = app.state
    with _init_lock:
        if getattr(st, "photo_sem", None) is None:
            st.photo_sem = threading.Lock()
            st.photo_limiter = PS.RateLimit(st.settings.photo_search_per_min, st.settings.photo_search_per_hour)
    return st.photo_sem, st.photo_limiter


def _limits(settings):
    return {"max_bytes": settings.photo_search_max_bytes, "max_megapixels": settings.photo_search_max_pixels // 1_000_000, "types": ["JPEG", "PNG", "WebP"],
            "per_minute": settings.photo_search_per_min, "per_hour": settings.photo_search_per_hour, "max_faces": PS.MAX_FACES, "per_face": PS.PER_FACE}


def _gallery_state(request, conn):
    """(gallery or None, reason). The gallery must belong to the active package."""
    pkg = repo.active_package(conn)
    if pkg is None:
        return None, "No review package has been imported."
    g = PS.cached_gallery(request.app)
    if g is None:
        return None, "The gallery of faces has not been built on this server (python -m review_server import-gallery)."
    if g.meta.get("package_id") != pkg["package_id"]:
        return None, "The gallery of faces was built for a different package. Build it again."
    return g, ""


def _require_on(conn, request):
    if not PS.enabled(conn, request.app.state.settings):
        raise ApiError(404)


@router.get("/api/photo-search")
def photo_search_status(request: Request, conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    _require_on(conn, request)
    ok, why = PS.engine_available(request.app)
    g, gwhy = _gallery_state(request, conn)
    reason = why if not ok else gwhy
    return {"enabled": True, "ready": ok and g is not None, "reason": reason, "limits": _limits(request.app.state.settings), "notice": PS.NOTICE,
            "note": RESULT_NOTE, "similarity_note": SIMILAR_NOTE, "name_note": NAME_NOTE}


async def _read_body(request, limit):
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > limit:
            raise ApiError(413, "payload_too_large", "That photograph is too large.")
    return bytes(buf)


def _work(app, data, view, visible, idx_images, idx_boxes):
    """Runs in a worker thread: decode, detect, search, shape. Returns the response dict. Raises ImageError / ApiError."""
    st = app.state.settings
    rgb = PS.decode_image(data, st.photo_search_max_pixels)
    h, w = rgb.shape[:2]
    engine = PS.get_engine(app)
    if engine is None:
        raise ApiError(503, "engine_unavailable", "The face search is not available on this server.")
    try:
        dets = engine.faces(rgb)
    except ApiError:
        raise
    except Exception:
        raise ApiError(500, "server_error", "The photograph could not be searched.")
    found = PS.search(dets, view)
    faces = []
    n_matches = 0
    for f in found:
        bx, by, bw, bh = f["box"]
        matches = []
        for m in f["matches"]:
            im = idx_images.get(m["image_id"])
            if im is None:
                continue
            matches.append({"face_id": m["face_id"], "box": idx_boxes.get(m["face_id"]), "image": _photo_summary(im), "score": _r2(m["cos"]), "cos": round(m["cos"], 4)})
        n_matches += len(matches)
        faces.append({"index": f["index"], "box": {"x": round(100 * bx / w, 2), "y": round(100 * by / h, 2), "w": round(100 * bw / w, 2), "h": round(100 * bh / h, 2)},
                      "detector_score": round(f["score"], 3), "matches": matches})
    return {"faces": faces, "n_faces_found": sum(1 for d in dets if d["score"] >= PS.MIN_DET_SCORE), "n_faces_searched": len(faces), "n_matches": n_matches,
            "width": w, "height": h}


@router.post("/api/photo-search")
async def photo_search(request: Request, conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    app = request.app
    st = app.state.settings
    _require_on(conn, request)                       # 404 while off, before anything else is looked at
    pkg = _package(conn)
    ok, why = PS.engine_available(app)
    if not ok:
        raise ApiError(503, "engine_unavailable", "The face search is not available on this server.")
    g, _ = _gallery_state(request, conn)
    if g is None:
        raise ApiError(503, "no_gallery", "The face search is not ready on this server.")
    ct = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if not (ct.startswith("image/") or ct == "application/octet-stream"):
        raise ApiError(415)
    try:
        declared = int(request.headers.get("content-length", "0") or 0)
    except ValueError:
        declared = 0
    if declared > st.photo_search_max_bytes:
        raise ApiError(413, "payload_too_large", "That photograph is too large.")
    sem, limiter = _runtime(app)
    if not sem.acquire(blocking=False):
        raise ApiError(503, "busy", "Another search is running. Try again in a few seconds.", headers={"Retry-After": "5"})
    try:
        now = st.clock()
        wait = limiter.hit(auth.uid, now)
        if wait:
            raise ApiError(429, "rate_limited", "You have searched a lot. Wait a little and try again.", headers={"Retry-After": str(wait)})
        data = None
        try:
            data = await _read_body(request, st.photo_search_max_bytes)
            if not data:
                raise ApiError(422, "invalid_input", "No photograph was sent.")
            idx = _index(request, conn, pkg)
            view = PS.visible_gallery(g, idx.face_image)               # second blind filter: only faces the Browse index shows
            try:
                res = await run_in_threadpool(_work, app, data, view, idx.face_image, idx.images, idx.face_box)
            except PS.ImageError as e:
                raise ApiError(e.status, e.code, e.message)
        except ApiError as e:
            if e.status in (413, 415, 422):
                repo.audit(conn, auth.clock, auth.username, "photo_search_refused", {"code": e.code}, auth.ip)
            raise
        finally:
            data = None                                                # the upload is dropped here; it was never stored
    finally:
        sem.release()
    repo.audit(conn, auth.clock, auth.username, "photo_search", {"faces": res["n_faces_searched"], "matches": res["n_matches"]}, auth.ip)
    res.update(note=RESULT_NOTE, similarity_note=SIMILAR_NOTE, name_note=NAME_NOTE, notice=PS.NOTICE, kept=False)
    return res


# ---------------------------------------------------------------- admin

class ToggleIn(Model):
    enabled: StrictBool


def _admin_view(request, conn):
    st = request.app.state.settings
    ok, why = PS.engine_available(request.app)
    g, gwhy = _gallery_state(request, conn)
    on = PS.toggled_on(conn)
    return {"env_flag": bool(st.photo_search_env), "enabled": on, "effective": bool(st.photo_search_env) and on,
            "engine": {"available": ok, "reason": why},
            "gallery": {"available": g is not None, "reason": gwhy, "faces": g.meta.get("n_faces") if g else 0, "images": g.meta.get("n_images") if g else 0,
                        "package_id": g.meta.get("package_id") if g else None, "built_at": g.meta.get("built_at") if g else None},
            "limits": _limits(st), "approval_note": PS.APPROVAL_NOTE, "notice": PS.NOTICE}


@admin_router.get("/photo-search")
def admin_photo_search(request: Request, conn=Depends(get_conn), auth: Auth = Depends(admin)):
    return _admin_view(request, conn)


@admin_router.put("/photo-search")
def admin_set_photo_search(request: Request, conn=Depends(get_conn), auth: Auth = Depends(admin), data: ToggleIn = Depends(body(ToggleIn, admin))):
    st = request.app.state.settings
    if data.enabled and not st.photo_search_env:
        raise ApiError(409, "env_flag_off", "The server setting REVIEW_PHOTO_SEARCH=1 is not set, so this cannot be switched on.")
    with tx(conn):
        repo.set_setting(conn, st.clock, PS.SETTING, "1" if data.enabled else "0", auth.username)
        repo.audit(conn, auth.clock, auth.username, "photo_search_on" if data.enabled else "photo_search_off", {}, auth.ip)
    return _admin_view(request, conn)
