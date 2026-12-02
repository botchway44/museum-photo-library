"""Private bundle: the cleaned-up names and the people's decisions as ONE zip of text/data files, for the project team only.

Never automatic, never committed (var/ and data/private/ are git-ignored). It holds NO museum photographs: only text/data files. The review
package (optional, --with-package) is the one exception to "no pictures": it carries small thumbnails of the photographs, so adding it is an
explicit, separately confirmed choice.

  export: scripts/export_private_bundle.py      import: scripts/import_private_bundle.py      docs/SHARING.md
"""
from __future__ import annotations

import hashlib
import json
import time
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
FORMAT = "museum-private-bundle-v1"
LABEL = "PRIVATE: museum data, share only with the project team over a private channel, never GitHub"
MANIFEST_NAME = "MANIFEST.json"
README_NAME = "READ_ME_PRIVATE.txt"
PREFIX = "files/"

# Name clean-up: everything the judge and the curator produced, except logs, scratch folders and the large HTML validator page.
NC_DIR = "data/private/name_cleanup"
NC_SKIP_NAMES = {"validate_names.html", "people_leads_clean.config.json"}
NC_ALLOWED_SUFFIX = {".csv", ".json", ".md", ".psv", ".py"}
# Single decision / reading files that cannot be regenerated without people or an LLM (or only with a Mac's Vision OCR).
DECISION_FILES = [
    "data/private/dup_decisions.csv",
    "data/private/person_aliases.csv",
    "data/private/person_aliases_confirmed.csv",
    "data/private/person_aliases_rejected.csv",
    "data/private/pilot_v1_frozen.csv",
    "data/private/blind_subset.csv",
    "data/private/caption_leads.csv",
    "data/private/caption_names.csv",
]
FORBIDDEN_SUFFIX = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp", ".gif", ".heic", ".sqlite", ".sqlite3", ".db", ".onnx", ".npy", ".pt", ".pth", ".env"}
MAX_FILE_BYTES = 64 * 1024 * 1024
ALLOWED_DEST_PREFIX = ("data/private/",)


class BundleError(Exception):
    pass


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_rel(rel: str) -> str:
    """A bundle path must be relative, forward-slash, with no '..'. Returns it normalised or raises."""
    p = PurePosixPath(rel)
    if p.is_absolute() or ".." in p.parts or "\\" in rel or rel.startswith("/") or not rel or "\x00" in rel:
        raise BundleError("unsafe path in bundle: %r" % rel)
    return str(p)


def dest_allowed(rel: str) -> bool:
    return rel.startswith(ALLOWED_DEST_PREFIX) or (rel.startswith("var/outputs/") and rel.count("/") == 2 and rel.endswith(".zip"))


def collect_decision_files(root: Path = ROOT) -> list:
    """Relative paths (posix) of the text/data files that belong in a bundle and exist under root."""
    found = []
    nc = root / NC_DIR
    if nc.is_dir():
        for p in sorted(nc.rglob("*")):
            if not p.is_file() or "__pycache__" in p.parts:
                continue
            if p.name in NC_SKIP_NAMES or p.suffix.lower() not in NC_ALLOWED_SUFFIX:
                continue
            found.append(p.relative_to(root).as_posix())
    for rel in DECISION_FILES:
        if (root / rel).is_file():
            found.append(rel)
    return found


def build_bundle(out: Path, root: Path = ROOT, package: Path | None = None, now: float | None = None) -> dict:
    """Write the bundle zip. Returns the manifest dict. Refuses an existing output file and any image/database/model-like file."""
    out = Path(out)
    if out.exists():
        raise BundleError("%s already exists; choose another name (nothing is overwritten)" % out)
    files = [(rel, root / rel, "decisions") for rel in collect_decision_files(root)]
    if package is not None:
        package = Path(package)
        if not package.is_file() or package.suffix.lower() != ".zip":
            raise BundleError("--package must be an existing .zip file: %s" % package)
        files.append(("var/outputs/" + package.name, package, "package"))
    if not any(k == "decisions" for _, _, k in files):
        raise BundleError("nothing to export: %s is missing or empty" % (root / NC_DIR))
    entries = []
    for rel, p, kind in files:
        if p.suffix.lower() in FORBIDDEN_SUFFIX or (kind == "decisions" and p.stat().st_size > MAX_FILE_BYTES):
            raise BundleError("refusing %s (image, database, model or too large)" % rel)
        entries.append(dict(path=rel, sha256=sha256_file(p), bytes=p.stat().st_size, kind=kind))
    manifest = dict(format=FORMAT, label=LABEL, created_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now if now is not None else time.time())),
                    contains_photo_thumbnails=package is not None, files=entries)
    readme = (LABEL + "\n\nThis zip holds cleaned-up names, the judge's and the curators' decisions, and (only if the manifest says\n"
              "contains_photo_thumbnails: true) a review package with small thumbnails of museum photographs.\n"
              "It holds no original photographs. It is for the project team only. Do not post it, commit it or put it in a shared drive.\n"
              "Unpack it with:  python scripts/import_private_bundle.py <this file>\nSee docs/SHARING.md.\n")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".part")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(MANIFEST_NAME, json.dumps(manifest, indent=2, sort_keys=True))
            z.writestr(README_NAME, readme)
            for e, (rel, p, _) in zip(entries, files):
                z.write(p, PREFIX + rel)
        tmp.replace(out)
    finally:
        if tmp.exists():
            tmp.unlink()
    return manifest


