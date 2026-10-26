"""Annotation page builder + CSV schema (task B2).

The page logic lives in cv_experiments/js/ (annmath.js: box maths/CSV/state, annotate_app.js: UI,
annotate_template.html) and is inlined into one static file var/outputs/annotate/index.html. Display
images are downscaled copies (max 1600 px, EXIF-oriented); the per-image scale (display/original) is
embedded. Boxes are always stored/exported in ORIGINAL EXIF-oriented pixels.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
JS_DIR = Path(__file__).resolve().parent / "js"
FIELDS = ["image_id", "face_id", "x", "y", "w", "h", "source", "model_face_id", "status",
          "person_name", "certainty", "evidence", "reviewer", "image_decision"]
STATUSES = ("accepted", "rejected", "unassessable")
CERTAINTIES = ("certain", "probable", "uncertain")
MAX_DISPLAY = 1600


def make_display_copy(src, dst, max_edge=MAX_DISPLAY):
    """Write an EXIF-oriented JPEG copy with long edge <= max_edge. Returns (orig_w, orig_h, disp_w, disp_h)."""
    with Image.open(src) as im:
        im.seek(0)
        im = ImageOps.exif_transpose(im).convert("RGB")
    ow, oh = im.size
    scale = min(1.0, max_edge / max(ow, oh))
    dw, dh = max(1, round(ow * scale)), max(1, round(oh * scale))
    if (dw, dh) != (ow, oh):
        im = im.resize((dw, dh), Image.LANCZOS)
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    im.save(dst, "JPEG", quality=88)
    return ow, oh, dw, dh


def image_meta(image_id, manifest_row, detections, disp_size, src):
    """Embedded per-image record. scale = display_w / original_w (display height gives the same ratio to rounding)."""
    ow, oh, dw, dh = disp_size
    return {"id": image_id, "category": manifest_row["category"], "album": manifest_row.get("album", ""),
            "w": ow, "h": oh, "dw": dw, "dh": dh, "scale": dw / ow, "src": src,
            "faces": [{"id": f["face_id"], "box": [round(v, 2) for v in f["box"]], "score": round(f["score"], 4)}
                      for f in detections["faces"]]}


def render_page(data):
    """Inline template + JS + embedded JSON into one HTML string."""
    tpl = (JS_DIR / "annotate_template.html").read_text()
    payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\!--")
    return (tpl.replace("/*DATA*/", payload, 1)
               .replace("/*ANNMATH*/", (JS_DIR / "annmath.js").read_text(), 1)
               .replace("/*APP*/", (JS_DIR / "annotate_app.js").read_text(), 1))


def page_id(image_ids):
    return hashlib.sha256("\n".join(sorted(image_ids)).encode()).hexdigest()[:12]


# ---------- CSV (schema from docs/EXPERIMENTS.md; mirrors AnnMath.encodeCsv/decodeCsv) ----------
def fmt_num(v):
    if v in ("", None):
        return ""
    return f"{round(float(v), 2):.2f}".rstrip("0").rstrip(".")


def encode_rows(rows):
    """rows: list of dicts with FIELDS keys -> CSV text (CRLF, RFC 4180 quoting like the JS exporter)."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(FIELDS)
    for r in rows:
        out = []
        for k in FIELDS:
            v = r.get(k, "")
            out.append(fmt_num(v) if k in ("x", "y", "w", "h") else ("" if v is None else str(v)))
        w.writerow(out)
    return buf.getvalue()


def decode_rows(text):
    """CSV text -> list of dicts (strings; x/y/w/h as float or None for image-level rows)."""
    if text.startswith("﻿"):
        text = text[1:]
    reader = csv.DictReader(io.StringIO(text, newline=""))
    missing = [f for f in FIELDS if f not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"annotation CSV missing columns: {missing}")
    rows = []
    for r in reader:
        r = {k: (r.get(k) or "") for k in FIELDS}
        for k in ("x", "y", "w", "h"):
            r[k] = float(r[k]) if r[k] != "" else None
        rows.append(r)
    return rows


def read_annotations(path):
    return decode_rows(Path(path).read_text(encoding="utf-8"))
