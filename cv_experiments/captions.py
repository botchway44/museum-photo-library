"""Typed-caption reading (task C1): local OCR leads, caption blocks, caption -> face links, name parsing.

Everything here is offline. The OCR engine is Apple Vision driven through a small Swift tool
(tools/ocr/ocr.swift); images are only ever read, and EXIF-oriented temporary JPEG copies for the
tool are written under var/outputs/ocr_tmp/ and deleted. Captions are LEADS, never ground truth.

Coordinates: pixels on the EXIF-oriented frame, boxes [x, y, w, h], top-left origin.
"""
from __future__ import annotations

import json
import os
import random
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from cv_experiments import people as P

MAX_TOOL_EDGE = 6000  # larger oriented images are downscaled for the tool; boxes are scaled back

CSV_COLUMNS = ["image_id", "face_id", "caption_text", "parsed_name", "aliases", "notes", "kind",
               "ocr_confidence", "link_confidence", "bbox",
               # appended after the contract columns
               "link_status", "block_id", "category", "album", "label_rect", "text_class"]


class OcrUnavailable(RuntimeError):
    pass


# ----------------------------------------------------------------------------- OCR driver

def build_tool(src, out) -> Path:
    """Compile tools/ocr/ocr.swift with swiftc. Raises OcrUnavailable with a clear message."""
    swiftc = shutil.which("swiftc")
    if not swiftc:
        raise OcrUnavailable("swiftc not found: install the Xcode command line tools (OCR uses Apple Vision)")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([swiftc, "-O", str(src), "-o", str(out)], capture_output=True, text=True)
    if r.returncode != 0:
        raise OcrUnavailable("swiftc failed: " + r.stderr.strip()[-500:])
    return out


def oriented_copy(src, dst, max_edge=MAX_TOOL_EDGE):
    """Write an EXIF-oriented RGB JPEG copy of src to dst (src is never modified).
    Returns (width, height, scale) of the ORIENTED original and the tool-image scale (<=1)."""
    Image.MAX_IMAGE_PIXELS = None
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        if getattr(im, "n_frames", 1) > 1:
            im.seek(0)
        im = im.convert("RGB")
        w, h = im.size
        scale = 1.0
        if max(w, h) > max_edge:
            scale = max_edge / max(w, h)
            im = im.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        im.save(dst, "JPEG", quality=95)
    return w, h, scale


def run_ocr_tool(tool, paths, timeout=900):
    """Run the OCR tool on image paths; returns {path: record} parsed from its JSONL output."""
    tool = Path(tool)
    if not tool.exists():
        raise OcrUnavailable("OCR tool not built: %s (run scripts/pipeline/read_captions.py --build)" % tool)
    try:
        r = subprocess.run([str(tool)] + [str(p) for p in paths], capture_output=True, text=True,
                           timeout=timeout)
    except OSError as e:
        raise OcrUnavailable("cannot run OCR tool: %s" % e)
    out = {}
    for line in r.stdout.splitlines():
        line = line.strip()
        if line:
            rec = json.loads(line)
            out[rec["path"]] = rec
    if r.returncode != 0 and not out:
        raise OcrUnavailable("OCR tool failed (%d): %s" % (r.returncode, r.stderr.strip()[-300:]))
    return out


def raw_record(image_id, rec, width, height, scale):
    """Raw per-image OCR result in ORIGINAL oriented pixel coordinates."""
    lines = []
    for ln in rec.get("lines", []):
        x, y, w, h = ln["box"]
        lines.append({"text": ln["text"], "confidence": round(float(ln["confidence"]), 4),
                      "box": [round(x / scale, 1), round(y / scale, 1), round(w / scale, 1), round(h / scale, 1)]})
    out = {"image_id": image_id, "width": width, "height": height, "tool_scale": scale, "lines": lines}
    if "error" in rec:
        out["error"] = rec["error"]
    return out


def stratified_sample(rows, n_unidentified=150, seed=0):
    """All identified + all album rows, plus n random unidentified (seeded). Returns sorted list of rows."""
    keep = [r for r in rows if r["category"] in ("identified", "album")]
    unid = sorted((r for r in rows if r["category"] == "unidentified"), key=lambda r: r["image_id"])
    rng = random.Random(seed)
    keep += rng.sample(unid, min(n_unidentified, len(unid)))
    return sorted(keep, key=lambda r: r["image_id"])


