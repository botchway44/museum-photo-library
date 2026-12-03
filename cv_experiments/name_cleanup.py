"""Name cleanup for file-name-derived names (`name_lead`): deterministic rules + judge records + safe-apply policy.

Stage 1 (`stage1`): rules that never change letters inside a name, only junk around it, punctuation, whitespace and case.
Stage 2 (the LLM judge, run by hand, see docs/reference/NAME_CLEANUP.md): one JSON record per distinct string.
Apply (`split_judgments`, `apply_to_rows`): only SAFE records change a name; everything else goes to a review table.

Everything here works on plain strings. Nothing reads images. AI output is never ground truth: the mapping is a display
cleanup, the original string stays in the row as `name_lead_raw` and in applied.csv.
"""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

KINDS = ("person", "group", "person_with_context", "description", "not_a_name", "ambiguous")
CONFIDENCE = ("high", "medium", "low")
CHANGE_TYPES = ("whitespace", "prefix_suffix_junk", "punctuation", "case", "counter", "description_removed", "none", "other")
SAFE_CHANGE_TYPES = ("whitespace", "prefix_suffix_junk", "punctuation", "case", "counter")
MAPPING_VERSION = 1
META_TYPES = ("catalog_id", "folder_code", "counter", "year", "position", "description", "other")
_YEAR = re.compile(r"(?<![\d.])(?:c\.?\s?)?((?:1[7-9]\d\d|20[0-3]\d)(?:\s?-\s?(?:1[7-9]\d\d|20[0-3]\d))?)(?!\d)")

_PEOPLE_PREFIX = re.compile(r"^People[_ ]Files?[_ ]+", re.I)
_PEOPLE_SUFFIX = re.compile(r"\s*-\s*People[_ ]Files?\s*$", re.I)
_APOS_S = re.compile(r"(?<=[A-Za-z])_s\b")
_ACCESSION_LEAD_DOTTED = re.compile(r"^\d[\w]*(?:\.[\w\-]+)+\s+")
_ACCESSION_LEAD_LETTERS = re.compile(r"^[A-Z]{1,4}\s+\d+\s+(?=\S)")
_ACCESSION_TRAIL = re.compile(r"\s+\d[\w]*(?:\.[\w]+)+$")
_COUNTER_PAREN = re.compile(r"\s*\(\d{1,3}\)\s*$")
_COUNTER_SPACE = re.compile(r"(?<=[A-Za-z.])\s+\d{1,3}$")
_COUNTER_GLUED = re.compile(r"(?<=[A-Za-z]{2})\d{1,3}$")
_SCANNER = re.compile(r"^(?:image|img|scan|dsc|photo|picture)[ _\-]?\d+$", re.I)
_PARTICLES = {"van", "von", "de", "der", "den", "la", "le", "du", "di", "da", "of", "and", "the"}
_EDGE = " -_,;"


@dataclass
class Stage1:
    raw: str
    clean: str
    codes: list = field(default_factory=list)
    kind_hint: str = ""  # "not_a_name" for scanner names, else ""
    meta: list = field(default_factory=list)  # fragments the rules removed: [{type, text}], see META_TYPES

    def as_dict(self):
        return dict(raw=self.raw, stage1=self.clean, codes=list(self.codes), kind_hint=self.kind_hint, meta=list(self.meta))


def letters(s: str) -> str:
    """Case-folded letters only: the part of a name that rules and safe fixes must never change."""
    return "".join(ch for ch in unicodedata.normalize("NFC", s).casefold() if ch.isalpha())


def _title_token(tok: str, first: bool) -> str:
    low = tok.lower()
    if not first and low in _PARTICLES:
        return low
    parts = re.split(r"([\-'.])", low)  # keep separators; capitalise each piece ('o'brien' -> "O'Brien")
    out = []
    for p in parts:
        if p in ("-", "'", ".") or not p:
            out.append(p)
        elif re.match(r"^mc[a-z]{3,}$", p):
            out.append("Mc" + p[2:].capitalize())
        else:
            out.append(p.capitalize())
    return "".join(out)


def title_case_if_lower(s: str) -> str:
    """Title-case a string that has no capital letter at all; any string with a capital is returned unchanged."""
    if not any(ch.isalpha() for ch in s) or s != s.lower():
        return s
    toks = s.split(" ")
    return " ".join(_title_token(t, i == 0) if t else t for i, t in enumerate(toks))


def year_meta(name: str) -> list:
    """Years and year ranges in a name as [{type: 'year', text}]. They stay in the name; this only records them."""
    out, seen = [], set()
    for m in _YEAR.finditer(name or ""):
        t = m.group(1).replace(" ", "")
        if t not in seen:
            seen.add(t)
            out.append({"type": "year", "text": t})
    return out


