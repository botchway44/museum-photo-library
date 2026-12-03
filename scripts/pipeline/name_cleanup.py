#!/usr/bin/env python
"""Name cleanup driver (docs/reference/NAME_CLEANUP.md).

  extract   manifest.csv -> <dir>/distinct_raw.csv (raw, count)
  stage1    distinct_raw.csv -> <dir>/stage1.csv and judge batches <dir>/batches/in_NN.json (about 60 strings each)
  apply     judge outputs (<dir>/batches/out_NN.json, optional pass2/out.json) -> applied.csv, review.csv, variants.csv, mapping.json, log

The judge step itself (reading in_NN.json, writing out_NN.json) is done by an LLM following <dir>/JUDGE_INSTRUCTIONS.md.
Usage: .venv/bin/python scripts/pipeline/name_cleanup.py extract|stage1|apply [--dir data/private/name_cleanup]
"""
import argparse
import csv
import json
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import name_cleanup as NC  # noqa: E402

BATCH = 60


def read_raw(d):
    with open(d / "distinct_raw.csv", newline="") as f:
        return [(r["raw"], int(r["count"])) for r in csv.DictReader(f)]


def cmd_extract(a, d):
    with open(a.manifest, newline="") as f:
        rows = list(csv.DictReader(f))
    c = Counter(r["name_lead"] for r in rows if r.get("name_lead"))
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "distinct_raw.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["raw", "count"])
        for k, v in sorted(c.items(), key=lambda kv: (kv[0].lower(), kv[0])):
            w.writerow([k, v])
    print("distinct strings %d, images %d" % (len(c), sum(c.values())))


