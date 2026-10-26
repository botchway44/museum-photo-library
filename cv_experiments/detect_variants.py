"""Detection variants (task B4): one change at a time versus the baseline (buffalo_l, det_size 640, whole image).

The baseline path in detect.py is untouched. Variants write the SAME per-image JSON format to
var/outputs/detections_variants/<variant>/<image_id>.json (boxes [x,y,w,h] in the original EXIF-oriented
pixel frame, landmarks, score, embedding_index). All coordinates below are mapped back to that frame.

Variants (see VARIANTS):
  det1280   whole image, det_size 1280
  det960    whole image, det_size 960
  up2x      images with long edge <= 800 px are Lanczos-upsampled 2x, det_size 640 on the upsampled image.
            NOTE: the detector letterboxes its input to det_size, so for images whose upsampled long edge
            exceeds 640 (i.e. original > 320 px) this is nearly equivalent to the baseline; reported as measured.
  tiles     for album-category images and for images with long edge > tile_min_edge: overlapping square tiles
            (tile_size, tile_overlap) over a work image that is the original, or a 2x Lanczos upscale of it when
            its long edge <= tile_upscale_max_edge. Each tile is detected at det_size 640 (tile_size == 640, so no
            further resize). Tile detections are mapped back (orig = (tile_offset + tile_xy) / work_scale),
            detections touching an INTERIOR tile border are dropped (a face cut by the tile edge is seen whole in a
            neighbouring tile), a baseline-style whole-image pass is added (faces larger than a tile), and the union is
            merged with NMS (nms_iou), keeping the highest score. Other images get the baseline path.
  thr03     whole image, det_size 640, detector score threshold 0.3 instead of 0.5. Raises false-positive risk.
  control640  the baseline settings through this code path; must reproduce the baseline (sanity check only).

Embeddings are computed only for faces that do not duplicate a baseline face (IoU < dup_iou, default 0.5, with every
baseline box) unless embed_all, from the ORIGINAL image with the mapped landmarks (norm_crop).
"""
from __future__ import annotations

import csv
import dataclasses
import json
import time
from collections import namedtuple
from pathlib import Path

import numpy as np
from PIL import Image

from . import detect
from .detscore import iou

RawFace = namedtuple("RawFace", "bbox score kps")  # bbox xyxy in the image given to the detector; kps (5,2) or None
EMBED_DIM = detect.EMBED_DIM
CONFIG_NAME = "_config.json"


@dataclasses.dataclass
class VariantConfig:
    name: str
    description: str = ""
    det_size: int = 640
    det_thresh: float = 0.5
    upsample_max_edge: int | None = None   # up2x: upsample images with long edge <= this
    upsample_factor: float = 2.0
    tiling: bool = False
    tile_size: int = 640
    tile_overlap: float = 0.5
    tile_min_edge: int = 1500               # tile images whose long edge exceeds this ...
    tile_categories: tuple = ("album",)     # ... or whose category is listed
    tile_upscale_max_edge: int = 800        # work image is 2x upscaled when long edge <= this
    nms_iou: float = 0.4
    global_pass: bool = True
    drop_border: bool = True
    border_margin: float = 2.0              # px in work-image pixels
    dup_iou: float = 0.5
    embed_all: bool = False
    note: str = ""

    def to_dict(self):
        d = dataclasses.asdict(self)
        d["tile_categories"] = list(self.tile_categories)
        return d


VARIANTS = {
    "control640": VariantConfig("control640", "baseline settings via the variant code path (sanity check)"),
    "det1280": VariantConfig("det1280", "whole image, det_size 1280", det_size=1280),
    "det960": VariantConfig("det960", "whole image, det_size 960", det_size=960),
    "up2x": VariantConfig("up2x", "2x Lanczos upsample of images with long edge <= 800, det_size 640",
                          upsample_max_edge=800,
                          note="detector letterboxes to det_size, so little change expected for originals > 320 px"),
    "tiles": VariantConfig("tiles", "640 px tiles at 50% overlap for album and large images, NMS-merged",
                           tiling=True),
    "thr03": VariantConfig("thr03", "detector score threshold 0.3 (default 0.5), det_size 640", det_thresh=0.3,
                           note="lower threshold raises false-positive risk; low-score faces are candidates only"),
}


def get_variant(name, **overrides):
    if name not in VARIANTS:
        raise KeyError(f"unknown variant {name!r}; known: {sorted(VARIANTS)}")
    return dataclasses.replace(VARIANTS[name], **{k: v for k, v in overrides.items() if v is not None})