def select_images(rows, all_images=False, n_unidentified=150, seed=0):
    """Images to OCR: every manifest row (all_images, task A6) or the stratified sample of task C1. Sorted by image id."""
    if all_images:
        return sorted(rows, key=lambda r: r["image_id"])
    return stratified_sample(rows, n_unidentified, seed)


# ----------------------------------------------------------------------------- line / block classification

# Photographer imprints printed on card mounts are text but not name captions: address and trade words.
_NOISE_WORDS = re.compile(r"photograph|photos?\b|studio|& ?co\b|\bco\.|negative|copyright|patent|all rights|"
                          r"cabinet|gallery|\bprint\b|\bstreet\b|\bstree\b|\bst\.|\broad\b|\bave(?:nue)?\b|"
                          r"\bmass\b|\bmaine\b|\bboston\b|\bbranch\b|\bopp\b|\bnear\b|\bsuccessor|\bsittings?\b|"
                          r"\bcopies\b|\bartist\b|\bpublished\b", re.I)
_STATE_TAIL = re.compile(r",\s*(?:ME|MA|RI|NH|VT|CT|NY|Mass|Me|R\. ?I)\b\.?\s*$")
_NAME_LIKE = re.compile(r"^(?:(?:mr|mrs|miss|dr|capt|captain|rev|judge|col)\.?\s+)?[A-Z][a-z]+(?:\s+[A-Z][a-z.]*){1,4}")


def line_ok(line, img_w, img_h, min_conf=0.5):
    """Cheap per-line rules (confidence, characters, geometry). Returns (ok, reason)."""
    t = line["text"].strip()
    x, y, w, h = line["box"]
    letters = sum(c.isalpha() for c in t)
    if line["confidence"] < min_conf:
        return False, "low_confidence"
    if letters < 3:
        return False, "too_few_letters"
    if letters / max(1, len(t.replace(" ", ""))) < 0.6:
        return False, "not_alphabetic"
    if h > w:
        return False, "vertical"
    if w < 1.5 * h:
        return False, "short_aspect"
    if h < 0.006 * img_h or h > 0.12 * img_h:
        return False, "text_height"
    return True, ""


def group_lines(lines, gap_ratio=1.0, height_ratio=1.7):
    """Group text lines into blocks: stacked lines of similar height, horizontally overlapping and
    left- or centre-aligned, vertical gap <= gap_ratio * line height. Returns lists of line indices."""
    n = len(lines)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        xi, yi, wi, hi = lines[i]["box"]
        for j in range(i + 1, n):
            xj, yj, wj, hj = lines[j]["box"]
            hr = max(hi, hj) / max(1e-6, min(hi, hj))
            if hr > height_ratio:
                continue
            top, bot = (i, j) if yi <= yj else (j, i)
            tx, ty, tw, th = lines[top]["box"]
            bx, by, bw, bh = lines[bot]["box"]
            gap = by - (ty + th)
            if gap > gap_ratio * min(th, bh) or by - ty < 0.4 * min(th, bh):
                continue
            ov = min(tx + tw, bx + bw) - max(tx, bx)
            if ov <= 0.3 * min(tw, bw):
                continue
            tol = 1.5 * min(th, bh)
            left = abs(tx - bx) <= tol
            centre = abs((tx + tw / 2) - (bx + bw / 2)) <= max(tol, 0.2 * max(tw, bw))
            if left or centre:
                parent[find(i)] = find(j)
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    out = [sorted(g, key=lambda k: (lines[k]["box"][1], lines[k]["box"][0])) for g in groups.values()]
    out.sort(key=lambda g: (lines[g[0]]["box"][1], lines[g[0]]["box"][0]))
    return out


def union_box(boxes):
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    x1 = max(b[0] + b[2] for b in boxes)
    y1 = max(b[1] + b[3] for b in boxes)
    return [x0, y0, x1 - x0, y1 - y0]


