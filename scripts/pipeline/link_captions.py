#!/usr/bin/env python
"""Task C1 steps 2-5: classify OCR lines, group caption blocks, link to faces, parse names, write
data/private/caption_leads.csv and a contact sheet for eyeballing. Leads only, never ground truth.

  .venv/bin/python scripts/pipeline/link_captions.py --seed 0
  .venv/bin/python scripts/pipeline/link_captions.py --handcheck 40 --hc-seed 1
"""
import argparse
import base64
import csv
import hashlib
import html
import io
import json
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cv_experiments import captions as C  # noqa: E402


def load_oriented(path):
    Image.MAX_IMAGE_PIXELS = None
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        if getattr(im, "n_frames", 1) > 1:
            im.seek(0)
        return im.convert("RGB")


def load_faces(det_dir, image_id):
    p = Path(det_dir) / (image_id + ".json")
    if not p.exists():
        return []
    return [dict(face_id=f["face_id"], box=f["box"]) for f in json.loads(p.read_text()).get("faces", [])]


def crop(im, box, pad=0.15, max_w=700, max_h=160):
    x, y, w, h = box
    x0, y0 = max(0, int(x - pad * w)), max(0, int(y - pad * h))
    x1, y1 = min(im.width, int(x + w + pad * w)), min(im.height, int(y + h + pad * h))
    c = im.crop((x0, y0, max(x1, x0 + 1), max(y1, y0 + 1)))
    s = min(max_w / c.width, max_h / c.height, 1.0 if max_h >= 0 else 1.0)
    return c.resize((max(1, int(c.width * s)), max(1, int(c.height * s))), Image.LANCZOS)


def b64(im, q=80):
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=q)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def write_sheet(path, items):
    cards = []
    for it in items:
        cards.append(
            '<div class="c"><div class="imgs"><img src="%s"><img class="f" src="%s"></div>'
            '<div class="t"><b>%s</b> <span class="k">[%s, %s]</span><br><small>OCR: %s<br>class %s, link %.2f, ocr %.2f, %s %s</small></div></div>'
            % (it["cap"], it["face"], html.escape(it["name"] or "(no name parsed)"), html.escape(it["kind"]),
               html.escape(it["status"]), html.escape(it["text"]), html.escape(it["cls"]), it["lc"], it["oc"],
               html.escape(it["image_id"]), html.escape(it["face_id"])))
    doc = ("<!doctype html><meta charset=utf-8><title>caption review</title><style>"
           "body{font:14px system-ui;margin:16px;background:#fafafa}.c{display:flex;gap:12px;align-items:center;"
           "border:1px solid #ccc;background:#fff;margin:8px 0;padding:8px}.imgs{display:flex;gap:8px;align-items:center}"
           ".imgs img{max-width:520px;max-height:130px}.imgs img.f{max-height:130px}.t{max-width:520px}.k{color:#666}</style>"
           "<h2>Typed caption leads (local, private; leads only, not ground truth)</h2>"
           "<p>%d captions. Left: caption crop. Right: linked face. Bold: parsed name.</p>%s" % (len(items), "".join(cards)))
    Path(path).write_text(doc)


def draw_overview(im, block_box, face_box, label_rect=None, max_edge=520):
    s = max_edge / max(im.size)
    ov = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)
    d = ImageDraw.Draw(ov)
    bx, by, bw, bh = block_box
    d.rectangle([bx * s, by * s, (bx + bw) * s, (by + bh) * s], outline=(0, 90, 255), width=3)
    if face_box:
        fx, fy, fw, fh = face_box
        d.rectangle([fx * s, fy * s, (fx + fw) * s, (fy + fh) * s], outline=(255, 0, 0), width=3)
    return ov


