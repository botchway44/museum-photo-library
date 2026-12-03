#!/usr/bin/env python
"""Measure the model using ONLY verified labels (task A7). Reads the outputs of scripts/analysis/build_verified_labels.py (data/private/) and writes
docs/results/verified_labels.md (aggregate numbers only, no names/files/paths) plus <out>.config.json. Missing inputs give 'insufficient data' /
'unsupported' statements, never invented numbers. Usage: .venv/bin/python scripts/analysis/eval_verified.py [--min-people 20] [--seed 0]
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import linking as L  # noqa: E402
from cv_experiments import people as P  # noqa: E402
from cv_experiments import verified as V  # noqa: E402
from cv_experiments import verified_eval as VE  # noqa: E402


def rows(path):
    return L.read_rows(path) if path and Path(path).exists() else []


def main(argv=None):
    d = ROOT / "data/private"
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--verified-dir", default=str(d), help="folder with the build outputs")
    ap.add_argument("--manifest", default=str(d / "manifest.csv"))
    ap.add_argument("--people-leads", default=str(d / "people_leads.csv"))
    ap.add_argument("--embeddings", default=str(ROOT / "var/outputs/embeddings.npy"))
    ap.add_argument("--index", default=str(ROOT / "var/outputs/embeddings_index.csv"))
    ap.add_argument("--dup-candidates", default=str(d / "dup_candidates.csv"))
    ap.add_argument("--dup-decisions", default=str(d / "dup_decisions.csv"))
    ap.add_argument("--same-photo", default=str(d / "same_photo_pairs.csv"))
    ap.add_argument("--same-photo-confirmed", default=str(d / "same_photo_confirmed.csv"))
    ap.add_argument("--aliases", nargs="*", default=[str(d / "person_aliases.csv"), str(d / "person_alias_suggestions.csv"), str(d / "person_aliases_confirmed.csv"),
                                                    str(d / "person_aliases_auto.csv")], help="alias-style files used ONLY to keep possibly-same people in one split half")
    ap.add_argument("--min-people", type=int, default=VE.MIN_PEOPLE)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--far", type=float, default=0.01)
    ap.add_argument("--out", default=str(ROOT / "docs/results/verified_labels.md"))
    ap.add_argument("--split-out", default=str(d / "verified_split.json"))
    a = ap.parse_args(argv)

    vd = Path(a.verified_dir)
    faces = rows(vd / "verified_faces.csv")
    pairs = rows(vd / "verified_pairs.csv")
    answers = rows(vd / "verified_suggestion_answers.csv")
    rel = rows(vd / "reviewer_reliability.csv")
    cfgp = vd / "verified_labels.config.json"
    bcfg = json.loads(cfgp.read_text()) if cfgp.exists() else {}
    V.check_outputs([a.out, a.out + ".config.json", a.split_out], [a.manifest, a.people_leads, a.embeddings, a.index, a.dup_candidates, a.dup_decisions,
                                                                 a.same_photo, a.same_photo_confirmed] + list(a.aliases))

    manifest = rows(a.manifest)
    index = rows(a.index)
    lead_images = set()
    for r in rows(a.people_leads):
        if r.get("kind") == "single":
            lead_images |= set(json.loads(r.get("image_ids") or "[]"))
    category = {r["image_id"]: r.get("category", "") for r in manifest}
    universe = None
    if index and manifest:
        universe = {r["face_id"] for r in index if category.get(r["image_id"]) in ("unidentified", "album") and r["image_id"] not in lead_images}

    verdicts = VE.answer_verdicts(answers)
    good = [r for r in faces if r["status"] in V.ACCEPTED]
    groups_by = {}
    for r in good:
        groups_by.setdefault(r["person_key"], set()).add(r["image_id"])
    img_group = {}
    if manifest:
        img_group = V.image_groups(manifest, L.read_dup_pairs(a.dup_candidates, a.dup_decisions), rows(a.same_photo), rows(a.same_photo_confirmed))
    n2 = sum(1 for ims in groups_by.values() if len({img_group.get(i, i) for i in ims}) >= 2)

    rec = None
    if faces and index and manifest and Path(a.embeddings).exists():
        face_ids, face_images, emb = L.load_faces(a.embeddings, a.index)
        fg = [img_group.get(im, im) for im in face_images]
        rec = VE.recognition(emb, {f: i for i, f in enumerate(face_ids)}, fg, faces, P.load_alias_pairs(*a.aliases), a.seed, 5, a.far, a.min_people)
        if rec.get("split"):
            Path(a.split_out).write_text(json.dumps(dict(seed=a.seed, validation=rec["split"]["validation"], test=rec["split"]["test"], units=rec["split"]["units"]), indent=1))

    st = Counter(r["status"] for r in faces)
    al = bcfg.get("aliases", {})
    inputs = ["verified faces table: %d rows; verified pairs: %d rows; reviewers: %d; suggestion answers: %d." % (len(faces), len(pairs), len(rel), len(answers))]
    if al:
        inputs.append("alias files used for the build: " + "; ".join("%s %s (%d rows)" % (k, "USED" if v["used"] else ("present, not used" if v["exists"] else "absent"), v["rows"])
                                                                   for k, v in al.items() if k != "dropped") + "; edges dropped: %s." % (al.get("dropped") or "none"))
        inputs.append("alias status relied on by verified faces: %s." % bcfg.get("counts", {}).get("alias_status_of_good", {}))
    else:
        inputs.append("no build config found: alias files used are unknown.")
    if not faces and not pairs and not answers:
        inputs.append("**No verified-label data found. Run scripts/analysis/build_verified_labels.py after collecting reviewer exports; every number below is empty.**")
    res = dict(inputs=inputs, status_counts={s: st.get(s, 0) for s in V.STATUSES}, n_people=len(groups_by), n_people_2plus=n2,
               n_independent_good=sum(1 for r in faces if r["independent_status"] in V.ACCEPTED),
               label_sources={s: sum(1 for r in faces if r["status"] in V.ACCEPTED and r.get("label_source") == s) for s in V.LABEL_SOURCES}, reliability=rel, reviewer_summary=VE.reviewer_summary(rel) if rel else
               dict(n=0, flagged=0, pair_control_same=VE.rate(0, 0)),
               pair_precision=VE.pair_precision(pairs), answer_precision={t: VE.answer_precision(verdicts, t) for t in ("verified", "single")},
               recognition=rec, acceptance=VE.acceptance(answers), source_error=VE.source_error(faces), coverage=VE.coverage(faces, pairs, verdicts, universe))
    md = VE.render(res)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md)
    cfg = dict(script="scripts/analysis/eval_verified.py", version=V.VERSION, args=V.relative_args(vars(a), ROOT), min_cell=VE.MIN_CELL, min_people=a.min_people,
               input_sha256={Path(p).name: V.sha256_file(p) for p in [vd / "verified_faces.csv", vd / "verified_pairs.csv", vd / "verified_suggestion_answers.csv",
                                                                    vd / "reviewer_reliability.csv", cfgp] if V.sha256_file(p)})
    Path(a.out + ".config.json").write_text(json.dumps(cfg, indent=1, sort_keys=True) + "\n")
    print(md)
    return res


if __name__ == "__main__":
    main()