def light_label_rect(gray, box, min_bg=165, max_grow=4.0, step_frac=0.12, light_frac=0.88, drop=28):
    """Simple image analysis for a light rectangular label around a text block.

    gray: 2-D uint8 array of the oriented image; box: [x,y,w,h]. The background level is the 80th
    percentile of the block's pixels; the rectangle grows side by side while the next thin strip is
    still mostly as light as the background. Returns dict(is_label, rect, bg, bounded_sides):
    is_label needs a light background (>= min_bg) and growth stopped by a darker region on >= 2 sides
    (not by the image edge or the growth limit)."""
    H, W = gray.shape
    x, y, w, h = [int(round(v)) for v in box]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return dict(is_label=False, rect=[x0, y0, 0, 0], bg=0.0, bounded_sides=0, contrast=0.0)
    bg = float(np.percentile(gray[y0:y1, x0:x1], 80))
    if bg < min_bg:
        return dict(is_label=False, rect=[x0, y0, x1 - x0, y1 - y0], bg=bg, bounded_sides=0, contrast=0.0)
    thr = bg - drop
    step = max(2, int(h * step_frac))
    lim_v, lim_h = max_grow * (y1 - y0), max_grow * (y1 - y0) + 0.5 * (x1 - x0)
    r = [x0, y0, x1, y1]
    stopped = {"l": None, "r": None, "t": None, "b": None}
    for _ in range(600):
        moved = False
        for side in "ltrb":
            if stopped[side] is not None:
                continue
            if side == "l":
                nx = r[0] - step
                if nx < 0 or r[0] - x0 >= lim_h:
                    stopped[side] = "edge"
                    continue
                strip = gray[r[1]:r[3], nx:r[0]]
            elif side == "r":
                nx = r[2] + step
                if nx > W or r[2] - x1 >= lim_h:
                    stopped[side] = "edge"
                    continue
                strip = gray[r[1]:r[3], r[2]:nx]
            elif side == "t":
                ny = r[1] - step
                if ny < 0 or y0 - r[1] >= lim_v:
                    stopped[side] = "edge"
                    continue
                strip = gray[ny:r[1], r[0]:r[2]]
            else:
                ny = r[3] + step
                if ny > H or r[3] - y1 >= lim_v:
                    stopped[side] = "edge"
                    continue
                strip = gray[r[3]:ny, r[0]:r[2]]
            # text pixels are dark: allow them by using a high percentile of each strip line
            if strip.size == 0:
                stopped[side] = "edge"
                continue
            axis = 0 if side in "lr" else 1
            lightish = (np.percentile(strip, 85, axis=axis) >= thr).mean()
            if lightish >= light_frac:
                if side == "l":
                    r[0] -= step
                elif side == "r":
                    r[2] += step
                elif side == "t":
                    r[1] -= step
                else:
                    r[3] += step
                moved = True
            else:
                stopped[side] = "dark"
        if not moved:
            break
    bounded = sum(1 for v in stopped.values() if v == "dark")
    # contrast of the rectangle against the ring just outside its bounded sides
    ring = []
    m = max(3, step * 3)
    if stopped["l"] == "dark" and r[0] - m >= 0:
        ring.append(gray[r[1]:r[3], r[0] - m:r[0] - step])
    if stopped["r"] == "dark" and r[2] + m <= W:
        ring.append(gray[r[1]:r[3], r[2] + step:r[2] + m])
    if stopped["t"] == "dark" and r[1] - m >= 0:
        ring.append(gray[r[1] - m:r[1] - step, r[0]:r[2]])
    if stopped["b"] == "dark" and r[3] + m <= H:
        ring.append(gray[r[3] + step:r[3] + m, r[0]:r[2]])
    ring = [q.ravel() for q in ring if q.size]
    contrast = float(bg - np.median(np.concatenate(ring))) if ring else 0.0
    return dict(is_label=bool(bounded >= 2), rect=[r[0], r[1], r[2] - r[0], r[3] - r[1]],
                bg=round(bg, 1), bounded_sides=bounded, contrast=round(contrast, 1))


