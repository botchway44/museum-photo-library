"""B4: detection variants (stub detector, synthetic images only), variant scoring plumbing, comparison numbers."""
import csv
import hashlib
import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import numpy as np
from PIL import Image

from cv_experiments import annotate, detect_variants as dv, variant_compare as vc
from cv_experiments.detect_variants import RawFace, VariantConfig

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, script_path(name))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def blank(w, h):
    return np.zeros((h, w, 3), np.uint8)


class FixedTileStub:
    """Returns the same faces (in the coordinates of whatever image it receives) for every call; records calls."""
    def __init__(self, faces):
        self.faces, self.calls = faces, []

    def detect_faces(self, bgr, det_size, det_thresh):
        self.calls.append((bgr.shape[1], bgr.shape[0], det_size, det_thresh))
        return [RawFace(np.array(b, dtype=np.float64), s, np.tile(np.array([[(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]]), (5, 1)))
                for b, s in self.faces]

    def embed(self, bgr, kps):
        v = np.zeros(512, np.float32)
        v[0] = 1.0
        return v


class TestGeometry(unittest.TestCase):
    def test_tile_grid_stride_and_flush_edge(self):
        g = dv.tile_grid(1600, 640, 640, 0.5)
        self.assertEqual(sorted({t[0] for t in g}), [0, 320, 640, 960])
        self.assertEqual({t[1] for t in g}, {0})
        self.assertEqual(max(t[2] for t in g), 1600)           # full coverage
        g = dv.tile_grid(1000, 700, 640, 0.5)                   # 1000: starts 0,320 then flush 360
        self.assertEqual(sorted({t[0] for t in g}), [0, 320, 360])
        self.assertEqual(sorted({t[1] for t in g}), [0, 60])
        self.assertTrue(all(t[2] - t[0] == 640 and t[3] - t[1] == 640 for t in g))

    def test_small_image_is_a_single_clipped_tile(self):
        self.assertEqual(dv.tile_grid(500, 300), [(0, 0, 500, 300)])

    def test_nms_keeps_highest_score_and_is_order_independent(self):
        a = {"box": [0, 0, 10, 10], "score": 0.6}
        b = {"box": [1, 0, 10, 10], "score": 0.9}   # IoU 9/11 with a
        c = {"box": [50, 0, 10, 10], "score": 0.5}
        for order in ([a, b, c], [c, b, a]):
            kept = dv.nms_merge(order, 0.4)
            self.assertEqual([k["score"] for k in kept], [0.9, 0.5])
        self.assertEqual(len(dv.nms_merge([a, b], 0.9)), 2)     # threshold param honoured

    def test_upscale_is_exactly_2x_lanczos(self):
        up, sx, sy = dv.upscale(blank(30, 20), 2.0)
        self.assertEqual((up.shape[1], up.shape[0], sx, sy), (60, 40, 2.0, 2.0))


class TestDetectWithVariant(unittest.TestCase):
    def test_tiling_maps_known_offsets_back(self):
        # image 1000x700, album (forced tiling); tile detector reports one face at tile coords (100,100)-(180,200)
        cfg = VariantConfig("t", tiling=True, drop_border=False, global_pass=False, nms_iou=0.4)
        stub = FixedTileStub([([100, 100, 180, 200], 0.9)])
        faces, info = dv.detect_with_variant(blank(1000, 700), cfg, "album", stub)
        grid = dv.tile_grid(1000, 700, 640, 0.5)
        self.assertEqual(info["tiles"], len(grid))
        self.assertEqual(len(stub.calls), len(grid))
        self.assertTrue(all(c[:2] == (640, 640) and c[2] == 640 and c[3] == 0.5 for c in stub.calls))
        got = sorted(tuple(round(v, 6) for v in f["box"]) for f in faces)
        want = sorted({(x0 + 100.0, y0 + 100.0, 80.0, 100.0) for x0, y0, _, _ in grid})
        self.assertEqual(got, want)  # every tile offset, no merging (boxes >0.4 apart or equal-position dedup)
        f0 = min(faces, key=lambda f: f["box"][:2])
        self.assertEqual(f0["landmarks"][0], [140.0, 150.0])  # landmarks share the mapping

    def test_tiling_on_small_album_page_uses_2x_copy_and_scales_back(self):
        cfg = VariantConfig("t", tiling=True, drop_border=False, global_pass=False)
        stub = FixedTileStub([([100, 100, 180, 200], 0.9)])
        faces, info = dv.detect_with_variant(blank(500, 300), cfg, "album", stub)  # 2x -> 1000x600: grid 3x1
        self.assertEqual(info["work_scale"], 2.0)
        self.assertEqual(info["work_size"], [1000, 600])
        grid = dv.tile_grid(1000, 600)
        want = sorted({((x0 + 100) / 2, (y0 + 100) / 2, 40.0, 50.0) for x0, y0, _, _ in grid})
        self.assertEqual(sorted(tuple(f["box"]) for f in faces), want)

    def test_non_album_small_image_is_not_tiled(self):
        cfg = VariantConfig("t", tiling=True)
        stub = FixedTileStub([([10, 10, 50, 50], 0.9)])
        _, info = dv.detect_with_variant(blank(900, 700), cfg, "unidentified", stub)
        self.assertEqual((info["mode"], len(stub.calls)), ("whole", 1))
        _, info = dv.detect_with_variant(blank(1600, 700), cfg, "unidentified", FixedTileStub([]))
        self.assertEqual(info["mode"], "tiles")   # long edge > tile_min_edge

    def test_border_touching_detections_are_dropped_only_on_interior_sides(self):
        # 1000x640 image: tiles x0 in (0, 320, 360). Face at tile x 0..60 touches the left side: interior for x0>0.
        cfg = VariantConfig("t", tiling=True, global_pass=False, drop_border=True)
        stub = FixedTileStub([([0, 100, 60, 160], 0.9)])
        faces, info = dv.detect_with_variant(blank(1000, 640), cfg, "album", stub)
        self.assertEqual(info["dropped_border"], 2)           # the two tiles with x0 > 0
        self.assertEqual([f["box"] for f in faces], [[0.0, 100.0, 60.0, 60.0]])  # kept: left side of the image itself
        t = (320, 0, 960, 640)
        self.assertTrue(dv.touches_interior_border([0, 10, 50, 60], t, (1000, 640), 2))
        self.assertFalse(dv.touches_interior_border([300, 0, 400, 60], t, (1000, 640), 2))  # y0 == 0: image top

    def test_tile_duplicates_merge_to_highest_score_with_global_pass(self):
        class Stub(FixedTileStub):
            def detect_faces(self, bgr, det_size, det_thresh):
                if bgr.shape[1] == 1000:    # whole-image pass
                    return [RawFace(np.array([320.0, 100.0, 400.0, 200.0]), 0.6, np.zeros((5, 2)))]
                return super().detect_faces(bgr, det_size, det_thresh)
        cfg = VariantConfig("t", tiling=True, drop_border=False, global_pass=True, nms_iou=0.4)
        # tile 0 (x0=0) sees the face at 320..400 as (320,100,400,200); tiles x0=320 see it at (0,...) -> same box mapped
        stub = Stub([([320, 100, 400, 200], 0.95)])
        faces, _ = dv.detect_with_variant(blank(1000, 640), cfg, "album", stub)
        hit = [f for f in faces if abs(f["box"][0] - 320) < 1 and abs(f["box"][1] - 100) < 1]
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0]["score"], 0.95)               # tile score beats the global pass score 0.6

    def test_upsample_variant_maps_coordinates_and_only_for_small_images(self):
        cfg = dv.get_variant("up2x")
        stub = FixedTileStub([([100, 60, 200, 180], 0.8)])
        faces, info = dv.detect_with_variant(blank(400, 300), cfg, "unidentified", stub)
        self.assertEqual(stub.calls[0][:2], (800, 600))
        self.assertEqual(faces[0]["box"], [50.0, 30.0, 50.0, 60.0])
        self.assertEqual(info["mode"], "upsample")
        stub = FixedTileStub([([100, 60, 200, 180], 0.8)])
        faces, info = dv.detect_with_variant(blank(801, 300), cfg, "unidentified", stub)   # > 800: untouched
        self.assertEqual((stub.calls[0][:2], faces[0]["box"]), ((801, 300), [100.0, 60.0, 100.0, 120.0]))

    def test_det_size_and_threshold_are_passed_through(self):
        for name, size, thr in (("det1280", 1280, 0.5), ("det960", 960, 0.5), ("thr03", 640, 0.3), ("control640", 640, 0.5)):
            stub = FixedTileStub([])
            dv.detect_with_variant(blank(300, 200), dv.get_variant(name), "album", stub)
            self.assertEqual(stub.calls[0][2:], (size, thr), name)

    def test_unknown_variant_and_overrides(self):
        with self.assertRaises(KeyError):
            dv.get_variant("nope")
        self.assertEqual(dv.get_variant("tiles", nms_iou=0.25, tile_size=None).nms_iou, 0.25)
        self.assertEqual(dv.get_variant("tiles", tile_size=None).tile_size, 640)


