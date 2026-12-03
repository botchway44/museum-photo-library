#!/usr/bin/env python
"""Evaluate a trained adapter against the raw embeddings, same protocol for both. See docs/archive/ADAPTER.md.

Default: held-out TEST persons from adapter_split.json (weak filename labels; the test split is
evaluated once per adapter, a second run refuses unless --allow-retest, which is then flagged).
Validation persons are reported for information. --verified-labels: use verified faces
(scripts/analysis/build_verified_labels.py) as the held-out set instead; the adapter must have been trained
with the same --verified-labels so its images/groups/people were barred from training.
Writes an aggregate report (no names, no ids) and a config record next to it.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import adapt as A  # noqa: E402

METRICS = [("top1", "top-1 (leave-one-image-out)"), ("topk", "top-5 (leave-one-image-out)"), ("auc", "pair AUC"),
           ("tpr@0.01", "TPR at FPR 1%"), ("tpr@0.05", "TPR at FPR 5%")]


def build_parser():
    d = ROOT / "data/private"
    v = ROOT / "var/outputs"
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--manifest", default=str(d / "manifest.csv"))
    ap.add_argument("--embeddings", default=str(v / "embeddings.npy"))
    ap.add_argument("--index", default=str(v / "embeddings_index.csv"))
    ap.add_argument("--same-photo", default=str(d / "same_photo_pairs.csv"))
    ap.add_argument("--dup-candidates", default=str(d / "dup_candidates.csv"))
    ap.add_argument("--dup-decisions", default=str(d / "dup_decisions.csv"))
    ap.add_argument("--source-groups", default=str(d / "source_groups.csv"))
    ap.add_argument("--alias-files", nargs="*", default=[str(d / n) for n in (
        "person_aliases.csv", "person_aliases_auto.csv", "person_aliases_confirmed.csv", "person_alias_suggestions.csv")])
    ap.add_argument("--pilot", default=str(d / "pilot_v1_frozen.csv"))
    ap.add_argument("--blind", default=str(d / "blind_subset.csv"))
    ap.add_argument("--adapter", default=str(v / "adapter/adapter.npz"))
    ap.add_argument("--split", default=str(d / "adapter_split.json"))
    ap.add_argument("--verified-labels", default=None, help="verified_faces.csv: held-out set = verified faces (clearly labelled in the report)")
    ap.add_argument("--report", default=None, help="default docs/results/adapter_experiment.md (adapter_experiment_verified.md with --verified-labels)")
    ap.add_argument("--n-boot", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--allow-retest", action="store_true", help="evaluate the test split again (flagged in the report)")
    return ap


def ci_s(ci):
    return "[%.3f, %.3f]" % ci


def verdict(res, rel):
    lines = []
    for key, label in (("top1", "top-1"), ("auc", "pair AUC")):
        r = res[key]
        lo, hi = r["diff_ci"]
        if lo != lo:
            word = "undefined"
        elif lo > 0:
            word = "gain (interval above 0)"
        elif hi < 0:
            word = "WORSE (interval below 0)"
        else:
            word = "inconclusive (interval spans 0)"
        if rel["insufficient"]:
            word += " [UNRELIABLE: insufficient data]"
        lines.append("- %s: difference %+.3f, 95%% interval %s -> %s" % (label, r["diff"], ci_s(r["diff_ci"]), word))
    if rel["insufficient"]:
        lines.append("- INSUFFICIENT DATA (%s). All numbers on this split are UNRELIABLE and must not be used to claim a gain or a loss." % rel["why"])
    return lines


def table(res, rel, a_name="raw (baseline)", b_name="adapter"):
    out = ["| metric | %s [95%% CI] | %s [95%% CI] | adapter minus baseline [95%% paired CI] |" % (a_name, b_name), "|---|---|---|---|"]
    for key, label in METRICS:
        r = res[key]
        out.append("| %s | %.3f %s | %.3f %s | %+.3f %s |" % (label, r["a"], ci_s(r["a_ci"]), r["b"], ci_s(r["b_ci"]), r["diff"], ci_s(r["diff_ci"])))
    return out


def section(title, ev_a, ev_b, n_boot, seed, note=""):
    rel = A.reliability(ev_a)
    res = A.paired_bootstrap(ev_a, ev_b, n_boot, seed)
    s = ["### " + title, ""]
    if note:
        s += [note, ""]
    s += ["Held-out persons contributing queries: **%d**; queries: **%d**; gallery faces: %d; people in gallery (distractor pool, held-out only): %d; "
          "same-person pairs: %d; different-person pairs: %d." % (rel["persons"], rel["queries"], ev_a["n_gallery_faces"], ev_a["n_people"],
                                                                  int(ev_a["pair_same"].sum()), int((~ev_a["pair_same"]).sum()))]
    if rel["insufficient"]:
        s += ["", "**INSUFFICIENT DATA: %s. The numbers below are printed but UNRELIABLE.**" % rel["why"]]
    if ev_a["n_people"] <= ev_a["k"]:
        s += ["", "Top-5 is trivially 1.0 or near it when the gallery has at most 5 people."]
    s += [""] + table(res, rel) + ["", "Read:"] + verdict(res, rel) + [""]
    return s, res, rel


def main(argv=None):
    a = build_parser().parse_args(argv)
    adapter_path = Path(a.adapter)
    cfg = json.loads(Path(str(adapter_path) + ".config.json").read_text())
    ad = A.Adapter.load(adapter_path)
    proj = A.load_project(a.manifest, a.embeddings, a.index, a.same_photo, a.dup_candidates, a.dup_decisions,
                          a.source_groups, a.alias_files, a.pilot, a.blind)
    ctx, emb = proj["ctx"], proj["emb"]
    fg = ctx["face_group"]
    emb_t = ad.transform(emb)
    report = Path(a.report) if a.report else ROOT / "docs/results" / ("adapter_experiment_verified.md" if a.verified_labels else "adapter_experiment.md")
    rec = dict(version=A.VERSION, n_boot=a.n_boot, seed=a.seed, adapter_sha256=A.sha256_file(adapter_path),
               adapter_config=dict(chosen=cfg.get("chosen"), seed=cfg.get("seed")), mode="verified" if a.verified_labels else "weak_filename_labels")

    lines = ["# Adapter experiment (%s)" % ("VERIFIED labels" if a.verified_labels else "weak filename labels, dry run"), "",
             "Aggregate numbers only. No names, ids or images. Never an identity accuracy claim.", ""]
    if not a.verified_labels:
        lines += ["**Dry run on WEAK labels.** Person labels are derived from file names (aliases NOT applied, because they use face "
                  "similarity and would be circular). Filenames are leads, not ground truth; some are wrong or mean a different person. "
                  "The real verdict needs verified reviewer labels (`--verified-labels`).", ""]
    else:
        lines += ["**Held-out set = VERIFIED reviewer labels** (status and independent_status verified/verified_by_source). "
                  "Not comparable with the weak-label dry run.", ""]
    lines += ["Adapter: %s, chosen on validation persons only: `%s`. Training: %d people / %d labelled faces (%d people with a same-person pair across different photographs), unsupervised pool %d faces. Pilot and blind images and their same-photograph groups excluded from all training." % (
                  ad.kind, json.dumps(cfg["chosen"], sort_keys=True), cfg["n_train_people"], cfg["n_labelled_train_faces"],
                  cfg.get("n_train_people_with_same_person_pair", -1), cfg["n_pool_faces"]), "",
              "Protocol (identical for baseline and adapter): the gallery is the held-out people's faces only; every face with another face of the "
              "same person in a different exclusion group (same photograph / near-duplicate / same source) is a query; its own group is removed; "
              "top-k lists distinct people. Pairs: same-person vs different-person cosines across different groups, AUC and TPR at fixed FPR. "
              "Intervals: person-level bootstrap (%d resamples, seed %d); differences use the same resampled persons for both systems. "
              "Because the distractor pool is only the held-out people, top-k is easier than the full-gallery figures in poc_linking_report.md and "
              "is not comparable with them." % (a.n_boot, a.seed), ""]

    if a.verified_labels:
        if not cfg.get("verified_excluded"):
            print("REFUSING: this adapter was trained without --verified-labels, so verified images may be in its training data. "
                  "Retrain with train_adapter.py --verified-labels.", file=sys.stderr)
            return 3
        gal, skipped, vimg, vper = A.read_verified_faces(a.verified_labels, proj["face_ids"])
        rec["verified_faces_used"] = len(gal)
        rec["verified_skipped"] = skipped
        lines += ["Verified faces used: %d (skipped: %s)." % (len(gal), json.dumps(skipped, sort_keys=True)), ""]
        if not gal:
            lines += ["**No verified faces available yet. Nothing was evaluated.**", ""]
            rec["evaluated"] = False
        else:
            ev0, ev1 = A.eval_system(emb, gal, fg, a.k), A.eval_system(emb_t, gal, fg, a.k)
            s, res, rel = section("Verified held-out set", ev0, ev1, a.n_boot, a.seed)
            lines += s
            rec.update(evaluated=True, reliability=rel)
    else:
        split = json.loads(Path(a.split).read_text())
        if A.sha256_file(a.split) != cfg.get("split_sha256"):
            print("REFUSING: split file does not match the one the adapter was trained with.", file=sys.stderr)
            return 3
        guard = Path(str(adapter_path) + ".test_eval.json")
        retest = guard.exists()
        if retest and not a.allow_retest:
            print("REFUSING: the test split was already evaluated for this adapter (%s). Pass --allow-retest to repeat; "
                  "the report will say so." % guard, file=sys.stderr)
            return 3
        val = set(split["validation"])
        test = set(split["test"])
        vgal = [g for g in ctx["gallery"] if g[1] in val]
        tgal = [g for g in ctx["gallery"] if g[1] in test]
        s, vres, vrel = section("Validation persons (used to choose the adapter's hyperparameters; optimistic for the adapter, information only)",
                                A.eval_system(emb, vgal, fg, a.k), A.eval_system(emb_t, vgal, fg, a.k), a.n_boot, a.seed)
        note = "TEST persons: never used for training or selection."
        if retest:
            note = "**RETEST: the test split had already been evaluated for this adapter; this repeat is not a clean held-out result.**"
        t, tres, trel = section("Test persons (held out)", A.eval_system(emb, tgal, fg, a.k), A.eval_system(emb_t, tgal, fg, a.k),
                                a.n_boot, a.seed, note)
        d1, da = tres["top1"], tres["auc"]
        if trel["insufficient"]:
            head = ("**Summary: INSUFFICIENT DATA (%s). On %d held-out persons / %d queries the adapter shows no detectable change and the data "
                    "cannot show one either way. No gain is claimed.**" % (trel["why"], trel["persons"], trel["queries"]))
        elif d1["diff_ci"][0] > 0 and da["diff_ci"][0] > 0:
            head = "**Summary: gain on held-out persons (top-1 and pair AUC intervals above 0), still on WEAK filename labels.**"
        elif d1["diff_ci"][1] < 0 or da["diff_ci"][1] < 0:
            head = "**Summary: the adapter is WORSE on held-out persons.**"
        else:
            head = "**Summary: inconclusive (intervals span 0).**"
        lines += [head, ""] + t + s
        guard.write_text(json.dumps(dict(adapter_sha256=rec["adapter_sha256"], n_boot=a.n_boot, seed=a.seed, retest=retest), sort_keys=True))
        rec.update(evaluated=True, test_reliability=trel, validation_reliability=vrel, retest=retest,
                   n_split=dict(train=len(split["train"]), validation=len(split["validation"]), test=len(split["test"])))

    lines += ["## What it would take to trust a gain", "",
              "- At least %d held-out persons and %d queries on verified (reviewer-agreed, model-independent) labels, not filename leads." % (A.MIN_PERSONS, A.MIN_QUERIES),
              "- A paired person-level interval for the difference that excludes 0 on both top-1 and pair AUC, on a test set that was evaluated once.",
              "- More training people with 2 or more distinct photographs than the handful available now; with a 512-d embedding and this few same-person samples, a learned map mostly fits noise.",
              "- The same result when re-split with another seed.", ""]
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(lines))
    Path(str(report) + ".config.json").write_text(json.dumps(rec, indent=1, sort_keys=True, default=str))
    print("\n".join(l for l in lines if l.startswith(("###", "- top-1", "- pair AUC", "- INSUFF", "Held-out persons"))))
    print("wrote", report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
