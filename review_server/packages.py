"""Package import from the folder / zip written by scripts/build_review_package.py.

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
import zipfile
from pathlib import Path, PurePosixPath

from cv_experiments import annotate as ANN
from review_server import db, policy_page, repo, tasks

FORMAT = "museum-review-data-v1"
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
PKG_RE = re.compile(r"^[A-Za-z0-9]{6,40}$")
MEDIA_RE = re.compile(r"^(thumbs|crops|annotate/images)/([A-Za-z0-9][A-Za-z0-9_.-]{0,63})\.jpg$", re.I)
MEDIA_KIND = {"thumbs": "thumb", "crops": "crop", "annotate/images": "display"}
MEDIA_DIR = {"thumb": "thumbs", "crop": "crops", "display": "display"}  # directory under media/<package_id>/
ANNOTATE_FILE = "annotate/annotate.json"
ANNOTATE_FORMAT = "museum-annotate-v1"
ANNOTATE_FILE_RE = re.compile(r"^annotate/images/([A-Za-z0-9][A-Za-z0-9_.-]{0,63})\.jpg$")
MAX_ANNOTATE_JSON = 8 * 1024 * 1024
MAX_DATA_JSON = 64 * 1024 * 1024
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


class _Source:
    """Yields (relative name, bytes) for allowed members; enforces limits while reading."""

    def __init__(self, path, max_total):
        self.path = Path(path)
        self.max_total = max_total
        self.total = 0

    def _take(self, fh, limit):
        data = fh.read(limit + 1)
        if len(data) > limit:
            raise PackageError("too_large", "A file in the package is too large.")
        self.total += len(data)
        if self.total > self.max_total:
            raise PackageError("too_large", "The package is too large.")
        return data

    def members(self):
        if self.path.is_dir():
            yield from self._dir()
        elif self.path.is_file() and zipfile.is_zipfile(self.path):
            yield from self._zip()
        else:
            raise PackageError("bad_source", "Source must be a package folder or a zip file.")

    def _dir(self):
        root = self.path
        top = [e for e in os.scandir(root)]
        base = root
        if not any(e.name == "data.json" for e in top):  # a folder holding one package folder
            subs = [e for e in top if e.is_dir(follow_symlinks=False) and (Path(e.path) / "data.json").is_file()]
            if len(subs) != 1:
                raise PackageError("bad_source", "data.json not found.")
            base = Path(subs[0].path)
        for rel in ("data.json",):
            p = base / rel
            if not p.is_file() or p.is_symlink():
                raise PackageError("bad_source", "data.json not found.")
            with open(p, "rb") as fh:
                yield rel, self._take(fh, MAX_DATA_JSON)
        ann = base / "annotate"
        if ann.is_dir() and not ann.is_symlink():
            p = ann / "annotate.json"
            if p.is_file() and not p.is_symlink():
                with open(p, "rb") as fh:
                    yield ANNOTATE_FILE, self._take(fh, MAX_ANNOTATE_JSON)
        for sub in ("thumbs", "crops", "annotate/images"):
            d = base / sub
            if not d.is_dir() or d.is_symlink() or (sub.startswith("annotate/") and ann.is_symlink()):
                continue
            for e in sorted(os.scandir(d), key=lambda e: e.name):
                rel = sub + "/" + e.name
                if e.is_symlink() or not e.is_file(follow_symlinks=False) or not MEDIA_RE.match(rel):
                    continue
                with open(e.path, "rb") as fh:
                    yield rel, self._take(fh, MAX_MEDIA_FILE)

    def _zip(self):
        with zipfile.ZipFile(self.path) as z:
            infos = z.infolist()
            if len(infos) > MAX_ENTRIES:
                raise PackageError("too_large", "Too many files in the archive.")
            for zi in infos:
                _check_name(zi.filename)  # every entry, including ignored ones
            names = [zi.filename for zi in infos if not zi.is_dir()]
            if "data.json" in names:
                prefix = ""
            else:
                tops = {n.split("/", 1)[0] for n in names if "/" in n}
                cands = [t for t in tops if t + "/data.json" in names]
                if len(cands) != 1:
                    raise PackageError("bad_source", "data.json not found.")
                prefix = cands[0] + "/"
            for zi in infos:
                if zi.is_dir() or not zi.filename.startswith(prefix):
                    continue
                mode = zi.external_attr >> 16
                if mode and stat.S_ISLNK(mode):
                    continue
                rel = zi.filename[len(prefix):]
                if rel == "data.json":
                    limit = MAX_DATA_JSON
                elif rel == ANNOTATE_FILE:
                    limit = MAX_ANNOTATE_JSON
                elif MEDIA_RE.match(rel):
                    limit = MAX_MEDIA_FILE
                else:
                    continue
                if zi.file_size > limit:
                    raise PackageError("too_large", "A file in the package is too large.")
                with z.open(zi) as fh:
                    yield rel, self._take(fh, limit)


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


def _check_references(items, thumbs, crops):
    missing = []
    for p in items["pair"]:
        missing += [k for k in (p["ia"], p["ib"]) if k not in thumbs] + [k for k in (p["fa"], p["fb"]) if k not in crops]
    missing += [x["id"] for x in items["label"] if x["id"] not in thumbs]
    for x in items["dup"]:
        missing += [k for k in (x["a"], x["b"]) if k not in thumbs]
    for x in items["alias"]:
        missing += [k for k in list(x["ia"]) + list(x["ib"]) if k not in thumbs]
    missing += [x["id"] for x in items["image"] if x["id"] not in thumbs]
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
        clean.append({"id": iid, "position": pos, "blind": im["blind"], "faces": faces,
                      "meta": {"id": iid, "category": _text(im.get("category", ""), "category", 40), "album": _text(im.get("album", ""), "album", 200),
                               "w": dims["w"], "h": dims["h"], "dw": dims["dw"], "dh": dims["dh"], "scale": scale}})
    blind_ids = sorted(c["id"] for c in clean if c["blind"])
    det_fp = _hex64(sec.get("detections_fingerprint"), "detections fingerprint")
    if ANN.fingerprint_from_metas([{"id": c["id"], "faces": c["faces"]} for c in clean]) != det_fp:
        raise PackageError("bad_package", "annotate: detections fingerprint does not match the model boxes.")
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
           "detections_fingerprint": det_fp, "blind_fingerprint": bfp, "names": names, "blind_ids": set(blind_ids)}
    return out, policy_page.render_page(text, sha)


def import_package(settings, source, imported_by, force=False):
    """Returns a summary dict. Raises PackageError."""
    data_dir = Path(settings.data_dir)
    src = _Source(source, settings.max_package_bytes * 4)
    data, media, annotate_raw = None, {}, None
    for rel, blob in src.members():
        if rel == "data.json":
            try:
                data = json.loads(blob.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise PackageError("bad_package", "data.json is not valid JSON.")
        elif rel == ANNOTATE_FILE:
            try:
                annotate_raw = json.loads(blob.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise PackageError("bad_package", "annotate.json is not valid JSON.")
        else:
            if blob[:3] != b"\xff\xd8\xff":
                raise PackageError("bad_package", "A photo is not a JPEG.")
            m = MEDIA_RE.match(rel)
            media[(MEDIA_KIND[m.group(1).lower()], m.group(2))] = blob
    if data is None:
        raise PackageError("bad_source", "data.json not found.")
    pid, items = _validate_data(data)
    thumbs = {k for kind, k in media if kind == "thumb"}
    crops = {k for kind, k in media if kind == "crop"}
    displays = {k for kind, k in media if kind == "display"}
    _check_references(items, thumbs, crops)
    ann = policy_html = None
    if annotate_raw is not None:
        ann, policy_html = _validate_annotate(annotate_raw)
        ids = {c["id"] for c in ann["images"]}
        if displays != ids:
            raise PackageError("bad_package", "annotate: display images do not match the image list (%d files for %d images)." % (len(displays), len(ids)))
        _check_blind_not_in_tasks(items, ann["blind_ids"])
    elif displays:
        raise PackageError("bad_package", "annotate display images without annotate.json.")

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
            for (kind, key), blob in media.items():
                (stage / MEDIA_DIR[kind] / (key + ".jpg")).write_bytes(blob)
            with db.tx(conn):
                counts = {t: len(v) for t, v in items.items()}
                if ann is not None:
                    counts["annotate"] = len(ann["images"])
                if existing is not None:
                    conn.execute("DELETE FROM items WHERE package_id=?", (pid,))
                    conn.execute("DELETE FROM media WHERE package_id=?", (pid,))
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
                                 [(pid, kind, key, "media/%s/%s/%s.jpg" % (pid, MEDIA_DIR[kind], key)) for (kind, key) in sorted(media)])
                if ann is not None:
                    pol = ann["policy"]
                    conn.execute("""INSERT INTO annotate_meta(package_id, page_id, policy_text, policy_sha256, policy_line, policy_html,
                                    detections_fingerprint, blind_fingerprint, names_json) VALUES (?,?,?,?,?,?,?,?,?)""",
                                 (pid, ann["page_id"], pol["text"], pol["sha256"], pol["line"], policy_html, ann["detections_fingerprint"],
                                  ann["blind_fingerprint"], json.dumps(ann["names"])))
                    conn.executemany("INSERT INTO annotate_images(package_id, image_id, position, blind, meta_json, model_json) VALUES (?,?,?,?,?,?)",
                                     [(pid, c["id"], c["position"], int(c["blind"]), json.dumps(c["meta"], sort_keys=True), json.dumps(c["faces"], sort_keys=True))
                                      for c in ann["images"]])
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
    return {"package_id": pid, "counts": counts, "thumbs": len(thumbs), "crops": len(crops), "display": len(displays)}
