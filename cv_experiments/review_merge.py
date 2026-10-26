"""Merge reviewer exports (pure logic): latest-record rule, consensus, agreement, verified identities.

Reviewer judgments are the ground-truth candidates of this project, but each one is still a human
judgment on a sample: 'consensus' needs >= 2 reviewers agreeing with no dissent; a lone reviewer is
reported as 'single'. Nothing here edits person_aliases.csv or dup_decisions.csv.
"""
from __future__ import annotations

import csv
import io
import json
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from cv_experiments import csvsafe
from cv_experiments import people as P
from cv_experiments.review_build import reviewer_key

FORMAT = "museum-review-v1"
COLUMNS = ["ts", "reviewer", "task", "item_id", "decision", "note", "face_id", "corrected_name",
           "extra", "details_used", "ref_a", "ref_b", "package_id"]
JUDGED_TASKS = ("pair", "label", "dup", "alias")
VALID = {
    "pair": {"same", "different", "cant_tell", "skip"},
    "label": {"correct", "wrong", "unsure", "skip"},
    "dup": {"same_exposure", "same_sitting", "different", "unsure", "skip"},
    "alias": {"same", "different", "unsure", "skip"},
    "comment": {"comment"},
    "flag": {"flag", "unflag"},
}
PROTECTED_OUTPUTS = {"person_aliases.csv", "dup_decisions.csv"}
MIN_KAPPA_OVERLAP = 10
NON_SINGLE_PREFIXES = tuple(v for v in P.KIND_PREFIX.values() if v)


def _norm(o):
    r = {c: ("" if o.get(c) is None else str(o.get(c))) for c in COLUMNS}
    r["details_used"] = "1" if r["details_used"].strip().lower() in ("1", "true") else "0"
    return r


def parse_export(path):
    """One exported file (.csv or .json) -> (records, info). Invalid rows are counted, not dropped silently."""
    p = Path(path)
    text = p.read_text(encoding="utf-8-sig")
    if p.suffix.lower() == ".json":
        j = json.loads(text)
        if j.get("format") != FORMAT:
            raise ValueError("%s: not a review export (format)" % p.name)
        recs = [_norm(o) for o in j.get("decisions", [])]
    else:
        meta, body = csvsafe.split_header(text)  # leading '# key=value' lines; a plain export has none
        rd = csv.DictReader(io.StringIO(body))
        need = {"task", "item_id", "decision", "reviewer", "ts"}
        if not need <= set(rd.fieldnames or []):
            raise ValueError("%s: not a review export (columns)" % p.name)
        # the one leading quote is removed ONLY when the file says `# excel_safe=1` (see cv_experiments/csvsafe.py)
        fix = csvsafe.unprotect if csvsafe.is_safe(meta) else (lambda v: v)
        recs = [_norm({k: (fix(v) if isinstance(v, str) else v) for k, v in o.items() if k is not None}) for o in rd]
    good, bad = [], 0
    for r in recs:
        if r["task"] in VALID and r["decision"] in VALID[r["task"]] and r["item_id"] and r["reviewer"].strip():
            r["source_file"] = p.name
            good.append(r)
        else:
            bad += 1
    return good, dict(file=p.name, n=len(good), invalid=bad)


def read_exports(folder):
    recs, infos, skipped = [], [], []
    for p in sorted(Path(folder).iterdir()):
        if p.suffix.lower() not in (".csv", ".json") or p.name.startswith("."):
            continue
        try:
            r, info = parse_export(p)
        except Exception as e:  # not a review file; report it
            skipped.append((p.name, str(e)))
            continue
        recs.extend(r)
        infos.append(info)
    return recs, infos, skipped


def dedupe_latest(records):
    """Keep the latest record (by ts) for each (reviewer, task, item). Ties go to the file read later
    (files are read in sorted name order). Returns (records, n_collapsed)."""
    best, count = {}, Counter()
    for r in records:
        k = (reviewer_key(r["reviewer"]), r["task"], r["item_id"])
        count[k] += 1
        if k not in best or r["ts"] >= best[k]["ts"]:
            best[k] = r
    out = []
    for k in sorted(best):
        r = dict(best[k])
        r["n_versions"] = count[k]
        out.append(r)
    return out, len(records) - len(out)


def reviewer_display(records):
    """reviewer key -> most common surface form."""
    c = defaultdict(Counter)
    for r in records:
        c[reviewer_key(r["reviewer"])][r["reviewer"].strip()] += 1
    return {k: sorted(v.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] for k, v in c.items()}


def is_judged(r):
    """A usable judgment: judged task, not a skip, and the reviewer did not open the score/provenance details."""
    return r["task"] in JUDGED_TASKS and r["decision"] != "skip" and r["details_used"] != "1"


# ---------------------------------------------------------------- consensus

