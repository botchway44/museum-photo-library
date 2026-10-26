"""Face detection + embedding extraction runner (task B1).

Coordinates: pixels on the EXIF-oriented frame, boxes [x, y, w, h], top-left origin.
Per-image JSON: var/outputs/detections/<image_id>.json; embeddings merged into
var/outputs/embeddings.npy + embeddings_index.csv.
"""
import csv
import hashlib
import json
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
MODEL_ROOT = ROOT / "var" / "models"
MODEL_NAME = "buffalo_l"
EMBED_DIM = 512
FAILURE_FIELDS = ["image_id", "path", "error"]


# ---------- image handling ----------
def load_oriented_bgr(path):
    """Open, apply EXIF orientation (first frame), return BGR uint8 array."""
    with Image.open(path) as img:
        img.seek(0)
        rgb = ImageOps.exif_transpose(img).convert("RGB")
    return np.ascontiguousarray(np.asarray(rgb)[:, :, ::-1])


def resize_max_edge(bgr, max_edge):
    """Downscale so the longest edge <= max_edge. Returns (image, scale) with scale = resized/original."""
    h, w = bgr.shape[:2]
    if not max_edge or max(h, w) <= max_edge:
        return bgr, 1.0
    scale = max_edge / max(h, w)
    new_w, new_h = max(1, round(w * scale)), max(1, round(h * scale))
    resized = Image.fromarray(bgr[:, :, ::-1]).resize((new_w, new_h), Image.LANCZOS)
    return np.ascontiguousarray(np.asarray(resized)[:, :, ::-1]), scale


def map_to_original(bbox_xyxy, landmarks, scale):
    """Map detector output (resized frame) back to original pixels. Returns (box [x,y,w,h], landmarks [[x,y]*5])."""
    x1, y1, x2, y2 = [float(v) / scale for v in bbox_xyxy]
    box = [x1, y1, x2 - x1, y2 - y1]
    lm = (np.asarray(landmarks, dtype=np.float64) / scale).tolist()
    return box, lm


# ---------- detectors ----------
class Detection:
    def __init__(self, bbox, score, landmarks, embedding):
        self.bbox = bbox  # x1,y1,x2,y2 in the image passed to the detector
        self.score = score
        self.landmarks = landmarks  # (5,2)
        self.embedding = embedding  # (512,) L2-normalised


def model_checksums(model_dir=None):
    model_dir = Path(model_dir or MODEL_ROOT / "models" / MODEL_NAME)
    out = {}
    for f in sorted(model_dir.glob("*.onnx")):
        digest = hashlib.sha256()
        with f.open("rb") as h:
            for chunk in iter(lambda: h.read(1 << 20), b""):
                digest.update(chunk)
        out[f.name] = digest.hexdigest()
    return out


class InsightDetector:
    def __init__(self, det_size=640, model_root=MODEL_ROOT, name=MODEL_NAME):
        from insightface.app import FaceAnalysis
        self.name = name
        self.app = FaceAnalysis(name=name, root=str(model_root), providers=["CPUExecutionProvider"])
        self.app.prepare(ctx_id=-1, det_size=(det_size, det_size))
        self.sha256s = model_checksums(Path(model_root) / "models" / name)

    def detect(self, bgr):
        faces = self.app.get(bgr)
        return [Detection(f.bbox, float(f.det_score), f.kps, f.normed_embedding) for f in faces]


# ---------- per-image processing ----------
def detection_json_path(det_dir, image_id):
    return Path(det_dir) / f"{image_id}.json"


def part_path(parts_dir, image_id):
    return Path(parts_dir) / f"{image_id}.npy"


def process_image(image_id, image_path, detector, det_dir, parts_dir, det_size, max_edge,
                  model_info, overlay_dir=None):
    """Detect faces in one image, write JSON + embedding part (+ overlay). Returns the record."""
    start = time.perf_counter()
    bgr = load_oriented_bgr(image_path)
    small, scale = resize_max_edge(bgr, max_edge)
    dets = detector.detect(small)
    dets = sorted(dets, key=lambda d: (-d.score, float(d.bbox[0]), float(d.bbox[1])))
    faces, embs = [], []
    for k, d in enumerate(dets):
        box, lm = map_to_original(d.bbox, d.landmarks, scale)
        faces.append({"face_id": f"{image_id}_{k}", "box": box, "score": float(d.score),
                      "landmarks": lm, "embedding_index": None})
        embs.append(np.asarray(d.embedding, dtype=np.float32))
    record = {"image_id": image_id, "model": model_info, "det_size": det_size, "max_edge": max_edge,
              "runtime_s": round(time.perf_counter() - start, 4), "faces": faces}
    Path(parts_dir).mkdir(parents=True, exist_ok=True)
    arr = np.stack(embs) if embs else np.zeros((0, EMBED_DIM), dtype=np.float32)
    np.save(part_path(parts_dir, image_id), arr)  # part before JSON: JSON marks completion
    if overlay_dir is not None:
        write_overlay(bgr, faces, Path(overlay_dir) / f"{image_id}.jpg")
    Path(det_dir).mkdir(parents=True, exist_ok=True)
    tmp = detection_json_path(det_dir, image_id).with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=1))
    tmp.replace(detection_json_path(det_dir, image_id))
    return record