def detect_blocks(lines, gray, min_conf=0.5, label_min_conf=0.6, nolabel_min_conf=0.85):
    """Classify lines and group the good ones into typed-caption blocks.

    Returns (blocks, rejected). A block is kept when its lines pass line_ok and either sit on a light
    label rectangle (mean confidence >= label_min_conf) or look strongly like a printed name
    (nolabel_min_conf). Imprints (studio names, 'photograph', ...) are rejected."""
    H, W = gray.shape
    good, rejected = [], []
    for ln in lines:
        ok, why = line_ok(ln, W, H, min_conf)
        (good if ok else rejected).append(ln if ok else dict(ln, reject=why))
    blocks = []
    for gi, idxs in enumerate(group_lines(good)):
        ls = [good[i] for i in idxs]
        text = " ".join(l["text"].strip() for l in ls)
        box = union_box([l["box"] for l in ls])
        wts = [max(1, len(l["text"])) for l in ls]
        conf = sum(l["confidence"] * w for l, w in zip(ls, wts)) / sum(wts)
        lab = light_label_rect(gray, box)
        letters = sum(c.isalpha() for c in text)
        reason = ""
        if letters < 5:
            reason = "too_short"
        elif _NOISE_WORDS.search(text) or _STATE_TAIL.search(text):
            reason = "imprint"
        elif lab["is_label"]:
            if conf < label_min_conf:
                reason = "low_confidence"
        elif conf >= nolabel_min_conf and _NAME_LIKE.match(text.strip()):
            pass
        else:
            reason = "no_label_rectangle"
        if lab["is_label"] and lab["bounded_sides"] >= 4 and lab.get("contrast", 0) >= 50:
            tclass = "typed_label"          # closed light rectangle contrasting with its surroundings
        elif lab["is_label"]:
            tclass = "light_region"         # light on >= 2 sides only (mats, card mounts, handwriting on paper)
        else:
            tclass = "unlabelled"           # name-like text with no light rectangle (mostly handwriting)
        blk = dict(block_id="b%d" % gi, text_class=tclass, lines=[l["text"].strip() for l in ls], text=text, bbox=[round(v, 1) for v in box], confidence=round(conf, 3),
                   n_lines=len(ls), label_rect=lab["rect"], on_label=bool(lab["is_label"]),
                   label_contrast=lab.get("contrast", 0.0))
        if reason:
            blk["reject"] = reason
            rejected.append(blk)
        else:
            blocks.append(blk)
    return blocks, rejected


# ----------------------------------------------------------------------------- name parsing

REL = (r"(?:brother|sister|son|daughter|dau|wife|husband|mother|father|widow|widower|cousin|uncle|aunt|"
       r"grandson|granddaughter|grandfather|grandmother|nephew|niece|friend|stepson|stepdaughter|"
       r"brother-in-law|sister-in-law|father-in-law|mother-in-law)")
_REL_START = re.compile(r"^(?:%s|of|the|his|her|their|and)\b" % REL, re.I)
_REL_OF = re.compile(r"[,;]?\s*\b%s\s+of\b.*$" % REL, re.I)
_DATES = re.compile(r"\b(?:born|died|b\.|d\.)\b.*$|\b1[5-9]\d\d\s*[-–]\s*(?:1[5-9]\d\d|\d\d)\b|\b1[5-9]\d\d\b", re.I)
_DASH = re.compile(r"\s+[-–—]+\s+|\s+[-–—]+(?=[A-Za-z])|(?<=[A-Za-z.])[-–—]+\s+")
_TOKEN_OK = re.compile(r"^[A-Z][A-Za-z'’]*\.?$|^[A-Z]\.$")
_PARTICLES = {"de", "van", "von", "la", "le", "du", "di", "st"}
_GROUP_RE = re.compile(r"\band\b|&|\bfamily\b|\bchildren\b|\bbrothers\b|\bsisters\b|\bgroup\b|\bcouple\b|\bsons\b|\bdaughters\b", re.I)


def _title_case(tok):
    return tok if not tok.isupper() or len(tok) <= 1 else tok.capitalize()


