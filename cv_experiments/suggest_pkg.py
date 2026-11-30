"""'Looks like' suggestions for the web face-labelling task (task A5): everything the package builder needs, no I/O except readers.

Per detected face of the annotate set (pilot + groups) the section carries up to 3 candidate names, each with the face crop of the
matching reference face (the supporting face from data/private/face_suggestions.csv), an optional 'from filename' name and an
empty `caption_name` hook for the OCR builder. For a seeded fraction (default 15%) of the faces the top candidate is replaced by a
deliberately weak one (a person whose similarity to this face is below that face's 20th percentile and who is not the person the
image's file-name leads name) so rubber-stamping can be measured. The control list lives in the package only; the server stores
the flag and never gives it, nor any score, to reviewers.

Section shape (annotate.json -> "suggest"):
  {"format": "museum-suggest-v1", "seed": int, "control_frac": float, "score_bands": [floats ascending],
   "people": {person_key: display_name},
   "faces": {face_id: {"c": [{"k": person_key, "crop": support_face_id, "s": score}, ...<=3], "file": person_key | "", "caption_name": "",
                       optional (task A6): "cap": "<image_id>_cap<N>", "cap_link": "linked|group|ambiguous", "cap_cls": "typed_label|light_region|unlabelled"}},
   "controls": [face_id, ...]}
`caption_name` is a plain display name read from a photograph's caption ("" = none; ONLY from typed-class captions, see caption_pkg); it is
filled from the optional CSV data/private/caption_names.csv (columns image_id, face_id, caption_name, ...; an empty face_id applies to a
single-face image) and kept only for a face that also has a caption crop `cap` with link linked/group. `cap` = key of the caption crop
(annotate/captions/<key>.jpg, shared by the faces under one caption block), `cap_link` how sure the link is (ambiguous: the caption may
belong to a neighbouring face; never with a name), `cap_cls` the text class of the block (typed_label, light_region, unlabelled).
Blind-subset images: their faces get suggestions like any other (delivered only after the reviewer unlocks the image), but
reference crops are never taken from a blind-subset image.
"""
from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from cv_experiments import linking as L

FORMAT = "museum-suggest-v1"
GROUP_KINDS = ("single", "group", "surname_only", "uncertain")
MAX_CANDIDATES = 3
WEAK_PERCENTILE = 20.0
DEFAULT_BANDS = [0.2, 0.3, 0.4, 0.6]


def select_groups(image_leads, n_faces, pilot_ids, categories=("identified", "album"), category_of=None, caption_images=None):
    """Image ids of the 'groups' set, minus the frozen pilot (an image belongs to exactly one set). Sorted. NOT a random sample.
    An image with >= 2 detected faces qualifies when
      * it is an identified or album photo whose file-name lead is of kind single / group / surname_only / uncertain (task A5), or
      * (task A6) it has a caption: `caption_images` = ids of images with at least one captioned face, i.e. a caption crop is shown
        for it (typed or handwritten, any category: a caption is a lead of its own)."""
    pilot = set(pilot_ids)
    cap = set(caption_images or ())
    out = []
    for iid in set(image_leads) | cap:
        if iid in pilot or n_faces.get(iid, 0) < 2:
            continue
        lead = image_leads.get(iid)
        by_lead = (lead is not None and lead.kind in GROUP_KINDS and (category_of is None or category_of.get(iid) in categories))
        if by_lead or iid in cap:
            out.append(iid)
    return sorted(out)


