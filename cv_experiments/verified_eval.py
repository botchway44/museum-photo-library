"""Evaluation of the model using ONLY verified labels (task A7). Pure logic; scripts/analysis/eval_verified.py does the I/O.

Everything is a measurement against reviewer-verified labels on a sample; Wilson intervals treat items as independent although faces repeat
within people and reviewers repeat across items, so they are optimistic. Cells with fewer than MIN_CELL items print 'insufficient data'.
"""
from __future__ import annotations

from collections import Counter, defaultdict

import numpy as np

from cv_experiments import linking as L
from cv_experiments import people as P
from cv_experiments.verified import ACCEPTED, GOOD, SUGGESTION_PROVS

MIN_CELL = 20
MIN_PEOPLE = 20
MIN_HALF_QUERIES = 10


def rate(k, n):
    lo, hi = L.wilson(k, n)
    return dict(k=int(k), n=int(n), p=(k / n if n else float("nan")), lo=lo, hi=hi)


def fmt(r, min_n=MIN_CELL):
    if r["n"] == 0:
        return "no data (0 items)"
    if r["n"] < min_n:
        return "insufficient data (%d/%d; fewer than %d items)" % (r["k"], r["n"], min_n)
    return "%d/%d = %.1f%% [%.1f, %.1f]" % (r["k"], r["n"], 100 * r["p"], 100 * r["lo"], 100 * r["hi"])


def _band_key(label):
    digits = "".join(c if (c.isdigit() or c == ".") else " " for c in label).split()
    return (float(digits[0]) if digits else (-1.0 if label.startswith("<") else 99.0), label)


# ---------------------------------------------------------------- (a) precision

def pair_precision(pairs):
    """Verified suggestion pairs only (status verified, prov sug_*, verdict same/different), duplicate photographs already collapsed."""
    rows = [r for r in pairs if r["status"] == "verified" and r["prov"] in SUGGESTION_PROVS and r["verdict"] in ("same", "different")]
    same = lambda rs: sum(r["verdict"] == "same" for r in rs)  # noqa: E731
    out = dict(overall=rate(same(rows), len(rows)), by_prov={}, by_bin={}, by_rank={})
    for p in SUGGESTION_PROVS:
        rs = [r for r in rows if r["prov"] == p]
        out["by_prov"][p] = rate(same(rs), len(rs))
    for b in sorted({r["score_bin"] for r in rows}, key=_band_key):
        rs = [r for r in rows if r["score_bin"] == b]
        out["by_bin"][b] = rate(same(rs), len(rs))
    for k in sorted({int(r["rank"]) for r in rows if str(r["rank"]).isdigit()}):
        rs = [r for r in rows if str(r["rank"]) == str(k)]
        out["by_rank"][k] = rate(same(rs), len(rs))
    return out


def answer_verdicts(answers, min_reviewers=2):
    """Per (face, rank): was the candidate shown at that rank the right person, judged by UNFLAGGED reviewers on NON-control faces
    (skips excluded). Tier 'verified' = >= min_reviewers reviewers, all the same verdict; 'single' = one reviewer.
    Returns list of dicts (face_id, rank, key, verdict, tier, band, has_lead)."""
    per = defaultdict(dict)  # face -> reviewer -> row
    for r in answers:
        if r["flagged"] in (1, "1") or r["control"] == "1" or r["action"] == "skipped" or not r["shown_keys"]:
            continue
        per[r["face_id"]][r["reviewer_id"]] = r
    out = []
    for f, byr in sorted(per.items()):
        rows = list(byr.values())
        shown = rows[0]["shown_keys"].split("|")
        for rank, key in enumerate(shown, 1):
            vs = {rr: (r["action"] == "accepted" and r["accepted_key"] == key) for rr, r in byr.items()}
            vals = set(vs.values())
            if len(vs) >= min_reviewers and len(vals) == 1:
                tier = "verified"
            elif len(vs) == 1:
                tier = "single"
            else:
                continue  # reviewers disagree: not used
            out.append(dict(face_id=f, rank=rank, key=key, verdict=vals.pop(), tier=tier, band=rows[0]["score_band"] if rank == 1 else "",
                            has_lead=int(rows[0]["has_filename_lead"])))
    return out


