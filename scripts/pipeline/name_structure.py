#!/usr/bin/env python
"""Structured, lossless name records (docs/reference/NAME_CLEANUP.md, section 'Structured names').

  apply   structured_pass1.json (+ pass2/structured_out.json) -> structured_names.json, structured_names.csv, and the structured `meta`
          plus the extra display-name fixes in mapping.json / applied.csv / apply_log.json (run scripts/pipeline/name_cleanup.py apply first)
  agree   agreement of the two judge passes (pass2/structured_in.json vs structured_out.json) -> pass2/structured_agreement.json

The judge step itself (writing structured_pass1.json and pass2/structured_out.json) is done by an LLM following
data/private/name_cleanup/STRUCTURE_INSTRUCTIONS.md. Usage: .venv/bin/python scripts/pipeline/name_structure.py apply|agree [--dir ...]
"""
import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import name_cleanup as NC  # noqa: E402
from cv_experiments import name_structure as NS  # noqa: E402

FLAT = ["raw", "display", "kind", "is_group", "n_people", "people", "titles", "relations", "maiden_or_other", "positions", "uncertain", "group_label",
        "event_or_subject", "place", "dates", "catalog_ids", "counters", "folder_codes", "notes", "confidence", "variant_of", "second_pass"]


def norm(s):
    return " ".join(str(s or "").lower().replace(".", "").split())


def comparable(rec):
    ps = rec.get("people", [])
    return {
        "is_group": bool(rec.get("is_group")),
        "n_people": len(ps),
        "people": sorted(norm(p.get("name")) for p in ps),
        "titles": sorted(norm(p.get("title")) for p in ps if p.get("title")),
        "positions": sorted(norm(p.get("position")) for p in ps if p.get("position")),
        "event": norm(rec.get("event_or_subject")),
        "place": norm(rec.get("place")),
        "group_label": norm(rec.get("group_label")),
        "dates": sorted(norm(d.get("text")) for d in rec.get("dates", [])),
        "ids": sorted(norm(x) for x in rec.get("catalog_ids", []) + rec.get("counters", []) + rec.get("folder_codes", [])),
    }


def agreement(pass1, pass2, sample):
    """Field-by-field agreement of two passes over the strings in pass2 (sample = the 40 random ones)."""
    fields = list(comparable(next(iter(pass1.values()))))
    out = {"n": len(pass2), "fields": {}, "all_fields": 0, "disagreements": []}
    for f in fields:
        out["fields"][f] = sum(1 for r in pass2 if comparable(pass1[r["raw"]])[f] == comparable(r)[f])
    subsets = {"all": [r for r in pass2], "random40": [r for r in pass2 if r["raw"] in sample], "groups_or_3plus": [r for r in pass2 if r["raw"] not in sample or pass1[r["raw"]]["is_group"] or len(pass1[r["raw"]]["people"]) >= 3]}
    out["by_subset"] = {}
    for name, sub in subsets.items():
        same = [r for r in sub if comparable(pass1[r["raw"]]) == comparable(r)]
        out["by_subset"][name] = {"n": len(sub), "all_fields_agree": len(same)}
    for r in pass2:
        a, b = comparable(pass1[r["raw"]]), comparable(r)
        if a != b:
            out["disagreements"].append({"raw": r["raw"], "fields": [f for f in a if a[f] != b[f]], "pass1": {f: a[f] for f in a if a[f] != b[f]}, "pass2": {f: b[f] for f in a if a[f] != b[f]}})
    out["all_fields"] = out["by_subset"]["all"]["all_fields_agree"]
    return out


def load(d):
    recs = json.loads((d / "structured_pass1.json").read_text())
    return {r["raw"]: r for r in recs}


def second_pass(d):
    p = d / "pass2" / "structured_out.json"
    return {r["raw"]: r for r in json.loads(p.read_text())} if p.exists() else {}


def cmd_agree(a, d):
    p1, p2 = load(d), second_pass(d)
    import random
    raws = [r["raw"] for r in csv.DictReader(open(d / "distinct_raw.csv", newline=""))]
    sample = set(random.Random(a.seed).sample(raws, 40))
    ag = agreement(p1, list(p2.values()), sample)
    (d / "pass2" / "structured_agreement.json").write_text(json.dumps(ag, indent=1, ensure_ascii=False))
    print(json.dumps({k: v for k, v in ag.items() if k != "disagreements"}, indent=1))
    for x in ag["disagreements"]:
        print(x)


