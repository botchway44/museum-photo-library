"""Package import from the folder / zip written by scripts/pipeline/build_review_package.py.

Only data.json item payloads, thumbs/*.jpg and crops/*.jpg are read; everything else in the source (index.html,
data.js, README, ...) is ignored. Names are validated against strict patterns, zip entries with '..', absolute
paths, backslashes or drive letters reject the whole archive, sizes are capped while streaming, the database
change is one transaction and media are staged then renamed into place."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import threading
import zipfile
import zlib
from pathlib import Path, PurePosixPath

from cv_experiments import annotate as ANN
from review_server import db, policy_page, repo, tasks

FORMAT = "museum-review-data-v1"
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
PKG_RE = re.compile(r"^[A-Za-z0-9]{6,40}\Z")
MEDIA_RE = re.compile(r"^(thumbs|crops|annotate/images|annotate/captions)/([A-Za-z0-9][A-Za-z0-9_.-]{0,63})\.jpg\Z", re.I)
MEDIA_KIND = {"thumbs": "thumb", "crops": "crop", "annotate/images": "display", "annotate/captions": "caption"}
MEDIA_DIR = {"thumb": "thumbs", "crop": "crops", "display": "display", "caption": "captions"}  # directory under media/<package_id>/
# caption crops (task A6): key = <image_id>_cap<N> (strict), at most CAPTION_MAX_W px wide, small files
CAPTION_KEY_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]{0,63})_cap([0-9]{1,3})\Z")
CAPTION_MAX_W, CAPTION_MAX_H, MAX_CAPTION_FILE = 700, 1400, 1024 * 1024
CAPTION_LINKS = ("linked", "group", "ambiguous")
CAPTION_CLASSES = ("typed_label", "light_region", "unlabelled")
ANNOTATE_FILE = "annotate/annotate.json"
NEIGHBORS_FILE = "neighbors.json"
NEIGHBORS_FORMAT = "museum-neighbors-v1"
MAX_NEIGHBORS_JSON = 24 * 1024 * 1024
MAX_NEIGHBORS_PER_FACE = 20
ANNOTATE_FORMAT = "museum-annotate-v1"
SUGGEST_FORMAT = "museum-suggest-v1"
ANNOTATE_SETS = ("pilot", "groups")
ANNOTATE_FILE_RE = re.compile(r"^annotate/images/([A-Za-z0-9][A-Za-z0-9_.-]{0,63})\.jpg\Z")
MAX_ANNOTATE_JSON = 8 * 1024 * 1024
MAX_DATA_JSON = 32 * 1024 * 1024
MAX_MEDIA_FILE = 8 * 1024 * 1024
MAX_ENTRIES = 20000
MAX_ITEM_JSON = 400 * 1024


class PackageError(Exception):
    def __init__(self, code, message, status=422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _check_name(name):
    if (not name or "\x00" in name or "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name)
            or any(p == ".." for p in PurePosixPath(name).parts)):
        raise PackageError("unsafe_archive", "The archive contains an unsafe path.")


MAX_COMPRESSION_RATIO = 200       # declared size / compressed size; real JPEG and JSON are far below (JPEG ~1, JSON ~10-20)
RATIO_MIN_SIZE = 256 * 1024       # smaller entries cannot hurt and are not ratio-checked
COPY_CHUNK = 1024 * 1024
_IMPORT_LOCK = threading.Lock()   # one import at a time per process (a double click must not start two)


class _Budget:
    """Counts the bytes ACTUALLY written (the sizes a zip declares are not trusted)."""

    def __init__(self, cap):
        self.cap, self.used = cap, 0

    def add(self, n):
        self.used += n
        if self.used > self.cap:
            raise PackageError("too_large", "The package is too large once unpacked.")


class _Archive:
    """The entries of a package that can matter: data.json, annotate/annotate.json and media with a valid name.
    `rels` maps relative name -> declared size. Everything else (index.html, data.js, README, odd names) is ignored and never read."""

    def __init__(self):
        self.rels = {}

    def open(self, rel):  # -> binary file object (context manager)
        raise NotImplementedError

    def close(self):
        pass

    def read_small(self, rel, limit, budget):
        if rel not in self.rels:
            return None
        if self.rels[rel] > limit:
            raise PackageError("too_large", "A file in the package is too large.")
        with self.open(rel) as fh:
            data = fh.read(limit + 1)
        if len(data) > limit:
            raise PackageError("too_large", "A file in the package is too large.")
        budget.add(len(data))
        return data

    def extract(self, rel, dest, limit, budget, jpeg=True):
        """Copy one member to `dest` in 1 MiB chunks. Stops as soon as the member or the total budget is exceeded."""
        n = 0
        with self.open(rel) as src, open(dest, "wb") as out:
            while True:
                chunk = src.read(COPY_CHUNK)
                if not chunk:
                    break
                if n == 0 and jpeg and chunk[:3] != b"\xff\xd8\xff":
                    raise PackageError("bad_package", "A photo is not a JPEG.")
                n += len(chunk)
                if n > limit:
                    raise PackageError("too_large", "A file in the package is too large.")
                budget.add(len(chunk))
                out.write(chunk)
        if n == 0 and jpeg:
            raise PackageError("bad_package", "A photo is not a JPEG.")
        return n


class _ZipArchive(_Archive):
    def __init__(self, path, max_total):
        super().__init__()
        try:
            self.z = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError):
            raise PackageError("bad_source", "Source must be a package folder or a zip file.")
        try:
            self._scan(max_total)
        except BaseException:
            self.z.close()
            raise

    def _scan(self, max_total):
        infos = self.z.infolist()
        if len(infos) > MAX_ENTRIES:
            raise PackageError("too_large", "Too many files in the archive.")
        declared, seen = 0, set()
        for zi in infos:
            _check_name(zi.filename)  # every entry, including ignored ones
            if zi.flag_bits & 0x1:
                raise PackageError("bad_source", "Encrypted archives are not supported.")
            if zi.filename in seen:
                raise PackageError("unsafe_archive", "The archive contains the same name twice.")
            seen.add(zi.filename)
            if zi.is_dir():
                continue
            declared += zi.file_size
            if zi.file_size >= RATIO_MIN_SIZE and zi.file_size > MAX_COMPRESSION_RATIO * max(zi.compress_size, 1):
                raise PackageError("unsafe_archive", "The archive looks like a decompression bomb (an entry expands more than %dx)." % MAX_COMPRESSION_RATIO)
        if declared > max_total:  # also catches overlapping-entry bombs whose entries each look harmless
            raise PackageError("too_large", "The package is too large once unpacked.")
        names = [zi.filename for zi in infos if not zi.is_dir()]
        if "data.json" in names:
            prefix = ""
        else:
            tops = {n.split("/", 1)[0] for n in names if "/" in n}
            cands = [t for t in tops if t + "/data.json" in names]
            if len(cands) != 1:
                raise PackageError("bad_source", "data.json not found.")
            prefix = cands[0] + "/"
        self.members = {}
        for zi in infos:
            if zi.is_dir() or not zi.filename.startswith(prefix):
                continue
            mode = zi.external_attr >> 16
            if mode and stat.S_ISLNK(mode):
                continue
            rel = zi.filename[len(prefix):]
            if rel == "data.json" or rel == ANNOTATE_FILE or rel == NEIGHBORS_FILE or MEDIA_RE.match(rel):
                self.members[rel] = zi
                self.rels[rel] = zi.file_size

    def open(self, rel):
        try:
            return self.z.open(self.members[rel])
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, zlib.error):
            raise PackageError("bad_source", "The zip file is damaged or uses an unsupported format.")

    def close(self):
        self.z.close()


class _DirArchive(_Archive):
    def __init__(self, root):
        super().__init__()
        top = [e for e in os.scandir(root)]
        base = Path(root)
        if not any(e.name == "data.json" for e in top):  # a folder holding one package folder
            subs = [e for e in top if e.is_dir(follow_symlinks=False) and (Path(e.path) / "data.json").is_file()]
            if len(subs) != 1:
                raise PackageError("bad_source", "data.json not found.")
            base = Path(subs[0].path)
        self.base = base
        p = base / "data.json"
        if not p.is_file() or p.is_symlink():
            raise PackageError("bad_source", "data.json not found.")
        self.rels["data.json"] = p.stat().st_size
        p = base / NEIGHBORS_FILE
        if p.is_file() and not p.is_symlink():
            self.rels[NEIGHBORS_FILE] = p.stat().st_size
        ann = base / "annotate"
        if ann.is_dir() and not ann.is_symlink():
            p = ann / "annotate.json"
            if p.is_file() and not p.is_symlink():
                self.rels[ANNOTATE_FILE] = p.stat().st_size
        for sub in ("thumbs", "crops", "annotate/images", "annotate/captions"):
            d = base / sub
            if not d.is_dir() or d.is_symlink() or (sub.startswith("annotate/") and ann.is_symlink()):
                continue
            for e in sorted(os.scandir(d), key=lambda e: e.name):
                rel = sub + "/" + e.name
                if e.is_symlink() or not e.is_file(follow_symlinks=False) or not MEDIA_RE.match(rel):
                    continue
                self.rels[rel] = e.stat().st_size
                if len(self.rels) > MAX_ENTRIES:
                    raise PackageError("too_large", "Too many files in the package.")

    def open(self, rel):
        return open(self.base / rel, "rb")


def _open_archive(source, max_total):
    path = Path(source)
    if path.is_dir():
        return _DirArchive(path)
    if path.is_file() and zipfile.is_zipfile(path):
        return _ZipArchive(path, max_total)
    raise PackageError("bad_source", "Source must be a package folder or a zip file.")


def sweep_stale(data_dir):
    """Remove leftovers of an import that was killed (called once at server start, when nothing else is running)."""
    data_dir = Path(data_dir)
    for pat, root in (("pkg-*", data_dir), (".staging-*", data_dir / "media"), (".old-*", data_dir / "media")):
        if root.is_dir():
            for p in root.glob(pat):
                shutil.rmtree(p, ignore_errors=True)


def _validate_data(data):
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise PackageError("bad_package", "data.json is not a review package (format).")
    pid = data.get("package_id")
    if not isinstance(pid, str) or not PKG_RE.match(pid):
        raise PackageError("bad_package", "Invalid package_id.")
    out = {}
    for task, key in tasks.DATA_KEYS.items():
        out[task] = _items(data.get(key), task, tasks.REQUIRED[task])
    out["image"] = _items(data.get("images"), "image", ("file", "cat"))
    return pid, out


def _items(lst, task, required):
    if not isinstance(lst, list):
        raise PackageError("bad_package", "data.json: %s is not a list." % task)
    seen = set()
    for it in lst:
        if not isinstance(it, dict) or not isinstance(it.get("id"), str) or not ID_RE.match(it["id"]):
            raise PackageError("bad_package", "data.json: invalid item id in %s." % task)
        if it["id"] in seen:
            raise PackageError("bad_package", "data.json: duplicate item id in %s." % task)
        seen.add(it["id"])
        if any(k not in it for k in required):
            raise PackageError("bad_package", "data.json: %s item missing fields." % task)
        if len(json.dumps(it)) > MAX_ITEM_JSON:
            raise PackageError("bad_package", "data.json: %s item too large." % task)
    return lst


def _referenced(items):
    """(thumb ids, crop ids) that the items of data.json refer to. Only these are ever extracted."""
    thumbs, crops = set(), set()
    for p in items["pair"]:
        thumbs.update((p["ia"], p["ib"]))
        crops.update((p["fa"], p["fb"]))
    thumbs.update(x["id"] for x in items["label"])
    for x in items["dup"]:
        thumbs.update((x["a"], x["b"]))
    for x in items["alias"]:
        thumbs.update(list(x["ia"]) + list(x["ib"]))
    thumbs.update(x["id"] for x in items["image"])
    return thumbs, crops


def _check_references(items, thumbs, crops):
    rt, rc = _referenced(items)
    missing = [k for k in rt if k not in thumbs] + [k for k in rc if k not in crops]
    if missing:
        raise PackageError("bad_package", "%d referenced photos/crops are missing from the package (e.g. %s)." % (len(missing), ", ".join(sorted(set(missing))[:3])))


def _check_blind_not_in_tasks(items, blind):
    """Fail closed: a review-task item that shows a blind-subset photo or one of its faces would reveal model output
    (crops, boxes) before the photo is annotated blind. The builder leaves those images out; refuse a package that did not."""
    bad = set()
    for p in items["pair"]:
        bad.update(k for k in (p["ia"], p["ib"]) if k in blind)
        bad.update(f.rsplit("_", 1)[0] for f in (p["fa"], p["fb"]) if f.rsplit("_", 1)[0] in blind)
    bad.update(x["id"] for x in items["label"] if x["id"] in blind)
    for x in items["dup"]:
        bad.update(k for k in (x["a"], x["b"]) if k in blind)
    for x in items["alias"]:
        bad.update(k for k in list(x["ia"]) + list(x["ib"]) if k in blind)
    if bad:
        raise PackageError("bad_package", "Review tasks show %d blind-subset photo(s) (e.g. %s); rebuild the package so they are excluded." % (len(bad), sorted(bad)[0]))


# ---------------------------------------------------------------- "Is the name right?": names read from the picture only

def sync_caption_label_items(conn, pid):
    """Make the review items of the 'Is the name right?' task from the names the computer READ OFF THE PICTURE (a typed caption on the
    photograph, already in the package's face-labelling section: caption_name + caption crop). A name from a file name is written by the
    museum and is never asked again. One item per captioned face (item id `cap_<face id>`, payload source='caption'); blind-subset images
    never get one (no caption name is shown for them). Idempotent and additive: nothing is deleted or changed, so it also runs at start-up
    for a package imported before this rule. Returns the number of items added."""
    from cv_experiments import people as P
    blind = {r["image_id"] for r in conn.execute("SELECT image_id FROM annotate_images WHERE package_id=? AND blind=1", (pid,))}
    nf = {r["image_id"]: len(json.loads(r["model_json"])) for r in conn.execute("SELECT image_id, model_json FROM annotate_images WHERE package_id=?", (pid,))}
    have = {r["image_id"] for r in conn.execute("SELECT item_id AS image_id FROM items WHERE package_id=? AND task='image'", (pid,))}
    rows = []
    for r in conn.execute("SELECT image_id, face_id, payload_json FROM annotate_suggest WHERE package_id=? ORDER BY face_id", (pid,)):
        e = json.loads(r["payload_json"])
        name = " ".join(str(e.get("caption_name") or "").split())
        if not name or not e.get("cap") or e.get("cap_link") not in ("linked", "group") or r["image_id"] in blind or r["image_id"] not in have:
            continue
        lead = P.normalize_lead(name, 0)
        if lead.kind != "single":
            continue
        it = {"id": r["image_id"], "face": r["face_id"], "name": name, "key": lead.person_key, "kind": "single", "source": "caption",
              "cap": e["cap"], "nf": nf.get(r["image_id"], 0)}
        rows.append((pid, "label", "cap_" + r["face_id"], json.dumps(it, sort_keys=True), 0, None))
    before = conn.execute("SELECT COUNT(*) AS n FROM items WHERE package_id=? AND task='label'", (pid,)).fetchone()["n"]
    conn.executemany("INSERT OR IGNORE INTO items(package_id, task, item_id, payload_json, dbl, search) VALUES (?,?,?,?,?,?)", rows)
    return conn.execute("SELECT COUNT(*) AS n FROM items WHERE package_id=? AND task='label'", (pid,)).fetchone()["n"] - before


def sync_active_caption_items(data_dir):
    path = Path(data_dir) / "review.sqlite3"
    if not path.is_file():
        return 0
    conn = db.connect(path)
    try:
        pkg = repo.active_package(conn)
        if pkg is None or conn.execute("SELECT 1 FROM annotate_meta WHERE package_id=?", (pkg["package_id"],)).fetchone() is None:
            return 0
        with db.tx(conn):
            return sync_caption_label_items(conn, pkg["package_id"])
    finally:
        conn.close()


# ---------------------------------------------------------------- annotate section (face labelling)

def _text(v, field, maxlen, multiline=False):
    if not isinstance(v, str) or len(v) > maxlen:
        raise PackageError("bad_package", "annotate: invalid %s." % field)
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]" if multiline else r"[\x00-\x1f\x7f]", v):
        raise PackageError("bad_package", "annotate: control characters in %s." % field)
    return v


def _number(v, field, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not (lo <= v <= hi):
        raise PackageError("bad_package", "annotate: invalid %s." % field)
    return v


def _hex64(v, field):
    if not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{64}", v):
        raise PackageError("bad_package", "annotate: invalid %s." % field)
    return v


def _validate_annotate(sec):
    """Strict validation of annotate/annotate.json. Returns (clean section dict, policy_html). Everything the server later
    sends or exports comes from this normalised copy, never from raw package JSON."""
    if not isinstance(sec, dict) or sec.get("format") != ANNOTATE_FORMAT:
        raise PackageError("bad_package", "annotate.json is not an annotate section (format).")
    page_id = sec.get("page_id")
    if not isinstance(page_id, str) or not PKG_RE.match(page_id):
        raise PackageError("bad_package", "annotate: invalid page_id.")
    pol = sec.get("policy")
    if not isinstance(pol, dict):
        raise PackageError("bad_package", "annotate: policy missing.")
    text = _text(pol.get("text"), "policy text", 200000, multiline=True)
    sha = _hex64(pol.get("sha256"), "policy sha256")
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != sha:
        raise PackageError("bad_package", "annotate: policy text does not match its sha256.")
    line = _text(pol.get("line"), "policy line", 1000)
    imgs = sec.get("images")
    if not isinstance(imgs, list) or not (1 <= len(imgs) <= 5000):
        raise PackageError("bad_package", "annotate: images must be a non-empty list.")
    clean, seen = [], set()
    for pos, im in enumerate(imgs):
        if not isinstance(im, dict) or not isinstance(im.get("id"), str) or not ID_RE.match(im["id"]) or im["id"] in seen:
            raise PackageError("bad_package", "annotate: invalid or duplicate image id.")
        iid = im["id"]
        seen.add(iid)
        m = ANNOTATE_FILE_RE.match(im.get("file") if isinstance(im.get("file"), str) else "")
        if not m or m.group(1) != iid:
            raise PackageError("bad_package", "annotate: display file name does not match the image id.")
        dims = {}
        for k in ("w", "h", "dw", "dh"):
            v = im.get(k)
            if isinstance(v, bool) or not isinstance(v, int) or not (1 <= v <= 100000):
                raise PackageError("bad_package", "annotate: invalid %s." % k)
            dims[k] = v
        scale = _number(im.get("scale"), "scale", 1e-6, 1.0000001)
        if abs(scale - dims["dw"] / dims["w"]) > 1e-3 * max(1.0, scale) or abs(dims["dh"] / dims["h"] - scale) * max(dims["w"], dims["h"]) > 2.0:
            raise PackageError("bad_package", "annotate: scale factors are inconsistent for an image.")
        if not isinstance(im.get("blind"), bool):
            raise PackageError("bad_package", "annotate: blind flag must be true or false.")
        set_name = im.get("set", "pilot")
        if set_name not in ANNOTATE_SETS or (set_name != "pilot" and im["blind"]):
            raise PackageError("bad_package", "annotate: invalid set (only pilot images can be blind).")
        faces, fseen = [], set()
        fl = im.get("faces")
        if not isinstance(fl, list) or len(fl) > 500:
            raise PackageError("bad_package", "annotate: invalid faces list.")
        for f in fl:
            if not isinstance(f, dict) or not isinstance(f.get("id"), str) or not ID_RE.match(f["id"]) or f["id"] in fseen:
                raise PackageError("bad_package", "annotate: invalid or duplicate model face id.")
            fseen.add(f["id"])
            b = f.get("box")
            if not isinstance(b, list) or len(b) != 4:
                raise PackageError("bad_package", "annotate: invalid model box.")
            x, y, w, h = (_number(v, "model box", 0, 1e6) for v in b)
            if w <= 0 or h <= 0 or x + w > dims["w"] + 1 or y + h > dims["h"] + 1:
                raise PackageError("bad_package", "annotate: model box outside the image.")
            faces.append({"id": f["id"], "box": [x, y, w, h], "score": _number(f.get("score"), "model score", 0, 1)})
        clean.append({"id": iid, "position": pos, "blind": im["blind"], "set": set_name, "faces": faces,
                      "meta": {"id": iid, "category": _text(im.get("category", ""), "category", 40), "album": _text(im.get("album", ""), "album", 200),
                               "w": dims["w"], "h": dims["h"], "dw": dims["dw"], "dh": dims["dh"], "scale": scale}})
    blind_ids = sorted(c["id"] for c in clean if c["blind"])
    det_fp = _hex64(sec.get("detections_fingerprint"), "detections fingerprint")
    if ANN.fingerprint_from_metas([{"id": c["id"], "faces": c["faces"]} for c in clean if c["set"] == "pilot"]) != det_fp:
        raise PackageError("bad_package", "annotate: detections fingerprint does not match the model boxes.")
    groups = [{"id": c["id"], "faces": c["faces"]} for c in clean if c["set"] == "groups"]
    gfp = sec.get("groups_fingerprint", "")
    if groups:
        if _hex64(gfp, "groups fingerprint") != ANN.fingerprint_from_metas(groups):
            raise PackageError("bad_package", "annotate: groups fingerprint does not match the model boxes of the groups images.")
    elif gfp != "":
        raise PackageError("bad_package", "annotate: groups fingerprint given but no groups images.")
    bfp = sec.get("blind_fingerprint", "")
    if blind_ids:
        if _hex64(bfp, "blind fingerprint") != ANN.blind_fingerprint(blind_ids):
            raise PackageError("bad_package", "annotate: blind fingerprint does not match the blind images.")
    elif bfp != "":
        raise PackageError("bad_package", "annotate: blind fingerprint given but no blind images.")
    names = sec.get("names", [])
    if not isinstance(names, list) or len(names) > 5000:
        raise PackageError("bad_package", "annotate: invalid names list.")
    names = [_text(n, "name", 200) for n in names]
    out = {"page_id": page_id, "images": clean, "policy": {"text": text, "sha256": sha, "line": line},
           "detections_fingerprint": det_fp, "groups_fingerprint": gfp, "blind_fingerprint": bfp, "names": names, "blind_ids": set(blind_ids),
           "suggest": _validate_suggest(sec.get("suggest"), clean, set(blind_ids))}
    return out, policy_page.render_page(text, sha)


def _validate_suggest(sg, clean, blind_ids):
    """Strict validation of annotate.json's optional 'suggest' section (cv_experiments/suggest_pkg.py). Returns None or
    {meta: {...}, faces: {face_id: {image_id, c: [{k, n, crop}], scores: [..], file: {k, n}|None, caption_name}}, controls: set, crops: set}.
    Scores and the control list are kept for the server only (annotate_store never sends them to a reviewer)."""
    if sg is None:
        return None
    if not isinstance(sg, dict) or sg.get("format") != SUGGEST_FORMAT:
        raise PackageError("bad_package", "annotate: invalid suggest section.")
    bands = sg.get("score_bands")
    if (not isinstance(bands, list) or not (1 <= len(bands) <= 12) or any(isinstance(b, bool) or not isinstance(b, (int, float)) or b != b for b in bands)
            or bands != sorted(bands)):
        raise PackageError("bad_package", "annotate: invalid suggest score bands.")
    frac = _number(sg.get("control_frac"), "control fraction", 0, 1)
    people = sg.get("people")
    if not isinstance(people, dict) or len(people) > 5000:
        raise PackageError("bad_package", "annotate: invalid suggest people.")
    names = {_text(k, "person key", 200): _text(v, "person name", 200) for k, v in people.items()}
    model_faces = {}
    for c in clean:
        for f in c["faces"]:
            model_faces[f["id"]] = c["id"]
    fl = sg.get("faces")
    if not isinstance(fl, dict) or len(fl) > 50000:
        raise PackageError("bad_package", "annotate: invalid suggest faces.")
    faces, crops, caption_keys = {}, set(), set()
    for fid, e in fl.items():
        if fid not in model_faces or not isinstance(e, dict):
            raise PackageError("bad_package", "annotate: suggestion for an unknown face.")
        cl = e.get("c")
        if not isinstance(cl, list) or len(cl) > 3:
            raise PackageError("bad_package", "annotate: at most 3 candidates per face.")
        cands, scores, seen = [], [], set()
        for c in cl:
            if not isinstance(c, dict) or c.get("k") not in names or c["k"] in seen or not isinstance(c.get("crop"), str) or not ID_RE.match(c["crop"]):
                raise PackageError("bad_package", "annotate: invalid candidate.")
            if c["crop"].rsplit("_", 1)[0] in blind_ids:
                raise PackageError("bad_package", "annotate: a reference crop comes from a blind-subset image.")
            seen.add(c["k"])
            cands.append({"k": c["k"], "n": names[c["k"]], "crop": c["crop"]})
            scores.append(_number(c.get("s"), "suggestion score", -1, 1))
            crops.add(c["crop"])
        fk = e.get("file", "")
        if fk != "" and fk not in names:
            raise PackageError("bad_package", "annotate: invalid filename suggestion.")
        cap = _text(e.get("caption_name", ""), "caption name", 200)
        ckey = e.get("cap", "")
        clink, ccls = e.get("cap_link", ""), e.get("cap_cls", "")
        if ckey != "":
            km = CAPTION_KEY_RE.match(ckey) if isinstance(ckey, str) else None
            if not km or km.group(1) != model_faces[fid]:
                raise PackageError("bad_package", "annotate: invalid caption crop key (must be <image id>_cap<N> of this face's image).")
            if clink not in CAPTION_LINKS or ccls not in CAPTION_CLASSES:
                raise PackageError("bad_package", "annotate: invalid caption link or class.")
            caption_keys.add(ckey)
        elif clink != "" or ccls != "":
            raise PackageError("bad_package", "annotate: caption link without a caption crop.")
        if cap and not (ckey and clink in ("linked", "group") and ccls == "typed_label"):
            raise PackageError("bad_package", "annotate: a caption name needs a typed caption crop with a linked or group link (handwriting is never "
                                              "machine-read, and a name is never shown without the picture).")
        faces[fid] = {"image_id": model_faces[fid], "c": cands, "scores": scores, "file": {"k": fk, "n": names[fk]} if fk else None, "caption_name": cap,
                      "cap": ckey, "cap_link": clink, "cap_cls": ccls}
    ctl = sg.get("controls")
    if not isinstance(ctl, list) or len(set(ctl)) != len(ctl) or any(c not in faces or not faces[c]["c"] for c in ctl):
        raise PackageError("bad_package", "annotate: invalid control list.")
    return {"meta": {"score_bands": [float(b) for b in bands], "control_frac": frac, "seed": sg.get("seed") if isinstance(sg.get("seed"), int) else None},
            "faces": faces, "controls": set(ctl), "crops": crops, "captions": caption_keys}


def _validate_neighbors(sec, images, blind_ids):
    """Strict validation of neighbors.json (cv_experiments/review_build.neighbors_section). `images` = the data.json image items.
    Returns rows (face_id, rank, nb_face_id, image_id, nb_image_id, cos). Fails closed: a face or neighbour that is not a face of a listed
    photograph, a link inside one photograph, or ANY mention of a blind-subset photograph refuses the whole package."""
    if not isinstance(sec, dict) or sec.get("format") != NEIGHBORS_FORMAT:
        raise PackageError("bad_package", "neighbors.json is not a neighbours file (format).")
    k = sec.get("k")
    if isinstance(k, bool) or not isinstance(k, int) or not (1 <= k <= MAX_NEIGHBORS_PER_FACE):
        raise PackageError("bad_package", "neighbors: invalid k.")
    face_image = {}
    for im in images:
        for f in im.get("faces") or []:
            if isinstance(f, dict) and isinstance(f.get("id"), str):
                face_image[f["id"]] = im["id"]
    fl = sec.get("faces")
    if not isinstance(fl, dict) or len(fl) > 100000:
        raise PackageError("bad_package", "neighbors: invalid faces.")
    rows = []
    for fid, lst in fl.items():
        src = face_image.get(fid)
        if src is None or not isinstance(lst, list) or len(lst) > k:
            raise PackageError("bad_package", "neighbors: a face is unknown or has too many neighbours.")
        if src in blind_ids:
            raise PackageError("bad_package", "neighbors: a blind-subset photograph is a source; rebuild the package so it is excluded.")
        seen, prev = set(), None
        for rank, e in enumerate(lst):
            if not isinstance(e, list) or len(e) != 2 or not isinstance(e[0], str):
                raise PackageError("bad_package", "neighbors: invalid neighbour entry.")
            nb, cos = e
            tgt = face_image.get(nb)
            if tgt is None or tgt == src or nb in seen:
                raise PackageError("bad_package", "neighbors: a neighbour is unknown, duplicated or in the same photograph.")
            if tgt in blind_ids:
                raise PackageError("bad_package", "neighbors: a blind-subset photograph is a target; rebuild the package so it is excluded.")
            if isinstance(cos, bool) or not isinstance(cos, (int, float)) or cos != cos or not (-1.0 <= cos <= 1.0) or (prev is not None and cos > prev):
                raise PackageError("bad_package", "neighbors: invalid or unsorted similarity.")
            seen.add(nb)
            prev = cos
            rows.append((fid, rank, nb, src, tgt, float(cos)))
    return rows


def _jpeg_size(path):
    """(width, height) from the first SOF marker of a JPEG file, or None when it cannot be found (no image library needed)."""
    with open(path, "rb") as fh:
        head = fh.read(1 << 16)
    if head[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 9 < len(head):
        if head[i] != 0xFF:
            i += 1
            continue
        m = head[i + 1]
        if m == 0xFF:
            i += 1
            continue
        if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
            i += 2
            continue
        seglen = int.from_bytes(head[i + 2:i + 4], "big")
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(head[i + 7:i + 9], "big"), int.from_bytes(head[i + 5:i + 7], "big")
        i += 2 + seglen
    return None


def _check_caption_jpeg(path):
    """A caption crop must be a JPEG of a sane size (builder: <= 700 px wide). Anything else refuses the whole package."""
    dims = _jpeg_size(path)
    if dims is None or not (1 <= dims[0] <= CAPTION_MAX_W and 1 <= dims[1] <= CAPTION_MAX_H):
        raise PackageError("bad_package", "A caption crop is not a JPEG of at most %d px wide." % CAPTION_MAX_W)


def _load_json(arc, rel, limit, budget, what):
    blob = arc.read_small(rel, limit, budget)
    if blob is None:
        return None
    try:
        return json.loads(blob.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise PackageError("bad_package", "%s is not valid JSON." % what)
    finally:
        del blob


def import_package(settings, source, imported_by, force=False):
    """Returns a summary dict. Raises PackageError.

    Memory and disk behaviour: nothing but the two small JSON files is held in memory. Photos are copied one at a time
    (1 MiB chunks) from the zip/folder into a staging folder on the data volume, so RSS does not grow with the package and
    nothing is written to the system temp directory. Only photos that data.json / annotate.json refer to are extracted;
    every other entry (index.html, data.js, unreferenced or oddly named files) is never read. The total of bytes written is
    capped by settings.unpacked_limit_bytes, entries with an absurd compression ratio refuse the whole archive."""
    if not _IMPORT_LOCK.acquire(blocking=False):
        raise PackageError("import_busy", "Another import is running. Wait for it to finish.", 409)
    try:
        return _import(settings, source, imported_by, force)
    finally:
        _IMPORT_LOCK.release()


def _import(settings, source, imported_by, force):
    data_dir = Path(settings.data_dir)
    cap = settings.unpacked_limit_bytes
    budget = _Budget(cap)
    arc = _open_archive(source, cap)
    try:
        data = _load_json(arc, "data.json", MAX_DATA_JSON, budget, "data.json")
        if data is None:
            raise PackageError("bad_source", "data.json not found.")
        annotate_raw = _load_json(arc, ANNOTATE_FILE, MAX_ANNOTATE_JSON, budget, "annotate.json")
        neighbors_raw = _load_json(arc, NEIGHBORS_FILE, MAX_NEIGHBORS_JSON, budget, "neighbors.json")
        pid, items = _validate_data(data)
        present, where = {}, {}
        for rel in arc.rels:
            m = MEDIA_RE.match(rel)
            if m:
                kk = (MEDIA_KIND[m.group(1).lower()], m.group(2))
                if kk in where:
                    raise PackageError("unsafe_archive", "The package contains the same photo twice.")
                where[kk] = rel
                present.setdefault(kk[0], set()).add(kk[1])
        thumbs_present, crops_present, displays = present.get("thumb", set()), present.get("crop", set()), present.get("display", set())
        captions_present = present.get("caption", set())
        _check_references(items, thumbs_present, crops_present)
        ref_thumbs, ref_crops = _referenced(items)
        ann = policy_html = None
        if annotate_raw is not None:
            ann, policy_html = _validate_annotate(annotate_raw)
            ids = {c["id"] for c in ann["images"]}
            if displays != ids:
                raise PackageError("bad_package", "annotate: display images do not match the image list (%d files for %d images)." % (len(displays), len(ids)))
            _check_blind_not_in_tasks(items, ann["blind_ids"])
            if ann["suggest"] is not None:
                missing = sorted(ann["suggest"]["crops"] - crops_present)
                if missing:
                    raise PackageError("bad_package", "annotate: %d suggestion reference crop(s) are missing from the package (e.g. %s)." % (len(missing), missing[0]))
                ref_crops = set(ref_crops) | ann["suggest"]["crops"]
            expected_captions = ann["suggest"]["captions"] if ann["suggest"] is not None else set()
            if captions_present != expected_captions:
                raise PackageError("bad_package", "annotate: caption crops do not match the captions named by the suggestions (%d files for %d captions)."
                                   % (len(captions_present), len(expected_captions)))
        elif displays or captions_present:
            raise PackageError("bad_package", "annotate display images or caption crops without annotate.json.")
        nb_rows = None
        if neighbors_raw is not None:
            nb_rows = _validate_neighbors(neighbors_raw, items["image"], ann["blind_ids"] if ann is not None else set())
        del neighbors_raw
        wanted = sorted({("thumb", k) for k in ref_thumbs} | {("crop", k) for k in ref_crops} | {("display", k) for k in displays} | {("caption", k) for k in captions_present})
        unreferenced = sum(len(keys) for keys in present.values()) - len(wanted)
        return _commit(settings, data_dir, arc, budget, imported_by, force, pid, data, items, ann, policy_html, wanted, where, unreferenced, nb_rows)
    finally:
        arc.close()


def _commit(settings, data_dir, arc, budget, imported_by, force, pid, data, items, ann, policy_html, wanted, where, unreferenced, nb_rows=None):
    media_root = data_dir / "media"
    media_root.mkdir(parents=True, exist_ok=True)
    stage = media_root / (".staging-" + secrets.token_hex(6))
    final = media_root / pid
    old_dir = None
    placed = False
    conn = db.connect(data_dir / "review.sqlite3")

    def n_work(package_id):  # answers that depend on a package: decisions, comments, annotations
        return sum(conn.execute("SELECT COUNT(*) AS n FROM %s WHERE package_id=?" % t, (package_id,)).fetchone()["n"]
                   for t in ("decisions", "comments", "annotations"))
    try:
        existing = conn.execute("SELECT * FROM packages WHERE package_id=?", (pid,)).fetchone()
        active = repo.active_package(conn)
        if existing is not None and not force:
            raise PackageError("already_imported", "This package is already imported (use force to replace it).", 409)
        if active is not None and active["package_id"] != pid and not force:
            n = n_work(active["package_id"])
            if n:
                raise PackageError("has_decisions", "The active package has %d decisions; refusing to replace it without force." % n, 409)
        for folder in sorted(set(MEDIA_DIR.values())):
            (stage / folder).mkdir(parents=True)
        try:
            for kind, key in wanted:  # one photo at a time: nothing but one 1 MiB chunk is in memory
                dest = stage / MEDIA_DIR[kind] / (key + ".jpg")
                arc.extract(where[(kind, key)], dest, MAX_CAPTION_FILE if kind == "caption" else MAX_MEDIA_FILE, budget)
                if kind == "caption":
                    _check_caption_jpeg(dest)
            with db.tx(conn):
                counts = {t: len(v) for t, v in items.items()}
                if ann is not None:
                    counts["annotate"] = len(ann["images"])
                    if any(c["set"] == "groups" for c in ann["images"]):
                        counts["annotate_groups"] = sum(1 for c in ann["images"] if c["set"] == "groups")
                if existing is not None:
                    conn.execute("DELETE FROM items WHERE package_id=?", (pid,))
                    conn.execute("DELETE FROM media WHERE package_id=?", (pid,))
                    conn.execute("DELETE FROM neighbors WHERE package_id=?", (pid,))
                    conn.execute("DELETE FROM annotate_suggest WHERE package_id=?", (pid,))
                    conn.execute("DELETE FROM annotate_images WHERE package_id=?", (pid,))
                    conn.execute("DELETE FROM annotate_meta WHERE package_id=?", (pid,))
                removed_old = None
                if active is not None and active["package_id"] != pid:
                    n = n_work(active["package_id"])
                    conn.execute("UPDATE packages SET active=0 WHERE package_id=?", (active["package_id"],))
                    if n == 0:  # nothing depends on it: drop it and its files
                        conn.execute("DELETE FROM details_seen WHERE package_id=?", (active["package_id"],))
                        conn.execute("DELETE FROM annotate_unlocks WHERE package_id=?", (active["package_id"],))
                        conn.execute("DELETE FROM packages WHERE package_id=?", (active["package_id"],))
                        removed_old = active["package_id"]
                args = (repo.iso(settings.clock()), imported_by, json.dumps(counts, sort_keys=True),
                        json.dumps(data.get("params") or {}, sort_keys=True), str(data.get("built") or ""),
                        data.get("seed") if isinstance(data.get("seed"), int) else None)
                if existing is not None:  # same id: keep the row (decisions reference it), refresh the content
                    conn.execute("UPDATE packages SET imported_at=?, imported_by=?, item_counts_json=?, params_json=?, built=?, seed=?, active=1 WHERE package_id=?", args + (pid,))
                else:
                    conn.execute("INSERT INTO packages(imported_at, imported_by, item_counts_json, params_json, built, seed, package_id, active) VALUES (?,?,?,?,?,?,?,1)", args + (pid,))
                rows = []
                for task, lst in items.items():
                    for it in lst:
                        search = str(it.get("search") or it.get("file") or "").lower() if task == "image" else None
                        rows.append((pid, task, it["id"], json.dumps(it, sort_keys=True), int(bool(it.get("dbl"))), search))
                conn.executemany("INSERT INTO items(package_id, task, item_id, payload_json, dbl, search) VALUES (?,?,?,?,?,?)", rows)
                conn.executemany("INSERT INTO media(package_id, kind, key, path, content_type) VALUES (?,?,?,?,'image/jpeg')",
                                 [(pid, kind, key, "media/%s/%s/%s.jpg" % (pid, MEDIA_DIR[kind], key)) for (kind, key) in wanted])
                if ann is not None:
                    pol = ann["policy"]
                    sug = ann["suggest"]
                    conn.execute("""INSERT INTO annotate_meta(package_id, page_id, policy_text, policy_sha256, policy_line, policy_html,
                                    detections_fingerprint, blind_fingerprint, names_json, groups_fingerprint, suggest_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                                 (pid, ann["page_id"], pol["text"], pol["sha256"], pol["line"], policy_html, ann["detections_fingerprint"],
                                  ann["blind_fingerprint"], json.dumps(ann["names"]), ann["groups_fingerprint"],
                                  json.dumps(sug["meta"], sort_keys=True) if sug else ""))
                    conn.executemany("INSERT INTO annotate_images(package_id, image_id, position, blind, meta_json, model_json, set_name) VALUES (?,?,?,?,?,?,?)",
                                     [(pid, c["id"], c["position"], int(c["blind"]), json.dumps(c["meta"], sort_keys=True), json.dumps(c["faces"], sort_keys=True), c["set"])
                                      for c in ann["images"]])
                    if sug:
                        conn.executemany("INSERT INTO annotate_suggest(package_id, image_id, face_id, payload_json, control, top_score) VALUES (?,?,?,?,?,?)",
                                         [(pid, e["image_id"], fid, json.dumps({"c": e["c"], "file": e["file"], "caption_name": e["caption_name"], "cap": e["cap"], "cap_link": e["cap_link"], "cap_cls": e["cap_cls"]}, sort_keys=True),
                                           int(fid in sug["controls"]), e["scores"][0] if e["scores"] else None) for fid, e in sorted(sug["faces"].items())])
                        counts["suggestions"] = len(sug["faces"])
                        counts["name_read_items"] = sync_caption_label_items(conn, pid)
                        if sug["captions"]:
                            counts["caption_crops"] = len(sug["captions"])
                            counts["caption_faces"] = sum(1 for e in sug["faces"].values() if e["cap"])
                if nb_rows:
                    conn.executemany("INSERT INTO neighbors(package_id, face_id, rank, nb_face_id, image_id, nb_image_id, cos) VALUES (?,?,?,?,?,?,?)",
                                     [(pid,) + r for r in nb_rows])
                    counts["neighbor_faces"] = len({r[0] for r in nb_rows})
                    counts["neighbor_links"] = len(nb_rows)
                repo.audit(conn, settings.clock, imported_by, "package_import", {"package_id": pid, "counts": counts, "force": bool(force),
                                                                                   "replaced_active": removed_old or (active["package_id"] if active else None)})
                if final.exists():
                    old_dir = media_root / (".old-" + secrets.token_hex(6))
                    os.replace(final, old_dir)
                os.replace(stage, final)
                placed = True
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True)
            if placed:
                shutil.rmtree(final, ignore_errors=True)
            if old_dir is not None and old_dir.exists():
                os.replace(old_dir, final)
                old_dir = None
            raise
        if old_dir is not None:
            shutil.rmtree(old_dir, ignore_errors=True)
        if removed_old:
            shutil.rmtree(media_root / removed_old, ignore_errors=True)
    finally:
        conn.close()
    return {"package_id": pid, "counts": counts, "captions": sum(1 for k, _ in wanted if k == "caption"), "thumbs": sum(1 for k, _ in wanted if k == "thumb"), "crops": sum(1 for k, _ in wanted if k == "crop"),
            "display": sum(1 for k, _ in wanted if k == "display"), "unreferenced_media_ignored": unreferenced, "unpacked_bytes": budget.used}