def consensus(records):
    """Rows per (task, item) over judged records. status: consensus (>=2 reviewers, all identical),
    conflict (>=2 reviewers, any dissent), single (exactly one reviewer), skipped (only skips/details)."""
    by = defaultdict(list)
    meta = {}
    for r in records:
        if r["task"] not in JUDGED_TASKS:
            continue
        k = (r["task"], r["item_id"])
        by[k].append(r)
        meta.setdefault(k, r)
    rows = []
    for k in sorted(by):
        rs = by[k]
        used = [r for r in rs if is_judged(r)]
        revs = {reviewer_key(r["reviewer"]) for r in used}
        counts = Counter(r["decision"] for r in used)
        if not used:
            status, value = "skipped", ""
        elif len(revs) == 1:
            status, value = "single", used[0]["decision"]
        elif len(counts) == 1:
            status, value = "consensus", next(iter(counts))
        else:
            status, value = "conflict", ""
        m = meta[k]
        rows.append(dict(task=k[0], item_id=k[1], n_reviewers=len(revs), n_skip=sum(1 for r in rs if r["decision"] == "skip"),
                         n_details_excluded=sum(1 for r in rs if r["details_used"] == "1" and r["decision"] != "skip"),
                         counts=json.dumps(dict(sorted(counts.items()))), status=status, consensus=value,
                         ref_a=m["ref_a"], ref_b=m["ref_b"], extra=m["extra"]))
    return rows


# ---------------------------------------------------------------- agreement

def cohen_kappa(a, b):
    """-> (kappa or None, note). Refuses below MIN_KAPPA_OVERLAP paired items; undefined when chance agreement is 1."""
    n = len(a)
    if n < MIN_KAPPA_OVERLAP:
        return None, "not computed: only %d overlapping items (< %d)" % (n, MIN_KAPPA_OVERLAP)
    po = sum(1 for x, y in zip(a, b) if x == y) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum((ca[c] / n) * (cb[c] / n) for c in set(ca) | set(cb))
    if pe >= 1.0:
        return None, "undefined: no variation in the answers"
    return (po - pe) / (1 - pe), ""


def agreement(records):
    """Pairwise reviewer agreement per task and pooled ('all'), on items both judged (skips and
    details-opened answers excluded). Rows: reviewer_a, reviewer_b, task, n_overlap, n_agree,
    pct_agreement, kappa (None below 10 overlapping items), note."""
    disp = reviewer_display(records)
    by = defaultdict(dict)  # (task,item) -> {rkey: decision}
    for r in records:
        if is_judged(r):
            by[(r["task"], r["item_id"])][reviewer_key(r["reviewer"])] = r["decision"]
    revs = sorted({k for d in by.values() for k in d})
    rows = []
    for ra, rb in combinations(revs, 2):
        per = defaultdict(lambda: ([], []))
        for (task, _), d in by.items():
            if ra in d and rb in d:
                for t in (task, "all"):
                    per[t][0].append(d[ra])
                    per[t][1].append(d[rb])
        for t in sorted(per):
            a, b = per[t]
            kap, note = cohen_kappa(a, b)
            n = len(a)
            ag = sum(1 for x, y in zip(a, b) if x == y)
            rows.append(dict(reviewer_a=disp[ra], reviewer_b=disp[rb], task=t, n_overlap=n, n_agree=ag,
                             pct_agreement=round(100.0 * ag / n, 1) if n else None,
                             kappa=round(kap, 3) if kap is not None else None, note=note))
    return rows


# ---------------------------------------------------------------- verified identities

def _is_single_key(key, kind):
    if kind:
        return kind == "single"
    return bool(key) and not key.startswith(NON_SINGLE_PREFIXES)


def verified_identities(records, min_reviewers=2):
    """Faces confirmed or corrected by reviewers. Returns (rows, report).
    A label item contributes a face when >= min_reviewers judged it, all with the same decision, the
    same selected face, and (for corrections) the same corrected person key. Group/caption leads and
    multi-face photos without a selected face contribute nothing."""
    by = defaultdict(list)
    for r in records:
        if r["task"] == "label" and is_judged(r):
            by[r["item_id"]].append(r)
    rows, rep = [], Counter()
    for item in sorted(by):
        rs = by[item]
        revs = {reviewer_key(r["reviewer"]) for r in rs}
        if len(revs) < min_reviewers:
            rep["too_few_reviewers"] += 1
            continue
        decs = {r["decision"] for r in rs}
        if len(decs) > 1:
            rep["decision_conflict"] += 1
            continue
        dec = decs.pop()
        if dec == "unsure":
            rep["unsure"] += 1
            continue
        faces = {r["face_id"] for r in rs}
        if "" in faces:
            rep["no_face_selected"] += 1
            continue
        if len(faces) > 1:
            rep["face_conflict"] += 1
            continue
        face = faces.pop()
        if dec == "correct":
            key, kind = rs[0]["ref_b"], rs[0]["extra"]
            if not _is_single_key(key, kind):
                rep["caption_or_group_lead"] += 1
                continue
            rows.append(dict(face_id=face, person_key=key, source="filename+reviewer confirmed", n_reviewers=len(revs)))
            rep["confirmed"] += 1
        else:  # wrong
            keys = set()
            for r in rs:
                lead = P.normalize_lead(r["corrected_name"], 0) if r["corrected_name"].strip() else None
                keys.add(lead.person_key if lead is not None and lead.kind == "single" else "")
            if "" in keys:
                rep["correction_missing_or_unusable"] += 1
                continue
            if len(keys) > 1:
                rep["correction_conflict"] += 1
                continue
            rows.append(dict(face_id=face, person_key=keys.pop(), source="reviewer corrected", n_reviewers=len(revs)))
            rep["corrected"] += 1
    # a face verified twice for different people is dropped entirely
    seen = defaultdict(set)
    for r in rows:
        seen[r["face_id"]].add(r["person_key"])
    bad = {f for f, s in seen.items() if len(s) > 1}
    if bad:
        rep["face_with_two_identities_dropped"] = len(bad)
        rows = [r for r in rows if r["face_id"] not in bad]
    return rows, dict(rep)