def make_montages(keys, bylink, man, a, review, prefix, idx_path):
    idx_rows, tiles = [], []
    for n, key in enumerate(keys, 1):
        grp = bylink[key]
        r = grp[0]
        im = load_oriented(Path(a.root) / man[key[0]]["path"])
        fb = {f["face_id"]: f["box"] for f in load_faces(a.det_dir, key[0])}
        ov = draw_overview(im, json.loads(r["bbox"]), fb.get(r["face_id"]))
        cp = crop(im, json.loads(r["bbox"]), 0.1, 640, 140)
        tile = Image.new("RGB", (max(ov.width, cp.width) + 20, ov.height + cp.height + 30), "white")
        tile.paste(ov, (10, 24))
        tile.paste(cp, (10, ov.height + 28))
        ImageDraw.Draw(tile).text((10, 6), "#%d" % n, fill=(0, 0, 0))
        tiles.append(tile)
        idx_rows.append(dict(n=n, image_id=key[0], block_id=key[1], text_class=r["text_class"], n_face_rows=len(grp),
                             faces=";".join(g["face_id"] for g in grp), status=r["link_status"],
                             caption_text=r["caption_text"], parsed_name=r["parsed_name"], kind=r["kind"]))
    for k in range(0, len(tiles), 4):
        grp = tiles[k:k + 4]
        pairs = [grp[i:i + 2] for i in range(0, len(grp), 2)]
        sheet = Image.new("RGB", (max(sum(t.width for t in pr) for pr in pairs), sum(max(t.height for t in pr) for pr in pairs)), "white")
        y = 0
        for pr in pairs:
            x = 0
            for t in pr:
                sheet.paste(t, (x, y))
                x += t.width
            y += max(t.height for t in pr)
        sheet.save(review / ("%s_%02d.jpg" % (prefix, k // 4 + 1)), quality=90)
    with open(idx_path, "w", newline="") as f:
        w = csv.DictWriter(f, list(idx_rows[0].keys()))
        w.writeheader()
        w.writerows(idx_rows)
    print("%s: %d captions, montages in %s, index %s" % (prefix, len(keys), review, idx_path))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=str(ROOT / "data/private/manifest.csv"))
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--ocr-dir", default=str(ROOT / "var/outputs/ocr"))
    ap.add_argument("--det-dir", default=str(ROOT / "var/outputs/detections"))
    ap.add_argument("--out", default=str(ROOT / "data/private/caption_leads.csv"))
    ap.add_argument("--review-dir", default=str(ROOT / "var/outputs/caption_review"))
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--n-sheet", type=int, default=60)
    ap.add_argument("--handcheck", type=int, default=0, help="also write N random captions as montages for manual checking")
    ap.add_argument("--handcheck-typed", action="store_true", help="montages of every typed_label caption")
    ap.add_argument("--hc-seed", type=int, default=1)
    a = ap.parse_args(argv)

    with open(a.manifest, newline="") as f:
        manifest = list(csv.DictReader(f))
    man = {r["image_id"]: r for r in manifest}
    ocr_ids = sorted(p.stem for p in Path(a.ocr_dir).glob("*.json") if not p.stem.startswith("_"))
    rows, n_faces, ocr_err, n_lines = [], {}, 0, 0
    for iid in ocr_ids:
        if iid not in man:
            continue
        raw = json.loads((Path(a.ocr_dir) / (iid + ".json")).read_text())
        if raw.get("error"):
            ocr_err += 1
            continue
        n_lines += len(raw["lines"])
        faces = load_faces(a.det_dir, iid)
        n_faces[iid] = len(faces)
        if not raw["lines"]:
            continue
        im = load_oriented(Path(a.root) / man[iid]["path"])
        gray = np.asarray(im.convert("L"))
        r, _, _, _, _ = C.process_image(man[iid], raw, gray, faces)
        rows += r
    rows.sort(key=lambda r: (r["image_id"], r["block_id"], r["face_id"]))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, C.CSV_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    cfg = dict(task="C1 link_captions", seed=a.seed, params=C.DEFAULTS, manifest=a.manifest,
               manifest_sha256=hashlib.sha256(Path(a.manifest).read_bytes()).hexdigest(),
               n_ocr_images=len(ocr_ids), n_ocr_errors=ocr_err, n_ocr_lines=n_lines, n_rows=len(rows),
               csv_sha256=hashlib.sha256(Path(a.out).read_bytes()).hexdigest())
    Path(str(a.out) + ".config.json").write_text(json.dumps(cfg, indent=1))
    stats = C.summarise(rows, manifest, ocr_ids, n_faces)
    stats["n_ocr_lines"], stats["n_ocr_errors"] = n_lines, ocr_err
    review = Path(a.review_dir)
    review.mkdir(parents=True, exist_ok=True)
    (review / "stats.json").write_text(json.dumps(stats, indent=1))
    print(json.dumps(stats, indent=1))

    # contact sheet: seeded sample of linked captions
    linked = [r for r in rows if r["face_id"]]
    rng = random.Random(a.seed)
    pick = rng.sample(linked, min(a.n_sheet, len(linked)))
    pick.sort(key=lambda r: (r["image_id"], r["block_id"], r["face_id"]))
    cache, items = {}, []
    for r in pick:
        iid = r["image_id"]
        if iid not in cache:
            cache.clear()
            cache[iid] = (load_oriented(Path(a.root) / man[iid]["path"]), {f["face_id"]: f["box"] for f in load_faces(a.det_dir, iid)})
        im, fb = cache[iid]
        items.append(dict(cap=b64(crop(im, json.loads(r["bbox"]), 0.1, 700, 130)), face=b64(crop(im, fb[r["face_id"]], 0.3, 130, 130)),
                          name=r["parsed_name"], kind=r["kind"], status=r["link_status"], cls=r["text_class"], text=r["caption_text"],
                          lc=float(r["link_confidence"]), oc=float(r["ocr_confidence"]), image_id=iid, face_id=r["face_id"]))
    write_sheet(review / "contact_sheet.html", items)
    print("wrote %s (%d captions) and %d rows to %s" % (review / "contact_sheet.html", len(items), len(rows), a.out))

    all_keys = sorted({(r["image_id"], r["block_id"]) for r in rows})
    bylink = {}
    for r in rows:
        bylink.setdefault((r["image_id"], r["block_id"]), []).append(r)
    if a.handcheck:
        hc = sorted(random.Random(a.hc_seed).sample(all_keys, min(a.handcheck, len(all_keys))))
        make_montages(hc, bylink, man, a, review, "handcheck", Path(a.out).with_name("caption_handcheck_index.csv"))
    if a.handcheck_typed:
        tk = [k for k in all_keys if bylink[k][0]["text_class"] == "typed_label"]
        make_montages(tk, bylink, man, a, review, "typedcheck", Path(a.out).with_name("caption_typedcheck_index.csv"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
