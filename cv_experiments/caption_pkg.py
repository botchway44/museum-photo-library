"""Caption names and caption crops for the web face-labelling task (task A6). Builder side, offline.

Facts behind the rules (docs/results/caption_reading.md): typed captions are read reliably, handwriting is not (21% of the handwritten
captions of the hand check were fully correct) and Apple Vision's confidence is useless (about 1.0 for misread handwriting too). So:

  * TEXT SUGGESTION ("From caption: X"): only for a caption whose text class is `typed_label` (a light label rectangle closed on all four
    sides by darker pixels, see captions.light_label_rect), whose link to the face is `linked` or `group`, whose parsed kind is `single`
    and that parsed to a name. Everything else (`light_region`, `unlabelled`, `ambiguous` links, kinds group/uncertain) never becomes
    text. `typed_label` is a proxy, not proof of typewriting: on the 17 typed_label captions of the C1 hand check OCR was right for 11,
    which is why the reviewer always sees the crop of the caption next to the machine reading and has to confirm.
  * CAPTION CROP: for every captioned face of any class and any link status (`linked`, `group`, `ambiguous`) the reviewer gets the picture
    of the caption block (plus a small margin) so that they can read it themselves. One crop per caption block, shared by the faces under it.

A face has at most one caption: the best row of the face (linked > group > ambiguous, then link confidence). Captions are leads, never
ground truth: nothing here touches people_leads or the gallery; names enter the verified labels only after a reviewer accepted them.

Coordinates: pixels on the EXIF-oriented frame, boxes [x, y, w, h], top-left origin.
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

TYPED_CLASSES = ("typed_label",)
NAME_LINKS = ("linked", "group")
CAP_LINKS = ("linked", "group", "ambiguous")
CAP_CLASSES = ("typed_label", "light_region", "unlabelled")
NAME_KIND = "single"
SOURCE = "caption"
MAX_W = 700
MAX_H = 500
CROP_QUALITY = 85
NAMES_COLUMNS = ["image_id", "face_id", "caption_name", "source", "caption_text", "parsed_name", "aliases", "kind", "link_status", "text_class",
                 "block_id", "link_confidence", "ocr_confidence", "category"]
KEY_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]{0,63})_cap([0-9]{1,3})\Z")


def caption_key(image_id, block_id):
    """'b3' -> '<image_id>_cap3'. The image id is recoverable (rsplit('_cap')), the media route uses it for the blind rule."""
    digits = re.sub(r"\D", "", str(block_id))
    if not digits or int(digits) > 999:
        raise ValueError("block id %r has no usable number" % (block_id,))
    return "%s_cap%d" % (image_id, int(digits))


def key_image_id(key):
    m = KEY_RE.match(key or "")
    return m.group(1) if m else None


def read_rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


_LINK_RANK = {"linked": 0, "group": 1, "ambiguous": 2}


def best_rows(rows):
    """{face_id: best caption row} over rows of caption_leads.csv with a face and a link status in CAP_LINKS."""
    best = {}
    for r in rows:
        if not r.get("face_id") or r.get("link_status") not in CAP_LINKS:
            continue
        k = (_LINK_RANK[r["link_status"]], -float(r.get("link_confidence") or 0.0), r.get("block_id", ""))
        cur = best.get(r["face_id"])
        if cur is None or k < cur[0]:
            best[r["face_id"]] = (k, r)
    return {f: v[1] for f, v in best.items()}


def is_typed_name_row(r):
    """THE strict rule for a text suggestion (see module doc)."""
    return (r.get("text_class") in TYPED_CLASSES and r.get("link_status") in NAME_LINKS and r.get("kind") == NAME_KIND
            and bool((r.get("parsed_name") or "").strip()))


def typed_name_rows(rows):
    """One row per face (the face's best caption) that passes the strict rule, sorted by (image_id, face_id)."""
    return sorted((r for r in best_rows(rows).values() if is_typed_name_row(r)), key=lambda r: (r["image_id"], r["face_id"]))


def write_caption_names(rows, path):
    """data/private/caption_names.csv: the hook read by suggest_pkg.read_caption_names. ONLY typed-class captions; every row has
    source='caption' (these names are never merged into people_leads or the gallery; they enter the verified labels only after a reviewer
    confirmed them in the labelling task). Returns the written rows."""
    out = []
    for r in typed_name_rows(rows):
        out.append({"image_id": r["image_id"], "face_id": r["face_id"], "caption_name": r["parsed_name"].strip(), "source": SOURCE,
                    "caption_text": r["caption_text"], "parsed_name": r["parsed_name"], "aliases": r.get("aliases", ""), "kind": r["kind"],
                    "link_status": r["link_status"], "text_class": r["text_class"], "block_id": r["block_id"],
                    "link_confidence": r.get("link_confidence", ""), "ocr_confidence": r.get("ocr_confidence", ""), "category": r.get("category", "")})
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, NAMES_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(out)
    return out


def captioned_faces(rows, face_ids=None):
    """{face_id: {key, link, cls, image_id, bbox [x,y,w,h]}} for every captioned face (any class, any link status), optionally only the
    given faces. The typed name (if any) is NOT in here: names come from caption_names.csv only."""
    out = {}
    for fid, r in best_rows(rows).items():
        if face_ids is not None and fid not in face_ids:
            continue
        out[fid] = {"key": caption_key(r["image_id"], r["block_id"]), "link": r["link_status"], "cls": r["text_class"],
                    "image_id": r["image_id"], "bbox": json.loads(r["bbox"])}
    return out


def crop_box(bbox, width, height, margin=0.6):
    """Integer crop rectangle (l, t, r, b) inside the image: the caption block plus a small margin (a fraction of the block height, at least
    12 px, at most 8% of the image width)."""
    x, y, w, h = [float(v) for v in bbox]
    pad = max(12.0, min(margin * h, 0.08 * width))
    l, t = max(0, int(x - pad)), max(0, int(y - pad))
    r, b = min(int(width), int(x + w + pad + 0.999)), min(int(height), int(y + h + pad + 0.999))
    return l, t, max(r, l + 1), max(b, t + 1)


def make_crop(im, bbox, margin=0.6, max_w=MAX_W, max_h=MAX_H):
    """PIL RGB crop of `im` (the EXIF-oriented original) around the caption block, shrunk to fit max_w x max_h (never enlarged)."""
    from PIL import Image
    c = im.crop(crop_box(bbox, im.width, im.height, margin)).convert("RGB")
    s = min(max_w / c.width, max_h / c.height, 1.0)
    if s < 1.0:
        c = c.resize((max(1, int(round(c.width * s))), max(1, int(round(c.height * s)))), Image.LANCZOS)
    return c


def write_crops(faces, image_path_of, out_dir, expected_size_of=None):
    """Write one JPEG per caption key of `faces` (captioned_faces() result) into out_dir. image_path_of(image_id) -> Path of the original.
    expected_size_of(image_id) -> (w, h) of the manifest (a mismatch means the boxes would be cropped from the wrong frame: that image is
    reported as failed). Returns (written keys, failed keys). Deterministic: sorted order, fixed JPEG settings."""
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = None
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    by_image = {}
    for f in faces.values():
        by_image.setdefault(f["image_id"], {})[f["key"]] = f["bbox"]
    written, failed = [], []
    for iid in sorted(by_image):
        try:
            with Image.open(image_path_of(iid)) as im0:
                if getattr(im0, "n_frames", 1) > 1:
                    im0.seek(0)
                im = ImageOps.exif_transpose(im0).convert("RGB")
            if expected_size_of is not None:
                exp = expected_size_of(iid)
                if exp and (abs(im.width - exp[0]) > 1 or abs(im.height - exp[1]) > 1):
                    raise ValueError("oriented size differs from the manifest")
        except Exception:
            failed += sorted(by_image[iid])
            continue
        for key, bbox in sorted(by_image[iid].items()):
            try:
                make_crop(im, bbox).save(out_dir / (key + ".jpg"), "JPEG", quality=CROP_QUALITY, optimize=True)
                written.append(key)
            except Exception:
                failed.append(key)
    return sorted(written), sorted(failed)