def answer_precision(verdicts, tier="verified"):
    vs = [v for v in verdicts if v["tier"] == tier]
    out = dict(by_rank={}, by_band={})
    for k in sorted({v["rank"] for v in vs}):
        rs = [v for v in vs if v["rank"] == k]
        out["by_rank"][k] = rate(sum(v["verdict"] for v in rs), len(rs))
    for b in sorted({v["band"] for v in vs if v["rank"] == 1 and v["band"]}, key=_band_key):
        rs = [v for v in vs if v["rank"] == 1 and v["band"] == b]
        out["by_band"][b] = rate(sum(v["verdict"] for v in rs), len(rs))
    return out


# ---------------------------------------------------------------- (c) acceptance and rubber stamps

def acceptance(answers):
    """Looks-like acceptance on non-control faces and on controls (rubber-stamp rate); skips excluded; all reviewers, and unflagged only."""
    def part(rs):
        non = [r for r in rs if r["control"] != "1" and r["action"] != "skipped"]
        ctl = [r for r in rs if r["control"] == "1" and r["action"] != "skipped"]
        return dict(non_control=rate(sum(r["action"] == "accepted" for r in non), len(non)),
                    control=rate(sum(r["action"] == "accepted" for r in ctl), len(ctl)))
    return dict(all=part(answers), unflagged=part([r for r in answers if r["flagged"] not in (1, "1")]))


def reviewer_summary(rel):
    flagged = sum(int(r["flagged"]) for r in rel)
    pc = rate(sum(int(r["n_pair_control_same"]) for r in rel), sum(int(r["n_pair_control_judged"]) for r in rel))
    return dict(n=len(rel), flagged=flagged, pair_control_same=pc)


# ---------------------------------------------------------------- (d) label error of sources

def source_error(faces):
    """Among faces verified by >= 2 reviewers on evidence independent of the model that also have a file-name (or typed-caption) name:
    share where the verified person differs from the source name."""
    base = [r for r in faces if r["status"] == "verified" and r["independent_status"] == "verified"]
    out = {}
    for name, col in (("filename", "filename_key"), ("caption", "caption_key")):
        rs = [r for r in base if r[col]]
        out[name] = rate(sum(r[col] != r["person_key"] for r in rs), len(rs))
    return out


# ---------------------------------------------------------------- (e) coverage

def coverage(faces, pairs, verdicts, universe):
    """universe: set of 'unlabelled' face ids (faces of unidentified/album photographs with no clean file-name name), or None when the
    face index/manifest are not available."""
    good = {r["face_id"] for r in faces if r["status"] in GOOD}
    good_ind = {r["face_id"] for r in faces if r["independent_status"] in GOOD}
    out = dict(universe_known=universe is not None, n_verified_people=len({r["person_key"] for r in faces if r["status"] in GOOD}))
    if universe is not None:
        out["n_unlabelled"] = len(universe)
        out["verified_unlabelled"] = rate(len(good & universe), len(universe))
        out["verified_unlabelled_independent"] = rate(len(good_ind & universe), len(universe))
    vp = [r for r in pairs if r["status"] == "verified" and r["prov"] == "sug_unid"]
    out["unid_pairs"] = rate(sum(r["verdict"] == "same" for r in vp), len(vp))
    right_faces = set()
    for r in vp:
        if r["verdict"] == "same":
            right_faces |= ({r["face_a"], r["face_b"]} & universe) if universe is not None else set()
    out["unid_faces_with_right_pair_suggestion"] = len(right_faces)
    av = [v for v in verdicts if v["tier"] == "verified" and not v["has_lead"]]
    faces_judged = {v["face_id"] for v in av if v["rank"] == 1}   # faces whose top suggestion has a verified verdict
    out["answer_faces_judged"] = len(faces_judged)
    out["answer_faces_with_right_suggestion"] = len({v["face_id"] for v in av if v["verdict"] and v["face_id"] in faces_judged})
    out["answer_verdicts"] = rate(out["answer_faces_with_right_suggestion"], len(faces_judged))
    out["single_reviewer_right_faces"] = len({v["face_id"] for v in verdicts if v["tier"] == "single" and v["verdict"] and not v["has_lead"]})
    return out


