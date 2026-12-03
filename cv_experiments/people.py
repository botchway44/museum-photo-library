"""Lead normalisation (task L1): provisional filename text -> person keys.

Leads are NOT ground truth. kinds:
  single        clean full name (>=2 name tokens of length>=2, <=4 name tokens); usable as a gallery label
  uncertain     'Possibly', 'or', ambiguous/very long strings; never a gallery label
  group         several people / family / captions; never a single-person label
  surname_only  one surname, title+surname, or initials+surname; never a label
  none          no usable name (e.g. 'image00022'); not written to people_leads.csv
Merging across variants is conservative: only case/punctuation differences
(dots become spaces, hyphens/underscores spaces, digit descriptors dropped). Different
spellings, nicknames or titles ('Capt' vs 'Captain') are NOT merged automatically; the curator
lists them in data/private/person_aliases.csv (alias_key,canonical_key,note), which
build_people_leads applies when given. That file is never written by code. Since task A8 a detector
(cv_experiments/aliases.py) also proposes PROVISIONAL merges in person_aliases_auto.csv; precedence is
reviewer-rejected > reviewer-confirmed (person_aliases_confirmed.csv) > manual > auto, see resolve_aliases and
docs/reference/ALIASES.md. Auto merges are reversible (--no-aliases-auto).
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, OrderedDict
from dataclasses import dataclass, replace
from pathlib import Path

TITLES = {"mr", "mrs", "miss", "ms", "dr", "capt", "captain", "rev", "judge", "col", "prof"}
KINDS = ("single", "uncertain", "group", "surname_only", "none")
KIND_PREFIX = {"single": "", "uncertain": "uncertain:", "group": "group:", "surname_only": "surname:"}
GROUP_WORDS = {"family", "families", "brothers", "sisters", "twins", "grp", "group", "selectmen",
               "seletmen", "children", "bournes", "wife", "husband", "mother", "father", "son",
               "daughters", "sons", "baby", "couple"}
DESCRIPTOR_CUT = re.compile(
    r"\s+(holding|back row|navy uniform|wedding photo|daughter of|framed|the barber|at the sea)\b.*$",
    re.I)
TRAIL_DESC = re.compile(r"\s+(left|right|framed|center|centre)$", re.I)
ORDINAL = re.compile(r"^\d+(st|nd|rd|th)$", re.I)
PAREN = re.compile(r"\(([^()]*)\)")


@dataclass
class Lead:
    person_key: str
    display_name: str
    kind: str
    base_key: str = ""
    source: str = "identified"  # identified | album
    album: str = ""


def _tokens_clean(s: str) -> list[str]:
    s = s.replace("_s ", "s ").replace("_", " ").replace("’", "'")
    s = re.sub(r"[.\-]+", " ", s)
    s = re.sub(r"[^\w\s']", " ", s)
    return [t for t in s.split() if t]


def _strip_digits(tok: str) -> str | None:
    """Drop digit/accession tokens; strip digits glued to a word ('Waterhouse025')."""
    if ORDINAL.match(tok):
        return tok
    if re.search(r"\d", tok):
        m = re.fullmatch(r"([A-Za-z]{2,})\d+", tok)
        return m.group(1) if m else None
    return tok


def _paren_is_name(inner: str) -> bool:
    toks = inner.split()
    if len(toks) < 2 or any(re.search(r"\d", t) for t in toks):
        return False
    return toks[0].lower().strip(".") not in {"from", "see", "left", "right", "back", "navy"}


def normalize_lead(text: str, uncertain_flag: int = 0) -> Lead:
    raw = (text or "").strip()
    if not raw:
        return Lead("", "", "none")
    s = re.sub(r"^People[_ ]File[s]?[_ ]*", "", raw, flags=re.I)
    s = re.sub(r"\s+-\s+People Files?\b.*$", "", s, flags=re.I)
    uncertain = bool(uncertain_flag) or bool(re.match(r"\s*(possibly|maybe|probably)\b", s, re.I)) or "?" in s
    s = re.sub(r"^\s*(possibly|maybe|probably)\s+", "", s, flags=re.I)
    s = s.replace("_", " ")
    # 'Mrs George Lord -Olive Jefferds' -> maiden form
    m = re.match(r"^((?:Mrs|Miss)\.?\s.*?)\s+-(?=[A-Z])\s*(.+)$", s)
    if m:
        s = "%s (%s)" % (m.group(1), m.group(2))
    s = re.sub(r"\s+-\s+.*$", "", s)  # ' - brother' etc.
    # parentheses: keep name-like (maiden) content, drop years/descriptors
    maiden = ""

    def _p(mm):
        nonlocal maiden
        if _paren_is_name(mm.group(1)):
            maiden = mm.group(1).strip()
        return " "
    s = PAREN.sub(_p, s)
    s = DESCRIPTOR_CUT.sub("", s).strip()
    s = TRAIL_DESC.sub("", s)
    # leading catalog ids: 'KFL 193 x', 'IL 136 x', '2999.1-2 x'
    s = re.sub(r"^\s*[A-Z]{1,4}\s+\d+\b\s*", "", s)
    s = re.sub(r"^\s*\d[\w.\-]*\s+", "", s)
    s = TRAIL_DESC.sub("", s)
    s = " ".join(t for t in (_strip_digits(w) for w in s.split()) if t)

    def _group_flag(txt: str) -> bool:
        low = txt.lower()
        return bool(re.search(r"\band\b|&", low)) or any(w in GROUP_WORDS for w in re.findall(r"[a-z]+", low)) \
            or bool(re.match(r"^the\s+\w+s$", low))

    # 'Surname, Given' forms
    reordered = False
    if "," in s:
        parts = [p.strip() for p in s.split(",") if p.strip()]
        title = ""
        if len(parts) == 3 and parts[2].lower().strip(".") in TITLES:
            title = parts[2]
            parts = parts[:2]
        if len(parts) == 2 and len(parts[0].split()) == 1 and len(parts[1].split()) <= 3 \
                and not re.match(r"^(mrs|mr|miss)\b", parts[1], re.I) and not _group_flag(parts[1]):
            s = ((title + " ") if title else "") + parts[1] + " " + parts[0]
            reordered = True
        else:
            return _finish(raw, s, "group", maiden)
    if _group_flag(s):
        return _finish(raw, s, "group", maiden)
    if re.search(r"\bor\b", s, re.I):
        return _finish(raw, s, "uncertain", maiden)

    toks = [t for t in (_strip_digits(t) for t in _tokens_clean(s)) if t]
    if len(toks) >= 2 and len(toks[0]) == 1 and toks[1].lower() in TITLES:
        toks = toks[1:]  # stray leading letter ('A Capt Ivory Lord', 'b Mrs ...')
    if not toks or all(re.fullmatch(r"image\d*|img\d*", t, re.I) for t in toks):
        return Lead("", "", "none")
    title_toks = [t for t in toks if t.lower() in TITLES]
    lead_title = toks[0].lower() in TITLES
    if any(t.lower() in TITLES for t in toks[1:]) and not (len(toks) > 1 and toks[1].lower() in TITLES):
        kind = "uncertain"  # title mid-string: two names fused
    else:
        name = [t for t in toks if t.lower() not in TITLES]
        long_tokens = [t for t in name if len(t) >= 2]
        if len(name) >= 5 or len(title_toks) > 2:
            kind = "uncertain"
        elif len(long_tokens) >= 2:
            kind = "single"
        else:
            kind = "surname_only"
    if uncertain:
        kind = "uncertain"
    display = " ".join(toks)
    if maiden and kind != "uncertain":
        display += " (%s)" % maiden
    return _finish(raw, display, kind, maiden, toks)


def _finish(raw, display_src, kind, maiden, toks=None) -> Lead:
    if toks is None:
        toks = [t for t in (_strip_digits(t) for t in _tokens_clean(display_src)) if t]
    base = " ".join(t.lower() for t in toks)
    if maiden:
        base += " (%s)" % " ".join(t.lower() for t in _tokens_clean(maiden))
    display = " ".join(toks) + (" (%s)" % maiden if maiden else "")
    return Lead(KIND_PREFIX.get(kind, "") + base, display, kind, base)


ALIAS_COLUMNS = ["alias_key", "canonical_key", "note"]


def load_aliases(path) -> dict[str, str]:
    """person_aliases.csv -> {alias_key: canonical_key}, chains resolved (a->b, b->c gives a->c).
    Missing file -> {}. Rows with blank cells are ignored; a cycle raises ValueError."""
    if not path or not Path(path).exists():
        return {}
    with open(path, newline="") as f:
        raw = {}
        for r in csv.DictReader(f):
            a, c = (r.get("alias_key") or "").strip().lower(), (r.get("canonical_key") or "").strip().lower()
            if a and c and a != c:
                raw[a] = c
    out = {}
    for a in raw:
        seen, cur = {a}, raw[a]
        while cur in raw:
            if cur in seen:
                raise ValueError("alias cycle at %r" % cur)
            seen.add(cur)
            cur = raw[cur]
        out[a] = cur
    return out


def load_alias_pairs(*paths):
    """(alias_key, canonical_key) pairs from any number of alias-style CSVs (person_aliases.csv and
    person_alias_suggestions.csv). Missing files are skipped. For split grouping only: nothing is
    applied to labels. Keys are lower-cased; blank cells ignored."""
    out = []
    for path in paths:
        if not path or not Path(path).exists():
            continue
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                a, c = (r.get("alias_key") or "").strip().lower(), (r.get("canonical_key") or "").strip().lower()
                if a and c and a != c:
                    out.append((a, c))
    return out


ALIAS_STATUS_ORDER = ("auto", "manual", "confirmed")  # weakest first: a merge that involves any auto edge stays 'auto'


def read_alias_edges(path):
    """Ordered (alias_key, canonical_key) edges of an alias-style CSV (lower-cased, blanks and self-links dropped).
    Missing file -> []. Unlike load_aliases no chain is resolved and a cycle is not an error here."""
    if not path or not Path(path).exists():
        return []
    out = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            a, c = (r.get("alias_key") or "").strip().lower(), (r.get("canonical_key") or "").strip().lower()
            if a and c and a != c:
                out.append((a, c))
    return out


def resolve_aliases(rejected=(), confirmed=(), manual=(), auto=()):
    """Combine alias sources with the documented precedence
        reviewer-rejected  >  reviewer-confirmed  >  manual person_aliases.csv  >  auto (provisional).
    Each source is an iterable of (alias_key, canonical_key) edges (rejected: unordered pairs). Edges are applied
    strongest source first. An edge is skipped when it is itself rejected, or when applying it would put two keys that
    a reviewer rejected into one person (also through a chain). Returns (mapping, status, skipped):
      mapping  {alias_key: canonical_key}  (every non-canonical key -> the final canonical key, chains resolved)
      status   {alias_key: 'confirmed'|'manual'|'auto'}  the weakest source among the applied edges that touch the key
      skipped  [(alias, canonical, source, reason)] edges that were not applied."""
    rej = {frozenset(p) for p in rejected if p[0] != p[1]}
    parent, key_src, best = {}, {}, {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    members = {}
    skipped = []

    def comp_members(root):
        return members.get(root, {root})
    for source, edges in (("confirmed", confirmed), ("manual", manual), ("auto", auto)):
        for a, c in edges:
            if a == c:
                continue
            if frozenset((a, c)) in rej:
                skipped.append((a, c, source, "pair rejected by reviewer"))
                continue
            ra, rc = find(a), find(c)
            if ra == rc:
                continue
            ma, mc = comp_members(ra), comp_members(rc)
            if any(frozenset((x, y)) in rej for x in ma for y in mc):
                skipped.append((a, c, source, "would join keys a reviewer rejected"))
                continue
            # the root (= canonical key) of the more trusted component survives; ties keep the edge's canonical side
            if best.get(ra, -1) > best.get(rc, -1):
                ra, rc = rc, ra
                ma, mc = mc, ma
            parent[ra] = rc
            members[rc] = ma | mc
            members.pop(ra, None)
            for k_ in (a, c):
                key_src.setdefault(k_, set()).add(source)
            best[rc] = max(best.pop(ra, -1), best.get(rc, -1), ALIAS_STATUS_ORDER.index(source))
    mapping, status = {}, {}
    for k in sorted(parent):
        r = find(k)
        if r != k:
            mapping[k] = r
            status[k] = min(key_src[k], key=ALIAS_STATUS_ORDER.index)
    return mapping, status, skipped


def add_alias_args(ap, data_dir, manual_default=None):
    """Shared CLI flags of normalize_leads.py and build_links.py."""
    d = Path(data_dir)
    ap.add_argument("--aliases", default=str(manual_default or d / "person_aliases.csv"),
                    help="curator-edited alias_key,canonical_key,note (never written by code)")
    ap.add_argument("--aliases-auto", action=getattr(argparse, "BooleanOptionalAction"), default=True,
                    help="apply provisional detector merges from --aliases-auto-file (default on; --no-aliases-auto reproduces the pre-A8 outputs)")
    ap.add_argument("--aliases-auto-file", default=str(d / "person_aliases_auto.csv"))
    ap.add_argument("--aliases-confirmed", default=str(d / "person_aliases_confirmed.csv"), help="reviewer-confirmed pairs")
    ap.add_argument("--aliases-rejected", default=str(d / "person_aliases_rejected.csv"), help="reviewer-rejected pairs, never merged")


def alias_args_to_mapping(a):
    """parsed args -> (mapping, status, skipped) with the documented precedence."""
    return load_alias_sources(a.aliases, a.aliases_confirmed, a.aliases_rejected, a.aliases_auto_file, a.aliases_auto)


def load_alias_sources(manual_path=None, confirmed_path=None, rejected_path=None, auto_path=None, use_auto=True):
    """Read the four alias files (any may be missing) and resolve them with the documented precedence.
    use_auto=False ignores the auto file entirely (reproduces the pre-A8 behaviour)."""
    rejected = read_alias_edges(rejected_path)
    mapping, status, skipped = resolve_aliases(
        rejected, read_alias_edges(confirmed_path), read_alias_edges(manual_path),
        read_alias_edges(auto_path) if use_auto else [])
    return mapping, status, skipped


def _album_adjust(lead: Lead, unc_flag: int, album: str) -> Lead:
    """Album captions: 4+ name tokens (several first names + surname) are group captions, not one
    person ('Will Annie Mary Hackett'). Explicitly uncertain ('maybe') leads stay uncertain."""
    lead = replace(lead, source="album", album=album)
    n_name = len([t for t in lead.base_key.split() if t not in TITLES])
    if lead.kind in ("single", "uncertain") and not unc_flag and n_name >= 4:
        lead = replace(lead, kind="group", person_key="group:" + lead.base_key)
    return lead


def build_people_leads(manifest_rows: list[dict], aliases: dict[str, str] | None = None,
                       alias_status: dict[str, str] | None = None):
    """Returns (people_rows, image_leads). image_leads: image_id -> Lead for identified images
    with a usable name (category identified, or album when the manifest carries a lead). people_rows: person_key, display_name, kind, image_ids (json list).
    aliases (alias_key -> canonical_key, curator-supplied) rewrite person_key of 'single' leads
    only; the display name of the canonical key is kept where it occurs. alias_status (alias_key -> auto|confirmed|manual,
    default 'manual') is recorded per merged person: rows carry merged_from (JSON list of the original keys that were
    rewritten into this key) and alias_status ('' when nothing was merged into the row)."""
    aliases = aliases or {}
    alias_status = alias_status or {}
    image_leads: dict[str, Lead] = OrderedDict()
    groups: dict[str, dict] = OrderedDict()
    for r in manifest_rows:
        cat = r.get("category")
        if cat not in ("identified", "album") or not r.get("name_lead"):
            continue
        unc_flag = int(r.get("name_lead_uncertain") or 0)
        lead = normalize_lead(r["name_lead"], unc_flag)
        if lead.kind == "none":
            continue
        if cat == "album":
            lead = _album_adjust(lead, unc_flag, r.get("album", ""))
        orig_key = lead.person_key
        if lead.kind == "single" and lead.person_key in aliases:
            lead = replace(lead, person_key=aliases[lead.person_key])
        image_leads[r["image_id"]] = lead
        g = groups.setdefault(lead.person_key, dict(kind=lead.kind, names=Counter(), images=[], sources=set(), albums=set(),
                                                    merged=set(), status=set()))
        if lead.person_key != orig_key:
            g["merged"].add(orig_key)
            g["status"].add(alias_status.get(orig_key, "manual"))
        g["sources"].add(lead.source)
        if lead.album:
            g["albums"].add(lead.album)
        g["names"][lead.display_name] += 1
        g["images"].append(r["image_id"])
    rows = []
    for key, g in groups.items():
        # display: most common surface form; tie -> more capitals (proper case)
        best = sorted(g["names"].items(), key=lambda kv: (-kv[1], -sum(c.isupper() for c in kv[0]), kv[0]))[0][0]
        rows.append(dict(person_key=key, display_name=best, kind=g["kind"],
                         image_ids=json.dumps(sorted(set(g["images"]))),
                         source="+".join(sorted(g["sources"])), album="; ".join(sorted(g["albums"])),
                         merged_from=json.dumps(sorted(g["merged"])),
                         alias_status=min(g["status"], key=ALIAS_STATUS_ORDER.index) if g["status"] else ""))
    rows.sort(key=lambda r: (r["kind"], r["person_key"]))
    return rows, image_leads


REVIEW_COLUMNS = ["album", "file", "name_lead", "name_lead_uncertain", "name_lead_note", "kind", "person_key"]


def album_review_rows(manifest_rows, image_leads):
    """One row per album image (every album, leads or not) for eyeballing: file -> lead -> kind."""
    out = []
    for r in manifest_rows:
        if r.get("category") != "album":
            continue
        lead = image_leads.get(r["image_id"])
        out.append(dict(album=r.get("album", ""), file=Path(r["path"]).name, name_lead=r.get("name_lead", ""),
                        name_lead_uncertain=r.get("name_lead_uncertain", ""), name_lead_note=r.get("name_lead_note", ""),
                        kind=lead.kind if lead else "none", person_key=lead.person_key if lead else ""))
    out.sort(key=lambda d: (d["album"], d["file"]))
    return out


def cross_folder_keys(people_rows):
    """single keys that occur in both the identified folder and an album."""
    return sorted(r["person_key"] for r in people_rows if r["kind"] == "single" and r.get("source") == "album+identified")


def summarize(people_rows, n_none=0):
    kinds = Counter(r["kind"] for r in people_rows)
    cand = [r["person_key"] for r in people_rows
            if r["kind"] == "single" and len(json.loads(r["image_ids"])) >= 2]
    return dict(keys_per_kind={k: kinds.get(k, 0) for k in KINDS if k != "none"},
                none_leads=n_none, single_keys_in_2plus_images=cand)


def write_people_csv(path, rows):
    """merged_from/alias_status columns are written only when at least one person was merged, so a run without
    any alias reproduces the earlier file byte for byte."""
    cols = ["person_key", "display_name", "kind", "image_ids", "source", "album"]
    if any(r.get("alias_status") for r in rows):
        cols += ["merged_from", "alias_status"]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
