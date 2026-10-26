#!/usr/bin/env python
"""Task A4: select the annotation pilot. Writes data/private/pilot.csv and pilot.config.json.

Reproducibility modes (none of them change the pilot selection itself):
  --freeze  copy pilot.csv to pilot_v1_frozen.csv and record fingerprints of EVERY input in pilot.config.json
  --check   report drift (inputs changed since the freeze, frozen file edited, or a fresh selection that would
            differ) without writing anything; exit 1 when drift is found
The annotation page and the scorer read the frozen file by default.
"""
import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cv_experiments import pilot  # noqa: E402

FROZEN_NAME = "pilot_v1_frozen.csv"
V1_NOTE = ("pilot v1 was selected with every same_photo_pairs row (including kind 'adjacent_exposure') as a grouping edge. "
           "Those pairs chain: the largest source group has 112 images. New selections exclude adjacent_exposure pairs "
           "unless they are also criterion-1/2 same-photo pairs. v1 itself is frozen and unchanged.")


def read_csv(p):
    with open(p, newline="") as f:
        return list(csv.DictReader(f))


def input_paths(a):
    return {"manifest": a.manifest, "people_leads": a.leads, "same_photo_pairs": a.same_photo,
            "dup_candidates": a.dup_candidates, "dup_decisions": a.dup_decisions,
            "source_groups": a.source_groups, "detections_dir_manifest": a.detections}


def build_selection(a, adjacent_policy, params=None):
    """Pure computation of the pilot from the current inputs. Returns dict with rows and bookkeeping."""
    P = pilot.DEFAULTS
    params = params or {"n": a.n, "seed": a.seed, "min_zero_face": a.min_zero_face,
                        "min_low_score": a.min_low_score, "low_score_max": a.low_score_max}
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

    grouping, pairs, sp_rows = None, [], []
    sg = Path(a.source_groups)
    if sg.exists():
        rows = read_csv(sg)
        gcol = "source_group_id" if "source_group_id" in rows[0] else "group_id"
        grouping = {r["image_id"]: r[gcol] for r in rows}
        grouping_src = str(sg)
    else:
        sp = Path(a.same_photo)
        if sp.exists():
            sp_rows = read_csv(sp)
            pairs += pilot.same_photo_pair_list(sp_rows, adjacent_policy)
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
    rows = pilot.select_pilot(records, groups, lead_ids, params["n"], params["seed"], params["min_zero_face"],
                              params["min_low_score"], params["low_score_max"])
    return {"rows": rows, "records": records, "lead_ids": lead_ids, "grouping_src": grouping_src, "params": params,
            "sp_rows": sp_rows, "ids": ids}


def adjacency_report(a):
    """Largest same-photo source group with and without the adjacent_exposure pairs (computed from current data)."""
    sp = Path(a.same_photo)
    if not sp.exists():
        return None
    rows = read_csv(sp)
    ids = sorted({r[k] for r in rows for k in ("image_a", "image_b")})
    out = {}
    for pol in (pilot.POLICY_LEGACY, pilot.POLICY_NO_ADJACENT):
        sizes = pilot.component_sizes(ids, pilot.same_photo_pair_list(rows, pol))
        out[pol] = {"largest_group": sizes[0] if sizes else 0, "n_groups_ge2": sum(1 for s in sizes if s >= 2)}
    out["n_adjacent_exposure_pairs"] = sum(1 for r in rows if r.get("kind") == pilot.ADJACENT_KIND)
    return out