# ---------- geometry helpers ----------
def upscale(bgr, factor):
    """Lanczos upscale. Returns (image, sx, sy) with s = new_size / old_size per axis (exact, handles rounding)."""
    h, w = bgr.shape[:2]
    nw, nh = max(1, round(w * factor)), max(1, round(h * factor))
    img = Image.fromarray(np.ascontiguousarray(bgr[:, :, ::-1])).resize((nw, nh), Image.LANCZOS)
    return np.ascontiguousarray(np.asarray(img)[:, :, ::-1]), nw / w, nh / h


def _starts(length, tile, stride):
    if length <= tile:
        return [0]
    s = list(range(0, length - tile + 1, stride))
    if s[-1] + tile < length:
        s.append(length - tile)  # last tile flush with the edge so coverage is complete
    return s


def tile_grid(width, height, tile_size=640, overlap=0.5):
    """Tiles (x0, y0, x1, y1) in the work frame; stride = tile_size * (1 - overlap); edge tiles shifted inward."""
    if not 0 <= overlap < 1:
        raise ValueError("overlap must be in [0, 1)")
    stride = max(1, int(round(tile_size * (1 - overlap))))
    xs, ys = _starts(width, tile_size, stride), _starts(height, tile_size, stride)
    return [(x, y, min(x + tile_size, width), min(y + tile_size, height)) for y in ys for x in xs]


def _xyxy_to_xywh(b):
    return [float(b[0]), float(b[1]), float(b[2] - b[0]), float(b[3] - b[1])]


def nms_merge(faces, iou_thr=0.4):
    """faces: dicts with 'box' [x,y,w,h] and 'score'. Greedy NMS by descending score (ties: x, y); returns kept, sorted."""
    order = sorted(faces, key=lambda f: (-f["score"], f["box"][0], f["box"][1]))
    kept = []
    for f in order:
        if all(iou(f["box"], k["box"]) <= iou_thr for k in kept):
            kept.append(f)
    return kept


def touches_interior_border(bbox, tile, work_wh, margin):
    """bbox xyxy in TILE coordinates; tile (x0,y0,x1,y1) in the work frame. True if the box lies within `margin`
    of a tile side that is not also the work-image border (a face possibly cut by the tile edge)."""
    x0, y0, x1, y1 = tile
    tw, th = x1 - x0, y1 - y0
    W, H = work_wh
    return ((x0 > 0 and bbox[0] <= margin) or (y0 > 0 and bbox[1] <= margin)
            or (x1 < W and bbox[2] >= tw - margin) or (y1 < H and bbox[3] >= th - margin))


def _face(bbox, score, kps, sx, sy, ox=0.0, oy=0.0):
    """Map a detection from a work/tile frame (offset ox,oy; scale sx,sy vs original) to original pixels."""
    x1, y1, x2, y2 = (float(v) for v in bbox)
    box = [(x1 + ox) / sx, (y1 + oy) / sy, (x2 - x1) / sx, (y2 - y1) / sy]
    lm = None
    if kps is not None:
        k = np.asarray(kps, dtype=np.float64)
        lm = np.stack([(k[:, 0] + ox) / sx, (k[:, 1] + oy) / sy], axis=1).tolist()
    return {"box": box, "score": float(score), "landmarks": lm}


# ---------- core ----------
def is_tiled(cfg, category, hw):
    return bool(cfg.tiling and (category in cfg.tile_categories or max(hw) > cfg.tile_min_edge))