def cmd_stage1(a, d):
    raws = read_raw(d)
    s1 = [NC.stage1(r) for r, _ in raws]
    with open(d / "stage1.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["raw", "count", "stage1", "codes", "kind_hint"])
        for (r, n), s in zip(raws, s1):
            w.writerow([r, n, s.clean, "+".join(s.codes), s.kind_hint])
    (d / "batches").mkdir(exist_ok=True)
    items = [dict(raw=s.raw, stage1=s.clean, codes=s.codes) for s in s1]
    for i in range(0, len(items), BATCH):
        (d / "batches" / ("in_%02d.json" % (i // BATCH))).write_text(json.dumps(items[i:i + BATCH], indent=1, ensure_ascii=False))
    changed = sum(1 for s in s1 if s.clean != s.raw)
    print("stage 1 changed %d of %d strings; %d batches" % (changed, len(s1), -(-len(items) // BATCH)))
    # reproducible 40-string sample for the independent second pass (raw strings only)
    rnd = random.Random(a.seed)
    sample = sorted(rnd.sample([r for r, _ in raws], min(40, len(raws))))
    (d / "pass2").mkdir(exist_ok=True)
    (d / "pass2" / "in.json").write_text(json.dumps(sample, indent=1, ensure_ascii=False))


def load_outputs(paths):
    recs = []
    for p in paths:
        recs.extend(json.loads(Path(p).read_text()))
    return recs


def cmd_apply(a, d):
    raws = read_raw(d)
    counts = dict(raws)
    s1 = {r: NC.stage1(r) for r, _ in raws}
    recs = load_outputs(sorted((d / "batches").glob("out_*.json")))
    seen = Counter(r["raw"] for r in recs)
    missing = [r for r in s1 if r not in seen]
    extra = [r for r in seen if r not in s1 or seen[r] > 1]
    problems = [(r.get("raw"), p) for r in recs for p in NC.validate_record(r)]
    if missing or extra or problems:
        print("judge output problems: missing %d extra/dup %d invalid %d" % (len(missing), len(extra), len(problems)))
        for x in (missing + extra)[:10] + problems[:10]:
            print("  ", x)
        sys.exit(1)
    second = {}
    p2 = d / "pass2" / "out.json"
    if p2.exists():
        second = {r["raw"]: r for r in json.loads(p2.read_text())}
    applied, review = NC.split_judgments(recs, s1, second)
    applied, review, no_action = NC.apply_decisions(applied, review, NC.load_decisions(d / "decisions.csv"), s1)
    # report merges: distinct strings that become identical after the safe fixes
    final = {}
    ap = {x["raw"]: x["clean"] for x in applied}
    for r, _ in raws:
        final.setdefault(ap.get(r, r), []).append(r)
    merges = {k: v for k, v in final.items() if len(v) > 1 and k}
    for k, v in merges.items():
        if len({NC.letters(s1[x].clean) for x in v}) != 1:
            print("WARNING merge across different letters:", k, v)
    NC.write_csv(d / "applied.csv", NC.APPLIED_COLUMNS, applied)
    NC.write_csv(d / "review.csv", NC.REVIEW_COLUMNS, review)
    NC.write_csv(d / "no_action.csv", NC.REVIEW_COLUMNS, no_action)
    var = [dict(raw=r["raw"], other=r["possible_variant_of"], note=r["reason"]) for r in recs if r.get("possible_variant_of")]
    NC.write_csv(d / "variants.csv", ["raw", "other", "note"], var)
    NC.write_mapping(d / "mapping.json", applied)
    by_type = Counter(x["change_type"] for x in applied)
    rev_kind = Counter(x["kind"] for x in review)
    lost_years = [x["raw"] for x in applied if NC.year_meta(x["raw"]) and any(y not in NC.year_meta(x["clean"]) for y in NC.year_meta(x["raw"]))]
    summ = dict(applied_meta={x["raw"]: x["meta"] for x in applied if x.get("meta")}, applied_lost_year=lost_years,
                distinct=len(raws), images=sum(counts.values()), judged=len(recs), applied=len(applied),
                applied_images=sum(counts[x["raw"]] for x in applied), applied_by_change_type=dict(by_type),
                no_action=len(no_action), review_by_status=dict(Counter(x.get('status') for x in review)), review=len(review), review_by_kind=dict(rev_kind), variants_flagged=len(var),
                merges_after_cleaning={k: v for k, v in merges.items()}, second_pass_strings=len(second))
    (d / "apply_log.json").write_text(json.dumps(summ, indent=1, ensure_ascii=False, sort_keys=True))
    print(json.dumps({k: v for k, v in summ.items() if k != "merges_after_cleaning"}, indent=1))
    print("merges:", len(merges))


def cmd_agree(a, d):
    mine = {r["raw"]: r for r in load_outputs(sorted((d / "batches").glob("out_*.json")))}
    other = json.loads((d / "pass2" / "out.json").read_text())
    n = len(other)
    ck = sum(1 for o in other if mine[o["raw"]]["clean"] == o["clean"])
    kk = sum(1 for o in other if mine[o["raw"]]["kind"] == o["kind"])
    both = sum(1 for o in other if mine[o["raw"]]["clean"] == o["clean"] and mine[o["raw"]]["kind"] == o["kind"])
    out = dict(n=n, clean_agree=ck, kind_agree=kk, both_agree=both, clean_rate=ck / n, kind_rate=kk / n, both_rate=both / n,
               disagreements=[dict(raw=o["raw"], pass1=dict(clean=mine[o["raw"]]["clean"], kind=mine[o["raw"]]["kind"]), pass2=dict(clean=o["clean"], kind=o["kind"]))
                              for o in other if mine[o["raw"]]["clean"] != o["clean"] or mine[o["raw"]]["kind"] != o["kind"]])
    (d / "pass2" / "agreement.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    print(json.dumps({k: v for k, v in out.items() if k != "disagreements"}, indent=1))
    for x in out["disagreements"]:
        print(x)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("extract", "stage1", "apply", "agree"))
    ap.add_argument("--dir", default=str(ROOT / "data/private/name_cleanup"))
    ap.add_argument("--manifest", default=str(ROOT / "data/private/manifest.csv"))
    ap.add_argument("--seed", type=int, default=20261116)
    a = ap.parse_args(argv)
    {"extract": cmd_extract, "stage1": cmd_stage1, "apply": cmd_apply, "agree": cmd_agree}[a.cmd](a, Path(a.dir))


if __name__ == "__main__":
    main()
