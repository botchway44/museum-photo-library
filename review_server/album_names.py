"""Display names for album folders. The raw folder name stays the ID everywhere (filters, URLs, data); only the label shown to people changes.

Automatic fix: whitespace collapsed and trimmed (the 'Bryant  Wormwood ...' folder has a double space). Optional curator mapping
review_server/data/album_display_names.json {raw folder name: display name}; a mapping entry wins over the automatic fix. Nothing else is
guessed: no spelling fixes, no dropped numbers. Proposals live in docs/ALBUM_NAMES.md and are applied only by editing the JSON file.
The raw name is kept as secondary text and as a search term."""
from __future__ import annotations

import json
from pathlib import Path

MAPPING_PATH = Path(__file__).resolve().parent / "data" / "album_display_names.json"
_cache: dict = {}


def clean(raw: str) -> str:
    return " ".join(str(raw or "").split())


def load_mapping(path=None) -> dict:
    p = Path(path) if path else MAPPING_PATH
    key = str(p)
    try:
        mt = p.stat().st_mtime
    except OSError:
        return {}
    if _cache.get(key, (None,))[0] != mt:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        m = {str(k): clean(v) for k, v in d.items() if isinstance(d, dict) and isinstance(v, str) and clean(v)} if isinstance(d, dict) else {}
        _cache[key] = (mt, m)
    return _cache[key][1]


def album_label(raw: str, mapping=None) -> str:
    """Display name of an album folder ('' for no album)."""
    if not raw:
        return ""
    m = load_mapping() if mapping is None else mapping
    return clean(m.get(raw) or "") or clean(raw)