def write_selection(a, sel):
    rows = sel["rows"]
    pilot.write_pilot_csv(rows, a.out)
    counts = pilot.stratum_counts(rows)
    P = pilot.DEFAULTS
    p = sel["params"]
    cfg = {"n_requested": p["n"], "n_selected": len(rows), "seed": p["seed"], "min_zero_face": p["min_zero_face"],
           "min_low_score": p["min_low_score"], "low_score_max": p["low_score_max"],
           "size_bins_long_edge_px": [list(b) for b in pilot.SIZE_BINS], "face_bins": list(pilot.FACE_BINS),
           "lead_rule": {"kind": P["lead_kind"], "min_images": P["lead_min_images"], "n_lead_images_in_pool": len(sel["lead_ids"])},
           "grouping": sel["grouping_src"], "adjacent_exposure_policy": a.adjacent_policy,
           "n_candidates": len(sel["records"]),
           "inputs_sha256": pilot.fingerprint_inputs(input_paths(a)),
           "adjacent_exposure_report": adjacency_report(a),
           "stratum_counts": counts}
    cfg_path = Path(a.out).with_name("pilot.config.json")
    cfg_path.write_text(json.dumps(cfg, indent=1) + "\n")
    return cfg_path


def selection_fingerprint(rows):
    import hashlib
    return hashlib.sha256("\n".join(",".join(r) for r in rows).encode()).hexdigest()


def fresh_selection_state(a, cfg, ref_path):
    """Re-run the selection with the recorded parameters/policy (in memory) and compare with ref_path."""
    policy = cfg.get("adjacent_exposure_policy", pilot.POLICY_LEGACY)
    params = {k: cfg[k] for k in ("seed", "min_zero_face", "min_low_score", "low_score_max")}
    params["n"] = cfg["n_requested"]
    now = build_selection(a, policy, params)["rows"]
    have = [(r["image_id"], r["stratum"], r["reason"]) for r in read_csv(ref_path)]
    ih, inow = {x[0] for x in have}, {x[0] for x in now}
    return {"policy": policy, "sha256": selection_fingerprint(now), "matches_frozen": have == now,
            "n_added": len(inow - ih), "n_removed": len(ih - inow)}


def freeze(a):
    d = Path(a.out).parent
    src, dst, cfg_path = Path(a.out), d / FROZEN_NAME, d / "pilot.config.json"
    if not src.exists() or not cfg_path.exists():
        print("cannot freeze: pilot.csv or pilot.config.json missing", file=sys.stderr)
        return 2
    if dst.exists() and dst.read_bytes() != src.read_bytes():
        print(f"REFUSING: {dst} already exists and differs from {src}; a frozen pilot is never overwritten.", file=sys.stderr)
        return 2
    if not dst.exists():
        dst.write_bytes(src.read_bytes())
    cfg = json.loads(cfg_path.read_text())
    cfg.setdefault("adjacent_exposure_policy", pilot.POLICY_LEGACY)  # v1 used every same-photo row
    cfg["frozen"] = {"file": FROZEN_NAME, "sha256": pilot.sha_file(dst), "n_images": len(read_csv(dst)),
                     "inputs_sha256_at_freeze": pilot.fingerprint_inputs(input_paths(a)),
                     "adjacent_exposure_policy_v1": pilot.POLICY_LEGACY,
                     "adjacent_exposure_report": adjacency_report(a), "note": V1_NOTE,
                     "fresh_selection_at_freeze": fresh_selection_state(a, cfg, dst)}
    cfg_path.write_text(json.dumps(cfg, indent=1) + "\n")
    print(f"froze {dst} (sha256 {cfg['frozen']['sha256'][:16]}...) and recorded fingerprints of {len(cfg['frozen']['inputs_sha256_at_freeze'])} inputs in {cfg_path}")
    return 0