def parse_caption(text):
    """Parse one typed caption conservatively. Returns dict(parsed_name, aliases, notes, kind, printed, title).

    Rules (documented in docs/results/caption_reading.md):
    - relationship phrases ('brother of Walter Dane's grandfather', 'daughter of Ivory Lord'), dates and
      anything after ' - ' go to notes only; they are never used as names.
    - titles Mr/Miss/Dr/Capt/... are stripped. A married woman 'Mrs. <Husband Given> <Surname> (<Given Maiden>)'
      becomes parsed_name '<Given Maiden> <Surname>' ('Louise Lord Dane') with alias '<Given Maiden>'
      ('Louise Lord') so she cannot collide with her husband; the printed form goes in notes.
    - 'Mrs. Joseph Dane' with no maiden name keeps the title ('Mrs Joseph Dane') for the same reason.
    - kind: single (2-4 capitalised name tokens), group ('and', '&', family, plural words), else uncertain.
    - Nothing is merged with existing person keys."""
    notes, aliases = [], []
    t = (text or "").replace("’", "'").replace("“", '"').replace("”", '"')
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"(\w)- (\w)", r"\1\2", t) if re.search(r"\w- [a-z]", t) else t  # soft hyphen line breaks
    # unclosed '(' (OCR cut the line): treat the remainder as a parenthetical
    if t.count("(") > t.count(")"):
        t += ")"
    uncertain = "?" in t
    # after a spaced dash: relationship note
    parts = _DASH.split(t, maxsplit=1)
    name_part = parts[0]
    if len(parts) > 1 and parts[1].strip(" .,;"):
        notes.append("rel:" + parts[1].strip(" .,;"))
    # parentheticals
    def _paren(m):
        inner = m.group(1).strip(" .,;")
        if not inner:
            return " "
        toks = inner.replace(",", " ").split()
        if _REL_START.match(inner) or re.search(r"\d", inner) or len(toks) > 4:
            notes.append("rel:" + inner)
        elif all(_TOKEN_OK.match(_title_case(k)) or k.lower() in _PARTICLES for k in toks):
            aliases.append(" ".join(_title_case(k) for k in toks))
        else:
            notes.append("paren:" + inner)
        return " "
    name_part = re.sub(r"\(([^()]*)\)", _paren, name_part)
    m = _REL_OF.search(name_part)
    if m:
        notes.append("rel:" + m.group(0).strip(" ,;."))
        name_part = name_part[:m.start()]
    d = _DATES.search(name_part)
    if d:
        notes.append("dates:" + d.group(0).strip())
        name_part = name_part[:d.start()] + " " + name_part[d.end():]
    name_part = re.sub(r"\s+", " ", name_part).strip(" .,;:")
    raw_tokens = [k for k in re.split(r"[\s,]+", name_part) if k]
    title, toks = "", []
    for k in raw_tokens:
        if not toks and k.strip(".").lower() in P.TITLES:
            title = title or k.strip(".")
            continue
        toks.append(k)
    toks = [_title_case(k) for k in toks]
    group = bool(_GROUP_RE.search(" " + name_part + " "))
    printed = " ".join(([title + "."] if title else []) + toks)

    def ok_tok(k):
        return bool(_TOKEN_OK.match(k)) or k.lower() in _PARTICLES

    name_toks = [k.rstrip(".") for k in toks if k.lower().strip(".") not in {"and"}]
    parsed, kind = "", "uncertain"
    if group:
        kind, parsed = ("group", " ".join(name_toks)) if len(name_toks) <= 7 else ("uncertain", "")
    elif toks and all(ok_tok(k) for k in toks) and 2 <= len([k for k in toks if len(k.strip(".")) >= 2]) <= 4 \
            and len(toks) <= 5 and not uncertain:
        kind = "single"
        parsed = " ".join(name_toks)
        if title.lower() == "mrs":
            husband_surname = name_toks[-1]
            if aliases:
                a = aliases[0].split()
                if len(a) >= 2:
                    parsed = " ".join(a + [husband_surname])
                    notes.append("printed:" + printed)
                else:
                    kind, parsed = "uncertain", ""  # single-word alias: given or maiden name? do not guess
                    notes.append("printed:" + printed)
            else:
                parsed = "Mrs " + parsed
    if kind == "single":
        # cross-check with the repository's own normaliser: it must also see one clean name
        lead = P.normalize_lead(parsed.replace("Mrs ", "Mrs. ", 1) if parsed.startswith("Mrs ") else parsed)
        if lead.kind not in ("single",):
            kind = "uncertain"
    return dict(parsed_name=parsed, aliases=aliases, notes=notes, kind=kind, printed=printed, title=title)