def cmd_apply(a, d):
    p1, p2 = load(d), second_pass(d)
    base = json.loads((d / "mapping.json").read_text())
    mapping = dict(base["map"])
    applied = list(csv.DictReader(open(d / "applied.csv", newline="")))
    s1 = {r: NC.stage1(r) for r in p1}
    meta_out, extra, notes = {}, [], Counter()
    for raw, rec in p1.items():
        for k in NS.validate(rec) or []:
            sys.exit("invalid record %r: %s" % (raw, k))
        miss = NS.coverage_missing(raw, rec)
        if miss:
            sys.exit("not lossless %r: %s" % (raw, miss))
        agree = None
        if raw in p2:
            agree = comparable(rec) == comparable(p2[raw])
        rec["second_pass"] = "" if agree is None else ("agrees" if agree else "differs")
        cur = mapping.get(raw, raw)
        new = NS.structured_display(raw, rec, cur) if raw in p1 else None
        if new is not None and agree is False:
            notes["blocked_by_second_pass"] += 1
            new = None
        if new is not None:
            mapping[raw] = new
            extra.append(dict(raw=raw, clean=new, reason="structured: person kept, the rest moved to metadata; %s" % rec.get("notes", "")))
            notes["display_changed"] += 1
        nm = NS.to_name_meta(rec)
        if NS.is_informative(nm):
            meta_out[raw] = nm
    # the earlier typed fragments are part of these records (migrated, not duplicated)
    for r in applied:
        r["meta"] = json.dumps(NS.to_name_meta(p1[r["raw"]]), ensure_ascii=False) if r["raw"] in p1 else r.get("meta", "")
    done = {x["raw"] for x in extra}      # a structured change replaces the earlier cosmetic one for the same string
    applied = [r for r in applied if r["raw"] not in done] + extra
    NC.write_csv(d / "applied.csv", NC.APPLIED_COLUMNS, applied)
    Path(d / "mapping.json").write_text(json.dumps(dict(version=NC.MAPPING_VERSION, map=mapping, meta=meta_out), indent=1, sort_keys=True, ensure_ascii=False))
    (d / "structured_names.json").write_text(json.dumps(list(p1.values()), indent=1, ensure_ascii=False))
    with open(d / "structured_names.csv", "w", newline="") as f:
        w = csv.DictWriter(f, FLAT)
        w.writeheader()
        for raw, rec in p1.items():
            ps = rec["people"]
            w.writerow(dict(raw=raw, display=mapping.get(raw, raw), kind=rec.get("kind", ""), is_group=int(rec["is_group"]), n_people=len(ps),
                            people="; ".join(p["name"] for p in ps), titles="; ".join(p["title"] for p in ps if p["title"]),
                            relations="; ".join(p["role_or_relation"] for p in ps if p["role_or_relation"]),
                            maiden_or_other="; ".join(p["maiden_or_other_name"] for p in ps if p["maiden_or_other_name"]),
                            positions="; ".join(p["position"] for p in ps if p["position"]), uncertain=int(any(p["uncertain"] for p in ps)),
                            group_label=rec["group_label"], event_or_subject=rec["event_or_subject"], place=rec["place"],
                            dates="; ".join(x["text"] for x in rec["dates"]), catalog_ids="; ".join(rec["catalog_ids"]), counters="; ".join(rec["counters"]),
                            folder_codes="; ".join(rec["folder_codes"]), notes=rec["notes"], confidence=rec["confidence"], variant_of=rec.get("variant_of", ""),
                            second_pass=rec["second_pass"]))
    # review.csv: the strings whose name was split are no longer 'kept as is'
    rev = list(csv.DictReader(open(d / "review.csv", newline="")))
    changed = {x["raw"] for x in extra}
    for r in rev:
        if r["raw"] in changed:
            r["status"] = "split into person + metadata"
            r["reason"] = "[structured] " + r["reason"]
    NC.write_csv(d / "review.csv", NC.REVIEW_COLUMNS, rev)
    log = json.loads((d / "apply_log.json").read_text())
    from cv_experiments import people as P
    keychg = [dict(raw=x["raw"], new=x["clean"], key_before=P.normalize_lead(x["raw"]).person_key, kind_before=P.normalize_lead(x["raw"]).kind,
                   key_after=P.normalize_lead(x["clean"]).person_key, kind_after=P.normalize_lead(x["clean"]).kind) for x in extra]
    log.update(structured=dict(records=len(p1), groups=sum(1 for r in p1.values() if r["is_group"]), with_3_plus_people=sum(1 for r in p1.values() if len(r["people"]) >= 3),
                               display_changed=notes["display_changed"], blocked_by_second_pass=notes["blocked_by_second_pass"],
                               by_confidence=dict(Counter(r["confidence"] for r in p1.values())), second_pass_strings=len(p2),
                               person_key_changes=[k for k in keychg if (k["key_before"], k["kind_before"]) != (k["key_after"], k["kind_after"])]),
               applied_total=len(applied))
    (d / "apply_log.json").write_text(json.dumps(log, indent=1, ensure_ascii=False, sort_keys=True))
    print(json.dumps(log["structured"], indent=1, ensure_ascii=False)[:3000])
    print("applied total", log["applied_total"])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("apply", "agree"))
    ap.add_argument("--dir", default=str(ROOT / "data/private/name_cleanup"))
    ap.add_argument("--seed", type=int, default=20261116)
    a = ap.parse_args(argv)
    {"apply": cmd_apply, "agree": cmd_agree}[a.cmd](a, Path(a.dir))


if __name__ == "__main__":
    main()