def control_draw(seed, page_id, face_id):
    """Deterministic uniform draw in [0, 1) per (seed, package page id, face id)."""
    h = hashlib.sha256(("control|%s|%s|%s" % (seed, page_id, face_id)).encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big") / float(1 << 64)


def read_caption_names(path):
    """{(image_id, face_id or ''): name} from the optional OCR hook CSV; {} when the file does not exist."""
    if not path or not Path(path).is_file():
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {(r["image_id"], r.get("face_id", "") or ""): (r.get("caption_name") or "").strip() for r in csv.DictReader(f) if (r.get("caption_name") or "").strip()}


def weak_pool(emb, face_ids, face_images, face_group, gallery, queries, blind_ids):
    """For each query face index: [(person_key, score, support_face_id)] of ALL gallery persons, best first (max similarity per
    person, same-group faces excluded: exactly linking.suggest). The gallery never contains faces of blind-subset images."""
    gal = [(fi, pk) for fi, pk in gallery if face_images[fi] not in blind_ids]
    n_persons = len({pk for _, pk in gal})
    res = L.suggest(emb, face_group, gal, k=max(n_persons, 1), queries=queries)
    return {q: [(pk, sc, face_ids[sup]) for pk, sc, sup in lst] for q, lst in res.items()}


def build_suggest(annotate_faces, sug_rows, names, lead_keys, single_lead, blind_ids, pool, face_index, seed, page_id,
                  control_frac=0.15, caption_names=None, bands=None, captions=None):
    """annotate_faces: {face_id: image_id} (model faces of every annotate image); sug_rows: face_suggestions.csv rows;
    names: {person_key: display_name}; lead_keys: {image_id: set(person_key)} (every lead of the image, any kind);
    single_lead: {image_id: person_key} for images with exactly one clean (single) lead; pool: weak_pool() result keyed by
    embedding index; face_index: {face_id: embedding index}. caption_names: read_caption_names() (typed captions only); captions:
    caption_pkg.captioned_faces() {face_id: {key, link, cls, ...}} (a caption crop for the face, any class). A caption NAME is only
    kept for a face that also has a caption crop with link linked/group: the reviewer never sees a machine reading without the picture.
    Returns (section dict, [crop face ids needed])."""
    caption_names = caption_names or {}
    captions = captions or {}
    by_face = defaultdict(list)
    for r in sug_rows:
        by_face[r["face_id"]].append((int(r["rank"]), r))
    per_image = defaultdict(list)
    for fid, iid in annotate_faces.items():
        per_image[iid].append(fid)
    faces, controls, used_people, crops = {}, [], set(), set()
    for fid in sorted(annotate_faces):
        iid = annotate_faces[fid]
        cands, seen = [], set()
        for _, r in sorted(by_face.get(fid, []), key=lambda t: t[0]):
            pk = r["person_key"]
            if pk in seen or pk not in names or r["supporting_image_id"] in blind_ids:
                continue
            seen.add(pk)
            cands.append({"k": pk, "crop": r["supporting_face_id"], "s": round(float(r["score"]), 4)})
            if len(cands) == MAX_CANDIDATES:
                break
        is_control = False
        if cands and control_draw(seed, page_id, fid) < control_frac:
            weak = _pick_weak(pool.get(face_index.get(fid)), lead_keys.get(iid, set()), seen, names, seed, page_id, fid)
            if weak is not None:
                cands = [weak] + cands[1:]
                is_control = True
        # the museum wrote this name on purpose; on a photograph with several faces every face carries it as a suggestion, so the reviewer only
        # taps the face it belongs to (accepting it on one face is the whole answer; nothing asks whether the name is right)
        file_key = single_lead.get(iid, "") if single_lead.get(iid) in names else ""
        cap = caption_names.get((iid, fid)) or (caption_names.get((iid, "")) if len(per_image[iid]) == 1 else "") or ""
        ci = captions.get(fid)
        if cap and not (ci and ci["link"] in ("linked", "group")):
            cap = ""
        if not (cands or file_key or cap or ci):
            continue
        faces[fid] = {"c": cands, "file": file_key, "caption_name": cap}
        if ci:
            faces[fid].update({"cap": ci["key"], "cap_link": ci["link"], "cap_cls": ci["cls"]})
        if is_control:
            controls.append(fid)
        for c in cands:
            used_people.add(c["k"])
            crops.add(c["crop"])
        if file_key:
            used_people.add(file_key)
    section = {"format": FORMAT, "seed": seed, "control_frac": control_frac, "score_bands": list(bands or DEFAULT_BANDS),
               "people": {k: names[k] for k in sorted(used_people)}, "faces": faces, "controls": sorted(controls)}
    return section, sorted(crops)


def _pick_weak(plist, own_keys, already, names, seed, page_id, face_id):
    """Deterministic weak candidate for one face or None. plist: [(person_key, score, support_face_id)] best first."""
    if not plist:
        return None
    scores = np.array([s for _, s, _ in plist], dtype=float)
    cut = float(np.percentile(scores, WEAK_PERCENTILE))
    eligible = [(pk, sc, sup) for pk, sc, sup in plist if sc < cut and pk not in own_keys and pk not in already and pk in names]
    if not eligible:
        return None
    eligible.sort(key=lambda t: hashlib.sha256(("weak|%s|%s|%s|%s" % (seed, page_id, face_id, t[0])).encode("utf-8")).hexdigest())
    pk, sc, sup = eligible[0]
    return {"k": pk, "crop": sup, "s": round(float(sc), 4)}


def section_stats(section):
    c = section["controls"]
    n = len(section["faces"])
    with_c = sum(1 for f in section["faces"].values() if f["c"])
    return {"faces_with_suggestions": n, "faces_with_candidates": with_c, "controls": len(c),
            "control_fraction": round(len(c) / with_c, 4) if with_c else 0.0,
            "filename_suggestions": sum(1 for f in section["faces"].values() if f["file"]),
            "caption_suggestions": sum(1 for f in section["faces"].values() if f["caption_name"]),
            "caption_crops": sum(1 for f in section["faces"].values() if f.get("cap")),
            "caption_crop_files": len({f["cap"] for f in section["faces"].values() if f.get("cap")}),
            "caption_ambiguous": sum(1 for f in section["faces"].values() if f.get("cap_link") == "ambiguous"),
            "reference_crops": len({c["crop"] for f in section["faces"].values() for c in f["c"]})}


def band_of(score, edges):
    """Label of the score band: '<0.20', '0.20-0.30', ..., '>=0.60'. Edges ascending."""
    edges = list(edges)
    if score is None:
        return ""
    if score < edges[0]:
        return "<%.2f" % edges[0]
    for lo, hi in zip(edges, edges[1:]):
        if score < hi:
            return "%.2f-%.2f" % (lo, hi)
    return ">=%.2f" % edges[-1]


def dumps(section):
    return json.dumps(section, sort_keys=True, separators=(",", ":"))
