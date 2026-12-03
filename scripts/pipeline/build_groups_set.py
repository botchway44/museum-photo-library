#!/usr/bin/env python
"""Task A5: choose the second face-labelling set 'groups' and write its display copies.

Rule (deterministic, NOT random): photos with >= 2 detected faces that are EITHER identified/album photos whose file-name lead is of kind
single, group, surname_only or uncertain (task A5) OR have a caption (task A6: typed or handwritten text linked to at least one face, i.e. a
caption crop is shown for the image; any category; data/private/caption_leads.csv), minus the frozen pilot (an image belongs to exactly
one set). Because the images are chosen by this rule
and not sampled, scripts/analysis/score_annotations.py reports them separately and keeps them out of the detection baseline numbers.

Writes data/private/groups_set.csv (image_id, category, lead_kind, n_faces, source = lead|caption|both; private), display copies <= 1600 px into --display-dir
(shared with the pilot copies of scripts/pipeline/build_annotation_page.py) and groups_set.config.json next to the CSV. Never touches the
museum image folder (read only).
Usage: .venv/bin/python scripts/pipeline/build_groups_set.py [--no-images]
"""
import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import annotate, caption_pkg, suggest_pkg  # noqa: E402
from cv_experiments import people as P  # noqa: E402


def read_csv(p):
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def caption_image_ids(caption_leads_path):
    """Images with at least one captioned face (a caption crop is shown for them); empty set when the file does not exist."""
    if not caption_leads_path or not Path(caption_leads_path).is_file():
        return set()
    return {r["image_id"] for r in caption_pkg.best_rows(caption_pkg.read_rows(caption_leads_path)).values()}


def choose(manifest_rows, detections_dir, pilot_ids, aliases=None, caption_images=None):
    """Returns [(image_id, category, lead_kind, n_faces, source)] sorted by image id; source = lead (task A5 rule), caption (only the
    caption qualifies it) or both."""
    _, image_leads = P.build_people_leads(manifest_rows, aliases or {})
    cat = {r["image_id"]: r["category"] for r in manifest_rows}
    n_faces = {}
    for iid in set(image_leads) | set(caption_images or ()):
        p = Path(detections_dir) / (iid + ".json")
        if p.is_file():
            n_faces[iid] = len(json.loads(p.read_text())["faces"])
    by_lead = set(suggest_pkg.select_groups(image_leads, n_faces, pilot_ids, category_of=cat))
    ids = suggest_pkg.select_groups(image_leads, n_faces, pilot_ids, category_of=cat, caption_images=caption_images)
    cap = set(caption_images or ())
    return [(i, cat[i], image_leads[i].kind if i in image_leads else "none", n_faces[i],
             "both" if (i in by_lead and i in cap) else ("lead" if i in by_lead else "caption")) for i in ids]


def main(argv=None):
    d = ROOT / "data" / "private"
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--manifest", default=d / "manifest.csv")
    ap.add_argument("--detections", default=ROOT / "var" / "outputs" / "detections")
    ap.add_argument("--pilot", default=d / "pilot_v1_frozen.csv")
    ap.add_argument("--person-aliases", default=d / "person_aliases.csv")
    ap.add_argument("--root", default=ROOT, help="project root the manifest paths are relative to (read only)")
    ap.add_argument("--caption-leads", default=d / "caption_leads.csv", help="scripts/pipeline/link_captions.py output; images with a captioned face qualify (task A6)")
    ap.add_argument("--out", default=d / "groups_set.csv")
    ap.add_argument("--display-dir", default=ROOT / "var" / "outputs" / "annotate" / "images")
    ap.add_argument("--max-display", type=int, default=annotate.MAX_DISPLAY)
    ap.add_argument("--no-images", action="store_true", help="only write the CSV")
    a = ap.parse_args(argv)
    manifest = read_csv(a.manifest)
    pilot = [r["image_id"] for r in read_csv(a.pilot)]
    aliases = P.load_aliases(a.person_aliases) if Path(a.person_aliases).exists() else {}
    chosen = choose(manifest, a.detections, pilot, aliases, caption_image_ids(a.caption_leads))
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["image_id", "category", "lead_kind", "n_faces", "source"])
        w.writerows(chosen)
    rows = {r["image_id"]: r for r in manifest}
    n_img = 0
    if not a.no_images:
        for iid, *_ in chosen:
            size = annotate.make_display_copy(Path(a.root) / rows[iid]["path"], Path(a.display_dir) / (iid + ".jpg"), a.max_display)
            if (size[0], size[1]) != (int(rows[iid]["width"]), int(rows[iid]["height"])):
                print("WARNING %s: oriented size %s differs from manifest %sx%s" % (iid, size[:2], rows[iid]["width"], rows[iid]["height"]))
            n_img += 1
    kinds = {}
    for _, _, k, _, _ in chosen:
        kinds[k] = kinds.get(k, 0) + 1
    cfg = {"n_images": len(chosen), "by_lead_kind": kinds, "by_source": {c: sum(1 for x in chosen if x[4] == c) for c in ("lead", "caption", "both")},
           "caption_leads": str(a.caption_leads), "caption_leads_sha256": annotate.file_sha256(a.caption_leads) if Path(a.caption_leads).is_file() else "", "by_category": {c: sum(1 for x in chosen if x[1] == c) for c in sorted({x[1] for x in chosen})},
           "display_copies_written": n_img, "pilot": str(a.pilot), "pilot_sha256": annotate.file_sha256(a.pilot),
           "manifest_sha256": annotate.file_sha256(a.manifest), "csv_sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
           "rule": ">=2 detected faces, not in the frozen pilot, and (identified|album with lead kind in single|group|surname_only|uncertain, OR a caption crop is present)"}
    (out.parent / (out.stem + ".config.json")).write_text(json.dumps(cfg, indent=1, sort_keys=True) + "\n")
    print("wrote %s: %d images %s; %d display copies" % (out, len(chosen), kinds, n_img))
    return chosen


if __name__ == "__main__":
    main()
