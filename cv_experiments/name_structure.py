"""Structured, lossless name records (docs/reference/NAME_CLEANUP.md).

One record per distinct name string: who is named (people[], titles, relations), what the picture shows (event_or_subject), where (place),
dates, catalogue ids, counters, folder codes, a group label and notes. The record supersedes the typed fragments `[{type, text}]` of
cv_experiments/name_cleanup.py (`from_typed_fragments` migrates them). Nothing here changes letters of a name; `coverage_missing` checks that
every word of the raw string is found in some field, so the split is lossless. AI output is a proposal, never ground truth.
"""
from __future__ import annotations

import re

from cv_experiments import name_cleanup as NC

TITLES = {"mr", "mrs", "miss", "ms", "dr", "capt", "captain", "rev", "judge", "col", "prof"}
PERSON_KEYS = ("name", "title", "role_or_relation", "maiden_or_other_name", "position", "uncertain")
DATE_KINDS = ("year", "range", "date")
LIST_FIELDS = ("catalog_ids", "counters", "folder_codes")
FLAG_WORDS = {"possibly", "maybe", "probably"}          # carried by people[].uncertain
CONNECTORS = {"and", "or", "at"}
_DATE = re.compile(r"(?<![\d.])((?:c\.?\s?)?(?:1[7-9]\d\d|20[0-3]\d)(?:\s?-\s?(?:1[7-9]\d\d|20[0-3]\d))?)(?!\d|s)")
_WORD = re.compile(r"[A-Za-z0-9]+")


def person(name="", title="", role="", maiden="", position="", uncertain=False):
    return {"name": name, "title": title, "role_or_relation": role, "maiden_or_other_name": maiden, "position": position, "uncertain": bool(uncertain)}


def date_items(text):
    """Years and ranges exactly as written ('c.1880', '1819-1851') -> [{text, kind}]."""
    out, seen = [], set()
    for m in _DATE.finditer(text or ""):
        t = m.group(1)
        if t not in seen:
            seen.add(t)
            out.append({"text": t, "kind": "range" if "-" in t else "year"})
    return out


def split_title(name):
    """('Mrs. Ann Example') -> ('Mrs.', 'Ann Example'). Up to two leading titles ('Rev. Mr.')."""
    toks = name.split()
    k = 0
    while k < len(toks) and k < 2 and toks[k].lower().strip(".,") in TITLES and len(toks) - k > 1 + (0 if k == 0 else 0):
        k += 1
    if k == len(toks) and k:
        k -= 1                      # 'Dr' alone is a name, not a title
    if k and len(toks) > k:
        return " ".join(toks[:k]), " ".join(toks[k:])
    return "", name


def empty_record(raw):
    return {"raw": raw, "people": [], "is_group": False, "group_label": "", "event_or_subject": "", "place": "", "dates": [],
            "catalog_ids": [], "counters": [], "folder_codes": [], "notes": "", "confidence": "high", "judge_pass": 1}


def default_record(raw, s1, confidence="high", kind=""):
    """The rule-based part: titles, years, catalogue ids, counters and folder codes come from the rules; a plain name is one person."""
    r = empty_record(raw)
    for m in s1.meta:
        if m["type"] == "catalog_id":
            r["catalog_ids"].append(m["text"])
        elif m["type"] == "counter":
            r["counters"].append(m["text"])
        elif m["type"] == "folder_code":
            r["folder_codes"].append(m["text"])
        else:
            r["notes"] = (r["notes"] + "; " if r["notes"] else "") + m["text"]
    name = s1.clean
    r["dates"] = date_items(name)
    if s1.kind_hint != "not_a_name" and name:
        t, n = split_title(name)
        r["people"] = [person(n, t)]
    r["confidence"] = confidence
    r["kind"] = kind
    return r


def merge_override(rec, ov):
    """An override replaces the fields it names (people, event_or_subject, place, group_label, dates, notes, is_group, confidence...)."""
    for k, v in ov.items():
        if k == "dates_add":
            rec["dates"] += [d for d in v if d not in rec["dates"]]
        else:
            rec[k] = v
    return rec


def tokens(text):
    return [t.lower() for t in _WORD.findall(text or "")]


def record_text(rec):
    parts = [rec.get("group_label", ""), rec.get("event_or_subject", ""), rec.get("place", ""), rec.get("notes", "")]
    for p in rec.get("people", []):
        parts += [p.get("name", ""), p.get("title", ""), p.get("role_or_relation", ""), p.get("maiden_or_other_name", ""), p.get("position", "")]
    parts += [d["text"] for d in rec.get("dates", [])] + list(rec.get("catalog_ids", [])) + list(rec.get("counters", [])) + list(rec.get("folder_codes", []))
    return " ".join(parts)


