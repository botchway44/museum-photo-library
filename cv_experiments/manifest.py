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
           "height", "format", "frames", "name_lead", "name_lead_uncertain", "name_lead_note"]
# Albums whose filenames carry person names (user decision, L4). Every other album has scanner
# names ('image00001', 'Dudley Family album (9)') and gets no lead. Weak labels, never ground truth.
# Titcomb Family: only 3 of 33 files carry names (001 Joseph and Mary, 004 Joseph, 005 Mary Wise); the
# other 30 are '002'/'image00001' scanner names, for which parse_album_lead yields no lead (tested).
ALBUM_NAME_LEAD_ALBUMS = {"Lord Thompson Hacket Warren", "Lord Family 5465", "Titcomb Family"}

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


KIN_TERMS = {"aunt", "auntie", "uncle", "grampa", "grandma", "grandpa", "grandmother", "grandfather",
             "mother", "father", "cousin"}
_ALBUM_FLAGS = {"maybe", "possibly", "probably", "?"}
_NOT_PERSON_WORDS = {"church", "parish", "unitarian", "house", "school", "hall", "street", "store", "building"}
_NOT_PERSON_PREFIX = (("unknown",), ("old", "gray"), ("old", "grey"))


def parse_album_lead(filename: str):
    """Return (name_lead, uncertain, note) for a file of a named family album. NOT ground truth.

    Reuses parse_name_lead cleaning, then: generic scanner names (duplicates.normalise_stem == ''
    or the word 'album') -> empty; 'unknown...', 'old gray', place words -> empty (note says why);
    maybe/possibly/? removed and uncertain=1; leading kin term (Aunt, Uncle, Grampa...) removed and
    recorded as note 'kin:Aunt'; trailing digit tokens ('Nathaniel Thompson 2') removed, note 'number:2'.
    """
    from cv_experiments.duplicates import normalise_stem
    if not normalise_stem(filename):
        return "", 0, ""
    lead, _ = parse_name_lead(filename)
    toks = lead.replace("?", " ? ").split()
    low = [t.lower().strip(".,") for t in toks]
    if not toks or "album" in low:
        return "", 0, ""
    for pre in _NOT_PERSON_PREFIX:
        if tuple(low[:len(pre)]) == pre:
            return "", 0, "not_a_name:" + " ".join(pre)
    if any(t in _NOT_PERSON_WORDS for t in low):
        return "", 0, "not_a_name:place_or_object"
    notes, unc = [], 0
    keep = [(t, l) for t, l in zip(toks, low) if l not in _ALBUM_FLAGS]
    if len(keep) != len(toks):
        unc = 1
        notes.append("maybe")
    toks = [t for t, _ in keep]
    nums = []
    while toks and re.fullmatch(r"\(?\d+\)?", toks[-1]):
        nums.append(toks.pop().strip("()"))
    if nums:
        notes.append("number:" + ",".join(reversed(nums)))
    if toks and toks[0].lower().strip(".,") in KIN_TERMS:
        notes.insert(0, "kin:" + toks.pop(0))
        if not toks:
            return "", 0, "kin_only"
    return " ".join(toks), unc, ";".join(notes)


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
        lead, unc, note = "", 0, ""
        if category == "identified":
            lead, unc = parse_name_lead(Path(rel).name)
            if not lead:
                unc = 1
        elif category == "album" and album in ALBUM_NAME_LEAD_ALBUMS:
            lead, unc, note = parse_album_lead(Path(rel).name)
        rows.append({
            "image_id": sha[:16], "sha256": sha, "path": rel,
            "aliases": json.dumps([i[0] for i in items], ensure_ascii=False),
            "category": category, "album": album, "width": w, "height": h,
            "format": fmt, "frames": frames, "name_lead": lead,
            "name_lead_uncertain": unc,
            "name_lead_note": note,
        })
        if progress:
            progress(len(rows))
    rows.sort(key=lambda r: r["path"])
    return rows, errors
