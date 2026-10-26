import csv
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from cv_experiments import detect
from cv_experiments.detect import Detection, MODEL_ROOT, MODEL_NAME


def unit(seed):
    v = np.random.RandomState(seed).randn(512).astype(np.float32)
    return v / np.linalg.norm(v)


class StubDetector:
    """Returns one face at fixed fractional position of the image it receives."""
    def __init__(self):
        self.calls = 0
        self.seen_shapes = []

    def detect(self, bgr):
        self.calls += 1
        h, w = bgr.shape[:2]
        self.seen_shapes.append((h, w))
        x1, y1, x2, y2 = w * 0.25, h * 0.25, w * 0.5, h * 0.75
        kps = np.array([[w * 0.3, h * 0.4]] * 5, dtype=np.float32)
        return [Detection(np.array([x1, y1, x2, y2]), 0.9, kps, unit(1)),
                Detection(np.array([0, 0, w * 0.1, h * 0.1]), 0.99, kps, unit(2))]


class FailingDetector(StubDetector):
    def detect(self, bgr):
        if bgr.shape[1] == 50:
            raise RuntimeError("boom")
        return super().detect(bgr)


class DetectTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        self.rows = []
        for iid, size in (("aaaa", (200, 100)), ("bbbb", (50, 40)), ("cccc", (400, 300))):
            Image.new("RGB", size, "gray").save(self.tmp / f"{iid}.png")
            self.rows.append({"image_id": iid, "path": f"{iid}.png"})
        self.out = self.tmp / "out"
        self.model = {"name": "stub", "sha256s": {}}

    def run_it(self, det, **kw):
        return detect.run_detection(self.rows, det, self.out, 640, kw.pop("max_edge", None), self.model,
                                    root=self.tmp, log=lambda m: None, **kw)

    def test_box_mapping_with_scaling(self):
        det = StubDetector()
        stats = self.run_it(det, max_edge=100)
        self.assertEqual(det.seen_shapes[0], (50, 100))  # 200x100 image halved
        rec = json.loads((self.out / "detections" / "aaaa.json").read_text())
        # sorted by score: face 0 is the 0.99 box (0,0,.1w,.1h) -> original 20x10
        self.assertEqual(rec["faces"][0]["box"], [0.0, 0.0, 20.0, 10.0])
        x, y, w, h = rec["faces"][1]["box"]
        for got, want in zip((x, y, w, h), (50, 25, 50, 50)):
            self.assertAlmostEqual(got, want, places=4)
        self.assertAlmostEqual(rec["faces"][1]["landmarks"][0][0], 60, places=3)
        self.assertEqual(rec["max_edge"], 100)
        self.assertEqual(stats["failed"], 0)

    def test_map_to_original_scale(self):
        box, lm = detect.map_to_original([10, 20, 30, 60], [[5, 5]] * 5, 0.5)
        self.assertEqual(box, [20.0, 40.0, 40.0, 80.0])
        self.assertEqual(lm[0], [10.0, 10.0])

    def test_exif_orientation(self):
        img = Image.new("RGB", (60, 30), "red")
        exif = img.getexif()
        exif[0x0112] = 6  # rotate 90 CW on display
        img.save(self.tmp / "rot.jpg", exif=exif)
        bgr = detect.load_oriented_bgr(self.tmp / "rot.jpg")
        self.assertEqual(bgr.shape[:2], (60, 30))

    def test_merge_and_contract_files(self):
        stats = self.run_it(StubDetector())
        self.assertEqual(stats["embeddings"], 6)
        emb = np.load(self.out / "embeddings.npy")
        self.assertEqual((emb.shape, emb.dtype), ((6, 512), np.float32))
        self.assertTrue(np.allclose(np.linalg.norm(emb, axis=1), 1, atol=1e-5))
        idx = list(csv.DictReader((self.out / "embeddings_index.csv").open()))
        self.assertEqual([r["embedding_index"] for r in idx], [str(i) for i in range(6)])
        self.assertEqual(idx[0]["face_id"], "aaaa_0")
        self.assertEqual(idx[0]["image_id"], "aaaa")
        rec = json.loads((self.out / "detections" / "bbbb.json").read_text())
        self.assertEqual([f["embedding_index"] for f in rec["faces"]], [2, 3])
        np.testing.assert_allclose(emb[2], unit(2))  # highest score face first
        self.assertTrue((self.out / "overlays" / "aaaa.jpg").exists())
        with Image.open(self.out / "overlays" / "cccc.jpg") as ov:
            self.assertLessEqual(ov.width, 1600)

    def test_limit_does_not_overwrite_full_embeddings(self):
        self.run_it(StubDetector())
        full = np.load(self.out / "embeddings.npy").copy()
        idx = (self.out / "embeddings_index.csv").read_text()
        jsons = {p.name: p.read_text() for p in (self.out / "detections").glob("*.json")}
        stats = self.run_it(StubDetector(), limit=1, force=True)
        self.assertIn("subset_output", stats)
        self.assertTrue(np.array_equal(np.load(self.out / "embeddings.npy"), full))
        self.assertEqual((self.out / "embeddings_index.csv").read_text(), idx)
        self.assertTrue((self.out / "subset" / "embeddings.npy").exists())
        self.assertEqual(len(np.load(self.out / "subset" / "embeddings.npy")), 2)
        for p in (self.out / "detections").glob("*.json"):
            if p.name != "_config.json" and p.name != "aaaa.json":
                self.assertEqual(p.read_text(), jsons[p.name])
        # explicit override still possible
        self.run_it(StubDetector(), limit=1, force=True, force_subset=True)
        self.assertEqual(len(np.load(self.out / "embeddings.npy")), 2)

    def test_resume_and_force(self):
        d1 = StubDetector()
        self.run_it(d1)
        self.assertEqual(d1.calls, 3)
        d2 = StubDetector()
        stats = self.run_it(d2)
        self.assertEqual((d2.calls, stats["skipped"], stats["embeddings"]), (0, 3, 6))
        d3 = StubDetector()
        self.run_it(d3, force=True)
        self.assertEqual(d3.calls, 3)

    def test_failures_do_not_stop_run(self):
        stats = self.run_it(FailingDetector())
        self.assertEqual((stats["processed"], stats["failed"], stats["embeddings"]), (2, 1, 4))
        fails = list(csv.DictReader((self.out / "detections" / "_failures.csv").open()))
        self.assertEqual([f["image_id"] for f in fails], ["bbbb"])
        self.assertIn("boom", fails[0]["error"])
        self.assertFalse((self.out / "detections" / "bbbb.json").exists())

    def test_no_faces_image(self):
        class Empty:
            def detect(self, bgr):
                return []
        stats = self.run_it(Empty())
        self.assertEqual(stats["embeddings"], 0)
        self.assertEqual(np.load(self.out / "embeddings.npy").shape, (0, 512))


@unittest.skipUnless((MODEL_ROOT / "models" / MODEL_NAME / "det_10g.onnx").exists(), "buffalo_l missing")
class IntegrationTest(unittest.TestCase):
    def test_real_detector_on_blank_image_runs(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            Image.new("RGB", (320, 240), "gray").save(t / "x.png")
            det = detect.InsightDetector(det_size=320)
            stats = detect.run_detection([{"image_id": "x", "path": "x.png"}], det, t / "o", 320, None,
                                         {"name": det.name, "sha256s": det.sha256s}, root=t, log=lambda m: None)
            self.assertEqual(stats["failed"], 0)
            rec = json.loads((t / "o" / "detections" / "x.json").read_text())
            self.assertEqual(rec["model"]["name"], MODEL_NAME)
            self.assertEqual(len(rec["model"]["sha256s"]), 5)


if __name__ == "__main__":
    unittest.main()
