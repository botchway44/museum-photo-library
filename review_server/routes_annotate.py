"""Face labelling (annotation) routes: /api/annotate/* for reviewers, /api/admin/annotate/* for admins.

Model boxes leave the server only through GET /api/annotate/images/{id}?mode=assisted, and only after annotate_store's blind rule
allows it. Every query is scoped to the signed-in user; one user can never read another's annotations except an admin through
the admin routes. Undo is client-side (the browser keeps 50 steps and saves the restored state like any other edit)."""
from __future__ import annotations

import json
from typing import Annotated, Literal, Union

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import Field, StrictFloat, StrictInt

from review_server import annotate_store as store
from review_server import packages, policy_page, repo, security
from review_server.db import tx
from review_server.deps import Auth, Model, admin, body, get_conn, reviewer
from review_server.errors import ApiError

router = APIRouter(prefix="/api/annotate")
admin_router = APIRouter(prefix="/api/admin/annotate")
# Pixel coordinates: finite and bounded BEFORE any arithmetic (a 400-digit integer would overflow float() in the store's isfinite check).
Num = Union[Annotated[StrictInt, Field(ge=-10_000_000, le=10_000_000)], Annotated[StrictFloat, Field(ge=-1e7, le=1e7, allow_inf_nan=False)]]


def _pkg(conn):
    pkg = repo.active_package(conn)
    if pkg is None:
        raise ApiError(404, "no_package", "No review package has been imported.")
    meta = store.meta_row(conn, pkg["package_id"])
    if meta is None:
        raise ApiError(404, "no_annotate", "This package has no face-labelling task.")
    return pkg["package_id"], meta


def _pkg_any(conn, package_id):
    """Active package, or (admin exports only) an older package that still holds annotations."""
    if package_id is None:
        return _pkg(conn)
    if not packages.PKG_RE.match(package_id):
        raise ApiError(422, "invalid_input", "Invalid package_id.")
    meta = store.meta_row(conn, package_id)
    if meta is None:
        raise ApiError(404)
    return package_id, meta


def _image(conn, pid, image_id):
    row = store.image_row(conn, pid, image_id)
    if row is None:
        raise ApiError(404)
    return row


def _store_error(e: store.AnnotateError):
    payload = {"error": {"code": e.code, "message": e.message}}
    payload.update(e.extra)
    return JSONResponse(payload, status_code=e.status)


def _active_mode(conn, uid, pid, row):
    return "assisted" if (not row["blind"]) or store.is_unlocked(conn, uid, pid, row["image_id"]) else "blind"


# ---------------------------------------------------------------- list