def stage1(raw: str) -> Stage1:
    """Deterministic cleanup with reason codes. Letters are never changed (only case, edges, counters, junk).
    Every removed fragment is recorded in `meta` ([{type, text}]) so no information is thrown away."""
    s = unicodedata.normalize("NFC", raw or "")
    codes, meta = [], []

    def step(code, new, mtype=None, removed=""):
        nonlocal s
        if new != s:
            s = new
            if code not in codes:
                codes.append(code)
            if mtype and removed.strip(" -_,;()"):
                meta.append({"type": mtype, "text": removed.strip(" -_,;()")})

    def cut(code, rx, mtype):
        m = rx.search(s)
        step(code, rx.sub("", s, count=1), mtype, m.group(0) if m else "")

    step("whitespace", re.sub(r"\s+", " ", s).strip())
    if _SCANNER.match(s):
        return Stage1(raw, "", ["scanner_name"], "not_a_name", [{"type": "other", "text": s}])
    cut("prefix_people_file", _PEOPLE_PREFIX, "folder_code")
    cut("suffix_people_files", _PEOPLE_SUFFIX, "folder_code")
    step("apostrophe_s", _APOS_S.sub("'s", s))
    step("underscore_to_space", s.replace("_", " "))
    cut("catalog_id_prefix", _ACCESSION_LEAD_DOTTED, "catalog_id")
    cut("catalog_id_prefix", _ACCESSION_LEAD_LETTERS, "catalog_id")
    cut("catalog_id_suffix", _ACCESSION_TRAIL, "catalog_id")
    # counters: bare 1-3 digit numbers only; a 4-digit number (year) or a range is never touched
    cut("counter_parenthesis", _COUNTER_PAREN, "counter")
    cut("counter_trailing_number", _COUNTER_SPACE, "counter")
    cut("counter_glued_digits", _COUNTER_GLUED, "counter")
    step("edge_punctuation", s.strip(_EDGE))
    step("case_title", title_case_if_lower(s))
    step("whitespace", re.sub(r"\s+", " ", s).strip())
    return Stage1(raw, s, codes, "", meta)


# ---------------------------------------------------------------- judge records

def validate_record(r: dict) -> list:
    """Problems with one judge record (empty list = fine)."""
    bad = []
    for k in ("raw", "clean", "kind", "confidence", "change_type", "reason"):
        if k not in r:
            bad.append("missing " + k)
    if r.get("kind") not in KINDS:
        bad.append("kind %r" % r.get("kind"))
    if r.get("confidence") not in CONFIDENCE:
        bad.append("confidence %r" % r.get("confidence"))
    if r.get("change_type") not in CHANGE_TYPES:
        bad.append("change_type %r" % r.get("change_type"))
    return bad


def _word_count(s: str) -> int:
    return len([t for t in re.split(r"[\s'.\-]+", s) if re.search(r"[A-Za-z]", t)])


def safe_decision(rec: dict, s1: Stage1, second: dict | None = None):
    """(is_safe, why). SAFE means the judge and the rules agree on a pure cosmetic fix that keeps the letters.

    - scanner names (^image\\d+$ and the like) -> clear the name (needs the rule hint, not only the judge)
    - kind person / person_with_context with 2+ words, confidence high, change_type in SAFE_CHANGE_TYPES
      (counter only when high), and letters(clean) == letters(stage 1 output)
    - if a second judge pass saw this string, it must agree on clean and kind
    """
    raw, clean = rec["raw"], rec["clean"]
    if s1.kind_hint == "not_a_name":
        if rec["kind"] == "not_a_name" and clean == "":
            return True, "scanner name"
        return False, "scanner rule and judge disagree"
    if rec.get("possible_variant_of"):
        return False, "flagged as a possible spelling variant"
    if clean == raw:
        return False, "no change"
    if rec["kind"] not in ("person", "person_with_context"):
        return False, "kind " + rec["kind"]
    if rec["confidence"] != "high":
        return False, "confidence " + rec["confidence"]
    if rec["change_type"] not in SAFE_CHANGE_TYPES:
        return False, "change_type " + rec["change_type"]
    if _word_count(clean) < 2:
        return False, "one-word name"
    if letters(clean) != letters(s1.clean):
        return False, "letters differ from the rule output"
    if letters(clean) != letters(raw) and not s1.codes:
        return False, "letters differ from raw and no rule explains it"
    if second is not None and (second.get("clean") != clean or second.get("kind") != rec["kind"]):
        return False, "second pass disagrees"
    return True, "safe " + rec["change_type"]


def split_judgments(records, stage1_by_raw, second_by_raw=None):
    """-> (applied, review). applied rows: dict(raw, clean, reason, change_type). review rows: see REVIEW_COLUMNS."""
    second_by_raw = second_by_raw or {}
    applied, review = [], []
    for rec in records:
        raw = rec["raw"]
        s1 = stage1_by_raw[raw]
        ok, why = safe_decision(rec, s1, second_by_raw.get(raw))
        if ok:
            applied.append(dict(raw=raw, clean=rec["clean"], reason="%s; %s; stage1=%s" % (why, rec["reason"], "+".join(s1.codes) or "-"),
                                change_type=rec["change_type"], meta=list(s1.meta)))
        elif not (why == "no change" and rec["kind"] == "person" and rec["confidence"] == "high" and not rec.get("possible_variant_of")):
            review.append(dict(raw=raw, suggested=rec["clean"], kind=rec["kind"], confidence=rec["confidence"],
                               reason="[%s] %s" % (why, rec["reason"]), possible_variant_of=rec.get("possible_variant_of") or ""))
    return applied, review


