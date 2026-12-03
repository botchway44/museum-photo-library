#!/usr/bin/env python
"""Task A2: near-duplicate candidates + review sheets.
Usage: .venv/bin/python scripts/pipeline/find_duplicates.py [--manifest data/private/manifest.csv]
"""
import argparse
import csv
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import duplicates as D  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ROOT), help="project root that manifest paths are relative to")
    ap.add_argument("--manifest", default=str(ROOT / "data/private/manifest.csv"))
    ap.add_argument("--out-csv", default=str(ROOT / "data/private/dup_candidates.csv"))
    ap.add_argument("--decisions", default=str(ROOT / "data/private/dup_decisions.csv"))
    ap.add_argument("--sheet-dir", default=str(ROOT / "var/outputs/dups"))
    ap.add_argument("--phash-max", type=int, default=D.DEFAULT_PHASH_MAX)
    ap.add_argument("--dhash-max", type=int, default=D.DEFAULT_DHASH_MAX)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-pairs", type=int, default=0, help="debug: cap sheet pairs (0 = all)")
    a = ap.parse_args(argv)

    rows = D.read_manifest(a.manifest)
    root = Path(a.root)
    hashes = D.hash_paths([root / r["path"] for r in rows], a.workers)
    failed = [r["path"] for r, h in zip(rows, hashes) if h is None]
    cands = D.build_candidates(rows, hashes, a.phash_max, a.dhash_max)
    D.write_csv(a.out_csv, D.CANDIDATE_COLUMNS, cands)
    sheet_cands = cands[:a.max_pairs] if a.max_pairs else cands
    pages = D.write_contact_sheets(sheet_cands, rows, root, a.sheet_dir)

    out = Path(a.out_csv).parent
    D.write_csv(out / "dup_decisions_template.csv", D.DECISION_COLUMNS,
                [dict(image_id_a=c["image_id_a"], image_id_b=c["image_id_b"], decision="") for c in cands])
    dpath = Path(a.decisions)
    if dpath.exists():  # refresh, never lose curator decisions
        with open(dpath, newline="") as f:
            old = list(csv.DictReader(f))
        new, dropped = D.refresh_decisions(old, cands)
        if new != [dict(image_id_a=r["image_id_a"], image_id_b=r["image_id_b"], decision=r.get("decision", "")) for r in old]:
            if any((r.get("decision") or "").strip() for r in old):
                shutil.copy2(dpath, str(dpath) + ".bak")  # decisions exist: keep a backup before rewriting
            D.write_csv(dpath, D.DECISION_COLUMNS, new)
        print("decisions: %d rows kept/added, %d stale blank rows dropped" % (len(new), dropped), file=sys.stderr)
    else:
        D.write_csv(a.decisions, D.DECISION_COLUMNS,
                    [dict(image_id_a=c["image_id_a"], image_id_b=c["image_id_b"], decision="") for c in cands])
    reasons = {}
    for c in cands:
        reasons[c["reason"]] = reasons.get(c["reason"], 0) + 1
    cfg = dict(task="A2", hash="imagehash phash+dhash", hash_size=D.HASH_SIZE, max_edge=D.MAX_EDGE,
               phash_max=a.phash_max, dhash_max=a.dhash_max, manifest=a.manifest,
               n_images=len(rows), n_candidates=len(cands), by_reason=reasons,
               hash_failed=failed, pages=len(pages), page_size=D.PAGE_SIZE)
    (Path(a.sheet_dir) / "config.json").write_text(json.dumps(cfg, indent=2, sort_keys=True))
    print(json.dumps({k: cfg[k] for k in ("n_images", "n_candidates", "by_reason", "pages")}))
    if failed:
        print("could not hash %d images (see config.json)" % len(failed), file=sys.stderr)


if __name__ == "__main__":
    main()
