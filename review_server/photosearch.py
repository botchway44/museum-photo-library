"""Find similar faces from a photograph a reviewer uploads (OFF by default; see docs/reference/PHOTO_SEARCH.md and docs/ADMIN_GUIDE.md).

Pieces, all in memory and with no route code in here:
  * switch      `enabled()`: REVIEW_PHOTO_SEARCH=1 (settings.photo_search_env) AND the administrator's toggle in the database (app_settings
                'photo_search_enabled' = '1'). Both default to off.
  * image       `sniff()` / `decode_image()`: the type is decided from the first bytes (JPEG, PNG, WebP only; the declared type and file name
                are ignored), the pixel count is read from the header and refused above a limit BEFORE any pixel is decoded, only the first frame
                is read, Pillow's decompression-bomb warning is treated as an error, EXIF orientation is applied, and the picture is cut down
                to MAX_EDGE. Every refusal is an `ImageError` with a fixed message (no input is echoed).
  * engine      `InsightEngine`: the same insightface buffalo_l models as scripts/pipeline/run_detection.py (SCRFD det_10g + ArcFace w600k_r50), CPU only,
                loaded lazily on the first search. It is OPTIONAL: the default Docker image has no insightface/onnxruntime/model, then
                `engine_status()` says why and the feature answers 503. Tests inject a fake engine (`app.state.photo_engine`).
  * gallery     `Gallery`: face embeddings of the active package, written by `python -m review_server import-gallery` into
                <data dir>/photo_search/ (blind-subset photographs are dropped at import AND again when a search runs). The embeddings of
                the UPLOADED picture are never stored, returned or logged.
  * limits      `RateLimit`: per user, in memory, counted when a search starts.

Nothing about an upload is written anywhere: not to disk, not to the database, not to the log (the audit line holds only a face count and a
match count). Results are proposals ('looks closer to'), never an identity.
"""
from __future__ import annotations

import hashlib
import io
import json
import threading
import warnings
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from review_server import repo

SETTING = "photo_search_enabled"
GALLERY_DIR = "photo_search"
GALLERY_FORMAT = "museum-gallery-v1"
EMBED_DIM = 512
MAX_EDGE = 2000          # the picture is shrunk to this longest edge before detection (the detector works at 640 anyway)
MAX_FACES = 5            # faces of the upload that are searched (best detector score first)
PER_FACE = 8             # matches shown per face (one per photograph)
MIN_DET_SCORE = 0.5      # insightface's own default detection threshold
ALLOWED_TYPES = {"jpeg": "JPEG", "png": "PNG", "webp": "WEBP"}
MODEL_NAME = "buffalo_l"
NEEDED_MODELS = ("det_10g.onnx", "w600k_r50.onnx")

NOTICE = ("Photos you upload here are not kept: the picture is looked at in the server's memory and thrown away as soon as the answer is ready, "
          "and nothing about it is saved or written to the log (only that a search happened). Results are the computer's proposals "
          "('looks closer to'): a similarity score between faces, not an identity. Only use photographs that the museum allows you to use here.")
APPROVAL_NOTE = ("Switch this on only after the museum has said in writing that staff may upload photographs to this site for this purpose. "
                 "The feature is off until the server setting REVIEW_PHOTO_SEARCH=1 is set AND an administrator switches it on here.")


class ImageError(Exception):
    """A refused upload. `status` and `code` go to the client with a fixed message; nothing from the file is repeated."""

    def __init__(self, status, code, message):
        super().__init__(code)
        self.status, self.code, self.message = status, code, message


# ---------------------------------------------------------------- the switch

def toggled_on(conn):
    return repo.get_setting(conn, SETTING, "0") == "1"


def enabled(conn, settings):
    """True only when the server flag and the administrator's toggle are both on."""
    return bool(settings.photo_search_env) and toggled_on(conn)


# ---------------------------------------------------------------- the image

