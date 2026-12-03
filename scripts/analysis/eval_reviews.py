#!/usr/bin/env python
"""Evaluate suggestions, controls, labels and (if supported) recognition from merged reviewer decisions.
Reads data/private/review_decisions.csv + review_consensus.csv (+ verified_identities.csv) and the package's
data.json (pair provenance). Writes docs/results/review_feedback.md: aggregate numbers only, no names or paths.
Usage: .venv/bin/python scripts/analysis/eval_reviews.py
"""
import argparse
from collections import Counter
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import linking as L  # noqa: E402
from cv_experiments import people as P  # noqa: E402
from cv_experiments import review_eval as RE  # noqa: E402
from cv_experiments import review_build as RB  # noqa: E402


def agreement_summary(path):
    lines = []
    if not Path(path).exists():
        return ["no agreement file"]
    rows = L.read_rows(path)
    for task in ("pair", "label", "dup", "alias", "all"):
        rs = [r for r in rows if r["task"] == task]
        if not rs:
            continue
        ok = [r for r in rs if r["kappa"] not in ("", None)]
        tot = sum(int(r["n_overlap"]) for r in rs)
        agree = sum(int(r["n_agree"]) for r in rs)
        s = "%s: %d reviewer pair(s), %d overlapping judgments, pooled agreement %.1f%%" % (task, len(rs), tot, 100.0 * agree / max(tot, 1))
        if ok:
            ks = [float(r["kappa"]) for r in ok]
            s += "; kappa computed for %d pair(s) (range %.2f to %.2f)" % (len(ok), min(ks), max(ks))
        s += "; kappa refused for %d pair(s) with < %d overlapping items or no variation" % (len(rs) - len(ok), 10)
        lines.append(s)
    return lines or ["no overlapping judgments between reviewers"]


def build_groups(a, rows):
    dup_pairs = L.read_dup_pairs(a.dup_candidates, a.dup_decisions)
    sp = L.read_rows(a.same_photo) if Path(a.same_photo).exists() else []
    _, gp = L.same_photo_groups(sp)
    if Path(a.same_photo_confirmed).exists():  # reviewer-confirmed same exposure also excluded
        gp = gp + [(r["image_id_a"], r["image_id_b"]) for r in L.read_rows(a.same_photo_confirmed) if r["decision"] == "confirm"]
    return L.build_image_groups(rows, dup_pairs, gp)


def main(argv=None):
    d = ROOT / "data/private"
    ap = argparse.ArgumentParser()
    ap.add_argument("--decisions", default=str(d / "review_decisions.csv"))
    ap.add_argument("--consensus", default=str(d / "review_consensus.csv"))
    ap.add_argument("--verified", default=str(d / "verified_identities.csv"))
    ap.add_argument("--agreement", default=str(d / "review_agreement.csv"))
    ap.add_argument("--package-data", default=str(ROOT / "var/outputs/review_package/data.json"))
    ap.add_argument("--manifest", default=str(d / "manifest.csv"))
    ap.add_argument("--embeddings", default=str(ROOT / "var/outputs/embeddings.npy"))
    ap.add_argument("--index", default=str(ROOT / "var/outputs/embeddings_index.csv"))
    ap.add_argument("--dup-candidates", default=str(d / "dup_candidates.csv"))
    ap.add_argument("--dup-decisions", default=str(d / "dup_decisions.csv"))
    ap.add_argument("--same-photo", default=str(d / "same_photo_pairs.csv"))
    ap.add_argument("--same-photo-confirmed", default=str(d / "same_photo_confirmed.csv"))
    ap.add_argument("--min-people", type=int, default=RE.MIN_VERIFIED_PEOPLE)
    ap.add_argument("--out", default=str(ROOT / "docs/results/review_feedback.md"))
    a = ap.parse_args(argv)

    decisions = L.read_rows(a.decisions) if Path(a.decisions).exists() else []
    cons = L.read_rows(a.consensus) if Path(a.consensus).exists() else []
    for c in cons:
        c["n_reviewers"] = int(c["n_reviewers"])
    data = json.loads(Path(a.package_data).read_text())
    pair_meta = {p["id"]: p for p in data["pairs"]}
    edges = data.get("params", {}).get("bin_edges", RB.DEFAULTS["bin_edges"])
    j = RE.pair_judgments(decisions, pair_meta)
    prec = RE.precision_tables(j, edges)
    ctrl = RE.control_false_accept(j)
    plevel = RE.pair_level(cons, pair_meta)
    lab = RE.label_error(decisions)
    verified = L.read_rows(a.verified) if Path(a.verified).exists() else []
    rec = dict(n_verified_faces=len(verified), n_verified_people=len({r["person_key"] for r in verified}),
               n_people_2plus_photos=0, supported=False, min_people=a.min_people)
    if verified and Path(a.embeddings).exists() and Path(a.index).exists() and Path(a.manifest).exists():
        rows = L.read_rows(a.manifest)
        face_ids, face_images, emb = L.load_faces(a.embeddings, a.index)
        groups = build_groups(a, rows)
        rec = RE.recognition(emb, face_ids, face_images, [groups.get(im, im) for im in face_images], verified, 5, a.min_people)
    counts = {
        "reviewers with any decision": len({r["reviewer"].strip().lower() for r in decisions}),
        "decisions (latest per reviewer and item)": len(decisions),
        "pair decisions by answer": dict(sorted(Counter(r["decision"] for r in decisions if r["task"] == "pair").items())),
        "pair judgments set aside (details opened)": sum(1 for r in decisions if r["task"] == "pair" and r["details_used"] == "1"),
        "consensus status, pairs": dict(sorted(Counter(c["status"] for c in cons if c["task"] == "pair").items())),
    }
    md = RE.render_report(prec, ctrl, plevel, lab, rec, counts, agreement_summary(a.agreement), edges)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(md)
    print(md)
    return md


if __name__ == "__main__":
    main()
