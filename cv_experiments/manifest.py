"""Manifest builder (task A1): one row per distinct sha256 of the collection.

Pure functions; originals are only read. Name leads are filename-derived hints,
never ground truth.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path

from PIL import Image

IMAGE_EXTS = {".tif", ".tiff", ".jpg", ".jpeg", ".png", ".bmp", ".webp"}
IGNORED_NAMES = {"thumbs.db", ".ds_store"}
CATEGORY_DIRS = {
    "identified people": "identified",
    "unidentified people": "unidentified",
    "named family albums": "album",
}
COLUMNS = ["image_id", "sha256", "path", "aliases", "category", "album", "width",
           "height", "format", "frames", "name_lead", "name_lead_uncertain"]

_RES_SUFFIX = re.compile(r"\s*\(\d+\s*x\s*\d+\)\s*$", re.I)
_ALBUM_PREFIX = re.compile(r"^Album_\d+_[A-Za-z]_\d+[_\s-]*")
_ACCESSION_TOKEN = re.compile(r"^(?:\(+\d+\)+|\d[\w.]*|[A-Za-z]{1,4}[._]\d[\w.]*|[A-Za-z]{1,2}\d[\w.]*)$")
_UNCERTAIN = re.compile(r"possibly|maybe|\?", re.I)


def is_image_name(name: str) -> bool:
    low = name.lower()
    if low in IGNORED_NAMES or name.startswith("._"):
        return False
    return Path(name).suffix.lower() in IMAGE_EXTS


def scan(root, base=None):
    """Sorted list of (relative_path_str, category, album) for image files under root.

    Paths are relative to `base` (default: root's parent). Files outside the three
    known top-level folders, and hidden/AppleDouble/Thumbs.db files, are skipped.
    """
    root = Path(root)
    base = Path(base) if base is not None else root.parent
    out = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or not is_image_name(p.name):
            continue
        parts = p.relative_to(root).parts
        if len(parts) < 2:
            continue
        category = CATEGORY_DIRS.get(parts[0].lower())
        if category is None:
            continue
        album = parts[1] if category == "album" and len(parts) > 2 else ""
        out.append((p.relative_to(base).as_posix(), category, album))
    return sorted(out)


def parse_name_lead(filename: str):
    """Return (name_lead, uncertain) from a filename. A lead is NOT ground truth."""
    stem = unicodedata.normalize("NFC", Path(filename).stem)
    stem = _RES_SUFFIX.sub("", stem).strip()
    m = _ALBUM_PREFIX.match(stem)
    if m:
        stem = stem[m.end():]
        if " " not in stem:  # e.g. "MaryBryant"
            stem = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", stem)
    tokens = stem.split() if " " in stem else stem.split("_")
    # Leading accession ids such as "1965.401", "1978.M.d.52 (573)", "KFL.1.23", "65_401".
    while tokens and _ACCESSION_TOKEN.match(tokens[0]):
        tokens.pop(0)
    lead = " ".join(tokens).strip(" -_,;")
    lead = _RES_SUFFIX.sub("", lead).strip()
    uncertain = 1 if (not lead or _UNCERTAIN.search(lead) or _UNCERTAIN.search(stem)) else 0
    return lead, uncertain


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def image_info(path):
    """(width, height, format, frames) of the EXIF-oriented first frame; ('', '', '', '') if undecodable."""
    Image.MAX_IMAGE_PIXELS = None
    try:
        with Image.open(path) as im:
            fmt = im.format or ""
            frames = getattr(im, "n_frames", 1)
            im.load()
            w, h = im.size
            try:
                orientation = im.getexif().get(0x0112, 1)
            except Exception:
                orientation = 1
            if orientation in (5, 6, 7, 8):
                w, h = h, w
            return w, h, fmt, frames
    except Exception:
        return "", "", "", ""


def build(root, base=None, progress=None):
    """Return (rows, errors). One row per distinct sha256, sorted by path."""
    base = Path(base) if base is not None else Path(root).parent
    groups = {}
    for rel, category, album in scan(root, base):
        groups.setdefault(sha256_file(base / rel), []).append((rel, category, album))
    rows, errors = [], []
    for sha, items in groups.items():
        items.sort()
        rel, category, album = items[0]
        w, h, fmt, frames = image_info(base / rel)
        if fmt == "":
            errors.append(rel)
        lead, unc = ("", 0)
        if category == "identified":
            lead, unc = parse_name_lead(Path(rel).name)
            if not lead:
                unc = 1
        rows.append({
            "image_id": sha[:16], "sha256": sha, "path": rel,
            "aliases": json.dumps([i[0] for i in items], ensure_ascii=False),
            "category": category, "album": album, "width": w, "height": h,
            "format": fmt, "frames": frames, "name_lead": lead,
            "name_lead_uncertain": unc,
        })
        if progress:
            progress(len(rows))
    rows.sort(key=lambda r: r["path"])
    return rows, errors
