#!/usr/bin/env python
"""Task A5: evaluate the 'looks like' suggestions of the web labelling task from the admin suggestion log.

Input: one or more CSVs from GET /api/admin/annotate/suggestions.csv (raw, or the Excel-safe variant: `# excel_safe=1` is honoured).
One row = one answered face. Columns used: set, action, control, accepted_source, score_band (bands are computed on the server from
the stored scores and are never shown to reviewers). Prints (and with --out writes, plus <out>.config.json):
  * suggestion acceptance rate: accepted / answered faces (and excluding 'skipped'), with Wilson 95% intervals;
  * acceptance on CONTROLS (rubber-stamp rate): the top suggestion of a control face is a deliberately weak candidate, so every
    acceptance there is a rubber-stamp or a wrong guess; compared with the acceptance on non-control faces;
  * acceptance by score band (band of the first suggestion shown; controls reported on their own line per band);
  * answers by action and by source of the accepted suggestion; per set (pilot / groups).
Aggregate numbers only (no names, no reviewer ids). Deterministic. Does not read images.
"""
import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import csv  # noqa: E402
import io  # noqa: E402

from cv_experiments import csvsafe  # noqa: E402
from cv_experiments.linking import wilson  # noqa: E402

ACTIONS = ("accepted", "rejected_all", "typed", "skipped")


def read_log(path):
    text = Path(path).read_text(encoding="utf-8")
    meta, body = csvsafe.split_header(text)
    fix = csvsafe.unprotect if csvsafe.is_safe(meta) else (lambda v: v)
    rows = [{k: fix(v or "") for k, v in r.items()} for r in csv.DictReader(io.StringIO(body, newline=""))]
    need = {"set", "action", "control", "accepted_source", "score_band"}
    missing = need - set(rows[0].keys() if rows else need)
    if missing:
        raise ValueError("%s: missing columns %s (is this a suggestions.csv export?)" % (path, sorted(missing)))
    return meta, rows


def rate(k, n):
    if not n:
        return "n/a"
    lo, hi = wilson(k, n)
    return "%d/%d = %.1f%% [%.1f, %.1f]" % (k, n, 100.0 * k / n, 100 * lo, 100 * hi)


def summarise(rows):
    """Plain dict of the numbers (also what the tests check)."""
    out = {"answered": len(rows), "actions": {a: 0 for a in ACTIONS}}
    for r in rows:
        out["actions"][r["action"]] = out["actions"].get(r["action"], 0) + 1
    acc = lambda rs: sum(1 for r in rs if r["action"] == "accepted")  # noqa: E731
    skipped = lambda rs: sum(1 for r in rs if r["action"] == "skipped")  # noqa: E731
    ctl = [r for r in rows if r["control"] == "1"]
    non = [r for r in rows if r["control"] != "1"]
    out["accepted"] = acc(rows)
    out["controls"] = {"n": len(ctl), "accepted": acc(ctl), "skipped": skipped(ctl)}
    out["non_controls"] = {"n": len(non), "accepted": acc(non), "skipped": skipped(non)}
    bands = defaultdict(lambda: {"n": 0, "accepted": 0, "controls": 0, "controls_accepted": 0})
    for r in non + ctl:
        b = bands[r["score_band"] or "(none)"]
        key = "controls" if r["control"] == "1" else "n"
        b[key] += 1
        if r["action"] == "accepted":
            b["controls_accepted" if r["control"] == "1" else "accepted"] += 1
    out["bands"] = dict(sorted(bands.items(), key=lambda kv: _band_key(kv[0])))
    out["sources"] = dict(Counter(r["accepted_source"] for r in rows if r["action"] == "accepted"))
    out["sets"] = {s: {"n": sum(1 for r in rows if r["set"] == s), "accepted": acc([r for r in rows if r["set"] == s])} for s in sorted({r["set"] for r in rows})}
    return out


def _band_key(label):
    digits = "".join(c if (c.isdigit() or c == ".") else " " for c in label).split()
    return (float(digits[0]) if digits else 99.0, label)


def render(s, meta):
    c, n = s["controls"], s["non_controls"]
    L = ["# Suggestion acceptance (web labelling task)", "",
         "Source: suggestion log export (package page %s, policy %s...). Aggregate only." % (meta.get("page_id", "?"), (meta.get("policy_sha256") or "?")[:12]), "",
         "- Answered faces: %d (accepted %d, rejected all %d, typed %d, skipped %d)." % (s["answered"], s["accepted"], s["actions"]["rejected_all"], s["actions"]["typed"], s["actions"]["skipped"]),
         "- Suggestion acceptance rate (accepted / all answered): %s." % rate(s["accepted"], s["answered"]),
         "- Excluding skipped: %s." % rate(s["accepted"], s["answered"] - s["actions"]["skipped"]),
         "- Non-control faces: %s." % rate(n["accepted"], n["n"]),
         "- **Controls (rubber-stamp rate; the top suggestion was deliberately weak): %s.**" % rate(c["accepted"], c["n"]),
         "- Controls excluding skipped: %s." % rate(c["accepted"], c["n"] - c["skipped"]), "",
         "A rubber-stamp rate far above 0 means reviewers accept the top suggestion without looking; compare it with the non-control rate before trusting accepted names.", "",
         "## By score band (band of the first suggestion shown, from the stored scores; never shown to reviewers)", "",
         "| Band | Non-control faces | Accepted | Controls | Controls accepted |", "|---|---|---|---|---|"]
    for band, b in s["bands"].items():
        L.append("| %s | %d | %s | %d | %s |" % (band, b["n"], rate(b["accepted"], b["n"]), b["controls"], rate(b["controls_accepted"], b["controls"])))
    L += ["", "## Accepted by source", "", ", ".join("%s: %d" % kv for kv in sorted(s["sources"].items())) or "none", "", "## By set", ""]
    for name, v in s["sets"].items():
        L.append("- %s: %d answered, %s." % (name, v["n"], rate(v["accepted"], v["n"])))
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("logs", nargs="+", help="suggestions.csv export(s)")
    ap.add_argument("--set", choices=("pilot", "groups"), default=None, help="only this set (default: all)")
    ap.add_argument("--out", default=None, help="write the report here (and <out>.config.json); default: print only")
    a = ap.parse_args(argv)
    rows, meta = [], {}
    for p in a.logs:
        m, r = read_log(p)
        meta = meta or m
        rows += r
    if a.set:
        rows = [r for r in rows if r["set"] == a.set]
    s = summarise(rows)
    text = render(s, meta)
    print(text)
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
        cfg = {"script": "scripts/analysis/score_suggestions.py", "logs": [{"path": str(p), "sha256": hashlib.sha256(Path(p).read_bytes()).hexdigest()} for p in a.logs],
               "set": a.set, "answered": s["answered"]}
        Path(str(out) + ".config.json").write_text(json.dumps(cfg, indent=1, sort_keys=True) + "\n")
        print("wrote", out)
    return s


if __name__ == "__main__":
    main()
