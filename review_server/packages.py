"""Package import from the folder / zip written by scripts/build_review_package.py.

Only data.json item payloads, thumbs/*.jpg and crops/*.jpg are read; everything else in the source (index.html,
data.js, README, ...) is ignored. Names are validated against strict patterns, zip entries with '..', absolute
paths, backslashes or drive letters reject the whole archive, sizes are capped while streaming, the database
change is one transaction and media are staged then renamed into place."""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import stat
import zipfile
from pathlib import Path, PurePosixPath

from review_server import db, repo, tasks

FORMAT = "museum-review-data-v1"
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
PKG_RE = re.compile(r"^[A-Za-z0-9]{6,40}$")
MEDIA_RE = re.compile(r"^(thumbs|crops)/([A-Za-z0-9][A-Za-z0-9_.-]{0,63})\.jpg$", re.I)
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
        for sub in ("thumbs", "crops"):
            d = base / sub
            if not d.is_dir() or d.is_symlink():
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


def import_package(settings, source, imported_by, force=False):
    """Returns a summary dict. Raises PackageError."""
    data_dir = Path(settings.data_dir)
    src = _Source(source, settings.max_package_bytes * 4)
    data, media = None, {}
    for rel, blob in src.members():
        if rel == "data.json":
            try:
                data = json.loads(blob.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise PackageError("bad_package", "data.json is not valid JSON.")
        else:
            if blob[:3] != b"\xff\xd8\xff":
                raise PackageError("bad_package", "A photo is not a JPEG.")
            m = MEDIA_RE.match(rel)
            media[(("thumb" if m.group(1).lower() == "thumbs" else "crop"), m.group(2))] = blob
    if data is None:
        raise PackageError("bad_source", "data.json not found.")
    pid, items = _validate_data(data)
    thumbs = {k for kind, k in media if kind == "thumb"}
    crops = {k for kind, k in media if kind == "crop"}
    _check_references(items, thumbs, crops)

    media_root = data_dir / "media"
    media_root.mkdir(parents=True, exist_ok=True)
    stage = media_root / (".staging-" + secrets.token_hex(6))
    final = media_root / pid
    old_dir = None
    placed = False
    conn = db.connect(data_dir / "review.sqlite3")
    try:
        existing = conn.execute("SELECT * FROM packages WHERE package_id=?", (pid,)).fetchone()
        active = repo.active_package(conn)
        if existing is not None and not force:
            raise PackageError("already_imported", "This package is already imported (use force to replace it).", 409)
        if active is not None and active["package_id"] != pid and not force:
            n = conn.execute("SELECT COUNT(*) AS n FROM decisions WHERE package_id=?", (active["package_id"],)).fetchone()["n"]
            if n:
                raise PackageError("has_decisions", "The active package has %d decisions; refusing to replace it without force." % n, 409)
        for kind, folder in (("thumb", "thumbs"), ("crop", "crops")):
            (stage / folder).mkdir(parents=True)
        try:
            for (kind, key), blob in media.items():
                (stage / ("thumbs" if kind == "thumb" else "crops") / (key + ".jpg")).write_bytes(blob)
            with db.tx(conn):
                counts = {t: len(v) for t, v in items.items()}
                if existing is not None:
                    conn.execute("DELETE FROM items WHERE package_id=?", (pid,))
                    conn.execute("DELETE FROM media WHERE package_id=?", (pid,))
                removed_old = None
                if active is not None and active["package_id"] != pid:
                    n = conn.execute("SELECT COUNT(*) AS n FROM decisions WHERE package_id=?", (active["package_id"],)).fetchone()["n"]
                    n2 = conn.execute("SELECT COUNT(*) AS n FROM comments WHERE package_id=?", (active["package_id"],)).fetchone()["n"]
                    conn.execute("UPDATE packages SET active=0 WHERE package_id=?", (active["package_id"],))
                    if n == 0 and n2 == 0:  # nothing depends on it: drop it and its files
                        conn.execute("DELETE FROM details_seen WHERE package_id=?", (active["package_id"],))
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
                                 [(pid, kind, key, "media/%s/%s/%s.jpg" % (pid, "thumbs" if kind == "thumb" else "crops", key)) for (kind, key) in sorted(media)])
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
    return {"package_id": pid, "counts": counts, "thumbs": len(thumbs), "crops": len(crops)}
