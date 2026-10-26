#!/usr/bin/env python
"""Task B2: build the static annotation page for the pilot images (no server, works from file://)."""
import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cv_experiments import annotate  # noqa: E402


def read_csv(p):
    with open(p, newline="") as f:
        return list(csv.DictReader(f))


def main(argv=None):
    d = ROOT / "data" / "private"
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pilot", default=d / "pilot.csv")
    ap.add_argument("--manifest", default=d / "manifest.csv")
    ap.add_argument("--detections", default=ROOT / "var" / "outputs" / "detections")
    ap.add_argument("--leads", default=d / "people_leads.csv")
    ap.add_argument("--out-dir", default=ROOT / "var" / "outputs" / "annotate")
    ap.add_argument("--max-display", type=int, default=annotate.MAX_DISPLAY)
    a = ap.parse_args(argv)

    out = Path(a.out_dir)
    manifest = {r["image_id"]: r for r in read_csv(a.manifest)}
    metas = []
    for p in read_csv(a.pilot):
        iid = p["image_id"]
        row = manifest[iid]
        det = json.loads((Path(a.detections) / f"{iid}.json").read_text())
        rel = f"images/{iid}.jpg"
        size = annotate.make_display_copy(ROOT / row["path"], out / rel, a.max_display)
        if (size[0], size[1]) != (int(row["width"]), int(row["height"])):
            print(f"WARNING {iid}: oriented size {size[:2]} differs from manifest {row['width']}x{row['height']}")
        metas.append(annotate.image_meta(iid, row, det, size, rel))

    names = []
    if Path(a.leads).exists():  # autocomplete suggestions only; leads are not ground truth
        names = sorted({r["display_name"] for r in read_csv(a.leads) if r["kind"] in ("single", "uncertain")})
    data = {"page_id": annotate.page_id([m["id"] for m in metas]), "images": metas, "names": names}
    (out / "index.html").write_text(annotate.render_page(data), encoding="utf-8")
    (out / "annotate.config.json").write_text(json.dumps(
        {"n_images": len(metas), "max_display": a.max_display, "page_id": data["page_id"],
         "n_name_suggestions": len(names), "pilot": str(a.pilot)}, indent=1) + "\n")
    print(f"wrote {out / 'index.html'} with {len(metas)} images, {len(names)} name suggestions")


if __name__ == "__main__":
    main()
