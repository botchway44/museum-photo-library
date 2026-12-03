#!/usr/bin/env python
"""Train a Level-1 frozen-embedding adapter (task: adapter dry run). See docs/archive/ADAPTER.md.

Fits closed-form candidates on TRAIN persons only, picks hyperparameters on VALIDATION persons only,
never reads TEST persons. Labels are weak filename leads (no alias merges). Pilot and blind images
(and their same-photograph groups) are never used. Writes:
  <out-dir>/adapter.npz, adapter.npz.config.json, val_grid.csv   (var/outputs/adapter/, git-ignored)
  <split-out>                                                     (data/private/adapter_split.json, git-ignored)
Deterministic for fixed inputs and --seed.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import adapt as A  # noqa: E402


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
        "person_aliases.csv", "person_aliases_auto.csv", "person_aliases_confirmed.csv", "person_alias_suggestions.csv")],
        help="used ONLY to keep possibly-same people on one side of the split; never to label")
    ap.add_argument("--pilot", default=str(d / "pilot_v1_frozen.csv"))
    ap.add_argument("--blind", default=str(d / "blind_subset.csv"))
    ap.add_argument("--verified-labels", default=None,
                    help="verified_faces.csv from scripts/analysis/build_verified_labels.py. Its images, groups and people are barred from training "
                         "so eval_adapter.py --verified-labels is leakage-safe.")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--small-grid", action="store_true", help="tiny grid (tests)")
    ap.add_argument("--out-dir", default=str(v / "adapter"))
    ap.add_argument("--split-out", default=str(d / "adapter_split.json"))
    ap.add_argument("--stage2-augment", action="store_true",
                    help="Stage 2 (domain adaptation with augmented crops): NOT IMPLEMENTED, see docs/archive/ADAPTER.md section 6")
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    if a.stage2_augment:
        print("--stage2-augment: not implemented. Design, cost and risks are in docs/archive/ADAPTER.md (section 6). Nothing was run.")
        return 2
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    proj = A.load_project(a.manifest, a.embeddings, a.index, a.same_photo, a.dup_candidates, a.dup_decisions,
                          a.source_groups, a.alias_files, a.pilot, a.blind)
    ctx, emb, fim = proj["ctx"], proj["emb"], proj["face_images"]
    vimg, vper, vskip = set(), set(), {}
    if a.verified_labels:
        vg, vskip, vimg, vper = A.read_verified_faces(a.verified_labels, proj["face_ids"])
    split = A.make_three_way_split(ctx["gallery"], ctx["units"], a.seed)
    labelled, pool, excluded = A.training_sets(ctx, split, fim, vimg, vper)
    A.assert_no_leakage(ctx, split, labelled, pool, fim, vimg, vper)
    grid = A.candidate_grid(a.small_grid)
    best, cfg, rows, base_val, base_rel = A.select_adapter(emb, ctx, split, labelled, pool, grid, a.k)
    adapter_path = out / "adapter.npz"
    best.save(adapter_path)
    Path(a.split_out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.split_out).write_text(json.dumps(split, indent=1, sort_keys=True))
    with open(out / "val_grid.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["config", "val_auc", "val_top1", "val_topk"])
        for r in rows:
            w.writerow([json.dumps(r["cfg"], sort_keys=True), "%.6f" % r["auc"], "%.6f" % r["top1"], "%.6f" % r["topk"]])
    n_lab_people = len({p for _, p in labelled})
    grp = {}
    for f, p in labelled:
        grp.setdefault(p, set()).add(ctx["face_group"][f])
    n_pair_people = sum(1 for g in grp.values() if len(g) >= 2)
    cfgrec = dict(
        version=A.VERSION, seed=a.seed, k=a.k, args={k: v for k, v in vars(a).items()}, chosen=cfg,
        n_candidates=len(grid), selected_on="validation persons only (pair AUC, tie top-1)",
        n_train_people=len(split["train"]), n_val_people=len(split["validation"]), n_test_people=len(split["test"]),
        n_labelled_train_faces=len(labelled), n_labelled_train_people=n_lab_people, n_train_people_with_same_person_pair=n_pair_people, n_pool_faces=len(pool),
        excluded=excluded, verified_excluded=bool(a.verified_labels), verified_images=len(vimg), verified_people=len(vper),
        verified_skipped=vskip, label_source="filename leads, aliases NOT applied",
        validation_reliability=base_rel, torch_installed=_torch_available(),
        inputs={k: A.sha256_file(getattr(a, k)) for k in ("manifest", "embeddings", "index", "same_photo", "pilot", "blind")},
        split_sha256=A.sha256_file(a.split_out), adapter_sha256=A.sha256_file(adapter_path))
    (out / "adapter.npz.config.json").write_text(json.dumps(cfgrec, indent=1, sort_keys=True, default=str))
    print("train people %d (labelled %d faces, %d people), validation people %d, test people %d (not read)" % (
        len(split["train"]), len(labelled), n_lab_people, len(split["validation"]), len(split["test"])))
    print("chosen:", json.dumps(cfg, sort_keys=True))
    print("validation baseline: AUC %.3f top-1 %.3f" % (base_val["auc"], base_val["top1"]))
    top = max(rows, key=lambda r: (r["auc"], r["top1"]))
    print("validation best adapter: AUC %.3f top-1 %.3f (%d candidates)" % (top["auc"], top["top1"], len(rows)))
    print("wrote", adapter_path)
    return 0


def _torch_available():
    try:
        import torch  # noqa: F401
        return True
    except ImportError:
        return False


if __name__ == "__main__":
    sys.exit(main())
