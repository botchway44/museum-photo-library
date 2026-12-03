"""Display names for album folders. The raw folder name stays the ID everywhere (filters, URLs, data); only the label shown to people changes.

Automatic fix: whitespace collapsed and trimmed (the 'Bryant  Wormwood ...' folder has a double space). Optional curator mapping
review_server/data/album_display_names.json {raw folder name: display name}; a mapping entry wins over the automatic fix. An entry may also be
an object {"label": ..., "meta": [{"type": ..., "text": ...}]}. Nothing else is guessed: no spelling fixes; a trailing number leaves the label only through the mapping file and is always kept in `album_meta`.
Metadata (`album_meta`, [{type, text}]) is derived from the raw name and never lost when a label is shortened: a trailing 4-digit number from
1700 to 2030 is a `year`; any other trailing number is a `folder_code`. The shipped mapping file takes that number out of the label of three folders
(the number stays in `album_meta` and in search); the raw name stays the ID. Proposals live in docs/reference/ALBUM_NAMES.md and are applied only by editing the JSON file.
The raw name is kept as secondary text and as a search term."""
from __future__ import annotations

import json
import re
from pathlib import Path

MAPPING_PATH = Path(__file__).resolve().parent / "data" / "album_display_names.json"
_cache: dict = {}


def clean(raw: str) -> str:
    return " ".join(str(raw or "").split())


def _load(path=None):
    p = Path(path) if path else MAPPING_PATH
    key = str(p)
    try:
        mt = p.stat().st_mtime
    except OSError:
        return {}, {}
    if _cache.get(key, (None,))[0] != mt:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        labels, metas = {}, {}
        for k, v in (d.items() if isinstance(d, dict) else []):
            if isinstance(v, str) and clean(v):
                labels[str(k)] = clean(v)
            elif isinstance(v, dict):
                if isinstance(v.get("label"), str) and clean(v["label"]):
                    labels[str(k)] = clean(v["label"])
                ms = [_meta_item(i) for i in (v.get("meta") or []) if isinstance(i, dict)]
                if any(ms):
                    metas[str(k)] = [m for m in ms if m]
        _cache[key] = (mt, labels, metas)
    return _cache[key][1], _cache[key][2]


def _meta_item(i):
    t, x = str(i.get("type") or ""), clean(i.get("text"))
    return {"type": t if t in ("year", "folder_code", "catalog_id", "other") else "other", "text": x} if x else None


def load_mapping(path=None) -> dict:
    return _load(path)[0]


def album_label(raw: str, mapping=None) -> str:
    """Display name of an album folder ('' for no album)."""
    if not raw:
        return ""
    m = load_mapping() if mapping is None else mapping
    return clean(m.get(raw) or "") or clean(raw)


_TRAILING_NUMBER = re.compile(r"(?:^|\s)(\d+)$")
TRAILING_NUMBER = re.compile(r"\s+\d+\s*$")           # the number (and the space before it) that is moved out of a label


def derive_meta(raw: str) -> list:
    """Metadata read from the raw folder name: [{type: year|folder_code, text}] ([] when there is no trailing number)."""
    m = _TRAILING_NUMBER.search(clean(raw))
    if not m:
        return []
    n = m.group(1)
    if len(n) == 4 and 1700 <= int(n) <= 2030:
        return [{"type": "year", "text": n}]
    return [{"type": "folder_code", "text": n}]


def album_meta(raw: str, metas=None) -> list:
    """Metadata of an album folder: derived from the raw name plus any curator entries. Independent of the label, so a shorter label
    still shows the code."""
    if not raw:
        return []
    extra = (_load()[1] if metas is None else metas).get(raw, [])
    out = derive_meta(raw)
    return out + [m for m in extra if m not in out]


def meta_field(meta, key="album_meta") -> dict:
    """{key: meta} only when there is something to show, so payloads of folders without a code or year stay as they were. Use as **meta_field(...)."""
    return {key: meta} if meta else {}


def metas_field(metas, key="album_metas") -> dict:
    return {key: metas} if any(metas) else {}