def coverage_missing(raw, rec):
    """Words of the raw string that are in no field of the record (empty list = lossless). 'Possibly' is covered by people[].uncertain,
    'and'/'or' by the structure itself; glued counters ('Ann025') are covered by the counter text."""
    have = set(tokens(record_text(rec)))
    flagged = any(p.get("uncertain") for p in rec.get("people", [])) or "uncertain" in rec.get("notes", "").lower()
    missing = []
    for t in tokens(raw):
        if t in have or t in CONNECTORS:
            continue
        if t in FLAG_WORDS and flagged:
            continue
        if any(t.startswith(h) or t.endswith(h) for h in have if len(h) >= 2 and h.isdigit()):
            continue
        missing.append(t)
    return missing


def validate(rec):
    bad = []
    if rec.get("confidence") not in NC.CONFIDENCE:
        bad.append("confidence")
    for p in rec.get("people", []):
        if set(p) != set(PERSON_KEYS):
            bad.append("person keys")
    for d in rec.get("dates", []):
        if d.get("kind") not in DATE_KINDS or not d.get("text"):
            bad.append("date")
    for k in LIST_FIELDS:
        if not isinstance(rec.get(k), list):
            bad.append(k)
    return bad


def display_name(rec, stage1_clean):
    """The name to show. A single, non-group, non-alternative person: title + name (the extra words live in the record); anything else keeps the
    rule-cleaned string. Never applied for low confidence."""
    ps = rec.get("people", [])
    if rec.get("is_group") or len(ps) != 1 or not ps[0].get("name") or ps[0].get("uncertain") or rec.get("confidence") == "low":
        return stage1_clean
    p = ps[0]
    name = (p["title"] + " " if p["title"] else "") + p["name"]
    return name if len(name.split()) >= 2 else stage1_clean


def to_name_meta(rec):
    """Compact object for the package (`name_meta`): empty fields are left out."""
    out = {}
    for k in ("is_group", "group_label", "event_or_subject", "place", "notes"):
        v = rec.get(k)
        if v:
            out[k] = v
    if rec.get("confidence") in ("medium", "low"):
        out["confidence"] = rec["confidence"]
    ps = []
    for p in rec.get("people", []):
        q = {k: v for k, v in p.items() if v}
        if q:
            ps.append(q)
    if ps:
        out["people"] = ps
    for k in ("dates",) + LIST_FIELDS:
        if rec.get(k):
            out[k] = rec[k]
    if rec.get("variant_of"):
        out["variant_of"] = rec["variant_of"]
    return out


def from_typed_fragments(items):
    """Migration of the earlier `name_meta` ([{type, text}]) to the structured object (same information)."""
    out = {}
    for m in items or []:
        t, x = m.get("type"), m.get("text")
        if not x:
            continue
        if t == "catalog_id":
            out.setdefault("catalog_ids", []).append(x)
        elif t == "counter":
            out.setdefault("counters", []).append(x)
        elif t == "folder_code":
            out.setdefault("folder_codes", []).append(x)
        elif t == "year":
            out.setdefault("dates", []).append({"text": x, "kind": "range" if "-" in x else "year"})
        elif t == "position":
            out.setdefault("people", [{}])[0]["position"] = x
        elif t == "description":
            out["event_or_subject"] = x
        else:
            out["notes"] = (out.get("notes", "") + "; " if out.get("notes") else "") + x
    return out


def _is_subsequence(a, b):
    it = iter(b)
    return all(ch in it for ch in a)


def structured_display(raw, rec, base_clean):
    """The name to show after the split, or None when the name stays as it is. Applied only for a single named person (no group, no
    alternative, no maiden/other name, not low confidence) whose displayed letters are a subsequence of the current name's letters (so words only
    move out of the name into the record, nothing is added or reordered) and whose record covers every word of the raw string. Dates that
    are written in the raw string stay in the name."""
    ps = rec.get("people", [])
    if rec.get("is_group") or len(ps) != 1 or not ps[0].get("name") or ps[0].get("uncertain") or ps[0].get("maiden_or_other_name"):
        return None
    if rec.get("confidence") == "low" or coverage_missing(raw, rec):
        return None
    p = ps[0]
    new = ((p["title"] + " ") if p["title"] else "") + p["name"]
    for d in rec.get("dates", []):
        if d["text"] in base_clean and d["text"] not in new:
            new += " " + d["text"]
    if len(new.split()) < 2 or NC.letters(new) == NC.letters(base_clean):      # nothing moved out of the name (e.g. only a punctuation fix)
        return None
    return new if _is_subsequence(NC.letters(new), NC.letters(base_clean)) else None


def is_informative(nm):
    """True when a name_meta object says more than 'one person with a name and maybe a title' (that is already the displayed name)."""
    ps = nm.get("people", [])
    extra = any(set(p) - {"name", "title"} for p in ps)
    return bool(len(ps) > 1 or extra or any(nm.get(k) for k in ("dates", "catalog_ids", "counters", "folder_codes", "event_or_subject", "place", "group_label", "notes", "is_group", "confidence", "variant_of")))