def parse_block(block):
    """parse_caption on the whole block; if that finds no single/group name and the block has several
    lines, try the first line alone as the name and keep the remaining lines as a note
    ('Elizabeth Grace Huff / 2nd married Joseph Porter ...'). Conservative: only a clean 'single' first
    line is accepted."""
    ps = parse_caption(block["text"])
    lines = block.get("lines") or []
    if ps["kind"] == "uncertain" and len(lines) >= 2:
        first = parse_caption(lines[0])
        if first["kind"] == "single" and not first["notes"] and not first["aliases"]:
            first["notes"] = ["rest:" + " ".join(lines[1:])]
            return first
    return ps


# ----------------------------------------------------------------------------- caption -> face linking

DEFAULTS = dict(max_gap_ratio=4.5, col_margin_ratio=0.5, amb_threshold=0.45, contest_ratio=1.5,
                dominant_area_ratio=2.5, row_ratio=1.0)


def _cand_faces(block, faces, p):
    bx, by, bw, bh = block["bbox"]
    out = []
    for f in faces:
        fx, fy, fw, fh = f["box"]
        cx = fx + fw / 2
        if not (bx - p["col_margin_ratio"] * fw <= cx <= bx + bw + p["col_margin_ratio"] * fw):
            continue
        gap = by - (fy + fh)
        if gap < -0.25 * fh or gap > p["max_gap_ratio"] * fh:
            continue
        out.append((f, max(0.0, gap)))
    return out


def _score(block, f, gap, p):
    bx, by, bw, bh = block["bbox"]
    fx, fy, fw, fh = f["box"]
    half = max(bw / 2, 0.5 * fw) + fw / 2
    align = max(0.0, 1 - abs((fx + fw / 2) - (bx + bw / 2)) / half)
    gscore = max(0.0, 1 - gap / (p["max_gap_ratio"] * fh))
    return 0.5 * align + 0.5 * gscore


def link_blocks(blocks, faces, params=None):
    """Assign each caption block to the faces above it. blocks: dicts with block_id, bbox, parsed kind
    under 'kind'. faces: dicts with face_id, box. Returns one link dict per (block, face) plus one
    face-less dict (face_id '') for blocks with no face.

    Rules: a face belongs to the caption directly below it in its column with the smallest vertical gap
    (gap <= max_gap_ratio * face height, face centre within the caption's horizontal span +- 0.5 face
    widths). A caption that owns one face -> 'linked'. Several faces in one row under a group caption ->
    'group' (one row per face). Several faces under a single-name caption -> the clearly largest face
    ('linked', discounted) else every face is 'ambiguous'. A face contested by a second caption at a
    similar gap, or a score < amb_threshold, is 'ambiguous'."""
    p = dict(DEFAULTS, **(params or {}))
    cand = {b["block_id"]: _cand_faces(b, faces, p) for b in blocks}
    owner = {}
    contested = set()
    for b in blocks:
        for f, gap in cand[b["block_id"]]:
            cur = owner.get(f["face_id"])
            if cur is None or gap < cur[1]:
                if cur is not None and gap * p["contest_ratio"] >= cur[1]:
                    contested.add(f["face_id"])
                owner[f["face_id"]] = (b["block_id"], gap)
            elif cur is not None and cur[1] * p["contest_ratio"] >= gap:
                contested.add(f["face_id"])
    links = []
    for b in blocks:
        bid = b["block_id"]
        mine = [(f, g) for f, g in cand[bid] if owner[f["face_id"]][0] == bid]
        if mine:
            near = min(mine, key=lambda fg: fg[1])
            nh = near[0]["box"][3]
            mine = [(f, g) for f, g in mine if abs((f["box"][1] + f["box"][3] / 2) - (near[0]["box"][1] + nh / 2))
                    <= p["row_ratio"] * nh]
        if not mine:
            links.append(dict(block_id=bid, face_id="", status="unlinked", link_confidence=0.0))
            continue
        if len(mine) == 1:
            f, g = mine[0]
            sc = _score(b, f, g, p)
            amb = f["face_id"] in contested or sc < p["amb_threshold"] or b.get("kind") == "group"
            links.append(dict(block_id=bid, face_id=f["face_id"], status="ambiguous" if amb else "linked",
                              link_confidence=round(sc * (0.6 if f["face_id"] in contested else 1.0), 3)))
            continue
        areas = sorted(((f["box"][2] * f["box"][3], f, g) for f, g in mine), key=lambda t: -t[0])
        if b.get("kind") == "group":
            for f, g in sorted(mine, key=lambda fg: fg[0]["box"][0]):
                sc = _score(b, f, g, p)
                st = "ambiguous" if (f["face_id"] in contested or sc < p["amb_threshold"]) else "group"
                links.append(dict(block_id=bid, face_id=f["face_id"], status=st, link_confidence=round(sc, 3)))
        elif areas[0][0] >= p["dominant_area_ratio"] * areas[1][0]:
            _, f, g = areas[0]
            sc = 0.8 * _score(b, f, g, p)
            links.append(dict(block_id=bid, face_id=f["face_id"],
                              status="ambiguous" if sc < p["amb_threshold"] else "linked",
                              link_confidence=round(sc, 3)))
        else:
            for f, g in sorted(mine, key=lambda fg: fg[0]["box"][0]):
                links.append(dict(block_id=bid, face_id=f["face_id"], status="ambiguous",
                                  link_confidence=round(_score(b, f, g, p) * 0.5, 3)))
    return links


