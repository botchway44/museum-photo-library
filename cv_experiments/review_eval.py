"""Evaluation from merged reviewer decisions (pure logic).

Everything here measures reviewer JUDGMENT on a SAMPLE of pairs/photos, not ground truth about the
collection. Wilson 95% intervals treat judgments as independent, which they are not (several
judgments per pair, many pairs per person), so intervals are optimistic.
"""
from __future__ import annotations

from collections import Counter, defaultdict

import numpy as np

from cv_experiments import linking as L
from cv_experiments.review_build import bin_labels, reviewer_key
from cv_experiments.review_merge import is_judged

SUG = ("sug_unid", "sug_ident")
CTRL = ("ctrl_low", "ctrl_name")
MIN_VERIFIED_PEOPLE = 20


def rate(k, n):
    lo, hi = L.wilson(k, n)
    return dict(k=k, n=n, p=(k / n if n else float("nan")), lo=lo, hi=hi)


def fmt(r):
    if r["n"] == 0:
        return "n/a (0 judgments)"
    return "%d/%d = %.3f [%.3f, %.3f]" % (r["k"], r["n"], r["p"], r["lo"], r["hi"])


def pair_judgments(decisions, pair_meta):
    """(prov, rank, bin, decision, pair_id, reviewer) for usable same/different judgments on known pairs."""
    out = []
    for d in decisions:
        if d["task"] != "pair" or d["decision"] not in ("same", "different") or not is_judged(d):
            continue
        m = pair_meta.get(d["item_id"])
        if not m:
            continue
        out.append((m["prov"], int(m["rank"]), m["bin"], d["decision"], d["item_id"], reviewer_key(d["reviewer"])))
    return out


def precision_tables(judgments, edges):
    """Suggestion precision = Same/(Same+Different) over reviewer judgments of 'looks like' suggestions."""
    sug = [j for j in judgments if j[0] in SUG]
    allr = rate(sum(1 for j in sug if j[3] == "same"), len(sug))
    by_bin = {b: rate(sum(1 for j in sug if j[2] == b and j[3] == "same"), sum(1 for j in sug if j[2] == b)) for b in bin_labels(edges)}
    ranks = sorted({j[1] for j in sug})
    by_rank = {r: rate(sum(1 for j in sug if j[1] == r and j[3] == "same"), sum(1 for j in sug if j[1] == r)) for r in ranks}
    by_prov = {p: rate(sum(1 for j in sug if j[0] == p and j[3] == "same"), sum(1 for j in sug if j[0] == p)) for p in SUG}
    return dict(overall=allr, by_bin=by_bin, by_rank=by_rank, by_prov=by_prov, n_pairs=len({j[4] for j in sug}),
                n_reviewers=len({j[5] for j in sug}))


def control_false_accept(judgments):
    out = {}
    for p in CTRL:
        js = [j for j in judgments if j[0] == p]
        out[p] = rate(sum(1 for j in js if j[3] == "same"), len(js))
    js = [j for j in judgments if j[0] in CTRL]
    out["all_controls"] = rate(sum(1 for j in js if j[3] == "same"), len(js))
    return out


def pair_level(cons_rows, pair_meta):
    """Precision using one verdict per pair: only pairs where >=2 reviewers agree (status consensus)."""
    out = {}
    for group, provs in (("suggestions", SUG), ("controls", CTRL)):
        s = d = 0
        for r in cons_rows:
            if r["task"] != "pair" or r["status"] != "consensus":
                continue
            m = pair_meta.get(r["item_id"])
            if not m or m["prov"] not in provs:
                continue
            s += r["consensus"] == "same"
            d += r["consensus"] == "different"
        out[group] = rate(s, s + d)
    return out


def label_error(decisions):
    """Share of filename names that reviewers marked wrong, among correct+wrong judgments."""
    ds = [d for d in decisions if d["task"] == "label" and d["decision"] in ("correct", "wrong") and is_judged(d)]
    wrong = sum(1 for d in ds if d["decision"] == "wrong")
    single = [d for d in ds if d["extra"] == "single"]
    return dict(all=rate(wrong, len(ds)), single_lead=rate(sum(1 for d in single if d["decision"] == "wrong"), len(single)),
                n_items=len({d["item_id"] for d in ds}),
                n_unsure=sum(1 for d in decisions if d["task"] == "label" and d["decision"] == "unsure" and is_judged(d)))


def recognition(emb, face_ids, face_images, face_group, verified_rows, k=5, min_people=MIN_VERIFIED_PEOPLE):
    """Leave-one-photograph-out top-1/top-5 on reviewer-verified identities. Supported only if
    >= min_people verified people each have faces in >= 2 distinct exclusion groups (distinct
    photographs after the same exclusion rules as linking.py). Returns a dict with supported flag."""
    idx = {f: i for i, f in enumerate(face_ids)}
    gal, missing = [], 0
    for r in verified_rows:
        i = idx.get(r["face_id"])
        if i is None:
            missing += 1
            continue
        gal.append((i, r["person_key"]))
    gal = sorted(set(gal))
    groups_by = defaultdict(set)
    for i, p in gal:
        groups_by[p].add(face_group[i])
    multi = {p for p, g in groups_by.items() if len(g) >= 2}
    res = dict(n_verified_faces=len(gal), n_verified_people=len(groups_by), n_people_2plus_photos=len(multi),
               n_missing_faces=missing, min_people=min_people, supported=len(multi) >= min_people)
    if not res["supported"]:
        return res
    sug = L.suggest(emb, face_group, gal, k=k, queries=[i for i, _ in gal])
    h1 = hk = n = 0
    persons = set()
    for i, p in gal:
        if p not in multi:
            continue
        if not any(face_group[j] != face_group[i] for j, q in gal if q == p):
            continue
        names = [x[0] for x in sug[i]]
        n += 1
        persons.add(p)
        h1 += names[:1] == [p]
        hk += p in names[:k]
    res.update(n_queries=n, n_query_people=len(persons), top1=rate(h1, n), topk=rate(hk, n), k=k)
    return res


