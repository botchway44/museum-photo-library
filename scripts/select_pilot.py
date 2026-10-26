#!/usr/bin/env python
"""Task A4: select the annotation pilot. Writes data/private/pilot.csv and pilot.config.json."""
import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cv_experiments import pilot  # noqa: E402


def read_csv(p):
    with open(p, newline="") as f:
        return list(csv.DictReader(f))


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest() if Path(p).exists() else None


def main(argv=None):
    P = pilot.DEFAULTS
    ap = argparse.ArgumentParser(description=__doc__)
    d = ROOT / "data" / "private"
    ap.add_argument("--manifest", default=d / "manifest.csv")
    ap.add_argument("--detections", default=ROOT / "var" / "outputs" / "detections")
    ap.add_argument("--leads", default=d / "people_leads.csv")
    ap.add_argument("--source-groups", default=d / "source_groups.csv")
    ap.add_argument("--same-photo", default=d / "same_photo_pairs.csv")
    ap.add_argument("--dup-candidates", default=d / "dup_candidates.csv")
    ap.add_argument("--dup-decisions", default=d / "dup_decisions.csv")
    ap.add_argument("--out", default=d / "pilot.csv")
    ap.add_argument("--n", type=int, default=P["n"])
    ap.add_argument("--seed", type=int, default=P["seed"])
    ap.add_argument("--min-zero-face", type=int, default=P["min_zero_face"])
    ap.add_argument("--min-low-score", type=int, default=P["min_low_score"])
    ap.add_argument("--low-score-max", type=float, default=P["low_score_max"])
    a = ap.parse_args(argv)

    manifest = read_csv(a.manifest)
    det_dir = Path(a.detections)
    records = []
    for r in manifest:
        f = det_dir / f'{r["image_id"]}.json'
        if not f.exists():
            continue  # no detection result (listed in _failures.csv); cannot stratify
        scores = [x["score"] for x in json.loads(f.read_text())["faces"]]
        records.append({"image_id": r["image_id"], "category": r["category"], "width": int(r["width"]),
                        "height": int(r["height"]), "scores": scores})
    ids = [r["image_id"] for r in records]

    grouping = None
    sg = Path(a.source_groups)
    if sg.exists():
        rows = read_csv(sg)
        gcol = "source_group_id" if "source_group_id" in rows[0] else "group_id"
        grouping = {r["image_id"]: r[gcol] for r in rows}
        pairs, grouping_src = [], str(sg)
    else:
        pairs = []
        sp = Path(a.same_photo)
        if sp.exists():  # all kinds: same_photo and adjacent_exposure frames are one source group
            pairs += [(r["image_a"], r["image_b"]) for r in read_csv(sp)]
        dc = Path(a.dup_candidates)
        if dc.exists():
            rejected = set()
            if Path(a.dup_decisions).exists():
                rejected = {(r["image_id_a"], r["image_id_b"]) for r in read_csv(a.dup_decisions)
                            if r["decision"] == "reject"}
            pairs += [(r["image_id_a"], r["image_id_b"]) for r in read_csv(dc)
                      if (r["image_id_a"], r["image_id_b"]) not in rejected]
        grouping_src = "same_photo_pairs + dup_candidates (minus rejected)"
    groups = pilot.build_groups(ids, grouping, pairs)

    lead_ids = set()
    if Path(a.leads).exists():
        lead_ids = pilot.lead_image_ids(read_csv(a.leads), P["lead_kind"], P["lead_min_images"])
    rows = pilot.select_pilot(records, groups, lead_ids, a.n, a.seed, a.min_zero_face,
                              a.min_low_score, a.low_score_max)
    pilot.write_pilot_csv(rows, a.out)

    counts = pilot.stratum_counts(rows)
    cfg = {"n_requested": a.n, "n_selected": len(rows), "seed": a.seed, "min_zero_face": a.min_zero_face,
           "min_low_score": a.min_low_score, "low_score_max": a.low_score_max,
           "size_bins_long_edge_px": [list(b) for b in pilot.SIZE_BINS], "face_bins": list(pilot.FACE_BINS),
           "lead_rule": {"kind": P["lead_kind"], "min_images": P["lead_min_images"], "n_lead_images_in_pool": len(lead_ids)},
           "grouping": grouping_src, "n_candidates": len(records),
           "inputs_sha256": {"manifest": sha(a.manifest), "leads": sha(a.leads)},
           "stratum_counts": counts}
    cfg_path = Path(a.out).with_name("pilot.config.json")
    cfg_path.write_text(json.dumps(cfg, indent=1) + "\n")

    cat = {r["image_id"]: r for r in records}
    print(f"wrote {a.out} ({len(rows)} images) and {cfg_path}")
    print("by category:", dict(Counter(cat[i]["category"] for i, _, _ in rows)))
    print("by size bin:", dict(Counter(pilot.size_bin(cat[i]["width"], cat[i]["height"]) for i, _, _ in rows)))
    print("by face bin:", dict(Counter(pilot.face_bin(len(cat[i]["scores"])) for i, _, _ in rows)))
    print("zero-face:", sum(1 for i, _, _ in rows if not cat[i]["scores"]),
          " low-score-only:", sum(1 for i, _, _ in rows if cat[i]["scores"] and max(cat[i]["scores"]) < a.low_score_max),
          " repeated-lead:", sum(1 for i, _, _ in rows if i in lead_ids))
    print("strata:")
    for k, v in counts.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