def check(a):
    """Report drift. Writes nothing."""
    d = Path(a.out).parent
    cfg_path, frozen = d / "pilot.config.json", d / FROZEN_NAME
    drift = []
    if not cfg_path.exists():
        print("no pilot.config.json", file=sys.stderr)
        return 2
    cfg = json.loads(cfg_path.read_text())
    fz = cfg.get("frozen")
    if not fz:
        drift.append("pilot.config.json has no 'frozen' record: run --freeze once")
        recorded = cfg.get("inputs_sha256", {})
    else:
        recorded = fz["inputs_sha256_at_freeze"]
        if not frozen.exists():
            drift.append(f"{FROZEN_NAME} is missing")
        elif pilot.sha_file(frozen) != fz["sha256"]:
            drift.append(f"{FROZEN_NAME} was MODIFIED after the freeze")
    drift += ["input " + x for x in pilot.compare_fingerprints(recorded, pilot.fingerprint_inputs(input_paths(a)))]
    ref = frozen if frozen.exists() else Path(a.out)
    policy = cfg.get("adjacent_exposure_policy", pilot.POLICY_LEGACY)
    fresh = fresh_selection_state(a, cfg, ref)
    rec = (fz or {}).get("fresh_selection_at_freeze")
    if rec and fresh["sha256"] != rec["sha256"]:
        drift.append(f"a fresh selection from the current inputs now differs from the one recorded at freeze ({fresh['n_added']} added / {fresh['n_removed']} removed vs {ref.name})")
    if not fresh["matches_frozen"]:
        print(f"NOTE: current inputs no longer reproduce {ref.name} ({fresh['n_added']} image(s) would be added, "
              f"{fresh['n_removed']} removed). The frozen file is authoritative; this is recorded, not an error.")
    rep = adjacency_report(a)
    if rep:
        print(f"adjacent_exposure chain report: legacy largest group {rep[pilot.POLICY_LEGACY]['largest_group']} images, "
              f"without adjacent_exposure pairs {rep[pilot.POLICY_NO_ADJACENT]['largest_group']} (pilot v1 policy: {policy})")
    if drift:
        print("DRIFT detected (nothing was changed):")
        for x in drift:
            print("  -", x)
        return 1
    print(f"no drift since freeze: {len(read_csv(ref))} images, {len(recorded)} recorded inputs unchanged")
    return 0


def main(argv=None):
    P = pilot.DEFAULTS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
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
    ap.add_argument("--adjacent-policy", choices=[pilot.POLICY_NO_ADJACENT, pilot.POLICY_LEGACY], default=pilot.POLICY_NO_ADJACENT,
                    help="how same_photo_pairs 'adjacent_exposure' rows group images (default: excluded unless criterion 1/2)")
    ap.add_argument("--freeze", action="store_true", help="freeze the current pilot.csv + fingerprint all inputs")
    ap.add_argument("--check", action="store_true", help="report drift; write nothing")
    ap.add_argument("--force", action="store_true", help="allow overwriting pilot.csv although a frozen v1 exists")
    a = ap.parse_args(argv)

    if a.check:
        return check(a)
    if a.freeze:
        return freeze(a)
    if (Path(a.out).parent / FROZEN_NAME).exists() and Path(a.out).name == "pilot.csv" and not a.force:
        print(f"REFUSING: pilot v1 is frozen ({FROZEN_NAME}). Write a new pilot with --out data/private/pilot_v2.csv "
              "(or pass --force to overwrite pilot.csv).", file=sys.stderr)
        return 2
    sel = build_selection(a, a.adjacent_policy)
    cfg_path = write_selection(a, sel)
    rows, records, lead_ids = sel["rows"], sel["records"], sel["lead_ids"]
    cat = {r["image_id"]: r for r in records}
    print(f"wrote {a.out} ({len(rows)} images) and {cfg_path}")
    print("by category:", dict(Counter(cat[i]["category"] for i, _, _ in rows)))
    print("by size bin:", dict(Counter(pilot.size_bin(cat[i]["width"], cat[i]["height"]) for i, _, _ in rows)))
    print("by face bin:", dict(Counter(pilot.face_bin(len(cat[i]["scores"])) for i, _, _ in rows)))
    print("zero-face:", sum(1 for i, _, _ in rows if not cat[i]["scores"]),
          " low-score-only:", sum(1 for i, _, _ in rows if cat[i]["scores"] and max(cat[i]["scores"]) < a.low_score_max),
          " repeated-lead:", sum(1 for i, _, _ in rows if i in lead_ids))
    print("strata:")
    for k, v in pilot.stratum_counts(rows).items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