# ---------------------------------------------------------------- (b) recognition

def recognition(emb, face_index, face_group, faces, alias_pairs=(), seed=0, k=5, far=0.01, min_people=MIN_PEOPLE, statuses=ACCEPTED):
    """Leave-one-photograph-out top-1/top-k on verified people with >= 2 distinct source groups, using ONLY model-independent identities
    (independent_status in `statuses`). Person-level validation/test split with linking.person_units/make_split; the threshold is chosen
    on validation people only and reported on test people. face_index: face_id -> embedding row."""
    gal, missing = [], 0
    for r in faces:
        if r["independent_status"] in statuses:
            i = face_index.get(r["face_id"])
            if i is None:
                missing += 1
            else:
                gal.append((i, r["person_key"]))
    gal = sorted(set(gal))
    groups_by = defaultdict(set)
    for i, p in gal:
        groups_by[p].add(face_group[i])
    multi = {p for p, g in groups_by.items() if len(g) >= 2}
    res = dict(n_faces=len(gal), n_people=len(groups_by), n_people_2plus=len(multi), n_missing_embedding=missing, min_people=min_people,
               supported=len(multi) >= min_people, k=k, far=far, seed=seed)
    if not res["supported"]:
        return res
    units = L.person_units(gal, face_group, alias_pairs)
    split = L.make_split(gal, seed, units)
    L.assert_split_respects_units(split, units)
    queries = [i for i, p in gal if p in multi and any(face_group[j] != face_group[i] for j, q in gal if q == p)]
    sug = L.suggest(emb, face_group, gal, k=k, queries=queries)
    person = {i: p for i, p in gal}
    thr = L.threshold_validated(emb, gal, face_group, split, far)
    res["split"] = split
    res["threshold"] = thr
    for half in ("validation", "test"):
        ppl = set(split[half])
        qs = [q for q in queries if person[q] in ppl]
        top1 = [bool(sug[q]) and sug[q][0][0] == person[q] for q in qs]
        topk = [person[q] in [x[0] for x in sug[q]] for q in qs]
        h = dict(n_queries=len(qs), n_people=len({person[q] for q in qs}), top1=rate(sum(top1), len(qs)), topk=rate(sum(topk), len(qs)),
                 supported=len(qs) >= MIN_HALF_QUERIES)
        t = thr.get("value", float("nan"))
        if t == t:
            acc = [(bool(sug[q]) and sug[q][0][1] >= t, ok) for q, ok in zip(qs, top1)]
            h["accepted"] = rate(sum(a for a, _ in acc), len(qs))
            h["accepted_correct"] = rate(sum(a and ok for a, ok in acc), sum(a for a, _ in acc))
        res[half] = h
    return res


# ---------------------------------------------------------------- report

