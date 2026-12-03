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
import random
from pathlib import Path

from PIL import Image, ImageOps

from cv_experiments import csvsafe

ROOT = Path(__file__).resolve().parent.parent
JS_DIR = Path(__file__).resolve().parent / "js"
SCHEMA_PATH = Path(__file__).resolve().parent / "annotation_schema.json"
SCHEMA = json.loads(SCHEMA_PATH.read_text())  # single source of truth for the CSV columns (also checked against annmath.js and docs)
FIELDS = list(SCHEMA["fields"])
REQUIRED_FIELDS = list(SCHEMA["required_fields"])  # CSVs written before schema v2 lack edited/skip_reason/updated_at
STATUSES = tuple(SCHEMA["statuses"])
CERTAINTIES = tuple(SCHEMA["certainties"])
SKIP_REASONS = tuple(SCHEMA["skip_reasons"])
CSV_VERSION = SCHEMA["csv_version"]
POLICY_PATH = ROOT / "docs" / "results" / "annotation_policy.md"
DEFAULT_POLICY_LINE = "Follow docs/results/annotation_policy.md (policy file missing at build time)."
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


def choose_blind(image_ids, n, seed=0):
    """Seeded subset of the pilot to annotate blind first. Sorted input so the result does not depend on file order."""
    ids = sorted(image_ids)
    n = max(0, min(int(n), len(ids)))
    return sorted(random.Random(seed).sample(ids, n))


def render_page(data):
    """Inline template + JS + embedded JSON into one HTML string."""
    tpl = (JS_DIR / "annotate_template.html").read_text()
    payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\u0021--")
    return (tpl.replace("/*DATA*/", payload, 1)
               .replace("/*ANNMATH*/", (JS_DIR / "annmath.js").read_text(), 1)
               .replace("/*APP*/", (JS_DIR / "annotate_app.js").read_text(), 1))


def page_id(image_ids):
    return hashlib.sha256("\n".join(sorted(image_ids)).encode()).hexdigest()[:12]


# ---------- fingerprints (stale-state protection) ----------
def box_fingerprint(boxes_by_image):
    """sha256 of the detection boxes shown on a page. boxes_by_image: {image_id: [(box[4], score), ...]}.
    Rounded exactly like image_meta (2 decimals box, 4 decimals score) so the page build and the scorer agree."""
    canon = {i: sorted([[round(float(v), 2) for v in b] + [round(float(sc), 4)] for b, sc in fs])
             for i, fs in boxes_by_image.items()}
    return hashlib.sha256(json.dumps(canon, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def fingerprint_from_metas(metas):
    return box_fingerprint({m["id"]: [(f["box"], f["score"]) for f in m["faces"]] for m in metas})


def fingerprint_from_detection_dir(det_dir, image_ids):
    out = {}
    for i in image_ids:
        d = json.loads((Path(det_dir) / f"{i}.json").read_text())
        out[i] = [(f["box"], f["score"]) for f in d["faces"]]
    return box_fingerprint(out)


def blind_fingerprint(image_ids):
    """Box set of the blind page: no boxes at all, identified by its image list."""
    return hashlib.sha256(("blind-no-boxes\n" + "\n".join(sorted(image_ids))).encode()).hexdigest()


def file_sha256(path):
    p = Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


def policy_reminder(path=None):
    """First non-blank line under '## One-line reminder' in the policy file (shown on the page)."""
    p = Path(path or POLICY_PATH)
    if not p.exists():
        return DEFAULT_POLICY_LINE
    lines = p.read_text(encoding="utf-8").splitlines()
    for i, ln in enumerate(lines):
        if ln.strip().lower().startswith("## one-line reminder"):
            for nxt in lines[i + 1:]:
                if nxt.strip():
                    return nxt.strip()
    return DEFAULT_POLICY_LINE


# ---------- CSV (schema from docs/archive/EXPERIMENTS.md; mirrors AnnMath.encodeCsv/decodeCsv) ----------
def fmt_num(v):
    if v in ("", None):
        return ""
    return f"{round(float(v), 2):.2f}".rstrip("0").rstrip(".")


def encode_rows(rows, meta=None, safe=False):
    """rows: list of dicts with FIELDS keys -> CSV text (CRLF, RFC 4180 quoting like the JS exporter).
    meta: optional ordered [(key, value)] or dict written as leading '# key=value' lines.
    safe=True: the Excel-safe variant (cv_experiments/csvsafe.py): header line `# excel_safe=1`, formula-looking cells get a
    leading quote. The default output is unchanged."""
    buf = io.StringIO()
    items = list(meta.items() if isinstance(meta, dict) else meta) if meta else []
    if safe:
        items.append((csvsafe.KEY, "1"))
    for k, v in items:
        buf.write(f"# {k}={str(v).replace(chr(13), ' ').replace(chr(10), ' ')}\r\n")
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(FIELDS)
    for r in rows:
        out = []
        for k in FIELDS:
            v = r.get(k, "")
            out.append(fmt_num(v) if k in ("x", "y", "w", "h") else ("" if v is None else str(v)))
        w.writerow(csvsafe.protect_row(out) if safe else out)
    return buf.getvalue()


def split_header(text):
    """Leading '# key=value' lines -> (meta dict, remaining text)."""
    if text.startswith("\ufeff"):
        text = text[1:]
    meta, pos = {}, 0
    while text[pos:pos + 1] == "#":
        nl = text.find("\n", pos)
        line = (text[pos:] if nl < 0 else text[pos:nl]).rstrip("\r")
        if "=" in line:
            k, v = line[1:].split("=", 1)
            meta[k.strip()] = v.strip()
        pos = len(text) if nl < 0 else nl + 1
    return meta, text[pos:]


def decode_csv(text):
    """CSV text -> (meta dict, rows). Rows are dicts of strings (x/y/w/h float or None for image-level rows).
    Columns edited/skip_reason/updated_at are optional (schema v1 files) and come back as ''."""
    meta, body = split_header(text)
    fix = csvsafe.unprotect if csvsafe.is_safe(meta) else (lambda v: v)  # ONLY a file with `# excel_safe=1` has its quotes removed
    reader = csv.DictReader(io.StringIO(body, newline=""))
    missing = [f for f in REQUIRED_FIELDS if f not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"annotation CSV missing columns: {missing}")
    rows = []
    for r in reader:
        r = {k: fix(r.get(k) or "") for k in FIELDS}
        for k in ("x", "y", "w", "h"):
            r[k] = float(r[k]) if r[k] != "" else None
        rows.append(r)
    return meta, rows


def decode_rows(text):
    return decode_csv(text)[1]


def read_annotations(path):
    return decode_rows(Path(path).read_text(encoding="utf-8"))


def read_annotations_with_meta(path):
    return decode_csv(Path(path).read_text(encoding="utf-8"))