def write_img(path, w, h):
    Image.new("RGB", (w, h), (90, 90, 90)).save(path)


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class TestRunAndIsolation(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.d = Path(self.t.name)
        self.rows = []
        for i, (w, h) in enumerate([(400, 300), (1700, 1000)]):
            write_img(self.d / f"{i}.jpg", w, h)
            self.rows.append({"image_id": f"im{i}", "path": f"{i}.jpg", "category": "album" if i else "identified"})
        self.base = self.d / "detections"
        self.base.mkdir()
        # baseline has one face in im0 at the position the stub's first face will land (IoU 1) -> duplicate
        for r in self.rows:
            faces = [{"face_id": r["image_id"] + "_0", "box": [100.0, 60.0, 100.0, 120.0], "score": 0.9}] if r["image_id"] == "im0" else []
            (self.base / f"{r['image_id']}.json").write_text(json.dumps({"image_id": r["image_id"], "runtime_s": 0.1, "faces": faces}))
        (self.d / "embeddings.npy").write_bytes(b"baseline-embeddings")
        self.model = {"name": "buffalo_l", "sha256s": {"det_10g.onnx": "abc"}}

    def snapshot(self):
        return {str(p.relative_to(self.d)): sha(p) for p in self.d.rglob("*") if p.is_file() and "variants" not in p.parts}

    def run_it(self, cfg, **kw):
        # faces in the (upsampled 2x) frame: first duplicates the baseline box after /2, second is new
        stub = FixedTileStub([([200, 120, 400, 360], 0.9), ([10, 10, 60, 70], 0.8)])
        out = self.d / "variants" / cfg.name
        stats = dv.run_variant(self.rows, stub, cfg, out, self.base, self.model, self.d, log=lambda m: None, **kw)
        return out, stats

    def test_baseline_untouched_embeddings_only_for_new_faces_and_config_recorded(self):
        before = self.snapshot()
        cfg = dv.get_variant("up2x")
        out, stats = self.run_it(cfg)
        self.assertEqual(self.snapshot(), before)               # baseline JSONs and embeddings.npy byte-identical
        self.assertEqual(sorted(p.name for p in out.glob("im*.json")), ["im0.json", "im1.json"])
        rec = json.loads((out / "im0.json").read_text())
        self.assertEqual(rec["variant"], "up2x")
        f0, f1 = rec["faces"]
        self.assertEqual(f0["box"], [100.0, 60.0, 100.0, 120.0])
        self.assertTrue(f0["max_baseline_iou"] >= 0.99 and not f0["new_vs_baseline"] and not f0["embedded"])
        self.assertTrue(f1["new_vs_baseline"] and f1["embedded"])
        for k in ("face_id", "box", "score", "landmarks", "embedding_index"):
            self.assertIn(k, f1)
        # im1 (1700x1000, not upsampled, whole image): baseline has no faces -> both new -> embedded
        self.assertEqual(stats["embeddings"], 1 + 2)
        emb = np.load(out / "embeddings.npy")
        self.assertEqual(emb.shape, (3, 512))
        idx = list(csv.DictReader((out / "embeddings_index.csv").read_text().splitlines()))
        self.assertEqual([r["face_id"] for r in idx], ["im0_1", "im1_0", "im1_1"])
        self.assertEqual(json.loads((out / "im0.json").read_text())["faces"][1]["embedding_index"], 0)
        self.assertIsNone(json.loads((out / "im0.json").read_text())["faces"][0]["embedding_index"])
        conf = json.loads((out / "_config.json").read_text())
        self.assertEqual(conf["variant"]["upsample_max_edge"], 800)
        self.assertEqual(conf["variant"]["det_size"], 640)
        self.assertEqual(conf["model"]["sha256s"], {"det_10g.onnx": "abc"})
        self.assertIn("EXIF-oriented", conf["coordinates"])
        self.assertTrue((out / "_summary.json").exists())

    def test_embeddings_all(self):
        cfg = dv.get_variant("up2x", embed_all=True)
        out, stats = self.run_it(cfg)
        self.assertEqual(stats["embeddings"], 4)

    def test_output_inside_or_equal_to_baseline_is_refused(self):
        stub = FixedTileStub([])
        for bad in (self.base, self.base / "sub", self.d):
            with self.assertRaises(ValueError):
                dv.run_variant(self.rows, stub, dv.get_variant("up2x"), bad, self.base, self.model, self.d, log=lambda m: None)
        self.assertEqual(sorted(p.name for p in self.base.iterdir()), ["im0.json", "im1.json"])

    def test_resume_skips_and_changed_config_refused_without_force(self):
        cfg = dv.get_variant("up2x")
        out, _ = self.run_it(cfg)
        _, stats = self.run_it(cfg)
        self.assertEqual((stats["skipped"], stats["processed"]), (2, 0))
        with self.assertRaises(ValueError):
            self.run_it(dv.get_variant("up2x", nms_iou=0.1))
        _, stats = self.run_it(dv.get_variant("up2x", nms_iou=0.1), force=True)
        self.assertEqual(stats["processed"], 2)

    def test_failure_does_not_abort(self):
        self.rows.insert(0, {"image_id": "bad", "path": "missing.jpg", "category": "album"})
        out, stats = self.run_it(dv.get_variant("up2x"))
        self.assertEqual((stats["failed"], stats["processed"]), (1, 2))
        self.assertIn("bad", (out / "_failures.csv").read_text())


def mrow(i, cat="album", w=500, h=400):
    return {"image_id": i, "category": cat, "width": w, "height": h}


def rec(i, boxes, rt=1.0):
    return {"image_id": i, "runtime_s": rt, "faces": [{"face_id": f"{i}_{k}", "box": b, "score": s} for k, (b, s) in enumerate(boxes)]}


class TestCompare(unittest.TestCase):
    def test_new_lost_counts_on_hand_built_cases(self):
        rows = [mrow("a", "album", 500, 400), mrow("b", "identified", 2000, 1500), mrow("c", "album", 600, 600)]
        base = {"a": rec("a", [([0, 0, 10, 10], 0.9), ([100, 0, 10, 10], 0.5)], 1.0),
                "b": rec("b", [([0, 0, 10, 10], 0.8)], 2.0),
                "c": rec("c", [], 1.0)}
        var = {"a": rec("a", [([0, 0, 10, 10], 0.9), ([200, 0, 10, 10], 0.75), ([300, 0, 10, 10], 0.4)], 3.0),   # keeps 1, loses 1, 2 new (1 >=0.7)
               "b": rec("b", [([2, 0, 10, 10], 0.8)], 5.0)}   # IoU 8/12=0.67 with baseline: neither new nor lost
        r = vc.compare(rows, base, var, pilot_ids=["a"])
        a = r["groups"]["all"]
        self.assertEqual((a["images"], a["base_faces"], a["base_ge07"], a["var_faces"], a["var_ge07"]), (2, 3, 2, 4, 3))
        self.assertEqual((a["new"], a["new_ge07"], a["lost"]), (2, 1, 1))
        self.assertEqual((a["base_runtime_s"], a["var_runtime_s"]), (3.0, 8.0))
        self.assertEqual(r["groups"]["category: album"]["new"], 2)
        self.assertEqual(r["groups"]["category: identified"]["new"], 0)
        self.assertEqual(r["groups"]["size: small"]["images"], 1)      # 500 px long edge
        self.assertEqual(r["groups"]["size: large"]["images"], 1)      # 2000 px
        self.assertEqual(r["groups"]["frozen pilot"]["images"], 1)
        self.assertEqual(r["groups"]["frozen pilot"]["lost"], 1)
        self.assertEqual((r["images_compared"], r["images_missing_in_variant"], r["images_missing_in_baseline"]), (2, 1, 0))
        self.assertEqual(sorted(f["face_id"] for f in r["new_faces"]), ["a_1", "a_2"])

    def test_threshold_edge_is_iou_0_3_inclusive_overlap(self):
        # IoU exactly 0.3 counts as overlapping (not new)
        st, new, lost = vc.image_stats([{"box": [0, 0, 10, 10], "score": 0.9}],
                                       [{"box": [0, 0, 10, 10], "score": 0.9}, {"box": [0, 0, 10, 3], "score": 0.9}])
        self.assertEqual((st["new"], st["lost"]), (0, 0))
        st, new, lost = vc.image_stats([{"box": [0, 0, 10, 10], "score": 0.9}], [{"box": [0, 0, 10, 2.9], "score": 0.9}])
        self.assertEqual((st["new"], st["lost"]), (1, 1))

    def test_sample_is_seeded_and_input_order_independent(self):
        faces = [{"image_id": f"i{k}", "face_id": f"i{k}_0", "box": [0, 0, 5, 5], "score": 0.5} for k in range(100)]
        s1 = vc.sample_new_faces(faces, 40, 7)
        self.assertEqual(len(s1), 40)
        self.assertEqual(s1, vc.sample_new_faces(list(reversed(faces)), 40, 7))
        self.assertNotEqual([f["face_id"] for f in s1], [f["face_id"] for f in vc.sample_new_faces(faces, 40, 8)])
        self.assertEqual(len(vc.sample_new_faces(faces[:5], 40, 7)), 5)

    def test_verdict_template_blank_and_contact_sheet_written(self):
        sample = [{"image_id": "i0", "face_id": "i0_0", "box": [20.0, 20.0, 30.0, 40.0], "score": 0.55},
                  {"image_id": "i1", "face_id": "i1_0", "box": [0.0, 0.0, 30.0, 40.0], "score": 0.35}]
        with tempfile.TemporaryDirectory() as t:
            vc.write_verdict_template(Path(t) / "v.csv", "tiles", sample)
            rows = list(csv.DictReader((Path(t) / "v.csv").read_text().splitlines()))
            self.assertEqual([r["verdict"] for r in rows], ["", ""])
            self.assertEqual(rows[0]["cell"], "1")
            pages = vc.render_contact_sheets(sample, lambda i: np.full((200, 300, 3), 128, np.uint8), Path(t) / "sheets", cols=2, rows=1)
            self.assertEqual(len(pages), 1)
            self.assertTrue(pages[0].stat().st_size > 0)

    def test_markdown_is_aggregate_only_and_labelled_not_accuracy(self):
        rows = [mrow("secret_image_id")]
        r = vc.compare(rows, {"secret_image_id": rec("secret_image_id", [])}, {"secret_image_id": rec("secret_image_id", [([0, 0, 5, 5], .9)])})
        text = vc.render_markdown({"tiles": r}, {"tiles": {"description": "d"}})
        self.assertIn("no ground truth yet; new-face counts are candidates", text)
        self.assertNotIn("secret_image_id", text)


class TestScoreDetectionsDir(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.d = Path(self.t.name)
        self.ids = [f"img{i:03d}" for i in range(22)]
        for name, box in (("det", [0, 0, 50, 50]), ("detvar", [200, 0, 50, 50])):
            (self.d / name).mkdir()
            for i in self.ids:
                (self.d / name / f"{i}.json").write_text(json.dumps({"image_id": i, "model": {"name": "buffalo_l"}, "det_size": 640,
                    "faces": [{"face_id": f"{i}_0", "box": box, "score": 0.9}]}))
        (self.d / "detvar" / "_config.json").write_text(json.dumps({"variant": {"name": "tiles"}}))
        (self.d / "manifest.csv").write_text("image_id,category\n" + "".join(f"{i},album\n" for i in self.ids))
        (self.d / "pilot.csv").write_text("image_id,stratum,reason\n" + "".join(f"{i},s,r\n" for i in self.ids))
        (self.d / "policy.md").write_text("p\n")
        rows = []
        for i in self.ids:
            rows.append({"image_id": i, "face_id": f"{i}_0", "x": 0, "y": 0, "w": 50, "h": 50, "source": "model", "model_face_id": f"{i}_0",
                         "status": "accepted", "person_name": "", "certainty": "", "evidence": "", "reviewer": "r",
                         "image_decision": "done", "edited": "0", "skip_reason": "", "updated_at": "2026-01-01T00:00:00.000Z"})
        fp = annotate.fingerprint_from_detection_dir(self.d / "det", self.ids)
        (self.d / "a.csv").write_text(annotate.encode_rows(rows, [("mode", "assisted"), ("box_set_sha256", fp),
                                                                   ("policy_sha256", annotate.file_sha256(self.d / "policy.md"))]))

    def run_score(self, detdir, *extra, flag="--detections-dir"):
        mod = load_script("score_annotations")
        out = self.d / f"report_{detdir}.md"
        o, e = io.StringIO(), io.StringIO()
        with redirect_stdout(o), redirect_stderr(e):
            rc = mod.main([str(self.d / "a.csv"), flag, str(self.d / detdir), "--manifest", str(self.d / "manifest.csv"),
                           "--pilot", str(self.d / "pilot.csv"), "--blind-file", str(self.d / "none.csv"),
                           "--policy", str(self.d / "policy.md"), "--out", str(out), "--n-boot", "20", *extra])
        return rc, out, e.getvalue()

    def test_matching_directory_scores_and_legacy_flag_still_works(self):
        for flag in ("--detections-dir", "--detections"):
            rc, out, err = self.run_score("det", flag=flag)
            self.assertEqual(rc, 0, err)
            self.assertIn("| all | 22 | 22 | 0 | 0 |", out.read_text())

    def test_variant_directory_refused_with_clear_message_then_forced(self):
        rc, out, err = self.run_score("detvar")
        self.assertEqual(rc, 3)
        self.assertFalse(out.exists())
        self.assertIn("detvar", err)                      # names the directory actually used
        self.assertIn("variant tiles", err)
        self.assertIn("--force", err)
        rc, out, err = self.run_score("detvar", "--force")
        self.assertEqual(rc, 0, err)
        text = out.read_text()
        self.assertIn("variant tiles", text)              # report says what was scored
        self.assertIn("| all | 22 | 0 | 22 | 22 |", text)  # variant boxes miss every annotated face
        self.assertIn("--force used", text)

    def test_directory_not_covering_the_annotated_images_is_refused(self):
        (self.d / "detvar" / "img003.json").unlink()
        rc, out, err = self.run_score("detvar", "--force")
        self.assertEqual(rc, 2)
        self.assertIn("no detection JSON", err)


if __name__ == "__main__":
    unittest.main()