# ----------------------------------------------------------------------------- comparison with filename leads

_PAREN_SPLIT = re.compile(r"[()]")


def _tokset(s):
    return {t.lower() for t in P._tokens_clean(s or "") if t.lower() not in P.TITLES and len(t) > 0}


def compare_to_lead(parsed, name_lead, uncertain_flag=0):
    """Compare a parsed caption with a manifest filename lead.
    Returns one of agree_exact, agree_overlap, conflict, adds_name (lead none or surname-only),
    lead_group (lead is a group/uncertain-by-structure, not compared), no_name (caption has no name)."""
    if not parsed.get("parsed_name") or parsed["kind"] == "group":
        return "no_name"
    lead = P.normalize_lead(name_lead or "", uncertain_flag) if name_lead else P.Lead("", "", "none")
    if lead.kind in ("none", "surname_only"):
        return "adds_name"
    if lead.kind == "group":
        return "lead_group"
    L = _tokset(lead.base_key.replace("(", " ").replace(")", " "))
    parsed_t = _tokset(parsed["parsed_name"])
    printed_t = _tokset(parsed.get("printed", ""))
    alias_t = set().union(*[_tokset(a) for a in parsed.get("aliases", [])]) if parsed.get("aliases") else set()
    if L and (L == parsed_t or L == printed_t or L == (printed_t | alias_t)):
        return "agree_exact"
    U = parsed_t | printed_t | alias_t
    inter = U & L
    if len(inter) >= 2 and len(inter) / max(1, min(len(U), len(L))) >= 0.6:
        return "agree_overlap"
    return "conflict"


# ----------------------------------------------------------------------------- rows / summary

def bbox_union_text(box):
    return json.dumps([round(float(v), 1) for v in box])


def caption_rows(image, blocks, parsed_by_block, links, label_by_block=None):
    """CSV rows (dicts) for one image. image: manifest row."""
    rows = []
    bmap = {b["block_id"]: b for b in blocks}
    for lk in links:
        b = bmap[lk["block_id"]]
        ps = parsed_by_block[lk["block_id"]]
        rows.append(dict(
            image_id=image["image_id"], face_id=lk["face_id"], caption_text=b["text"],
            parsed_name=ps["parsed_name"], aliases=json.dumps(ps["aliases"], ensure_ascii=False),
            notes=" | ".join(ps["notes"]), kind=ps["kind"], ocr_confidence=b["confidence"],
            link_confidence=lk["link_confidence"], bbox=bbox_union_text(b["bbox"]),
            link_status=lk["status"], block_id=b["block_id"], category=image["category"],
            album=image.get("album", ""), label_rect=int(bool(b.get("on_label"))),
            text_class=b.get("text_class", "")))
    return rows


