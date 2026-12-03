#!/usr/bin/env python
"""Task C1 step 1: local OCR (Apple Vision via tools/ocr/ocr.swift) over a stratified sample.

Images never leave this machine. Oriented temporary JPEG copies go to --tmp-dir and are deleted.
Raw results: var/outputs/ocr/<image_id>.json (git-ignored: they contain names).

  .venv/bin/python scripts/pipeline/read_captions.py --build
  .venv/bin/python scripts/pipeline/read_captions.py --seed 0 --n-unidentified 150
  .venv/bin/python scripts/pipeline/read_captions.py --all        # every image of the manifest (task A6); re-running only does what is missing
"""
import argparse
import csv
import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import captions as C  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=str(ROOT / "data/private/manifest.csv"))
    ap.add_argument("--root", default=str(ROOT), help="directory the manifest paths are relative to")
    ap.add_argument("--src", default=str(ROOT / "tools/ocr/ocr.swift"))
    ap.add_argument("--tool", default=str(ROOT / "var/bin/ocr"))
    ap.add_argument("--out-dir", default=str(ROOT / "var/outputs/ocr"))
    ap.add_argument("--tmp-dir", default=str(ROOT / "var/outputs/ocr_tmp"))
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--n-unidentified", type=int, default=150)
    ap.add_argument("--all", action="store_true", help="OCR every manifest image (task A6) instead of the stratified sample; resumable")
    ap.add_argument("--batch", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0, help="debug: only the first N sampled images")
    ap.add_argument("--build", action="store_true", help="compile the Swift tool first")
    ap.add_argument("--force", action="store_true", help="re-run images that already have a result")
    a = ap.parse_args(argv)

    try:
        if a.build or not Path(a.tool).exists():
            C.build_tool(a.src, a.tool)
    except C.OcrUnavailable as e:
        print("ERROR: " + str(e), file=sys.stderr)
        return 2
    with open(a.manifest, newline="") as f:
        rows = list(csv.DictReader(f))
    sample = C.select_images(rows, a.all, a.n_unidentified, a.seed)
    if a.limit:
        sample = sample[:a.limit]
    out_dir, tmp_dir = Path(a.out_dir), Path(a.tmp_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    todo = [r for r in sample if a.force or not (out_dir / (r["image_id"] + ".json")).exists()]
    done = errors = 0
    for i in range(0, len(todo), a.batch):
        chunk = todo[i:i + a.batch]
        meta, paths = {}, []
        try:
            for r in chunk:
                tmp = tmp_dir / (r["image_id"] + ".jpg")
                try:
                    w, h, scale = C.oriented_copy(Path(a.root) / r["path"], tmp)
                except Exception as e:  # undecodable file
                    (out_dir / (r["image_id"] + ".json")).write_text(json.dumps(
                        dict(image_id=r["image_id"], lines=[], error="decode: %s" % e)))
                    errors += 1
                    continue
                meta[str(tmp)] = (r["image_id"], w, h, scale)
                paths.append(tmp)
            res = C.run_ocr_tool(a.tool, paths) if paths else {}
            for p, (iid, w, h, scale) in meta.items():
                rec = res.get(p, {"error": "no result from tool", "lines": []})
                raw = C.raw_record(iid, rec, w, h, scale)
                if "error" in raw:
                    errors += 1
                (out_dir / (iid + ".json")).write_text(json.dumps(raw, ensure_ascii=False))
                done += 1
        except C.OcrUnavailable as e:
            print("ERROR: " + str(e), file=sys.stderr)
            return 2
        finally:
            for p in paths:
                Path(p).unlink(missing_ok=True)
        print("%d/%d" % (min(i + a.batch, len(todo)), len(todo)), flush=True)
    try:
        tmp_dir.rmdir()
    except OSError:
        pass
    cfg = dict(task="C1/A6 read_captions", all_images=bool(a.all), seed=a.seed, n_unidentified=a.n_unidentified, manifest=a.manifest,
               manifest_sha256=hashlib.sha256(Path(a.manifest).read_bytes()).hexdigest(),
               tool_src_sha256=hashlib.sha256(Path(a.src).read_bytes()).hexdigest(),
               engine="Apple Vision VNRecognizeTextRequest accurate, en-US, language correction on, auto language off",
               sample_ids=[r["image_id"] for r in sample], n_sampled=len(sample), n_run_now=done, n_errors=errors)
    (out_dir / "_config.json").write_text(json.dumps(cfg, indent=1))
    print("sampled %d, ran %d now, errors %d" % (len(sample), done, errors))
    return 0


if __name__ == "__main__":
    sys.exit(main())
