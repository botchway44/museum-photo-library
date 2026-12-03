import io
import math
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

import importlib.util

from cv_experiments import annotate, detscore

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent


def load_script():
    spec = importlib.util.spec_from_file_location("score_annotations", script_path("score_annotations.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class TestMatching(unittest.TestCase):
    def test_iou_hand_computed(self):
        self.assertAlmostEqual(detscore.iou([0, 0, 10, 10], [5, 0, 10, 10]), 1 / 3)
        self.assertEqual(detscore.iou([0, 0, 10, 10], [10, 0, 5, 5]), 0.0)  # touching edges
        self.assertAlmostEqual(detscore.iou([0, 0, 10, 10], [0, 0, 10, 5]), 0.5)

    def test_one_to_one(self):
        # second prediction overlaps the same GT strongly but the GT is already taken
        m = detscore.match_image([("p1", [0, 0, 10, 10], 0.9), ("p2", [1, 0, 10, 10], 0.8)], [[0, 0, 10, 10]])
        self.assertEqual([t[0] for t in m["tp"]], ["p1"])
        self.assertEqual(m["fp"], ["p2"])
        self.assertEqual(m["fn"], [])

    def test_threshold_is_inclusive(self):
        hit = detscore.match_image([("p", [0, 0, 10, 5], 0.9)], [[0, 0, 10, 10]])  # IoU exactly 0.5
        self.assertEqual(len(hit["tp"]), 1)
        miss = detscore.match_image([("p", [0, 0, 10, 4.9], 0.9)], [[0, 0, 10, 10]])  # 0.49
        self.assertEqual((len(miss["tp"]), miss["fp"], miss["fn"]), (0, ["p"], [0]))

    def test_greedy_is_by_score_not_by_iou(self):
        m = detscore.match_image([("hi", [0, 0, 10, 6], 0.9), ("lo", [0, 0, 10, 10], 0.5)], [[0, 0, 10, 10]])
        self.assertEqual([t[0] for t in m["tp"]], ["hi"])
        self.assertEqual(m["fp"], ["lo"])

    def test_prediction_picks_best_free_gt(self):
        gts = [[0, 0, 10, 10], [20, 0, 10, 10]]
        m = detscore.match_image([("p", [19, 0, 10, 10], 0.9)], gts)
        self.assertEqual(m["tp"][0][1], 1)
        self.assertEqual(m["fn"], [0])

    def test_unassessable_ignored_both_ways(self):
        m = detscore.match_image([("p", [0, 0, 10, 10], 0.9)], [], ignores=[[0, 0, 10, 10]])
        self.assertEqual((m["fp"], m["ignored"]), ([], ["p"]))
        m = detscore.match_image([("p", [50, 50, 10, 10], 0.9)], [], ignore_pred_ids={"p"})
        self.assertEqual((m["fp"], m["ignored"]), ([], ["p"]))
        m = detscore.match_image([("p", [50, 50, 10, 10], 0.9)], [], ignores=[[0, 0, 10, 10]])
        self.assertEqual(m["fp"], ["p"])  # not overlapping: still a false detection

    def test_width_bins(self):
        self.assertEqual([detscore.width_bin(w) for w in (5, 19.9, 20, 39, 40, 79.9, 80, 500)],
                         ["<20px", "<20px", "20-39px", "20-39px", "40-79px", "40-79px", ">=80px", ">=80px"])


def row(image, face, box, source="model", status="accepted", decision="done", mid=None):
    x, y, w, h = box if box else (None, None, None, None)
    return {"image_id": image, "face_id": face, "x": x, "y": y, "w": w, "h": h,
            "source": source, "model_face_id": mid if mid is not None else (face if source == "model" else ""),
            "status": status, "person_name": "", "certainty": "", "evidence": "", "reviewer": "r", "image_decision": decision}


def det(image, faces):
    return {"image_id": image, "model": {"name": "buffalo_l"}, "det_size": 640,
            "faces": [{"face_id": f"{image}_{i}", "box": b, "score": s} for i, (b, s) in enumerate(faces)]}


class TestScoring(unittest.TestCase):
    def test_per_image_counts_by_width(self):
        rows = [row("i1", "i1_0", [0, 0, 100, 100]),                       # accepted, detected, 100px wide -> TP >=80
                row("i1", "i1_1", [200, 0, 30, 30], status="rejected"),    # model FP (30px wide)
                row("i1", "i1_2", [300, 0, 50, 50], status="unassessable"),  # ignored
                row("i1", "i1_m1", [400, 0, 25, 25], source="manual")]     # missed manual face, 25px
        ann = detscore.load_image_annotations(rows)["i1"]
        d = det("i1", [([0, 0, 100, 100], .9), ([200, 0, 30, 30], .8), ([300, 0, 50, 50], .7)])
        c = detscore.per_image_counts(ann, d, "album")
        self.assertEqual((c["tp"], c["fp"], c["fn"], c["ignored"], c["n_gt"], c["n_unassessable"]), (1, 1, 1, 1, 2, 1))
        self.assertEqual(c["bins"][">=80px"], [1, 0, 0])
        self.assertEqual(c["bins"]["20-39px"], [0, 1, 1])  # FP 30px wide; miss 25px wide -> 20-39 too
        # prf: tp=1, fp=1, fn=1
        self.assertEqual(detscore.prf(1, 1, 1), (0.5, 0.5))

    def test_edited_box_is_ground_truth(self):
        rows = [row("i1", "i1_0", [5, 0, 100, 100])]  # accepted but moved by 5 px: IoU 95/105
        ann = detscore.load_image_annotations(rows)["i1"]
        c = detscore.per_image_counts(ann, det("i1", [([0, 0, 100, 100], .9)]), "album")
        self.assertEqual((c["tp"], c["fp"], c["fn"]), (1, 0, 0))

    def test_zero_face_image(self):
        ann = detscore.load_image_annotations([row("i2", "", None, source="", status="", mid="")])["i2"]
        self.assertEqual(ann["decision"], "done")
        c = detscore.per_image_counts(ann, det("i2", [([0, 0, 40, 40], .6)]), "unidentified")
        self.assertEqual((c["tp"], c["fp"], c["fn"]), (0, 1, 0))

    def test_bootstrap_and_aggregate(self):
        imgs = [{"category": "album" if i < 3 else "identified", "tp": 1, "fp": 0, "fn": 1, "ignored": 0, "n_gt": 2,
                 "n_pred": 1, "n_unassessable": 0, "pending": 0, "bins": {b[0]: [0, 0, 0] for b in detscore.WIDTH_BINS}}
                for i in range(6)]
        res = detscore.evaluate(imgs, n_boot=200, seed=1)
        o = res["overall"]
        self.assertEqual((o["tp"], o["fp"], o["fn"]), (6, 0, 6))
        self.assertEqual((o["precision"], o["recall"]), (1.0, 0.5))
        self.assertEqual(o["precision_ci"], (1.0, 1.0))  # identical images: degenerate interval
        self.assertEqual(o["recall_ci"], (0.5, 0.5))
        self.assertEqual(res["by_category"]["album"]["images"], 3)
        self.assertTrue(math.isnan(res["by_width"]["<20px"]["precision"]))
        self.assertEqual(repr(detscore.evaluate(imgs, 200, 1)), repr(res))  # deterministic (repr: NaN != NaN)

    def test_bootstrap_interval_contains_estimate(self):
        counts = [[1, 0, 0], [0, 1, 1], [1, 1, 0], [1, 0, 1], [0, 0, 1], [1, 0, 0]]
        (plo, phi), (rlo, rhi) = detscore.bootstrap_prf(counts, 500, 0)
        p, r = detscore.prf(4, 2, 3)
        self.assertLessEqual(plo, p); self.assertGreaterEqual(phi, p)
        self.assertLessEqual(rlo, r); self.assertGreaterEqual(rhi, r)


class TestScoreScript(unittest.TestCase):
    def make(self, d, n_done):
        d = Path(d)
        (d / "det").mkdir()
        rows = []
        manifest = ["image_id,category"]
        for i in range(n_done):
            iid = f"img{i:03d}"
            manifest.append(f"{iid},album")
            (d / "det" / f"{iid}.json").write_text(__import__("json").dumps(det(iid, [([0, 0, 50, 50], .9)])))
            rows.append(row(iid, f"{iid}_0", [0, 0, 50, 50]))
        (d / "ann.csv").write_text(annotate.encode_rows(rows))
        (d / "manifest.csv").write_text("\n".join(manifest) + "\n")

    def run_script(self, d, *extra):
        mod = load_script()
        out = d / "report.md"
        buf, err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            rc = mod.main([str(d / "ann.csv"), "--detections", str(d / "det"), "--manifest", str(d / "manifest.csv"),
                           "--out", str(out), "--n-boot", "50", *extra])
        return rc, out, buf.getvalue()

    def test_refuses_under_20_but_prints(self):
        with tempfile.TemporaryDirectory() as t:
            self.make(t, 5)
            rc, out, stdout = self.run_script(Path(t))
            self.assertEqual(rc, 2)
            self.assertFalse(out.exists())
            self.assertIn("Overall", stdout)

    def test_writes_aggregate_only_report(self):
        with tempfile.TemporaryDirectory() as t:
            self.make(t, 22)
            rc, out, _ = self.run_script(Path(t))
            self.assertEqual(rc, 0)
            text = out.read_text()
            self.assertIn("| all | 22 | 22 | 0 | 0 |", text)
            self.assertNotIn("img000", text)


if __name__ == "__main__":
    unittest.main()
