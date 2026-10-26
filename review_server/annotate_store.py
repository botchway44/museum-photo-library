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
from review_server import repo

MODES = ("blind", "assisted")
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


def image_rows(conn, pid):
    """Blind images first (package order inside each group), then the rest."""
    return conn.execute("SELECT * FROM annotate_images WHERE package_id=? ORDER BY blind DESC, position", (pid,)).fetchall()


def image_row(conn, pid, image_id):
    if not isinstance(image_id, str) or not ID_RE.match(image_id):
        return None
    return conn.execute("SELECT * FROM annotate_images WHERE package_id=? AND image_id=?", (pid, image_id)).fetchone()


def public_meta(row):
    m = json.loads(row["meta_json"])
    m["blind"] = bool(row["blind"])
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


# ------------------------------------------------------------------ records

def load_record(conn, uid, pid, image_id, mode):
    a = conn.execute("SELECT * FROM annotations WHERE user_id=? AND package_id=? AND image_id=? AND mode=?", (uid, pid, image_id, mode)).fetchone()
    if a is None:
        return None
    faces = [{"face_id": f["face_id"], "source": f["source"], "model_face_id": f["model_face_id"], "status": f["status"],
              "x": f["x"], "y": f["y"], "w": f["w"], "h": f["h"], "person_name": f["person_name"], "certainty": f["certainty"],
              "evidence": f["evidence"], "edited": f["edited"]}
             for f in conn.execute("SELECT * FROM annotation_faces WHERE user_id=? AND package_id=? AND image_id=? AND mode=? ORDER BY idx", (uid, pid, image_id, mode))]
    return {"image_id": image_id, "mode": mode, "image_decision": a["image_decision"], "skip_reason": a["skip_reason"],
            "updated_at": a["updated_at"], "faces": faces}


def _canon(decision, reason, faces):
    return json.dumps([decision, reason, [[f[k] if k not in ("x", "y", "w", "h") else r2(f[k]) for k in FACE_KEYS] for f in faces]], sort_keys=True)


def record_canon(rec):
    return _canon(rec["image_decision"], rec["skip_reason"], rec["faces"])


def _next_ts(clock, prev):
    t = clock()
    s = repo.iso(t)
    while prev and s <= prev:
        t += 0.0011
        s = repo.iso(t)
    return s


def normalise(row, mode, data, model):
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
                "person_name": f.person_name, "certainty": f.certainty, "evidence": f.evidence}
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
                    "person_name": "", "certainty": "", "evidence": "", "edited": 0}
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
    decision, reason, faces = normalise(row, mode, data, model)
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


def export_rows(conn, pid, uid, username, mode):
    """Rows (dicts with annotate.FIELDS keys) of one user's annotations in one mode, in package order, exactly as AnnMath.encodeCsv:
    only touched images; pending model boxes have an empty status; an image without boxes is one image-level row."""
    rows = []
    for im in conn.execute("SELECT image_id FROM annotate_images WHERE package_id=? ORDER BY position", (pid,)):
        rec = load_record(conn, uid, pid, im["image_id"], mode)
        if rec is None or not _is_touched(rec):
            continue
        base = {"image_id": rec["image_id"], "reviewer": username, "image_decision": rec["image_decision"],
                "skip_reason": rec["skip_reason"], "updated_at": rec["updated_at"]}
        if not rec["faces"]:
            rows.append(dict(base, edited=""))
        for f in rec["faces"]:
            rows.append(dict(base, face_id=f["face_id"], x=f["x"], y=f["y"], w=f["w"], h=f["h"], source=f["source"],
                             model_face_id=f["model_face_id"], status="" if f["status"] == "pending" else f["status"],
                             person_name=f["person_name"], certainty=f["certainty"], evidence=f["evidence"], edited=f["edited"]))
    return rows


def export_csv(conn, clock, pid, user, mode, safe=False):
    """The exact CSV of the local annotation page (same header lines, same columns), for one user and one mode.
    safe=True adds the header line `# excel_safe=1` and quotes formula-looking cells (cv_experiments/csvsafe.py)."""
    meta = meta_row(conn, pid)
    fp = meta["detections_fingerprint"] if mode == "assisted" else meta["blind_fingerprint"]
    header = [("annotation_csv_version", ANN.CSV_VERSION), ("mode", mode), ("page_id", meta["page_id"]), ("box_set_sha256", fp),
              ("policy_sha256", meta["policy_sha256"] or "missing"), ("reviewer", user["username"]), ("exported_at", repo.iso(clock()))]
    return ANN.encode_rows(export_rows(conn, pid, user["id"], user["username"], mode), header, safe=safe)


def export_combined(conn, clock, pid, safe=False):
    """All users, both modes, one file: the standard columns plus a trailing `mode` column. Not for score_annotations.py (use the
    per-user files); header says kind=combined."""
    meta = meta_row(conn, pid)
    buf = io.StringIO()
    users = conn.execute("SELECT id, username FROM users ORDER BY username").fetchall()
    for k, v in [("annotation_csv_version", ANN.CSV_VERSION), ("kind", "combined"), ("page_id", meta["page_id"]), ("box_set_sha256", meta["detections_fingerprint"]),
                 ("blind_box_set_sha256", meta["blind_fingerprint"]), ("policy_sha256", meta["policy_sha256"] or "missing"),
                 ("users", ",".join(u["username"] for u in users)), ("exported_at", repo.iso(clock()))] + ([(csvsafe.KEY, "1")] if safe else []):
        buf.write("# %s=%s\r\n" % (k, str(v).replace("\r", " ").replace("\n", " ")))
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(ANN.FIELDS + ["mode"])
    for u in users:
        for mode in MODES:
            for r in export_rows(conn, pid, u["id"], u["username"], mode):
                row = [ANN.fmt_num(r.get(k, "")) if k in ("x", "y", "w", "h") else ("" if r.get(k) is None else str(r.get(k, ""))) for k in ANN.FIELDS] + [mode]
                w.writerow(csvsafe.protect_row(row) if safe else row)
    return buf.getvalue()