def detect_with_variant(bgr, cfg, category, det):
    """det: object with detect_faces(bgr, det_size, det_thresh) -> [RawFace]. Returns (faces, info); faces are dicts
    (box [x,y,w,h], score, landmarks) in original pixels, sorted by (-score, x, y)."""
    h, w = bgr.shape[:2]
    info = {"mode": "whole", "work_scale": 1.0, "tiles": 0}
    if is_tiled(cfg, category, (h, w)):
        small = max(h, w) <= cfg.tile_upscale_max_edge
        work, sx, sy = upscale(bgr, 2.0) if small else (bgr, 1.0, 1.0)
        wh, ww = work.shape[:2]
        tiles = tile_grid(ww, wh, cfg.tile_size, cfg.tile_overlap)
        cands, dropped = [], 0
        for t in tiles:
            x0, y0, x1, y1 = t
            for rf in det.detect_faces(work[y0:y1, x0:x1], cfg.det_size, cfg.det_thresh):
                if cfg.drop_border and touches_interior_border(rf.bbox, t, (ww, wh), cfg.border_margin):
                    dropped += 1
                    continue
                cands.append(_face(rf.bbox, rf.score, rf.kps, sx, sy, x0, y0))
        n_global = 0
        if cfg.global_pass:
            for rf in det.detect_faces(bgr, cfg.det_size, cfg.det_thresh):
                cands.append(_face(rf.bbox, rf.score, rf.kps, 1.0, 1.0))
                n_global += 1
        faces = nms_merge(cands, cfg.nms_iou)
        info = {"mode": "tiles", "work_scale": sx, "work_size": [ww, wh], "tiles": len(tiles),
                "candidates": len(cands), "dropped_border": dropped, "global_pass_faces": n_global,
                "after_nms": len(faces)}
    elif cfg.upsample_max_edge and max(h, w) <= cfg.upsample_max_edge:
        work, sx, sy = upscale(bgr, cfg.upsample_factor)
        faces = [_face(r.bbox, r.score, r.kps, sx, sy) for r in det.detect_faces(work, cfg.det_size, cfg.det_thresh)]
        info = {"mode": "upsample", "work_scale": sx, "tiles": 0}
    else:
        faces = [_face(r.bbox, r.score, r.kps, 1.0, 1.0) for r in det.detect_faces(bgr, cfg.det_size, cfg.det_thresh)]
    faces.sort(key=lambda f: (-f["score"], f["box"][0], f["box"][1]))
    return faces, info


class InsightRawDetector:
    """buffalo_l detector + recognition head with a per-call det_size/threshold. Does not use FaceAnalysis.get so a
    variant can detect first and embed only the faces it needs."""

    def __init__(self, model_root=detect.MODEL_ROOT, name=detect.MODEL_NAME):
        from insightface.app import FaceAnalysis
        self.name = name
        self.app = FaceAnalysis(name=name, root=str(model_root), providers=["CPUExecutionProvider"],
                                allowed_modules=["detection", "recognition"])
        self.app.prepare(ctx_id=-1, det_size=(640, 640))
        self.det_model = self.app.det_model
        self.rec = self.app.models["recognition"]
        self.sha256s = detect.model_checksums(Path(model_root) / "models" / name)

    def detect_faces(self, bgr, det_size, det_thresh):
        self.det_model.det_thresh = det_thresh
        bboxes, kpss = self.det_model.detect(bgr, input_size=(det_size, det_size), max_num=0, metric="default")
        return [RawFace(bboxes[i, :4], float(bboxes[i, 4]), None if kpss is None else kpss[i])
                for i in range(bboxes.shape[0])]

    def embed(self, bgr, kps):
        from insightface.app.common import Face
        f = Face(kps=np.asarray(kps, dtype=np.float32))
        self.rec.get(bgr, f)
        return np.asarray(f.normed_embedding, dtype=np.float32)


# ---------- per-image / per-run ----------
def baseline_boxes(baseline_dir, image_id):
    p = Path(baseline_dir) / f"{image_id}.json" if baseline_dir else None
    if p is None or not p.exists():
        return None
    return [f["box"] for f in json.loads(p.read_text())["faces"]]


def process_variant_image(image_id, image_path, category, det, cfg, out_dir, baseline_dir, model_info):
    start = time.perf_counter()
    bgr = detect.load_oriented_bgr(image_path)
    faces, info = detect_with_variant(bgr, cfg, category, det)
    t_det = time.perf_counter() - start
    base = baseline_boxes(baseline_dir, image_id)
    out_faces, embs = [], []
    for k, f in enumerate(faces):
        best = max((iou(f["box"], b) for b in base), default=0.0) if base else 0.0
        new = best < cfg.dup_iou
        want = (cfg.embed_all or new) and f["landmarks"] is not None
        if want:
            embs.append(det.embed(bgr, np.asarray(f["landmarks"])))
        out_faces.append({"face_id": f"{image_id}_{k}", "box": f["box"], "score": f["score"],
                          "landmarks": f["landmarks"], "embedding_index": None,
                          "embedded": bool(want), "max_baseline_iou": round(best, 4),
                          "new_vs_baseline": bool(new)})
    out_dir = Path(out_dir)
    parts = out_dir / "_parts"
    parts.mkdir(parents=True, exist_ok=True)
    np.save(parts / f"{image_id}.npy", np.stack(embs) if embs else np.zeros((0, EMBED_DIM), np.float32))
    record = {"image_id": image_id, "variant": cfg.name, "model": model_info, "det_size": cfg.det_size,
              "det_thresh": cfg.det_thresh, "max_edge": None, "category": category, "info": info,
              "detect_runtime_s": round(t_det, 4), "runtime_s": round(time.perf_counter() - start, 4),
              "faces": out_faces}
    tmp = out_dir / f"{image_id}.tmp"
    tmp.write_text(json.dumps(record, indent=1))
    tmp.replace(out_dir / f"{image_id}.json")  # JSON written last marks completion
    return record