def render(res):
    L_ = []
    a = L_.append
    a("# Verified labels: what the model gets right (aggregate only)")
    a("")
    a("**These numbers are measured against the accepted labels on a sample, not against ground truth about the collection, and nothing here claims that any identity is correct.** "
      "An accepted label is one of two kinds, always shown separately: `verified` / `verified_by_source` (reviewers took part) and `museum_filename` "
      "(a name the museum wrote in a photograph's file name: accepted as the museum wrote it, NOT checked by us, never counted as reviewer-verified, never model output). "
      "A face is reviewer-verified only when "
      "two distinct reviewers agree (or one reviewer agrees with a file-name or typed-caption name). Reviewers can be wrong together. Wilson 95%% intervals treat items "
      "as independent although faces repeat within people and reviewers repeat across items, so they are optimistic. Cells with fewer than %d items say "
      "'insufficient data' and no rate is claimed. No names, file names or paths appear here; reviewers are reviewer_01, reviewer_02 ..." % MIN_CELL)
    a("")
    a("## 0. Inputs and answer-key size")
    a("")
    for line in res["inputs"]:
        a("- " + line)
    a("")
    a("| status | faces |")
    a("|---|---|")
    for s, n in res["status_counts"].items():
        a("| %s | %d |" % (s, n))
    a("")
    a("Accepted people (status verified, verified_by_source or museum_filename): %d; with faces in 2 or more distinct source photographs: %d. Model-independent accepted faces "
      "(evidence that does not come from accepted 'looks like' suggestions or from pair answers about them): %d." % (res["n_people"], res["n_people_2plus"], res["n_independent_good"]))
    a("")
    a("Accepted faces by label source: " + ", ".join("%s %d" % (k, v) for k, v in res["label_sources"].items()) + ". `museum_filename` = written by the museum in the file name, unchecked by us; "
      "`reviewer+museum_filename` = reviewers took part and the museum name agrees; `reviewer` = reviewers only.")
    a("")
    a("## 1. Reviewer reliability")
    a("")
    if not res["reliability"]:
        a("No reviewer data: nothing to report.")
    else:
        a("| reviewer | flagged | control suggestions accepted | face votes | overlap faces | agree with others | mean kappa (pairs computed / refused) |")
        a("|---|---|---|---|---|---|---|")
        for r in res["reliability"]:
            nc, na = int(r["n_control_answers"]), int(r["n_control_accepted"])
            ag = "n/a" if not int(r["n_overlap_faces"]) else "%s/%s" % (r["n_agree_faces"], r["n_overlap_faces"])
            k = r["mean_kappa"] if r["mean_kappa"] != "" else "refused (fewer than 10 overlapping items for every partner)"
            a("| %s | %s | %s | %s | %s | %s | %s (%s / %s) |" % (r["reviewer_id"], "yes" if int(r["flagged"]) else "no", "%d/%d" % (na, nc) if nc else "no controls answered",
                                                          r["n_face_votes"], r["n_overlap_faces"], ag, k, r["n_kappa_pairs_computed"], r["n_kappa_pairs_refused"]))
        a("")
        a("A reviewer who accepted a control suggestion (a deliberately weak candidate) is flagged: their accepted-suggestion answers carry no weight. "
          "Kappa is refused below 10 overlapping items. Pair controls judged 'Same' (all reviewers): %s." % fmt(res["reviewer_summary"]["pair_control_same"]))
    a("")
    a("## 2. (a) Precision of the model's suggestions")
    a("")
    pp = res["pair_precision"]
    a("From verified 'Same person?' pairs (>= 2 reviewers agree, or two verified identities; duplicate photographs counted once; same-source pairs excluded):")
    a("")
    a("| group | precision [Wilson 95%] |")
    a("|---|---|")
    a("| all suggestions | %s |" % fmt(pp["overall"]))
    for p, lab in (("sug_unid", "for unidentified photos"), ("sug_ident", "for identified photos")):
        a("| %s | %s |" % (lab, fmt(pp["by_prov"][p])))
    for b, r in pp["by_bin"].items():
        a("| score bin %s | %s |" % (b, fmt(r)))
    for k, r in pp["by_rank"].items():
        a("| rank %s | %s |" % (k, fmt(r)))
    a("")
    for tier, label in (("verified", "two or more unflagged reviewers agree"), ("single", "ONE unflagged reviewer (not verified; shown for scale only)")):
        ap = res["answer_precision"][tier]
        a("From face-labelling answers on non-control faces, candidate judged right when %s:" % label)
        a("")
        a("| group | precision [Wilson 95%] |")
        a("|---|---|")
        if not ap["by_rank"]:
            a("| no usable answers | no data |")
        for k, r in ap["by_rank"].items():
            a("| rank %s | %s |" % (k, fmt(r)))
        for b, r in ap["by_band"].items():
            a("| top suggestion, score band %s | %s |" % (b, fmt(r)))
        a("")
    a("## 3. (b) Recognition on verified identities")
    a("")
    rc = res["recognition"]
    if rc is None:
        a("**Unsupported: embeddings, face index or manifest not supplied.** No recognition accuracy is claimed.")
    else:
        a("Model-independent verified faces: %d, people: %d, people with faces in >= 2 distinct source photographs under the linking.py exclusion rules: %d "
          "(%d verified faces have no embedding row)." % (rc["n_faces"], rc["n_people"], rc["n_people_2plus"], rc["n_missing_embedding"]))
        a("")
        if not rc["supported"]:
            a("**Unsupported: at least %d verified people with 2 or more distinct photographs are needed; recognition accuracy is not claimed.**" % rc["min_people"])
        else:
            a("Leave-one-photograph-out, max similarity per person, distractors = the other verified people. People are split into validation and test halves "
              "(seed %d; whole person-units, never faces); the threshold (cosine at %.0f%% false accepts among validation different-person pairs) is chosen on validation "
              "people only. This test half belongs to this verified-people split; it is not the project's frozen final test." % (rc["seed"], 100 * rc["far"]))
            a("")
            a("| half | queries (people) | top-1 | top-%d | top-1 accepted at the validation threshold | correct among accepted |" % rc["k"])
            a("|---|---|---|---|---|---|")
            for half in ("validation", "test"):
                h = rc[half]
                if not h["supported"]:
                    a("| %s | %d (%d) | insufficient data (fewer than %d queries) | | | |" % (half, h["n_queries"], h["n_people"], MIN_HALF_QUERIES))
                else:
                    a("| %s | %d (%d) | %s | %s | %s | %s |" % (half, h["n_queries"], h["n_people"], fmt(h["top1"], MIN_HALF_QUERIES), fmt(h["topk"], MIN_HALF_QUERIES),
                                                               fmt(h.get("accepted", rate(0, 0)), MIN_HALF_QUERIES), fmt(h.get("accepted_correct", rate(0, 0)), MIN_HALF_QUERIES)))
            a("")
            a("The gallery holds only verified people, so this is easier than the open-set museum problem; queries of one person are correlated.")
    a("")
    a("## 4. (c) 'Looks like' acceptance and rubber-stamping")
    a("")
    ac = res["acceptance"]
    a("| reviewers | non-control faces accepted | controls accepted (rubber-stamp rate) |")
    a("|---|---|---|")
    for key, lab in (("all", "all"), ("unflagged", "unflagged only")):
        a("| %s | %s | %s |" % (lab, fmt(ac[key]["non_control"]), fmt(ac[key]["control"])))
    a("")
    a("A control's top suggestion is a deliberately weak candidate, so every acceptance there is a rubber-stamp or a wrong guess. Skipped faces are excluded.")
    a("")
    a("## 5. (d) Label error of file-name and typed-caption names")
    a("")
    se = res["source_error"]
    a("Among faces verified by two or more reviewers on model-independent evidence, share where the verified person differs from the source name:")
    a("")
    a("| source | differs from verified person [Wilson 95%] |")
    a("|---|---|")
    a("| file-name name | %s |" % fmt(se["filename"]))
    a("| typed caption name | %s |" % fmt(se["caption"]))
    a("")
    a("## 6. (e) Coverage: what the review gave the museum")
    a("")
    cv = res["coverage"]
    if cv["universe_known"]:
        a("- Unlabelled faces (faces of unidentified or album photographs with no clean file-name name): %d. With a verified identity: %s. Of these, model-independent: %s."
          % (cv["n_unlabelled"], fmt(cv["verified_unlabelled"], 1), fmt(cv["verified_unlabelled_independent"], 1)))
    else:
        a("- Unlabelled-face universe unknown (face index or manifest not supplied): coverage denominators are not available.")
    a("- **Suggestions for unlabelled faces judged right** (headline): verified 'Same person?' pairs for unidentified photos judged Same: %s; distinct unlabelled faces with at least one such verified-right suggestion: %d."
      % (fmt(cv["unid_pairs"], 1), cv["unid_faces_with_right_pair_suggestion"]))
    a("- Face-labelling answers on faces without a file-name name: faces whose suggestions were judged by two or more reviewers who agree: %d; of these with a right suggestion: %s. "
      "A further %d such faces have a right suggestion from ONE reviewer only (not verified)." % (cv["answer_faces_judged"], fmt(cv["answer_verdicts"], 1), cv["single_reviewer_right_faces"]))
    a("")
    a("Counts in this section are shown without the %d-item cut-off because they are headline counts, not rates to compare; read them with the sample sizes above." % MIN_CELL)
    a("")
    return "\n".join(L_) + "\n"