def confirmed_aliases(cons_rows, min_reviewers=2):
    out = []
    for r in cons_rows:
        if r["task"] == "alias" and r["status"] in ("consensus", "single") and r["consensus"] == "same" and r["n_reviewers"] >= min_reviewers:
            out.append(dict(alias_key=r["ref_a"], canonical_key=r["ref_b"],
                            note="reviewer consensus: same person (%d reviewers); suggested, not applied" % r["n_reviewers"]))
    return out


def confirmed_same_photo(cons_rows, min_reviewers=2):
    mp = {"same_exposure": "confirm", "different": "reject", "same_sitting": "same_sitting"}
    out = []
    for r in cons_rows:
        if r["task"] == "dup" and r["status"] in ("consensus", "single") and r["consensus"] in mp and r["n_reviewers"] >= min_reviewers:
            a, b = sorted((r["ref_a"], r["ref_b"]))
            out.append(dict(image_id_a=a, image_id_b=b, decision=mp[r["consensus"]], source=r["extra"], n_reviewers=r["n_reviewers"]))
    return out


def write_csv(path, columns, rows):
    path = Path(path)
    if path.name in PROTECTED_OUTPUTS:
        raise ValueError("refusing to write protected file " + path.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, columns, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def merge_folder(in_dir, out_dir, min_reviewers=2):
    """Full merge. Returns a report dict. Writes only the files named below into out_dir."""
    out_dir = Path(out_dir)
    raw, infos, skipped = read_exports(in_dir)
    recs, collapsed = dedupe_latest(raw)
    pkgs = Counter(r["package_id"] for r in recs if r["package_id"])
    cons = consensus(recs)
    ver, ver_rep = verified_identities(recs, min_reviewers)
    ali = confirmed_aliases(cons, min_reviewers)
    sph = confirmed_same_photo(cons, min_reviewers)
    agr = agreement(recs)
    disp = reviewer_display(recs)
    out_recs = []
    for r in recs:
        o = dict(r)
        out_recs.append(o)
    out_recs.sort(key=lambda r: (r["task"], r["item_id"], reviewer_key(r["reviewer"])))
    write_csv(out_dir / "review_decisions.csv", COLUMNS + ["source_file", "n_versions"], out_recs)
    write_csv(out_dir / "review_consensus.csv", ["task", "item_id", "n_reviewers", "n_skip", "n_details_excluded", "counts", "status", "consensus", "ref_a", "ref_b", "extra"], cons)
    write_csv(out_dir / "verified_identities.csv", ["face_id", "person_key", "source", "n_reviewers"], ver)
    write_csv(out_dir / "person_aliases_confirmed.csv", ["alias_key", "canonical_key", "note"], ali)
    write_csv(out_dir / "same_photo_confirmed.csv", ["image_id_a", "image_id_b", "decision", "source", "n_reviewers"], sph)
    write_csv(out_dir / "review_agreement.csv", ["reviewer_a", "reviewer_b", "task", "n_overlap", "n_agree", "pct_agreement", "kappa", "note"], agr)
    notes = [r for r in out_recs if (r["task"] in ("comment", "flag") and (r["note"] or r["decision"] == "flag")) or (r["task"] in JUDGED_TASKS and r["note"].strip())]
    write_csv(out_dir / "review_notes.csv", ["reviewer", "task", "item_id", "decision", "extra", "note", "ts"], notes)
    return dict(files=infos, skipped_files=skipped, n_raw=len(raw), n_records=len(recs), n_collapsed=collapsed,
                reviewers=sorted(disp.values()), package_ids=dict(pkgs),
                status_counts={t: dict(Counter(r["status"] for r in cons if r["task"] == t)) for t in JUDGED_TASKS},
                verified=len(ver), verified_report=ver_rep, aliases_confirmed=len(ali), same_photo_confirmed=len(sph),
                agreement=agr, details_excluded=sum(1 for r in recs if r["details_used"] == "1" and r["task"] in JUDGED_TASKS))