def check_isolated(out_dir, baseline_dir):
    o = Path(out_dir).resolve()
    if baseline_dir:
        b = Path(baseline_dir).resolve()
        if o == b or b in o.parents or o in b.parents:
            raise ValueError(f"variant output {o} overlaps the baseline detections {b}; refusing")


def check_config_compatible(out_dir, config, force):
    p = Path(out_dir) / CONFIG_NAME
    if p.exists() and not force:
        old = json.loads(p.read_text())
        if old.get("variant") != config["variant"]:
            raise ValueError(f"{p} has different variant parameters; use --force to redo the variant from scratch")


def merge_variant_embeddings(image_ids, out_dir):
    """Assign embedding_index to embedded faces (sorted by image_id, face order); write embeddings.npy and
    embeddings_index.csv inside out_dir (never the baseline's). Returns the count."""
    out_dir = Path(out_dir)
    rows, chunks, n = [], [], 0
    for iid in sorted(set(image_ids)):
        jp = out_dir / f"{iid}.json"
        if not jp.exists():
            continue
        rec = json.loads(jp.read_text())
        part = np.load(out_dir / "_parts" / f"{iid}.npy")
        emb_faces = [f for f in rec["faces"] if f.get("embedded")]
        if len(part) != len(emb_faces):
            raise ValueError(f"{iid}: {len(part)} embeddings for {len(emb_faces)} embedded faces")
        for f in rec["faces"]:
            if f.get("embedded"):
                f["embedding_index"] = n
                rows.append((n, f["face_id"], iid))
                n += 1
            else:
                f["embedding_index"] = None
        if len(part):
            chunks.append(part)
        jp.write_text(json.dumps(rec, indent=1))
    emb = np.concatenate(chunks).astype(np.float32) if chunks else np.zeros((0, EMBED_DIM), np.float32)
    np.save(out_dir / "embeddings.npy", emb)
    with (out_dir / "embeddings_index.csv").open("w", newline="") as h:
        w = csv.writer(h)
        w.writerow(["embedding_index", "face_id", "image_id"])
        w.writerows(rows)
    return n


def run_variant(rows, det, cfg, out_dir, baseline_dir, model_info, root, force=False, log=print, limit=None,
                extra_config=None):
    """rows: manifest dicts (image_id, path, category). Resumable; per-image failures never abort."""
    out_dir = Path(out_dir)
    check_isolated(out_dir, baseline_dir)
    config = {"variant": cfg.to_dict(), "model": model_info, "baseline_dir": str(baseline_dir),
              "embeddings": "all faces" if cfg.embed_all else f"only faces with IoU < {cfg.dup_iou} against every baseline box",
              "coordinates": "pixels, EXIF-oriented original frame, boxes [x,y,w,h]", **(extra_config or {})}
    check_config_compatible(out_dir, config, force)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / CONFIG_NAME).write_text(json.dumps(config, indent=1))
    rows = rows[:limit] if limit else rows
    stats = {"processed": 0, "skipped": 0, "failed": 0}
    failures = []
    t0 = time.perf_counter()
    for i, row in enumerate(rows, 1):
        iid = row["image_id"]
        if (out_dir / f"{iid}.json").exists() and not force:
            stats["skipped"] += 1
            continue
        try:
            process_variant_image(iid, Path(root) / row["path"], row.get("category", ""), det, cfg, out_dir,
                                  baseline_dir, model_info)
            stats["processed"] += 1
        except Exception as exc:
            failures.append({"image_id": iid, "path": row["path"], "error": f"{type(exc).__name__}: {exc}"})
            stats["failed"] += 1
        if i % 25 == 0:
            log(f"[{i}/{len(rows)}] {stats}")
    detect.write_failures(out_dir / "_failures.csv", failures)
    stats["embeddings"] = merge_variant_embeddings([r["image_id"] for r in rows], out_dir)
    stats["wall_s_this_invocation"] = round(time.perf_counter() - t0, 1)
    recs = [json.loads((out_dir / f"{r['image_id']}.json").read_text()) for r in rows if (out_dir / f"{r['image_id']}.json").exists()]
    stats["images_with_output"] = len(recs)
    stats["sum_runtime_s"] = round(sum(r["runtime_s"] for r in recs), 1)
    (out_dir / "_summary.json").write_text(json.dumps(stats, indent=1))
    return stats