def apply_decisions(applied, review, decisions, stage1_by_raw):
    """Curator decisions on review rows (decisions.csv: raw, decision apply|keep, note).
    apply: the string moves to `applied`, but only when the cleaned name equals the stage 1 rule output (so letters never change);
    keep: the row stays in review marked 'kept as is'. Rows with no decision and a suggestion equal to the raw string need no action
    and are returned separately. -> (applied, review, no_action)."""
    applied, rest, no_action = list(applied), [], []
    by_raw = {r["raw"]: r for r in review}
    for raw, d in decisions.items():
        if raw not in by_raw:
            raise ValueError("decision for a string that is not in review: %r" % raw)
        if d["decision"] == "apply":
            clean = by_raw[raw]["suggested"]
            if clean != stage1_by_raw[raw].clean:
                raise ValueError("approved clean name differs from the rule output: %r" % raw)
            applied.append(dict(raw=raw, clean=clean, reason="approved by curator; %s; stage1=%s" % (d.get("note", ""), "+".join(stage1_by_raw[raw].codes) or "-"),
                                change_type="approved", meta=list(stage1_by_raw[raw].meta)))
        elif d["decision"] != "keep":
            raise ValueError("decision must be apply or keep: %r" % raw)
    for r in review:
        d = decisions.get(r["raw"])
        if d and d["decision"] == "apply":
            continue
        if d:
            rest.append(dict(r, reason="[kept as is] " + (d.get("note") or r["reason"]), status="kept as is"))
        elif r["suggested"] == r["raw"]:
            no_action.append(r)
        else:
            rest.append(dict(r, status="open"))
    return applied, rest, no_action


def load_decisions(path):
    if not path or not Path(path).exists():
        return {}
    with open(path, newline="") as f:
        return {r["raw"]: r for r in csv.DictReader(f)}


REVIEW_COLUMNS = ["raw", "suggested", "kind", "confidence", "reason", "possible_variant_of", "status"]
APPLIED_COLUMNS = ["raw", "clean", "reason", "meta"]


def write_csv(path, columns, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, columns, extrasaction="ignore")
        w.writeheader()
        w.writerows({k: (json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v) for k, v in r.items()} for r in rows)


def write_mapping(path, applied, extra_meta=None):
    """mapping.json: {"version": 1, "map": {raw: clean}, "meta": {raw: [{type, text}]}}. clean == "" clears a scanner name.
    `meta` holds the fragments that were removed, so they can be shown next to the name."""
    m = {a["raw"]: a["clean"] for a in applied}
    meta = {a["raw"]: a["meta"] for a in applied if a.get("meta")}
    if extra_meta:
        meta.update(extra_meta)
    Path(path).write_text(json.dumps(dict(version=MAPPING_VERSION, map=m, meta=meta), indent=1, sort_keys=True, ensure_ascii=False))
    return m


def load_mapping(path) -> dict:
    d = json.loads(Path(path).read_text())
    if d.get("version") != MAPPING_VERSION or not isinstance(d.get("map"), dict):
        raise ValueError("not a name-cleanup mapping (version %s)" % MAPPING_VERSION)
    return {str(k): str(v) for k, v in d["map"].items()}


def load_meta(path) -> dict:
    """{raw: structured name_meta object} from mapping.json. An older file with typed fragments [{type, text}] is migrated."""
    from cv_experiments import name_structure as NS
    d = json.loads(Path(path).read_text())
    out = {}
    for raw, v in (d.get("meta") or {}).items():
        out[str(raw)] = NS.from_typed_fragments(v) if isinstance(v, list) else (v if isinstance(v, dict) else {})
    return {k: v for k, v in out.items() if v}


def apply_to_rows(rows, mapping, meta=None) -> dict:
    """Set row['name_lead'] = mapped name and keep the original in row['name_lead_raw'] (only for rows that changed).
    row['name_meta'] = the structured object (people, titles, event, place, dates, catalogue ids, counters, ...) keyed by the RAW string in
    `meta`; years in the final name are added to `dates` when the record has none. Only set when there is something. Rows are mutated; the
    manifest file is never written."""
    from cv_experiments import name_structure as NS
    meta = meta or {}
    changed = cleared = with_meta = 0
    before, after = set(), set()
    for r in rows:
        raw = r.get("name_lead") or ""
        if raw in mapping and mapping[raw] != raw:
            r["name_lead_raw"] = raw
            r["name_lead"] = mapping[raw]
            changed += 1
            cleared += 1 if mapping[raw] == "" else 0
        if raw:
            before.add(raw)
        if r.get("name_lead"):
            after.add(r["name_lead"])
        m = dict(meta.get(raw, {}))
        if not m.get("dates") and r.get("name_lead"):
            ds = NS.date_items(r["name_lead"])
            if ds:
                m["dates"] = ds
        if m:
            r["name_meta"] = m
            with_meta += 1
    return dict(rows_changed=changed, rows_cleared=cleared, distinct_before=len(before), distinct_after=len(after), rows_with_meta=with_meta)
