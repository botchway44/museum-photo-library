"""Face-labelling (annotation) storage rules. All SQL parameterised; every function takes the acting user's id explicitly, so
no query can return another user's annotations by accident.

Blind rule (enforced here, used by every route that could reveal model boxes):
  * model boxes of an image flagged `blind` are given out only to a user who has an `annotate_unlocks` row for it;
  * that row is created only by `unlock()`, which requires this user's BLIND record of the image to be 'done';
  * from then on the user's blind record is frozen (it can no longer be changed), so a blind annotation can never be
    adjusted after seeing the model boxes.
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
from datetime import datetime, timezone

from cv_experiments import annotate as ANN
from cv_experiments import csvsafe
from cv_experiments.suggest_pkg import band_of
from review_server import repo

MODES = ("blind", "assisted")
SETS = ("pilot", "groups")
SUGGEST_ACTIONS = ("accepted", "rejected_all", "typed", "skipped")
SUGGEST_SOURCES = ("looks_like", "filename", "caption")
CAPTION_KEY_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]{0,63})_cap[0-9]{1,3}\Z")
MIN_SIZE = 2.0  # original pixels, same as AnnMath.MIN_SIZE
MAX_FACES = 120  # the pilot's busiest image has 33 model boxes; 120 faces still fit the 64 KiB JSON body limit
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
_CTRL_LINE = re.compile(r"[\x00-\x1f\x7f]")
_CTRL_TEXT = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
FACE_KEYS = ("face_id", "source", "model_face_id", "status", "x", "y", "w", "h", "person_name", "certainty", "evidence")


class AnnotateError(Exception):
    def __init__(self, status, code, message, extra=None):
        super().__init__(message)
        self.status, self.code, self.message, self.extra = status, code, message, extra or {}


def r2(v):
    return round(float(v) + 0.0, 2)


# ------------------------------------------------------------------ package side

def meta_row(conn, pid):
    return conn.execute("SELECT * FROM annotate_meta WHERE package_id=?", (pid,)).fetchone()


def image_rows(conn, pid, set_name=None):
    """Blind images first (package order inside each group), then the rest. set_name: 'pilot' | 'groups' | None (both)."""
    if set_name is None:
        return conn.execute("SELECT * FROM annotate_images WHERE package_id=? ORDER BY blind DESC, position", (pid,)).fetchall()
    return conn.execute("SELECT * FROM annotate_images WHERE package_id=? AND set_name=? ORDER BY blind DESC, position", (pid, set_name)).fetchall()


def set_counts(conn, pid):
    return {r["set_name"]: r["n"] for r in conn.execute("SELECT set_name, COUNT(*) AS n FROM annotate_images WHERE package_id=? GROUP BY set_name", (pid,))}


def image_row(conn, pid, image_id):
    if not isinstance(image_id, str) or not ID_RE.match(image_id):
        return None
    return conn.execute("SELECT * FROM annotate_images WHERE package_id=? AND image_id=?", (pid, image_id)).fetchone()


def public_meta(row):
    m = json.loads(row["meta_json"])
    m["blind"] = bool(row["blind"])
    m["set"] = row["set_name"]
    return m


def model_boxes(row):
    """Model boxes of one image (ORIGINAL EXIF-oriented pixels). Callers must have checked the blind rule."""
    return json.loads(row["model_json"])


# ------------------------------------------------------------------ blind rule

def is_unlocked(conn, uid, pid, image_id):
    return conn.execute("SELECT 1 FROM annotate_unlocks WHERE user_id=? AND package_id=? AND image_id=?", (uid, pid, image_id)).fetchone() is not None


def unlocked_ids(conn, uid, pid):
    return {r["image_id"] for r in conn.execute("SELECT image_id FROM annotate_unlocks WHERE user_id=? AND package_id=?", (uid, pid))}


def locked_blind_ids(conn, uid, pid):
    """Blind images whose model boxes this user may NOT see yet. Empty when the package has no annotate section."""
    blind = {r["image_id"] for r in conn.execute("SELECT image_id FROM annotate_images WHERE package_id=? AND blind=1", (pid,))}
    return blind - unlocked_ids(conn, uid, pid) if blind else set()


def redact_browse_image(img, locked):
    """THE serve-time filter for any response that carries a browse image payload (boxes, 'looks like' suggestions, chains).
    `locked` = locked_blind_ids() of the requesting user. Returns a redacted copy:
      * a locked blind image itself: no faces, no chain (and so no suggestion text), blind_locked=True;
      * any other image: chain hops and suggestions that point at a locked blind image (as the hop, its `via`, or the
        supporting photo of a suggestion) are removed, so another photo cannot reveal model output about a blind one."""
    img = dict(img)
    if img.get("id") in locked:
        img["faces"], img["chain"], img["blind_locked"] = [], [], True
        return img
    if not locked:
        return img
    img["chain"] = [h for h in img.get("chain") or [] if not (isinstance(h, dict) and (h.get("img") in locked or h.get("via") in locked))]
    faces = []
    for f in img.get("faces") or []:
        f = dict(f)
        f["sug"] = [s for s in f.get("sug") or [] if not (isinstance(s, dict) and s.get("img") in locked)]
        faces.append(f)
    img["faces"] = faces
    return img


def may_see_model_boxes(conn, uid, pid, row):
    return (not row["blind"]) or is_unlocked(conn, uid, pid, row["image_id"])


def caption_media_allowed(conn, uid, pid, key):
    """Media route rule for kind 'caption' (task A6): a caption crop is derived from the detection boxes (which block belongs to which
    face), so the crop of a LOCKED blind image is withheld exactly like its boxes and suggestions (the route answers 404, the same as for
    an unknown key). Crops of other images are served. A key that does not name an annotate image of this package is refused."""
    m = CAPTION_KEY_RE.match(key or "")
    if not m:
        return False
    row = image_row(conn, pid, m.group(1))
    return row is not None and may_see_model_boxes(conn, uid, pid, row)


# ------------------------------------------------------------------ 'looks like' suggestions (task A5)

def stored_suggestions(conn, pid, image_id):
    """{face_id: {c:[{k,n,crop}], file:{k,n}|None, caption_name, control, top_score}} for one image. SERVER SIDE ONLY: carries the control
    flag and the score; nothing here may be sent to a reviewer except through reviewer_suggestions()."""
    out = {}
    for r in conn.execute("SELECT face_id, payload_json, control, top_score FROM annotate_suggest WHERE package_id=? AND image_id=?", (pid, image_id)):
        e = json.loads(r["payload_json"])
        e["control"], e["top_score"] = bool(r["control"]), r["top_score"]
        out[r["face_id"]] = e
    return out


def reviewer_suggestions(conn, uid, pid, row, mode):
    """What the signed-in reviewer may see: {face_id: {candidates:[{key,name,crop}], filename:{key,name}|None, caption_name,
    caption:{url, link}|None}}. `caption` = the crop of the caption on the photograph (task A6; link linked|group|ambiguous), `caption_name`
    = the machine reading of a TYPED caption (never for handwriting or an ambiguous link; the builder and the importer enforce that).
    The ONLY route from stored suggestions, caption names and caption links to a response. Empty for blind mode and for a blind image that
    this user has not unlocked (the same rule as the model boxes: all of it is derived from the detection boxes). No score, no control
    flag, no band, no caption text class."""
    if mode != "assisted" or not may_see_model_boxes(conn, uid, pid, row):
        return {}
    return {fid: {"candidates": [{"key": c["k"], "name": c["n"], "crop": c["crop"]} for c in e["c"]],
                  "filename": {"key": e["file"]["k"], "name": e["file"]["n"]} if e.get("file") else None,
                  "caption_name": e.get("caption_name", ""),
                  "caption": {"url": "/media/caption/" + e["cap"], "link": e.get("cap_link", "")} if e.get("cap") else None}
            for fid, e in stored_suggestions(conn, pid, row["image_id"]).items()}


def score_bands(conn, pid):
    m = meta_row(conn, pid)
    try:
        return json.loads(m["suggest_json"] or "{}").get("score_bands") or []
    except ValueError:
        return []


# ------------------------------------------------------------------ records

def load_record(conn, uid, pid, image_id, mode):
    a = conn.execute("SELECT * FROM annotations WHERE user_id=? AND package_id=? AND image_id=? AND mode=?", (uid, pid, image_id, mode)).fetchone()
    if a is None:
        return None
    sg = {s["face_id"]: {"action": s["action"], "accepted_key": s["accepted_key"], "accepted_source": s["accepted_source"], "typed_name": s["typed_name"]}
          for s in conn.execute("SELECT * FROM annotation_suggest WHERE user_id=? AND package_id=? AND image_id=?", (uid, pid, image_id))} if mode == "assisted" else {}
    faces = [{"face_id": f["face_id"], "source": f["source"], "model_face_id": f["model_face_id"], "status": f["status"],
              "x": f["x"], "y": f["y"], "w": f["w"], "h": f["h"], "person_name": f["person_name"], "certainty": f["certainty"],
              "evidence": f["evidence"], "edited": f["edited"], "suggest": sg.get(f["face_id"])}
             for f in conn.execute("SELECT * FROM annotation_faces WHERE user_id=? AND package_id=? AND image_id=? AND mode=? ORDER BY idx", (uid, pid, image_id, mode))]
    return {"image_id": image_id, "mode": mode, "image_decision": a["image_decision"], "skip_reason": a["skip_reason"],
            "updated_at": a["updated_at"], "faces": faces}


def _sg_tuple(f):
    s = f.get("suggest")
    return [s["action"], s["accepted_key"], s["accepted_source"], s["typed_name"]] if s else None


def _canon(decision, reason, faces):
    return json.dumps([decision, reason, [[f[k] if k not in ("x", "y", "w", "h") else r2(f[k]) for k in FACE_KEYS] + [_sg_tuple(f)] for f in faces]], sort_keys=True)


def record_canon(rec):
    return _canon(rec["image_decision"], rec["skip_reason"], rec["faces"])


def _next_ts(clock, prev):
    t = clock()
    s = repo.iso(t)
    while prev and s <= prev:
        t += 0.0011
        s = repo.iso(t)
    return s


def _check_suggest(f, entry):
    """Canonical answer to the suggestions of one face, or AnnotateError. The server fills what was SHOWN, the control flag and the
    score itself (from its own store); the client only says what the reviewer did."""
    s = f.suggest
    bad = lambda msg: AnnotateError(422, "invalid_input", msg)  # noqa: E731
    if f.source != "model" or entry is None:
        raise bad("This face has no suggestions.")
    if _CTRL_LINE.search(s.typed_name) or _CTRL_LINE.search(s.accepted_key):
        raise bad("Invalid name.")
    keys = [c["k"] for c in entry["c"]]
    name = s.typed_name.strip()
    if s.action == "accepted":
        ok = ((s.accepted_source == "looks_like" and s.accepted_key in keys)
              or (s.accepted_source == "filename" and entry.get("file") and s.accepted_key == entry["file"]["k"])
              or (s.accepted_source == "caption" and entry.get("caption_name") and s.accepted_key == ""))
        if not ok or name:
            raise bad("The accepted suggestion was not offered for this face.")
        return {"action": "accepted", "accepted_key": s.accepted_key, "accepted_source": s.accepted_source, "typed_name": ""}
    if s.accepted_key or s.accepted_source:
        raise bad("A key is only valid for an accepted suggestion.")
    if s.action == "typed":
        if not name:
            raise bad("A typed answer needs a name.")
        return {"action": "typed", "accepted_key": "", "accepted_source": "", "typed_name": name}
    if name:
        raise bad("A name is only valid for a typed answer.")
    return {"action": s.action, "accepted_key": "", "accepted_source": "", "typed_name": ""}


def normalise(row, mode, data, model, sugs=None):
    """Validate a submitted annotation state and return the canonical (decision, reason, faces). Raises AnnotateError(422).
    model: that image's model boxes (list of {id, box, score}) or [] in blind mode. The server recomputes `edited` and
    reviewer; it never trusts them from the client."""
    W, H = row_dims(row)
    iid = row["image_id"]
    if data.image_decision != "skip" and data.skip_reason:
        raise AnnotateError(422, "invalid_input", "A skip reason is only valid for a skipped image.")
    if data.skip_reason and data.skip_reason not in ANN.SKIP_REASONS:
        raise AnnotateError(422, "invalid_input", "Unknown skip reason.")
    if len(data.faces) > MAX_FACES:
        raise AnnotateError(422, "invalid_input", "Too many faces.")
    model_by_id = {m["id"]: m for m in model}
    seen, model_out, manual_out = set(), {}, []
    manual_re = re.compile(r"^" + re.escape(iid) + r"_m\d+\Z")
    for f in data.faces:
        if not ID_RE.match(f.face_id) or f.face_id in seen:
            raise AnnotateError(422, "invalid_input", "Invalid or duplicate face id.")
        seen.add(f.face_id)
        for v in (f.x, f.y, f.w, f.h):
            if not math.isfinite(v):
                raise AnnotateError(422, "invalid_input", "Invalid box.")
        x, y, w, h = r2(f.x), r2(f.y), r2(f.w), r2(f.h)
        if x < 0 or y < 0 or w < MIN_SIZE or h < MIN_SIZE or x + w > W + 0.01 or y + h > H + 0.01:
            raise AnnotateError(422, "invalid_input", "A box is outside the image or too small.")
        if _CTRL_LINE.search(f.person_name) or _CTRL_TEXT.search(f.evidence) or f.certainty not in ("",) + ANN.CERTAINTIES:
            raise AnnotateError(422, "invalid_input", "Invalid name, certainty or evidence.")
        face = {"face_id": f.face_id, "source": f.source, "model_face_id": f.model_face_id, "status": f.status, "x": x, "y": y, "w": w, "h": h,
                "person_name": f.person_name, "certainty": f.certainty, "evidence": f.evidence, "suggest": None}
        if f.suggest is not None:
            if mode != "assisted":
                raise AnnotateError(422, "invalid_input", "Suggestions are only part of the assisted pass.")
            face["suggest"] = _check_suggest(f, (sugs or {}).get(f.model_face_id) if f.source == "model" else None)
        if f.source == "manual":
            if f.model_face_id or f.status == "pending" or not manual_re.match(f.face_id):
                raise AnnotateError(422, "invalid_input", "Invalid manual face.")
            face["edited"] = 1
            manual_out.append(face)
        else:
            if mode == "blind":
                raise AnnotateError(422, "invalid_input", "Model boxes cannot be part of a blind annotation.")
            m = model_by_id.get(f.model_face_id)
            if m is None or f.face_id != f.model_face_id or f.model_face_id in model_out:
                raise AnnotateError(422, "invalid_input", "Invalid model face.")
            mb = [r2(v) for v in m["box"]]
            face["edited"] = int(any(abs(a - b) > 0.004 for a, b in zip(mb, (x, y, w, h))))
            model_out[f.model_face_id] = face
    ordered = []
    for m in model:  # every model box is always present (missing ones come back as pending) in detection order
        face = model_out.get(m["id"])
        if face is None:
            bx = [r2(v) for v in m["box"]]
            face = {"face_id": m["id"], "source": "model", "model_face_id": m["id"], "status": "pending", "x": bx[0], "y": bx[1], "w": bx[2], "h": bx[3],
                    "person_name": "", "certainty": "", "evidence": "", "edited": 0, "suggest": None}
        ordered.append(face)
    ordered += manual_out
    if data.image_decision == "done" and any(f["status"] == "pending" for f in ordered):
        raise AnnotateError(422, "pending_boxes", "Resolve pending model boxes first (accept, reject or unassessable).")
    return data.image_decision, data.skip_reason, ordered


def row_dims(row):
    m = json.loads(row["meta_json"])
    return m["w"], m["h"]


def save(conn, clock, uid, pid, row, mode, data):
    """Validate, then store one image's full state for (user, mode). Must be called inside db.tx.
    Returns (record, changed). Raises AnnotateError (422/403/409; conflict carries the current record)."""
    iid = row["image_id"]
    if mode == "blind":
        if not row["blind"]:
            raise AnnotateError(422, "invalid_mode", "This image is not part of the blind subset.")
        if is_unlocked(conn, uid, pid, iid):
            raise AnnotateError(409, "blind_frozen", "The blind annotation of this image is frozen because you unlocked the model boxes.")
        model = []
    else:
        if not may_see_model_boxes(conn, uid, pid, row):
            raise AnnotateError(403, "blind_locked", "Finish this image in blind mode first.")
        model = model_boxes(row)
    sugs = stored_suggestions(conn, pid, iid) if mode == "assisted" else {}
    decision, reason, faces = normalise(row, mode, data, model, sugs)
    cur = load_record(conn, uid, pid, iid, mode)
    if cur is not None and _canon(decision, reason, faces) == record_canon(cur):
        return cur, False  # identical state (also makes a retried request after a lost response harmless)
    base = data.base_updated_at
    if (cur is None and base != "") or (cur is not None and base != cur["updated_at"]):
        raise AnnotateError(409, "conflict", "This image was saved from another place; choose which version to keep.", {"current": cur})
    ts = _next_ts(clock, cur["updated_at"] if cur else "")
    key = (uid, pid, iid, mode)
    conn.execute("""INSERT INTO annotations(user_id, package_id, image_id, mode, image_decision, skip_reason, updated_at) VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(user_id, package_id, image_id, mode) DO UPDATE SET image_decision=excluded.image_decision,
                    skip_reason=excluded.skip_reason, updated_at=excluded.updated_at""", key + (decision, reason, ts))
    conn.execute("DELETE FROM annotation_faces WHERE user_id=? AND package_id=? AND image_id=? AND mode=?", key)
    conn.executemany("""INSERT INTO annotation_faces(user_id, package_id, image_id, mode, idx, face_id, source, model_face_id, status, x, y, w, h,
                        person_name, certainty, evidence, edited) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     [key + (i, f["face_id"], f["source"], f["model_face_id"], f["status"], f["x"], f["y"], f["w"], f["h"], f["person_name"],
                             f["certainty"], f["evidence"], f["edited"]) for i, f in enumerate(faces)])
    if mode == "assisted":
        conn.execute("DELETE FROM annotation_suggest WHERE user_id=? AND package_id=? AND image_id=?", (uid, pid, iid))
        rows = []
        for f in faces:
            s, e = f.get("suggest"), sugs.get(f["face_id"])
            if s and e:  # what was shown, the control flag and the score come from the server's own store
                rows.append((uid, pid, iid, f["face_id"], json.dumps([c["k"] for c in e["c"]]), e["file"]["k"] if e.get("file") else "", e.get("caption_name", ""),
                             s["accepted_key"], s["accepted_source"], s["typed_name"], s["action"], int(e["control"]), e["top_score"], ts,
                             int(bool(e.get("cap"))), e.get("cap_link", ""), e.get("cap_cls", "")))
        conn.executemany("""INSERT INTO annotation_suggest(user_id, package_id, image_id, face_id, shown_json, filename_key, caption_name, accepted_key,
                            accepted_source, typed_name, action, control, top_score, updated_at, caption_crop, caption_link, caption_class)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", rows)
    rec = {"image_id": iid, "mode": mode, "image_decision": decision, "skip_reason": reason, "updated_at": ts, "faces": faces}
    conn.execute("INSERT INTO annotation_log(user_id, package_id, image_id, mode, action, state_json, at) VALUES (?,?,?,?,'save',?,?)",
                 key + (json.dumps(rec, sort_keys=True), ts))
    return rec, True


def unlock(conn, clock, uid, pid, row):
    """Create the unlock row (idempotent). Requires this user's blind record of the image to be 'done'."""
    iid = row["image_id"]
    if not row["blind"]:
        raise AnnotateError(422, "invalid_mode", "This image is not part of the blind subset.")
    if is_unlocked(conn, uid, pid, iid):
        return False
    cur = load_record(conn, uid, pid, iid, "blind")
    if cur is None or cur["image_decision"] != "done":
        raise AnnotateError(409, "blind_not_done", "Mark this image done in blind mode first.")
    ts = repo.iso(clock())
    conn.execute("INSERT INTO annotate_unlocks(user_id, package_id, image_id, at) VALUES (?,?,?,?)", (uid, pid, iid, ts))
    conn.execute("INSERT INTO annotation_log(user_id, package_id, image_id, mode, action, state_json, at) VALUES (?,?,?,'blind','unlock',?,?)",
                 (uid, pid, iid, json.dumps({"blind_updated_at": cur["updated_at"]}), ts))
    return True


# ------------------------------------------------------------------ status / progress

def status_of(rec):
    if rec is None:
        return None
    return {"decision": rec["image_decision"], "skip_reason": rec["skip_reason"], "updated_at": rec["updated_at"], "n_faces": len(rec["faces"])}


def image_statuses(conn, uid, pid):
    """{image_id: {mode: status}} for one user (own data only)."""
    out = {}
    for a in conn.execute("""SELECT a.image_id, a.mode, a.image_decision, a.skip_reason, a.updated_at,
                             (SELECT COUNT(*) FROM annotation_faces f WHERE f.user_id=a.user_id AND f.package_id=a.package_id AND f.image_id=a.image_id AND f.mode=a.mode) AS n
                             FROM annotations a WHERE a.user_id=? AND a.package_id=?""", (uid, pid)):
        out.setdefault(a["image_id"], {})[a["mode"]] = {"decision": a["image_decision"], "skip_reason": a["skip_reason"], "updated_at": a["updated_at"], "n_faces": a["n"]}
    return out


def progress_counts(images, statuses, unlocked):
    """images: [row]; returns blind/assisted totals for one user."""
    out = {"blind": {"total": 0, "done": 0, "skipped": 0}, "assisted": {"total": 0, "done": 0, "skipped": 0}}
    for r in images:
        iid = r["image_id"]
        st = statuses.get(iid, {})
        if r["blind"]:
            out["blind"]["total"] += 1
            d = (st.get("blind") or {}).get("decision")
            if d == "done":
                out["blind"]["done"] += 1
            elif d == "skip":
                out["blind"]["skipped"] += 1
        if (not r["blind"]) or iid in unlocked:
            out["assisted"]["total"] += 1
            d = (st.get("assisted") or {}).get("decision")
            if d == "done":
                out["assisted"]["done"] += 1
            elif d == "skip":
                out["assisted"]["skipped"] += 1
    return out


# ------------------------------------------------------------------ export (the local tool's CSV)

def _is_touched(rec):
    return bool(rec["image_decision"]) or any(f["source"] == "manual" or f["status"] != "pending" for f in rec["faces"])


def export_rows(conn, pid, uid, username, mode, set_name=None):
    """Rows (dicts with annotate.FIELDS keys, plus `set`) of one user's annotations in one mode, in package order, exactly as
    AnnMath.encodeCsv: only touched images; pending model boxes have an empty status; an image without boxes is one image-level row.
    set_name: 'pilot' | 'groups' | None (all sets)."""
    rows = []
    q = "SELECT image_id, set_name FROM annotate_images WHERE package_id=?" + (" AND set_name=?" if set_name else "") + " ORDER BY position"
    for im in conn.execute(q, (pid, set_name) if set_name else (pid,)):
        rec = load_record(conn, uid, pid, im["image_id"], mode)
        if rec is None or not _is_touched(rec):
            continue
        base = {"image_id": rec["image_id"], "reviewer": username, "image_decision": rec["image_decision"],
                "skip_reason": rec["skip_reason"], "updated_at": rec["updated_at"], "set": im["set_name"]}
        if not rec["faces"]:
            rows.append(dict(base, edited=""))
        for f in rec["faces"]:
            rows.append(dict(base, face_id=f["face_id"], x=f["x"], y=f["y"], w=f["w"], h=f["h"], source=f["source"],
                             model_face_id=f["model_face_id"], status="" if f["status"] == "pending" else f["status"],
                             person_name=f["person_name"], certainty=f["certainty"], evidence=f["evidence"], edited=f["edited"]))
    return rows


def export_csv(conn, clock, pid, user, mode, safe=False, set_name="pilot"):
    """The exact CSV of the local annotation page (same header lines, same columns), for one user, one mode and one set. The pilot
    file is unchanged (byte for byte). The groups file is the same format with `# set=groups`, the fingerprint of the groups boxes
    and the page id of the groups image list: scripts/analysis/score_annotations.py reports it separately (non-random images).
    safe=True adds the header line `# excel_safe=1` and quotes formula-looking cells (cv_experiments/csvsafe.py)."""
    meta = meta_row(conn, pid)
    if set_name == "groups":
        ids = [r["image_id"] for r in conn.execute("SELECT image_id FROM annotate_images WHERE package_id=? AND set_name='groups'", (pid,))]
        fp, page = (meta["groups_fingerprint"] if mode == "assisted" else ""), ANN.page_id(ids)
    else:
        fp, page = (meta["detections_fingerprint"] if mode == "assisted" else meta["blind_fingerprint"]), meta["page_id"]
    header = [("annotation_csv_version", ANN.CSV_VERSION), ("mode", mode), ("page_id", page), ("box_set_sha256", fp),
              ("policy_sha256", meta["policy_sha256"] or "missing"), ("reviewer", user["username"]), ("exported_at", repo.iso(clock()))]
    if set_name == "groups":
        header.insert(2, ("set", "groups"))
    return ANN.encode_rows(export_rows(conn, pid, user["id"], user["username"], mode, set_name), header, safe=safe)


SUGGEST_COLUMNS = ["reviewer", "set", "image_id", "face_id", "suggested_keys", "filename_key", "caption_name", "accepted_key", "accepted_source",
                   "typed_name", "action", "control", "top_score", "score_band", "updated_at", "caption_crop", "caption_link", "caption_class"]


def suggestion_rows(conn, pid):
    """One row per (reviewer, face) that got an answer to its 'looks like' suggestions: what was shown (ordered keys), what was accepted
    or typed, the action, the control flag, the stored top score and its band (bands from the package's score_bands, computed here,
    never sent to reviewers). ADMIN exports only."""
    bands = score_bands(conn, pid)
    out = []
    q = """SELECT u.username, i.set_name, s.* FROM annotation_suggest s JOIN users u ON u.id=s.user_id
           JOIN annotate_images i ON i.package_id=s.package_id AND i.image_id=s.image_id
           WHERE s.package_id=? ORDER BY u.username, i.position, s.face_id"""
    for r in conn.execute(q, (pid,)):
        out.append({"reviewer": r["username"], "set": r["set_name"], "image_id": r["image_id"], "face_id": r["face_id"],
                    "suggested_keys": "|".join(json.loads(r["shown_json"])), "filename_key": r["filename_key"], "caption_name": r["caption_name"],
                    "accepted_key": r["accepted_key"], "accepted_source": r["accepted_source"], "typed_name": r["typed_name"], "action": r["action"],
                    "control": r["control"], "top_score": "" if r["top_score"] is None else "%.4f" % r["top_score"],
                    "score_band": band_of(r["top_score"], bands) if bands else "", "updated_at": r["updated_at"],
                    "caption_crop": r["caption_crop"], "caption_link": r["caption_link"], "caption_class": r["caption_class"]})
    return out


def export_suggestions(conn, clock, pid, safe=False):
    meta = meta_row(conn, pid)
    buf = io.StringIO()
    for k, v in [("annotation_csv_version", ANN.CSV_VERSION), ("kind", "suggestions"), ("page_id", meta["page_id"]), ("package_id", pid),
                 ("policy_sha256", meta["policy_sha256"] or "missing"), ("score_bands", ",".join("%g" % b for b in score_bands(conn, pid))),
                 ("exported_at", repo.iso(clock()))] + ([(csvsafe.KEY, "1")] if safe else []):
        buf.write("# %s=%s\r\n" % (k, str(v).replace("\r", " ").replace("\n", " ")))
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(SUGGEST_COLUMNS)
    for r in suggestion_rows(conn, pid):
        row = [str(r[k]) for k in SUGGEST_COLUMNS]
        w.writerow(csvsafe.protect_row(row) if safe else row)
    return buf.getvalue()


COMBINED_EXTRA = ["mode", "set", "suggested_keys", "accepted_key", "action", "control", "caption_name", "caption_crop"]


def export_combined(conn, clock, pid, safe=False):
    """All users, both modes, one file: the standard columns plus trailing `mode`, `set`, and the suggestion columns `suggested_keys`,
    `accepted_key`, `action`, `control`, `caption_name`, `caption_crop` (admin only; control is the hidden control flag). Not for score_annotations.py (use the
    per-user files); header says kind=combined."""
    meta = meta_row(conn, pid)
    buf = io.StringIO()
    users = conn.execute("SELECT id, username FROM users ORDER BY username").fetchall()
    sugg = {}
    for r in suggestion_rows(conn, pid):
        sugg[(r["reviewer"], r["face_id"])] = r
    for k, v in [("annotation_csv_version", ANN.CSV_VERSION), ("kind", "combined"), ("page_id", meta["page_id"]), ("box_set_sha256", meta["detections_fingerprint"]),
                 ("blind_box_set_sha256", meta["blind_fingerprint"]), ("groups_box_set_sha256", meta["groups_fingerprint"]),
                 ("policy_sha256", meta["policy_sha256"] or "missing"),
                 ("users", ",".join(u["username"] for u in users)), ("exported_at", repo.iso(clock()))] + ([(csvsafe.KEY, "1")] if safe else []):
        buf.write("# %s=%s\r\n" % (k, str(v).replace("\r", " ").replace("\n", " ")))
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(ANN.FIELDS + COMBINED_EXTRA)
    for u in users:
        for mode in MODES:
            for r in export_rows(conn, pid, u["id"], u["username"], mode):
                s = sugg.get((u["username"], r.get("face_id", ""))) if mode == "assisted" else None
                row = ([ANN.fmt_num(r.get(k, "")) if k in ("x", "y", "w", "h") else ("" if r.get(k) is None else str(r.get(k, ""))) for k in ANN.FIELDS]
                       + [mode, r.get("set", "pilot"), s["suggested_keys"] if s else "", s["accepted_key"] if s else "", s["action"] if s else "", str(s["control"]) if s else "",
                                            s["caption_name"] if s else "", str(s["caption_crop"]) if s else ""])
                w.writerow(csvsafe.protect_row(row) if safe else row)
    return buf.getvalue()
