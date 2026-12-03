"""Annotation section of the hosted review package (task W5): everything the review server needs to run the face-labelling
task for the frozen pilot, in the layout `annotate/annotate.json` + `annotate/images/<image_id>.jpg`.

Display images are the <= 1600 px EXIF-oriented JPEG copies written by scripts/pipeline/build_annotation_page.py (var/outputs/annotate/
images/). Model boxes are in ORIGINAL EXIF-oriented pixels, rounded exactly like the local annotation page (2 decimals box,
4 decimals score), so the detections fingerprint equals the one the local page and scripts/analysis/score_annotations.py compute.
The section is kept out of data.json / data.js on purpose: the offline review page must never carry the blind subset's boxes.
"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

from PIL import Image

from cv_experiments import annotate

FORMAT = "museum-annotate-v1"
SECTION_FILE = "annotate/annotate.json"
IMAGE_DIR = "annotate/images"


def read_ids(path):
    with open(path, newline="") as f:
        return [r["image_id"] for r in csv.DictReader(f)]


def policy_record(policy_path):
    """{text, sha256, line}. sha256 is of the file's bytes (what scripts/analysis/score_annotations.py compares); text is that exact
    content decoded as UTF-8, so sha256(text.encode('utf-8')) reproduces it."""
    raw = Path(policy_path).read_bytes()
    return {"text": raw.decode("utf-8"), "sha256": hashlib.sha256(raw).hexdigest(), "line": annotate.policy_reminder(policy_path)}


def lead_names(leads_path):
    """Autocomplete suggestions only (filename leads, not ground truth)."""
    if not leads_path or not Path(leads_path).exists():
        return []
    with open(leads_path, newline="") as f:
        return sorted({r["display_name"] for r in csv.DictReader(f) if r["kind"] in ("single", "uncertain")})


def build_section(pilot_ids, manifest_rows, detections_dir, display_dir, blind_ids, policy_path, leads_path=None, max_display=annotate.MAX_DISPLAY,
                  groups_ids=(), suggest=None):
    """Returns (section dict, [(relative path in the package, source file)]). Raises ValueError on inconsistent inputs.
    groups_ids: the second annotate set ('groups': multi-face identified/album photos chosen by rule, NOT random; never blind);
    its boxes have their own fingerprint, `detections_fingerprint` and `page_id` stay those of the frozen pilot so the local tools
    and exports keep their meaning. suggest: the 'looks like' section from cv_experiments.suggest_pkg (optional)."""
    manifest = {r["image_id"]: r for r in manifest_rows}
    blind = set(blind_ids)
    unknown = sorted(blind - set(pilot_ids))
    if unknown:
        raise ValueError("blind subset contains %d image(s) that are not in the pilot (e.g. %s)" % (len(unknown), unknown[0]))
    groups_ids = list(groups_ids)
    overlap = sorted(set(groups_ids) & set(pilot_ids))
    if overlap or len(set(groups_ids)) != len(groups_ids):
        raise ValueError("groups set overlaps the pilot or repeats an image (e.g. %s)" % (overlap[0] if overlap else groups_ids[0]))
    metas, images, files = [], [], []
    set_of = {i: "pilot" for i in pilot_ids}
    set_of.update({i: "groups" for i in groups_ids})
    for iid in list(pilot_ids) + groups_ids:
        row = manifest[iid]
        src = Path(display_dir) / (iid + ".jpg")
        if not src.is_file():
            raise ValueError("display image missing: %s" % src.name)
        with Image.open(src) as im:
            dw, dh = im.size
        ow, oh = int(float(row["width"])), int(float(row["height"]))
        if max(dw, dh) > max_display:
            raise ValueError("display image %s is %dx%d, larger than %d px" % (iid, dw, dh, max_display))
        if abs(dw / ow - dh / oh) * max(ow, oh) > 1.5:
            raise ValueError("display image %s (%dx%d) does not match the manifest size %dx%d" % (iid, dw, dh, ow, oh))
        det = json.loads((Path(detections_dir) / (iid + ".json")).read_text())
        meta = annotate.image_meta(iid, row, det, (ow, oh, dw, dh), IMAGE_DIR + "/" + iid + ".jpg")
        metas.append(meta)
        images.append({"id": iid, "file": meta["src"], "category": row["category"], "album": row.get("album", "") or "",
                       "w": ow, "h": oh, "dw": dw, "dh": dh, "scale": meta["scale"], "blind": iid in blind, "set": set_of[iid], "faces": meta["faces"]})
        files.append((meta["src"], src))
    pilot_set = set(pilot_ids)
    section = {"format": FORMAT, "page_id": annotate.page_id(pilot_ids), "images": images,
               "policy": policy_record(policy_path),
               "detections_fingerprint": annotate.fingerprint_from_metas([m for m in metas if m["id"] in pilot_set]),
               "groups_fingerprint": annotate.fingerprint_from_metas([m for m in metas if m["id"] not in pilot_set]) if groups_ids else "",
               "blind_fingerprint": annotate.blind_fingerprint(sorted(blind)) if blind else "",
               "names": lead_names(leads_path)}
    if suggest is not None:
        section["suggest"] = suggest
    return section, files


def section_bytes(section):
    return json.dumps(section, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