@router.get("/images")
def list_images(set: str = Query("pilot", max_length=10), conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    """One set at a time (own list, own progress): `pilot` (default, the frozen pilot with its blind subset) or `groups`."""
    pid, meta = _pkg(conn)
    if set not in store.SETS:
        raise ApiError(422, "invalid_set", "Set must be pilot or groups.")
    counts = store.set_counts(conn, pid)
    rows = store.image_rows(conn, pid, set)
    statuses = store.image_statuses(conn, auth.uid, pid)
    unlocked = store.unlocked_ids(conn, auth.uid, pid)
    images = []
    for r in rows:
        m = store.public_meta(r)
        st = statuses.get(r["image_id"], {})
        images.append({"id": r["image_id"], "blind": bool(r["blind"]), "category": m["category"], "album": m["album"], "w": m["w"], "h": m["h"],
                       "unlocked": r["image_id"] in unlocked, "mode": "assisted" if (not r["blind"]) or r["image_id"] in unlocked else "blind",
                       "blind_status": st.get("blind"), "assisted_status": st.get("assisted")})
    blind_ids = {r["image_id"] for r in conn.execute("SELECT image_id FROM annotate_images WHERE package_id=? AND blind=1", (pid,))}
    seen_blind, seen_other = {}, {}       # dicts as ordered sets: the parameter `set` shadows the builtin here
    for r in conn.execute("SELECT item_id, payload_json FROM items WHERE package_id=? AND task='image'", (pid,)):
        lead = " ".join(str(json.loads(r["payload_json"]).get("lead") or "").split())
        if lead:
            (seen_blind if r["item_id"] in blind_ids else seen_other)[lead] = 1
    blind_only = [n for n in seen_blind if n not in seen_other]         # a name that exists only on blind-subset photographs is never sent
    names = [n for n in json.loads(meta["names_json"]) if " ".join(str(n).split()) not in blind_only]
    return {"package_id": pid, "page_id": meta["page_id"], "set": set, "images": images, "names": names,
            "sets": [{"name": s, "total": counts.get(s, 0)} for s in store.SETS if counts.get(s, 0)],
            "policy": {"sha256": meta["policy_sha256"], "line": meta["policy_line"]},
            "progress": store.progress_counts(rows, statuses, unlocked)}


# ---------------------------------------------------------------- one image

@router.get("/images/{image_id}")
def get_image(image_id: str, mode: str | None = Query(None, max_length=10), conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    pid, meta = _pkg(conn)
    row = _image(conn, pid, image_id[:100])
    if mode is None:
        mode = _active_mode(conn, auth.uid, pid, row)
    if mode not in store.MODES:
        raise ApiError(422, "invalid_mode", "Mode must be blind or assisted.")
    if mode == "blind" and not row["blind"]:
        raise ApiError(422, "invalid_mode", "This image is not part of the blind subset.")
    if mode == "assisted" and not store.may_see_model_boxes(conn, auth.uid, pid, row):
        raise ApiError(403, "blind_locked", "Finish this image in blind mode first.")  # no box data in this response
    img = store.public_meta(row)
    img["faces"] = store.model_boxes(row) if mode == "assisted" else []
    img["suggestions"] = store.reviewer_suggestions(conn, auth.uid, pid, row, mode)  # {} unless assisted AND allowed (same rule as the boxes)
    img["display"] = "/media/display/" + row["image_id"]  # media route; the id is the key (no path is ever sent)
    return {"image": img, "mode": mode, "policy_sha256": meta["policy_sha256"], "unlocked": (not row["blind"]) or store.is_unlocked(conn, auth.uid, pid, row["image_id"]),
            "record": store.load_record(conn, auth.uid, pid, row["image_id"], mode),
            "blind_record": store.load_record(conn, auth.uid, pid, row["image_id"], "blind") if row["blind"] else None}


class SuggestIn(Model):
    """What the reviewer did with the 'looks like' suggestions of one face. What was shown and the control flag are the server's."""
    action: Literal["accepted", "rejected_all", "typed", "skipped"]
    accepted_key: str = Field("", max_length=200)
    accepted_source: Literal["", "looks_like", "filename", "caption"] = ""
    typed_name: str = Field("", max_length=200)


class FaceIn(Model):
    face_id: str = Field(max_length=80)
    source: Literal["model", "manual"]
    model_face_id: str = Field("", max_length=80)
    status: Literal["pending", "accepted", "rejected", "unassessable"]
    x: Num
    y: Num
    w: Num
    h: Num
    person_name: str = Field("", max_length=200)
    certainty: str = Field("", max_length=20)
    evidence: str = Field("", max_length=2000)
    suggest: SuggestIn | None = None


class SaveIn(Model):
    mode: Literal["blind", "assisted"]
    base_updated_at: str = Field("", max_length=40)
    image_decision: Literal["", "done", "skip"] = ""
    skip_reason: str = Field("", max_length=30)
    faces: list[FaceIn] = Field(default_factory=list, max_length=store.MAX_FACES + 1)


@router.put("/images/{image_id}")
def save_image(image_id: str, conn=Depends(get_conn), auth: Auth = Depends(reviewer), data: SaveIn = Depends(body(SaveIn))):
    pid, meta = _pkg(conn)
    row = _image(conn, pid, image_id[:100])
    try:
        with tx(conn):
            rec, changed = store.save(conn, auth.clock, auth.uid, pid, row, data.mode, data)
    except store.AnnotateError as e:
        return _store_error(e)
    return {"record": rec, "changed": changed}


class UnlockIn(Model):
    pass


@router.post("/images/{image_id}/unlock")
def unlock_image(image_id: str, request: Request, conn=Depends(get_conn), auth: Auth = Depends(reviewer), data: UnlockIn = Depends(body(UnlockIn))):
    pid, meta = _pkg(conn)
    row = _image(conn, pid, image_id[:100])
    try:
        with tx(conn):
            created = store.unlock(conn, auth.clock, auth.uid, pid, row)
            if created:
                repo.audit(conn, auth.clock, auth.username, "annotate_unlock", {"image_id": row["image_id"]}, auth.ip)
    except store.AnnotateError as e:
        return _store_error(e)
    return {"unlocked": True, "created": created}


@router.get("/policy")
def policy(auth: Auth = Depends(reviewer)):
    """The old address of the rules page: signed-in users are sent to the React page (the page itself reads /policy.json)."""
    return RedirectResponse("/app/policy", status_code=307, headers={"Cache-Control": "no-store"})


@router.get("/policy.json")
def policy_json(conn=Depends(get_conn), auth: Auth = Depends(reviewer)):
    """The policy as structured blocks (plain data, never markup; the page shows every string as text)."""
    pid, meta = _pkg(conn)
    return JSONResponse({"sha256": meta["policy_sha256"], "line": meta["policy_line"], "blocks": policy_page.parse_blocks(meta["policy_text"])}, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- admin

def _download(text, name):
    return Response(text, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="%s"' % name, "Cache-Control": "no-store"})


@admin_router.get("/progress")
def admin_progress(conn=Depends(get_conn), auth: Auth = Depends(admin)):
    pkg = repo.active_package(conn)
    meta = store.meta_row(conn, pkg["package_id"]) if pkg else None
    if meta is None:
        return {"package_id": pkg["package_id"] if pkg else None, "available": False, "users": []}
    pid = pkg["package_id"]
    rows = store.image_rows(conn, pid)
    prows, grows = store.image_rows(conn, pid, "pilot"), store.image_rows(conn, pid, "groups")
    users = []
    for u in conn.execute("SELECT id, username, display_name, role, disabled FROM users ORDER BY username"):
        st = store.image_statuses(conn, u["id"], pid)
        unl = store.unlocked_ids(conn, u["id"], pid)
        last = conn.execute("SELECT MAX(updated_at) AS t FROM annotations WHERE user_id=? AND package_id=?", (u["id"], pid)).fetchone()["t"]
        users.append({"id": u["id"], "username": u["username"], "display_name": u["display_name"], "role": u["role"], "disabled": bool(u["disabled"]),
                      "unlocked": len(unl), "last_update": last, **store.progress_counts(prows, st, unl),
                      **({"groups": store.progress_counts(grows, st, unl)["assisted"]} if grows else {})})
    return {"package_id": pid, "available": True, "n_images": len(rows), "n_blind": sum(1 for r in rows if r["blind"]), "n_groups": len(grows),
            "suggestions": bool(store.score_bands(conn, pid)), "users": users}


@admin_router.get("/export.csv")
def admin_export(request: Request, user: str = Query(..., min_length=1, max_length=64), mode: str = Query(..., max_length=10),
                 package_id: str | None = Query(None, max_length=40), safe: int = Query(0, ge=0, le=1), set: str = Query("pilot", max_length=10),
                 conn=Depends(get_conn), auth: Auth = Depends(admin)):
    pid, meta = _pkg_any(conn, package_id)
    if mode not in store.MODES:
        raise ApiError(422, "invalid_mode", "Mode must be blind or assisted.")
    if set not in store.SETS:
        raise ApiError(422, "invalid_set", "Set must be pilot or groups.")
    u = repo.get_user_by_name(conn, security.normalize_username(user))
    if u is None:
        raise ApiError(404)
    text = store.export_csv(conn, auth.clock, pid, u, mode, safe=bool(safe), set_name=set)
    repo.audit(conn, auth.clock, auth.username, "annotate_export", {"user": u["username"], "mode": mode, "package_id": pid, "safe": bool(safe), "set": set}, auth.ip)
    return _download(text, "face_annotations_%s_%s%s%s.csv" % (u["username"], mode, "_groups" if set == "groups" else "", "_excel_safe" if safe else ""))


@admin_router.get("/export-combined.csv")
def admin_export_combined(package_id: str | None = Query(None, max_length=40), safe: int = Query(0, ge=0, le=1), conn=Depends(get_conn),
                          auth: Auth = Depends(admin)):
    pid, meta = _pkg_any(conn, package_id)
    text = store.export_combined(conn, auth.clock, pid, safe=bool(safe))
    repo.audit(conn, auth.clock, auth.username, "annotate_export", {"user": "*", "mode": "*", "package_id": pid, "safe": bool(safe)}, auth.ip)
    return _download(text, "face_annotations_combined_%s%s.csv" % (pid, "_excel_safe" if safe else ""))


@admin_router.get("/suggestions.csv")
def admin_export_suggestions(package_id: str | None = Query(None, max_length=40), safe: int = Query(0, ge=0, le=1), conn=Depends(get_conn),
                             auth: Auth = Depends(admin)):
    """The 'looks like' answer log (columns suggested_keys, accepted_key, action, control, score_band, ...). Contains the hidden control
    flag and the stored scores: admins only; read by scripts/analysis/score_suggestions.py."""
    pid, meta = _pkg_any(conn, package_id)
    text = store.export_suggestions(conn, auth.clock, pid, safe=bool(safe))
    repo.audit(conn, auth.clock, auth.username, "annotate_export", {"user": "*", "kind": "suggestions", "package_id": pid, "safe": bool(safe)}, auth.ip)
    return _download(text, "suggestion_answers_%s%s.csv" % (pid, "_excel_safe" if safe else ""))
