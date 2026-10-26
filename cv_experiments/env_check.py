"""Verify the pinned CV environment: package versions, model checksums and one detection run.

Usage: python -m cv_experiments.env_check [--download]
"""
import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODEL_ROOT = ROOT / "var" / "models"
MODEL_NAME = "buffalo_l"
MODEL_DIR = MODEL_ROOT / "models" / MODEL_NAME
COLLECTION = ROOT / "Brick Store Museum--Experiential Project Fall _26"
SAMPLE = COLLECTION / "Identified People" / "1197 Captain Charles Thompson, Susan Lord Thompson (1024x683).jpg"

# buffalo_l from insightface v0.7 release, recorded 2026-10-25.
MODEL_SHA256 = {
    "det_10g.onnx": "5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91",
    "w600k_r50.onnx": "4c06341c33c2ca1f86781dab0e829f88ad5b64be9fba56e56bc9ebdefc619e43",
    "2d106det.onnx": "f001b856447c413801ef5c42091ed0cd516fcd21f2d6b79635b1e733a7109dbf",
    "1k3d68.onnx": "df5c06b8a0c12e422b2ed8947b8869faa4105387f199c477af038aa01f9a45cc",
    "genderage.onnx": "4fde69b1c810857b88c64a335084f1c3fe8f01246c9a191b48c7bb756d6652fb",
}


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Download buffalo_l if missing")
    args = parser.parse_args()

    import cv2
    import insightface
    import numpy as np
    import onnxruntime
    from insightface.app import FaceAnalysis
    from PIL import Image, ImageOps

    print(f"python {sys.version.split()[0]}, onnxruntime {onnxruntime.__version__}, "
          f"insightface {insightface.__version__}, opencv {cv2.__version__}, numpy {np.__version__}")
    print("providers:", onnxruntime.get_available_providers())

    if not MODEL_DIR.is_dir() and not args.download:
        raise SystemExit(f"Model missing at {MODEL_DIR}; rerun with --download")
    app = FaceAnalysis(name=MODEL_NAME, root=str(MODEL_ROOT), providers=["CPUExecutionProvider"])
    app.prepare(ctx_id=-1, det_size=(640, 640))

    failures = [name for name, expected in MODEL_SHA256.items() if sha256(MODEL_DIR / name) != expected]
    if failures:
        raise SystemExit(f"Model checksum mismatch: {failures}")
    print("model checksums: ok")

    if not SAMPLE.exists():
        raise SystemExit(f"Sample image missing: {SAMPLE}")
    image = ImageOps.exif_transpose(Image.open(SAMPLE)).convert("RGB")
    faces = app.get(cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR))
    print(f"sample: {len(faces)} faces (expected 2), scores {[round(float(f.det_score), 3) for f in faces]}")
    if len(faces) != 2 or faces[0].normed_embedding.shape != (512,):
        raise SystemExit("Detection smoke test failed")
    print("environment ok")


if __name__ == "__main__":
    main()
