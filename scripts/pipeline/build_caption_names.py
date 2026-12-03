#!/usr/bin/env python
"""Task A6: data/private/caption_names.csv, the hook read by the package builder for the 'From caption: X' suggestion.

ONLY typed-class captions (text_class typed_label) linked to a face (link_status linked or group) with parsed kind single and a parsed
name; one row per face; every row has source='caption'. Handwriting, light-region/unlabelled text and ambiguous links never become a text
suggestion (they get a caption CROP for the reviewer to read instead). These names are NOT merged into people_leads or the gallery: they
enter the verified labels only after a reviewer accepted them in the labelling task (source 'caption' in the suggestion log).

  .venv/bin/python scripts/pipeline/build_caption_names.py [--leads data/private/caption_leads.csv] [--out data/private/caption_names.csv]

Writes the CSV and <out>.config.json (input hash, rule, aggregate counts; no names).
"""
import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import caption_pkg as CP  # noqa: E402


def main(argv=None):
    d = ROOT / "data" / "private"
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--leads", default=d / "caption_leads.csv")
    ap.add_argument("--out", default=d / "caption_names.csv")
    a = ap.parse_args(argv)
    rows = CP.read_rows(a.leads)
    out = CP.write_caption_names(rows, a.out)
    best = CP.best_rows(rows)
    cfg = {"task": "A6 build_caption_names", "leads": str(a.leads), "leads_sha256": hashlib.sha256(Path(a.leads).read_bytes()).hexdigest(),
           "rule": "text_class in %s, link_status in %s, kind == %s, parsed_name non-empty; one row per face (best caption of the face); source=caption"
                   % (list(CP.TYPED_CLASSES), list(CP.NAME_LINKS), CP.NAME_KIND),
           "n_faces": len(out), "n_images": len({r["image_id"] for r in out}), "by_link_status": dict(Counter(r["link_status"] for r in out)),
           "by_category": dict(Counter(r["category"] for r in out)),
           "n_captioned_faces_any_class": len(best), "n_captioned_images_any_class": len({r["image_id"] for r in best.values()}),
           "csv_sha256": hashlib.sha256(Path(a.out).read_bytes()).hexdigest()}
    Path(str(a.out) + ".config.json").write_text(json.dumps(cfg, indent=1, sort_keys=True) + "\n")
    print("wrote %s: %d faces in %d images (of %d captioned faces in %d images, any class)"
          % (a.out, cfg["n_faces"], cfg["n_images"], cfg["n_captioned_faces_any_class"], cfg["n_captioned_images_any_class"]))
    return out


if __name__ == "__main__":
    main()