def _row(label, r):
    return "| %s | %s |" % (label, fmt(r))


def render_report(prec, ctrl, plevel, lab, rec, counts, agree_summary, edges):
    L_ = []
    a = L_.append
    a("# Reviewer feedback summary (aggregate only)")
    a("")
    a("**These numbers reflect reviewer judgment on a SAMPLE of pairs and photographs, not ground truth about the collection.** "
      "Reviewers can be wrong; Wilson intervals treat judgments as independent although several judgments share a pair or a person, "
      "so they are optimistic. Scores are cosine similarities, not probabilities. No names, file names or paths appear here.")
    a("")
    a("## Inputs")
    a("")
    for k, v in counts.items():
        a("- %s: %s" % (k, v))
    a("")
    a("## 1. Precision of 'looks like' suggestions (Same / (Same + Different))")
    a("")
    a("Judgments of suggestion pairs only (controls excluded; 'Can't tell', skips and answers given after opening 'details' are excluded). "
      "%d distinct pairs, %d reviewer(s)." % (prec["n_pairs"], prec["n_reviewers"]))
    a("")
    a("| group | precision [Wilson 95%] |")
    a("|---|---|")
    a(_row("all suggestions", prec["overall"]))
    for p, r in prec["by_prov"].items():
        a(_row({"sug_unid": "for unidentified photos", "sug_ident": "for identified photos"}[p], r))
    a("")
    a("By cosine score bin:")
    a("")
    a("| score bin | precision [Wilson 95%] |")
    a("|---|---|")
    for b in bin_labels(edges):
        a(_row(b, prec["by_bin"][b]))
    a("")
    a("By suggestion rank (1 = top suggestion):")
    a("")
    a("| rank | precision [Wilson 95%] |")
    a("|---|---|")
    for r, v in prec["by_rank"].items():
        a(_row(str(r), v))
    a("")
    a("One verdict per pair (only pairs on which >= 2 reviewers agree): suggestions %s; controls judged Same %s." % (fmt(plevel["suggestions"]), fmt(plevel["controls"])))
    a("")
    a("## 2. Control pairs (reviewers should say Different)")
    a("")
    a("Controls were mixed into the same queue and looked like ordinary suggestions. 'False accept' = judged Same.")
    a("")
    a("| control type | judged Same [Wilson 95%] |")
    a("|---|---|")
    a(_row("low-scoring random pairs", ctrl["ctrl_low"]))
    a(_row("pairs of faces with different file names", ctrl["ctrl_name"]))
    a(_row("all controls", ctrl["all_controls"]))
    a("")
    a("A different-name control judged Same can also mean a spelling variant, a mislabelled photo or a real alias, so it is an upper bound on reviewer false accepts. "
      "Compare with section 1 before trusting precision: a reviewer false-accept rate near the precision of low-score bins means those bins are not informative.")
    a("")
    a("## 3. Label error rate of file-name names")
    a("")
    a("| group | judged Wrong among Correct + Wrong [Wilson 95%] |")
    a("|---|---|")
    a(_row("all photos with a file-name name", lab["all"]))
    a(_row("clean single-person names only", lab["single_lead"]))
    a("")
    a("%d photos judged; %d 'unsure' answers not counted." % (lab["n_items"], lab["n_unsure"]))
    a("")
    a("## 4. Recognition on reviewer-verified identities")
    a("")
    a("Verified faces: %d, verified people: %d, people with faces in >= 2 distinct photographs (after the linking.py exclusion rules): %d." % (rec["n_verified_faces"], rec["n_verified_people"], rec["n_people_2plus_photos"]))
    a("")
    if not rec["supported"]:
        a("**Unsupported.** At least %d verified people with 2 or more distinct photographs are needed before top-1/top-5 are reported; no recognition accuracy is claimed." % rec["min_people"])
    else:
        a("Leave-one-photograph-out, max similarity per person, distractors = other verified people. %d queries from %d people." % (rec["n_queries"], rec["n_query_people"]))
        a("")
        a("| metric | value [Wilson 95%] |")
        a("|---|---|")
        a(_row("top-1", rec["top1"]))
        a(_row("top-%d" % rec["k"], rec["topk"]))
        a("")
        a("Queries of one person are correlated; the gallery holds only the verified people, so this is easier than the open-set problem.")
    a("")
    a("## 5. Reviewer agreement (aggregate)")
    a("")
    for line in agree_summary:
        a("- " + line)
    a("")
    return "\n".join(L_) + "\n"
