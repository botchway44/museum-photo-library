#!/usr/bin/env python
"""Build the verified-label answer key from all reviewer output (task A7). See docs/reference/VERIFIED_LABELS.md.

Reads (all optional): reviewer exports in --exports-dir (review CSV/JSON, per-user annotation CSVs, the combined annotation CSV, the suggestion log),
people_leads.csv, caption_names.csv, the alias files (person_aliases_rejected > person_aliases_confirmed > person_aliases > person_aliases_auto),
the same-photograph files, the face index and manifest, and the package data.json (pair provenance).
Writes into --out-dir (default data/private/, git-ignored): verified_faces.csv, verified_pairs.csv, reviewer_reliability.csv, reviewer_agreement.csv,
reviewer_map.csv (private: pseudonym -> reviewer), verified_suggestion_answers.csv, verified_gallery_leads.csv (people_leads format + face columns,
for a later change to consume) and verified_labels.config.json. Never writes an input file or any curated file (aliases, same-photograph, leads).
Deterministic: same inputs, same bytes.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import linking as L  # noqa: E402
from cv_experiments import verified as V  # noqa: E402


def read_rows(path):
    return L.read_rows(path) if path and Path(path).exists() else []


def main(argv=None):
    d = ROOT / "data/private"
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exports-dir", default=str(ROOT / "var/outputs/review_exports"))
    ap.add_argument("--out-dir", default=str(d))
    ap.add_argument("--people-leads", default=str(d / "people_leads.csv"))
    ap.add_argument("--caption-names", default=str(d / "caption_names.csv"))
    ap.add_argument("--aliases", default=str(d / "person_aliases.csv"))
    ap.add_argument("--aliases-confirmed", default=str(d / "person_aliases_confirmed.csv"))
    ap.add_argument("--aliases-auto", default=str(d / "person_aliases_auto.csv"))
    ap.add_argument("--aliases-rejected", default=str(d / "person_aliases_rejected.csv"))
    ap.add_argument("--no-confirmed-aliases", action="store_true", help="do not apply person_aliases_confirmed.csv")
    ap.add_argument("--no-auto-aliases", action="store_true", help="do not apply person_aliases_auto.csv (provisional)")
    ap.add_argument("--manifest", default=str(d / "manifest.csv"))
    ap.add_argument("--blind-subset", default=str(d / "blind_subset.csv"), help="the blind images: their file-name names are never accepted as labels here")
    ap.add_argument("--index", default=str(ROOT / "var/outputs/embeddings_index.csv"), help="face_id,image_id index (face counts per image)")
    ap.add_argument("--package-data", default=str(ROOT / "var/outputs/review_package/data.json"))
    ap.add_argument("--dup-candidates", default=str(d / "dup_candidates.csv"))
    ap.add_argument("--dup-decisions", default=str(d / "dup_decisions.csv"))
    ap.add_argument("--same-photo", default=str(d / "same_photo_pairs.csv"))
    ap.add_argument("--same-photo-confirmed", default=str(d / "same_photo_confirmed.csv"))
    ap.add_argument("--min-reviewers", type=int, default=2)
    ap.add_argument("--flag-min-control-accepts", type=int, default=1, help="control suggestions accepted before a reviewer is flagged (0 = never flag)")
    ap.add_argument("--emit-all-different", action="store_true", help="also write every different-person pair of verified faces (quadratic)")
    a = ap.parse_args(argv)

    out = Path(a.out_dir)
    outputs = {n: out / n for n in ("verified_faces.csv", "verified_pairs.csv", "reviewer_reliability.csv", "reviewer_agreement.csv", "reviewer_map.csv",
                                    "verified_suggestion_answers.csv", "verified_gallery_leads.csv", "ambiguous_filename_leads.csv", "verified_labels.config.json")}
    inputs = [a.blind_subset, a.people_leads, a.caption_names, a.aliases, a.aliases_confirmed, a.aliases_auto, a.aliases_rejected, a.manifest, a.index, a.package_data,
              a.dup_candidates, a.dup_decisions, a.same_photo, a.same_photo_confirmed]
    V.check_outputs(outputs.values(), inputs)

    inp = V.read_exports(a.exports_dir)
    aliases, alias_rep = V.load_alias_map(a.aliases, a.aliases_confirmed, a.aliases_auto, a.aliases_rejected,
                                          use_confirmed=not a.no_confirmed_aliases, use_auto=not a.no_auto_aliases)
    manifest = read_rows(a.manifest)
    index = read_rows(a.index)
    face_image = {r["face_id"]: r["image_id"] for r in index}
    faces_of_image = {}
    for f, im in face_image.items():
        faces_of_image.setdefault(im, set()).add(f)
    pair_meta = {}
    if Path(a.package_data).exists():
        pair_meta = {p["id"]: p for p in json.loads(Path(a.package_data).read_text()).get("pairs", [])}
    groups = V.image_groups(manifest, L.read_dup_pairs(a.dup_candidates, a.dup_decisions), read_rows(a.same_photo), read_rows(a.same_photo_confirmed),
                            extra_images=set(face_image.values()))
    leads = read_rows(a.people_leads)
    blind = {r["image_id"] for r in read_rows(a.blind_subset)}
    res = V.build(inp, aliases, leads, read_rows(a.caption_names), face_image, faces_of_image, pair_meta, groups,
                  a.min_reviewers, a.flag_min_control_accepts, a.emit_all_different, blind_images=blind)
    # file-name leads that are ambiguous ('Possibly', '?', 'or'...): never accepted, listed here for the project owner (private, git-ignored)
    V.write_csv(outputs["ambiguous_filename_leads.csv"], ["person_key", "display_name", "kind", "image_ids", "album"],
                [r for r in leads if r.get("kind") == "uncertain"])

    V.write_csv(outputs["verified_faces.csv"], V.FACE_COLUMNS, res["faces"])
    V.write_csv(outputs["verified_pairs.csv"], V.PAIR_COLUMNS, res["pairs"])
    V.write_csv(outputs["reviewer_reliability.csv"], V.RELIABILITY_COLUMNS, res["reliability"])
    V.write_csv(outputs["reviewer_agreement.csv"], V.AGREEMENT_COLUMNS, res["agreement"])
    V.write_csv(outputs["reviewer_map.csv"], ["reviewer_id", "reviewer"], res["reviewer_map"])
    V.write_csv(outputs["verified_suggestion_answers.csv"], V.ANSWER_COLUMNS, res["answers"])
    V.write_csv(outputs["verified_gallery_leads.csv"], V.GALLERY_COLUMNS, res["gallery"])
    from collections import Counter
    cfg = dict(script="scripts/analysis/build_verified_labels.py", version=V.VERSION, args=V.relative_args(vars(a), ROOT), aliases=alias_rep,
               input_files=[dict(name=n, kind=k, rows=r) for n, k, r in inp.files], skipped_files=[dict(name=n, why=w) for n, w in inp.skipped],
               input_sha256={Path(p).name: V.sha256_file(p) for p in inputs if V.sha256_file(p)},
               counts=dict(faces=len(res["faces"]), pairs=len(res["pairs"]), reviewers=len(res["reliability"]),
                           statuses=dict(sorted(Counter(r["status"] for r in res["faces"]).items())),
                           label_sources=dict(sorted(Counter(r["label_source"] for r in res["faces"] if r["label_source"]).items())),
                           alias_status_of_good=dict(sorted(Counter(r["alias_status"] for r in res["faces"] if r["status"] in V.GOOD).items()))),
               report=res["report"])
    outputs["verified_labels.config.json"].write_text(json.dumps(cfg, indent=1, sort_keys=True) + "\n")

    print("files read: %s" % (", ".join("%s(%s:%d)" % f for f in inp.files) or "none (no exports found)"))
    for n, w in inp.skipped:
        print("SKIPPED %s: %s" % (n, w))
    for name, r in alias_rep.items():
        if name != "dropped":
            print("alias file %-26s %s rows=%d%s" % (name, "USED" if r["used"] else ("present, not used" if r["exists"] else "absent"), r["rows"], ""))
    print("alias edges dropped: %s" % (alias_rep["dropped"] or "none"))
    print("reviewers: %d, flagged: %d" % (len(res["reliability"]), res["report"].get("flagged_reviewers", 0)))
    print("faces by status: %s" % cfg["counts"]["statuses"])
    print("accepted faces by label source: %s" % cfg["counts"]["label_sources"])
    print("alias status relied on by verified faces: %s" % cfg["counts"]["alias_status_of_good"])
    print("pairs: %d" % len(res["pairs"]))
    print("notes: %s" % dict(res["report"]))
    return res


if __name__ == "__main__":
    main()