def read_manifest(z: zipfile.ZipFile) -> dict:
    try:
        m = json.loads(z.read(MANIFEST_NAME))
    except KeyError:
        raise BundleError("not a private bundle: %s is missing" % MANIFEST_NAME)
    except ValueError:
        raise BundleError("%s is not valid JSON" % MANIFEST_NAME)
    if m.get("format") != FORMAT:
        raise BundleError("unknown bundle format %r (expected %s)" % (m.get("format"), FORMAT))
    return m


def verify_bundle(path: Path) -> dict:
    """Check every file against the manifest (hash, size, no extras, safe names, allowed destinations). Returns the manifest."""
    path = Path(path)
    if not path.is_file():
        raise BundleError("no such file: %s" % path)
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise BundleError("%s is not a zip file" % path)
    with z:
        m = read_manifest(z)
        listed = {}
        for e in m.get("files", []):
            rel = safe_rel(e["path"])
            if not dest_allowed(rel):
                raise BundleError("bundle wants to write outside data/private/ (and var/outputs/*.zip): %s" % rel)
            if Path(rel).suffix.lower() in FORBIDDEN_SUFFIX and e.get("kind") != "package":
                raise BundleError("bundle holds a forbidden file type: %s" % rel)
            listed[PREFIX + rel] = e
        names = set(z.namelist())
        extra = sorted(n for n in names if n not in listed and n not in (MANIFEST_NAME, README_NAME) and not n.endswith("/"))
        if extra:
            raise BundleError("files in the zip that the manifest does not list: %s" % ", ".join(extra[:5]))
        for n, e in listed.items():
            if n not in names:
                raise BundleError("listed but missing in the zip: %s" % e["path"])
            h = hashlib.sha256()
            size = 0
            with z.open(n) as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
                    size += len(chunk)
            if h.hexdigest() != e["sha256"] or size != e["bytes"]:
                raise BundleError("hash mismatch (damaged or changed): %s" % e["path"])
    return m


def import_bundle(path: Path, root: Path = ROOT, force: bool = False, with_package: bool = True, now: float | None = None) -> dict:
    """Verify, then unpack into root/data/private (and the package zip into root/var/outputs).
    Refuses if any target exists unless force; with force the old file is MOVED to data/private/_replaced_by_import_<time>/, not deleted.
    Returns {'written': [...], 'moved': [...], 'skipped': [...]}."""
    m = verify_bundle(path)
    entries = [e for e in m["files"] if with_package or e.get("kind") != "package"]
    skipped = [e["path"] for e in m["files"] if e not in entries]
    conflicts = [e["path"] for e in entries if (root / safe_rel(e["path"])).exists()]
    if conflicts and not force:
        raise BundleError("refusing to overwrite %d existing file(s), for example %s. Nothing was written. Use --force to replace them "
                          "(the old versions are moved aside, not deleted)." % (len(conflicts), ", ".join(conflicts[:3])))
    moved = []
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(now if now is not None else time.time()))
    aside = root / "data" / "private" / ("_replaced_by_import_" + stamp)
    written = []
    with zipfile.ZipFile(path) as z:
        for e in entries:
            rel = safe_rel(e["path"])
            target = root / rel
            if target.exists():
                dest = aside / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                target.replace(dest)
                moved.append(rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.with_name(target.name + ".part")
            with z.open(PREFIX + rel) as src, open(part, "wb") as dst:
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk:
                        break
                    dst.write(chunk)
            if sha256_file(part) != e["sha256"]:
                part.unlink()
                raise BundleError("hash mismatch while writing %s" % rel)
            part.replace(target)
            written.append(rel)
    return dict(written=written, moved=moved, skipped=skipped, manifest=m)