def summarise(rows, manifest, ocr_image_ids, n_faces_by_image):
    """Aggregate numbers (no names) for the report."""
    from collections import Counter, defaultdict
    man = {r["image_id"]: r for r in manifest}
    sampled = Counter(man[i]["category"] for i in ocr_image_ids if i in man)
    by_img = defaultdict(list)
    for r in rows:
        by_img[r["image_id"]].append(r)
    imgs_by_cat = Counter(man[i]["category"] for i in by_img)
    caps_by_cat = Counter(r["category"] for r in rows if True)
    # one caption per block
    blocks = {(r["image_id"], r["block_id"]): r for r in rows}
    caps_by_cat = Counter(r["category"] for r in blocks.values())
    kinds = Counter(r["kind"] for r in blocks.values())
    named = [r for r in blocks.values() if r["parsed_name"] and r["kind"] != "group"]
    cmp_c = Counter()
    for r in named:
        m = man[r["image_id"]]
        cmp_c[compare_to_lead(dict(parsed_name=r["parsed_name"], kind=r["kind"],
                                   aliases=json.loads(r["aliases"]), printed=_printed(r)),
                              m["name_lead"], int(m.get("name_lead_uncertain") or 0))] += 1
    by_class = Counter(r["text_class"] for r in blocks.values())
    typed = {k: r for k, r in blocks.items() if r["text_class"] == "typed_label"}
    typed_imgs = Counter(man[k[0]]["category"] for k in typed)
    typed_imgs = Counter(man[i]["category"] for i in {k[0] for k in typed})
    typed_named = [r for r in typed.values() if r["parsed_name"] and r["kind"] != "group"]
    typed_cmp = Counter()
    for r in typed_named:
        m = man[r["image_id"]]
        typed_cmp[compare_to_lead(dict(parsed_name=r["parsed_name"], kind=r["kind"], aliases=json.loads(r["aliases"]),
                                       printed=_printed(r)), m["name_lead"], int(m.get("name_lead_uncertain") or 0))] += 1
    typed_faces = {r["face_id"] for r in rows if r["face_id"] and r["text_class"] == "typed_label"}
    typed_faces_named = {r["face_id"] for r in rows if r["face_id"] and r["text_class"] == "typed_label" and r["parsed_name"]
                         and r["kind"] == "single" and r["link_status"] in ("linked", "group")}
    face_status = Counter(r["link_status"] for r in rows if r["face_id"])
    faces_named = {r["face_id"] for r in rows if r["face_id"] and r["parsed_name"] and r["kind"] != "uncertain"
                   and r["link_status"] in ("linked", "group")}
    faces_any = {r["face_id"] for r in rows if r["face_id"]}
    return dict(sampled_by_category=dict(sampled), images_with_caption_by_category=dict(imgs_by_cat),
                n_images_with_caption=len(by_img), n_captions=len(blocks), captions_by_category=dict(caps_by_cat),
                caption_kinds=dict(kinds), n_parsed_names=len(named), lead_comparison=dict(cmp_c),
                link_status_rows=dict(face_status), n_faces_with_any_caption=len(faces_any),
                n_faces_with_caption_name=len(faces_named),
                captions_by_text_class=dict(by_class), typed_images_by_category=dict(typed_imgs),
                typed_n_captions=len(typed), typed_kinds=dict(Counter(r["kind"] for r in typed.values())),
                typed_n_parsed_names=len(typed_named), typed_lead_comparison=dict(typed_cmp),
                typed_link_status_rows=dict(Counter(r["link_status"] for r in rows if r["face_id"] and r["text_class"] == "typed_label")),
                typed_faces_with_caption=len(typed_faces), typed_faces_with_name=len(typed_faces_named),
                n_faces_in_captioned_images=sum(n_faces_by_image.get(i, 0) for i in by_img))


def _printed(r):
    for n in r["notes"].split(" | "):
        if n.startswith("printed:"):
            return n[len("printed:"):]
    return r["parsed_name"]


def process_image(image, raw, gray, faces, params=None):
    """OCR raw record + oriented gray array + faces -> (rows, blocks, parsed_by_block, links, rejected).
    Used by scripts/pipeline/link_captions.py and by the tests."""
    blocks, rejected = detect_blocks(raw.get("lines", []), gray)
    parsed = {}
    for b in blocks:
        ps = parse_block(b)
        parsed[b["block_id"]] = ps
        b["kind"] = ps["kind"]
    links = link_blocks(blocks, faces, params) if blocks else []
    rows = caption_rows(image, blocks, parsed, links)
    return rows, blocks, parsed, links, rejected