def write_overlay(bgr, faces, out_path, max_width=1600):
    import cv2
    img = np.ascontiguousarray(bgr)
    h, w = img.shape[:2]
    s = min(1.0, max_width / w)
    if s < 1.0:
        img = cv2.resize(img, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
    thick = max(1, round(min(img.shape[:2]) / 400))
    for k, f in enumerate(faces):
        x, y, bw, bh = [v * s for v in f["box"]]
        p1, p2 = (int(round(x)), int(round(y))), (int(round(x + bw)), int(round(y + bh)))
        cv2.rectangle(img, p1, p2, (0, 255, 0), thick)
        cv2.putText(img, str(k), (p1[0], max(12, p1[1] - 4)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.5 + thick * 0.2, (0, 0, 255), thick + 1, cv2.LINE_AA)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), img, [cv2.IMWRITE_JPEG_QUALITY, 85])


# ---------- merge ----------
def merge_embeddings(image_ids, det_dir, parts_dir, out_dir, update_json=True):
    """Merge per-image parts into embeddings.npy + embeddings_index.csv (sorted by image_id, face order),
    and write embedding_index back into each per-image JSON. Returns number of embeddings."""
    out_dir = Path(out_dir)
    rows, chunks, n = [], [], 0
    for image_id in sorted(set(image_ids)):
        jp = detection_json_path(det_dir, image_id)
        if not jp.exists():
            continue
        rec = json.loads(jp.read_text())
        part = np.load(part_path(parts_dir, image_id)) if rec["faces"] else np.zeros((0, EMBED_DIM), np.float32)
        if len(part) != len(rec["faces"]):
            raise ValueError(f"{image_id}: {len(part)} embeddings for {len(rec['faces'])} faces")
        for f, e in zip(rec["faces"], part):
            f["embedding_index"] = n
            rows.append((n, f["face_id"], image_id))
            n += 1
        if len(part):
            chunks.append(part)
        if update_json:
            jp.write_text(json.dumps(rec, indent=1))
    emb = np.concatenate(chunks).astype(np.float32) if chunks else np.zeros((0, EMBED_DIM), np.float32)
    out_dir.mkdir(parents=True, exist_ok=True)
    np.save(out_dir / "embeddings.npy", emb)
    with (out_dir / "embeddings_index.csv").open("w", newline="") as h:
        w = csv.writer(h)
        w.writerow(["embedding_index", "face_id", "image_id"])
        w.writerows(rows)
    return n


def write_failures(path, failures):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with Path(path).open("w", newline="") as h:
        w = csv.DictWriter(h, fieldnames=FAILURE_FIELDS)
        w.writeheader()
        w.writerows(failures)


def run_detection(manifest_rows, detector, out_dir, det_size, max_edge, model_info,
                  overlays=True, force=False, root=ROOT, log=print, limit=None, force_subset=False):
    """Process manifest rows (dicts with image_id, path). Resumable; failures never abort.
    With limit (a subset), the merged embeddings go to <out_dir>/subset/ and the per-image JSONs
    keep their embedding_index, so the full embeddings.npy/embeddings_index.csv are never
    overwritten with a subset; force_subset=True writes them into out_dir anyway."""
    out_dir = Path(out_dir)
    det_dir, parts_dir, overlay_dir = out_dir / "detections", out_dir / "embeddings_parts", out_dir / "overlays"
    stats = {"processed": 0, "skipped": 0, "failed": 0}
    failures = []
    rows = manifest_rows[:limit] if limit else manifest_rows
    for i, row in enumerate(rows, 1):
        image_id = row["image_id"]
        jp = detection_json_path(det_dir, image_id)
        if jp.exists() and not force:
            stats["skipped"] += 1
            continue
        try:
            process_image(image_id, Path(root) / row["path"], detector, det_dir, parts_dir, det_size,
                          max_edge, model_info, overlay_dir if overlays else None)
            stats["processed"] += 1
        except Exception as exc:  # per-image failures must not stop the run
            failures.append({"image_id": image_id, "path": row["path"], "error": f"{type(exc).__name__}: {exc}"})
            stats["failed"] += 1
        if i % 25 == 0:
            log(f"[{i}/{len(rows)}] {stats}")
    write_failures(det_dir / "_failures.csv", failures)
    is_subset = bool(limit) and limit < len(manifest_rows)
    if is_subset and not force_subset:
        merged = merge_embeddings([r["image_id"] for r in rows], det_dir, parts_dir, out_dir / "subset",
                                  update_json=False)
        stats["subset_output"] = str(out_dir / "subset")
    else:
        merged = merge_embeddings([r["image_id"] for r in rows], det_dir, parts_dir, out_dir)
    stats["embeddings"] = merged
    return stats