def sniff(data):
    """'jpeg' | 'png' | 'webp' | None from the first bytes. GIF, TIFF, HEIC, SVG, PDF, ZIP and everything else is None."""
    head = bytes(data[:16])
    if head[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def decode_image(data, max_pixels, max_edge=MAX_EDGE):
    """Bytes -> RGB uint8 array (H, W, 3), EXIF-oriented, longest edge at most `max_edge`. Raises ImageError."""
    kind = sniff(data)
    if kind is None:
        raise ImageError(415, "unsupported_image", "Use a JPEG, PNG or WebP photograph.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=[ALLOWED_TYPES[kind]]) as im:
                w, h = im.size
                if w < 1 or h < 1 or w * h > max_pixels:
                    raise ImageError(422, "too_many_pixels", "That picture is too large. Use one under %d megapixels." % max(1, max_pixels // 1_000_000))
                if w < 32 or h < 32:
                    raise ImageError(422, "too_small", "That picture is too small to contain a usable face.")
                im.seek(0)                                          # animated PNG / WebP: the first frame only
                if kind == "jpeg" and max(w, h) > max_edge * 2:
                    im.draft("RGB", (max(1, w * max_edge // max(w, h)), max(1, h * max_edge // max(w, h))))     # JPEG decodes at 1/2, 1/4, 1/8 size
                im.load()
                im = ImageOps.exif_transpose(im)
                rgb = im.convert("RGB")
    except ImageError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ImageError(422, "too_many_pixels", "That picture is too large. Use one under %d megapixels." % max(1, max_pixels // 1_000_000))
    except (OSError, ValueError, SyntaxError, EOFError, MemoryError, Image.UnidentifiedImageError):
        raise ImageError(422, "bad_image", "That file could not be read as a picture.")
    if max(rgb.size) > max_edge:
        s = max_edge / max(rgb.size)
        rgb = rgb.resize((max(1, round(rgb.width * s)), max(1, round(rgb.height * s))), Image.LANCZOS)
    return np.ascontiguousarray(np.asarray(rgb))


# ---------------------------------------------------------------- the engine (optional)

def engine_status(settings):
    """(available, reason). Does not load anything."""
    import importlib.util
    for mod in ("insightface", "onnxruntime"):
        if importlib.util.find_spec(mod) is None:
            return False, "The face model software (%s) is not installed on this server." % mod
    d = Path(settings.photo_search_model_dir) / "models" / MODEL_NAME
    for f in NEEDED_MODELS:
        if not (d / f).is_file():
            return False, "The face model files are not on this server (expected %s)." % MODEL_NAME
    return True, ""


class InsightEngine:
    """buffalo_l detection + recognition on CPU, loaded on first use. `faces(rgb)` -> [{box: [x, y, w, h] in pixels, score, emb (512, unit length)}]."""

    def __init__(self, model_dir, det_size=640):
        self.model_dir, self.det_size = Path(model_dir), det_size
        self._app, self._lock = None, threading.Lock()

    def _load(self):
        with self._lock:
            if self._app is None:
                from insightface.app import FaceAnalysis
                app = FaceAnalysis(name=MODEL_NAME, root=str(self.model_dir), allowed_modules=["detection", "recognition"], providers=["CPUExecutionProvider"])
                app.prepare(ctx_id=-1, det_size=(self.det_size, self.det_size))
                self._app = app
        return self._app

    def faces(self, rgb):
        bgr = np.ascontiguousarray(rgb[:, :, ::-1])
        out = []
        for f in self._load().get(bgr):
            x1, y1, x2, y2 = [float(v) for v in f.bbox]
            out.append({"box": [x1, y1, x2 - x1, y2 - y1], "score": float(f.det_score), "emb": np.asarray(f.normed_embedding, dtype=np.float32)})
        return out


def get_engine(app):
    """The engine of this app: an injected one (tests), else an InsightEngine when it can run, else None."""
    eng = getattr(app.state, "photo_engine", None)
    if eng is None:
        ok, _ = engine_status(app.state.settings)
        if ok:
            eng = app.state.photo_engine = InsightEngine(app.state.settings.photo_search_model_dir)
    return eng


def engine_available(app):
    if getattr(app.state, "photo_engine", None) is not None:
        return True, ""
    return engine_status(app.state.settings)


# ---------------------------------------------------------------- the gallery

def gallery_paths(data_dir):
    d = Path(data_dir) / GALLERY_DIR
    return d / "gallery.npz", d / "gallery.json"


class Gallery:
    """face_ids, image_ids and a unit-length float32 matrix of the active package's faces (no blind-subset photograph)."""

    def __init__(self, face_ids, image_ids, emb, meta):
        self.face_ids, self.image_ids, self.emb, self.meta = list(face_ids), list(image_ids), emb, meta


def load_gallery(data_dir):
    """Gallery or None. Cached by the caller on file stamps."""
    npz, js = gallery_paths(data_dir)
    if not npz.is_file() or not js.is_file():
        return None
    try:
        meta = json.loads(js.read_text(encoding="utf-8"))
        with np.load(npz, allow_pickle=False) as z:
            emb, fids, iids = z["emb"].astype(np.float32), [str(x) for x in z["face_ids"]], [str(x) for x in z["image_ids"]]
    except (OSError, ValueError, KeyError):
        return None
    if meta.get("format") != GALLERY_FORMAT or emb.ndim != 2 or emb.shape[1] != EMBED_DIM or not (len(fids) == len(iids) == emb.shape[0]):
        return None
    return Gallery(fids, iids, emb, meta)


def cached_gallery(app):
    npz, js = gallery_paths(app.state.settings.data_dir)
    try:
        key = (npz.stat().st_mtime_ns, npz.stat().st_size, js.stat().st_mtime_ns)
    except OSError:
        app.state.photo_gallery = None
        return None
    c = getattr(app.state, "photo_gallery", None)
    if c is None or c[0] != key:
        g = load_gallery(app.state.settings.data_dir)
        c = app.state.photo_gallery = (key, g)
    return c[1]


def build_gallery(data_dir, package_id, visible_faces, blind_images, emb_path, index_rows, now_iso):
    """Writes <data dir>/photo_search/gallery.npz + gallery.json from an embeddings array and its index.
    visible_faces = {face_id: image_id} of the package's NON-blind photographs; blind_images = ids of the blind subset (only counted).
    Faces that are not visible are dropped, so a blind-subset face can never reach the file. Returns the meta record."""
    emb = np.load(emb_path, allow_pickle=False)
    if emb.ndim != 2 or emb.shape[1] != EMBED_DIM or not np.isfinite(emb).all():
        raise ValueError("embeddings must be a finite array of shape (n, %d)" % EMBED_DIM)
    if len(index_rows) != emb.shape[0]:
        raise ValueError("the index has %d rows but the embeddings %d" % (len(index_rows), emb.shape[0]))
    norms = np.linalg.norm(emb.astype(np.float64), axis=1)
    if emb.shape[0] and (norms.min() < 0.98 or norms.max() > 1.02):
        raise ValueError("embeddings are not unit length (insightface normed_embedding is expected)")
    seen, keep, dropped_blind, dropped_other = set(), [], 0, 0
    for n, (fid, iid) in enumerate(index_rows):
        if fid in seen:
            raise ValueError("a face id appears twice in the index")
        seen.add(fid)
        if iid in blind_images:
            dropped_blind += 1
        elif visible_faces.get(fid) == iid:
            keep.append(n)
        else:
            dropped_other += 1
    if not keep:
        raise ValueError("none of the faces belong to the active package")
    fids = np.array([index_rows[n][0] for n in keep])
    iids = np.array([index_rows[n][1] for n in keep])
    mat = emb[keep].astype(np.float32)
    npz, js = gallery_paths(data_dir)
    npz.parent.mkdir(parents=True, exist_ok=True)
    tmp = npz.with_name("gallery.tmp.npz")
    np.savez(tmp, emb=mat, face_ids=fids, image_ids=iids)
    h = hashlib.sha256()
    with open(emb_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    meta = {"format": GALLERY_FORMAT, "package_id": package_id, "n_faces": len(keep), "n_images": len(set(iids.tolist())), "dim": EMBED_DIM,
            "dropped_blind_subset": dropped_blind, "dropped_not_in_package": dropped_other, "source_embeddings_sha256": h.hexdigest(), "built_at": now_iso,
            "model": MODEL_NAME, "note": "face embeddings of the review package, blind subset excluded; private, never commit or share"}
    tmp.chmod(0o600)
    tmp.replace(npz)
    js.write_text(json.dumps(meta, indent=1, sort_keys=True), encoding="utf-8")
    js.chmod(0o600)
    return meta


def visible_gallery(gallery, visible_faces):
    """(matrix, face ids, image ids) restricted to faces of photographs the Browse index shows (the blind subset is not in it)."""
    keep = [n for n, (f, i) in enumerate(zip(gallery.face_ids, gallery.image_ids)) if visible_faces.get(f) == i]
    if not keep:
        return np.zeros((0, EMBED_DIM), np.float32), [], []
    return gallery.emb[keep], [gallery.face_ids[n] for n in keep], [gallery.image_ids[n] for n in keep]


# ---------------------------------------------------------------- searching

def search(detections, view, per_face=PER_FACE, max_faces=MAX_FACES, min_score=MIN_DET_SCORE):
    """detections: engine output for the upload. view: (matrix, face ids, image ids). Returns a list (best detector score first, at most
    `max_faces`) of {index, box, score, matches: [{face_id, image_id, cos}]}, matches best first, one per photograph."""
    mat, fids, iids = view
    dets = sorted([d for d in detections if d["score"] >= min_score], key=lambda d: (-d["score"], d["box"][0], d["box"][1]))[:max_faces]
    out = []
    for k, d in enumerate(dets):
        matches = []
        if len(fids):
            sims = mat @ np.asarray(d["emb"], dtype=np.float32)
            order = np.lexsort((np.arange(len(sims)), -sims))
            seen = set()
            for j in order:
                if iids[j] in seen:
                    continue
                seen.add(iids[j])
                matches.append({"face_id": fids[j], "image_id": iids[j], "cos": float(sims[j])})
                if len(matches) >= per_face:
                    break
        out.append({"index": k + 1, "box": d["box"], "score": d["score"], "matches": matches})
    return out


# ---------------------------------------------------------------- the per-user limit

class RateLimit:
    """Rolling windows per user id, in memory: `per_min` searches in 60 s and `per_hour` in 3600 s. `hit` records a search and returns 0, or
    returns the seconds to wait (and records nothing) when a window is full."""

    def __init__(self, per_min, per_hour):
        self.per_min, self.per_hour, self.by, self.lock = per_min, per_hour, {}, threading.Lock()

    def hit(self, uid, now):
        with self.lock:
            q = self.by.setdefault(uid, deque())
            while q and now - q[0] >= 3600:
                q.popleft()
            recent = [t for t in q if now - t < 60]
            if len(recent) >= self.per_min:
                return max(1, int(60 - (now - recent[0])) + 1)
            if len(q) >= self.per_hour:
                return max(1, int(3600 - (now - q[0])) + 1)
            q.append(now)
            return 0

    def forget(self, uid, now):
        """Take the last recorded search back (a search that could not start, e.g. the server was busy)."""
        with self.lock:
            q = self.by.get(uid)
            if q and q[-1] == now:
                q.pop()
