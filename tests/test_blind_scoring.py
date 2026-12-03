"""Blind page build, anchoring-aware scorer, stale-detection refusal, skips, policy warnings (synthetic data only)."""
import csv
import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from PIL import Image

from cv_experiments import annotate, detscore

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, script_path(name))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def row(image, face, box, source="model", status="accepted", decision="done", mid=None, edited="", skip_reason=""):
    x, y, w, h = box if box else (None, None, None, None)
    return {"image_id": image, "face_id": face, "x": x, "y": y, "w": w, "h": h, "source": source,
            "model_face_id": mid if mid is not None else (face if source == "model" else ""), "status": status,
            "person_name": "", "certainty": "", "evidence": "", "reviewer": "r", "image_decision": decision,
            "edited": edited, "skip_reason": skip_reason, "updated_at": "2026-01-01T00:00:00.000Z"}


def det(image, faces):
    return {"image_id": image, "model": {"name": "buffalo_l"}, "det_size": 640,
            "faces": [{"face_id": f"{image}_{i}", "box": b, "score": s} for i, (b, s) in enumerate(faces)]}


class TestTolerantParsing(unittest.TestCase):
    def test_status_and_decision_case_and_whitespace(self):
        rows = [row("a", "a_0", [0, 0, 50, 50], status=" Accepted ", decision=" DONE ", edited="0"),
                row("a", "a_1", [60, 0, 50, 50], status="REJECTED"),
                row("a", "a_2", [120, 0, 50, 50], status="Unassessable"),
                row("a", "a_3", [180, 0, 50, 50], status="maybe")]
        w = []
        ann = detscore.load_image_annotations(rows, w)["a"]
        self.assertEqual((len(ann["gt"]), len(ann["ignore"]), ann["decision"], ann["model_rejected"]), (1, 1, "done", 1))
        self.assertEqual(ann["model_accepted_unedited"], 1)
        self.assertTrue(any("maybe" in x for x in w))

    def test_narrow_accepted_boxes_counted(self):
        ann = detscore.load_image_annotations([row("a", "a_0", [0, 0, 12, 12])])["a"]
        self.assertEqual(ann["narrow_gt"], 1)


class TestBlindComparison(unittest.TestCase):
    def test_counts(self):
        # model boxed faces F1 and F2; truth also has F3 (model miss) and F4 (model miss)
        d = det("i", [([0, 0, 50, 50], .9), ([100, 0, 50, 50], .9)])
        blind = detscore.load_image_annotations([row("i", "i_m1", [0, 0, 50, 50], "manual"), row("i", "i_m2", [100, 0, 50, 50], "manual"),
                                                 row("i", "i_m3", [200, 0, 50, 50], "manual")])["i"]  # F1 F2 F3 found blind
        assist = detscore.load_image_annotations([row("i", "i_0", [0, 0, 50, 50]), row("i", "i_1", [100, 0, 50, 50]),
                                                  row("i", "i_m1", [200, 0, 50, 50], "manual"),
                                                  row("i", "i_m2", [300, 0, 50, 50], "manual")])["i"]  # + F4 only with assist
        c = detscore.blind_comparison(blind, assist, d)
        self.assertEqual((c["blind_gt"], c["blind_found_model_missed"]), (3, 1))
        self.assertEqual((c["assist_only"], c["assist_only_not_model"], c["assist_only_model_boxed"]), (1, 1, 0))
        self.assertEqual((c["truth"], c["truth_model_missed"], c["truth_model_missed_found_blind"]), (4, 2, 1))
        self.assertEqual(c["blind_only"], 0)
        # a model box accepted in assist that the user did not draw blind -> assist-only, model boxed (anchoring signal)
        blind2 = detscore.load_image_annotations([row("i", "i_m1", [0, 0, 50, 50], "manual")])["i"]
        assist2 = detscore.load_image_annotations([row("i", "i_0", [0, 0, 50, 50]), row("i", "i_1", [100, 0, 50, 50])])["i"]
        c2 = detscore.blind_comparison(blind2, assist2, d)
        self.assertEqual((c2["assist_only"], c2["assist_only_model_boxed"]), (1, 1))
        self.assertFalse(detscore.blind_comparison(blind2, None, d)["has_assist"])

    def test_skip_and_accept_summaries(self):
        rows = [row("a", "", None, decision="done"), row("b", "", None, decision="skip", skip_reason="Hard"),
                row("c", "", None, decision="skip"), row("d", "", None, decision="done")]
        s = detscore.skip_summary(detscore.load_image_annotations(rows))
        self.assertEqual((s["skipped"], s["done"], s["warn"]), (2, 2, True))
        self.assertEqual(s["reasons"], {"(no reason given)": 1, "hard": 1})
        self.assertFalse(detscore.skip_summary(detscore.load_image_annotations(rows[:1] + rows[3:]), 0.1)["warn"])


class TestScorerScript(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.d = Path(self.t.name)
        self.addCleanup(self.t.cleanup)
        (self.d / "det").mkdir()
        self.ids = [f"img{i:03d}" for i in range(24)]
        self.blind = self.ids[:4]
        for i in self.ids:
            (self.d / "det" / f"{i}.json").write_text(json.dumps(det(i, [([0, 0, 50, 50], .9)])))
        (self.d / "manifest.csv").write_text("image_id,category\n" + "".join(f"{i},album\n" for i in self.ids))
        (self.d / "pilot.csv").write_text("image_id,stratum,reason\n" + "".join(f"{i},s,r\n" for i in self.ids))
        (self.d / "blind.csv").write_text("image_id,seed,n\n" + "".join(f"{i},0,4\n" for i in self.blind))
        (self.d / "policy.md").write_text("policy v1\n")
        self.fp = annotate.fingerprint_from_detection_dir(self.d / "det", self.ids)
        self.pol = annotate.file_sha256(self.d / "policy.md")

    def assisted_csv(self, fp=None, policy=None, skip=0, extra_rows=()):
        rows = []
        for n, i in enumerate(self.ids):
            if n < skip:
                rows.append(row(i, "", None, decision="skip", skip_reason="hard"))
                continue
            rows.append(row(i, f"{i}_0", [0, 0, 50, 50], edited="0" if n % 2 else "1"))
        rows += list(extra_rows)
        meta = [("mode", "assisted"), ("box_set_sha256", fp or self.fp), ("policy_sha256", policy or self.pol)]
        (self.d / "a.csv").write_text(annotate.encode_rows(rows, meta))
        return self.d / "a.csv"

    def blind_csv(self):
        rows = []
        for i in self.blind:  # blind: user finds the model face and one extra face the model missed
            rows += [row(i, f"{i}_m1", [0, 0, 50, 50], "manual"), row(i, f"{i}_m2", [200, 0, 50, 50], "manual")]
        (self.d / "b.csv").write_text(annotate.encode_rows(rows, [("mode", "blind"), ("box_set_sha256", annotate.blind_fingerprint(self.blind)),
                                                                 ("policy_sha256", self.pol)]))
        return self.d / "b.csv"

    def run_script(self, *files, extra=()):
        mod = load_script("score_annotations")
        out, buf, err = self.d / "report.md", io.StringIO(), io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            rc = mod.main([*map(str, files), "--detections", str(self.d / "det"), "--manifest", str(self.d / "manifest.csv"),
                           "--pilot", str(self.d / "pilot.csv"), "--blind-file", str(self.d / "blind.csv"),
                           "--policy", str(self.d / "policy.md"), "--out", str(out), "--n-boot", "30", *extra])
        return rc, out, buf.getvalue(), err.getvalue()

    def test_clean_run_reports_blind_and_accept_sections(self):
        rc, out, stdout, err = self.run_script(self.assisted_csv(), self.blind_csv())
        self.assertEqual(rc, 0, err)
        text = out.read_text()
        for needle in ("Anchoring check", "BLIND ground truth", "non-blind images only", "Accepted without edit",
                       "faces found blind but missed by the model", "Faces found only with assist", "Recall on model misses", "Skipped images"):
            self.assertIn(needle, text)
        self.assertIn("12 of 24 accepted model boxes were left unedited", text)  # half unedited
        self.assertNotIn("img000", text)
        self.assertEqual(err, "")  # nothing to warn about in a clean, complete run
        self.assertIn("(4 also reviewed with model boxes)", text)

    def test_blind_gt_differs_from_assisted(self):
        rc, out, *_ = self.run_script(self.assisted_csv(), self.blind_csv())
        text = out.read_text()
        # blind GT has 2 faces/image, model finds 1: blind recall 0.5 on the 4 blind images
        line = [l for l in text.splitlines() if l.startswith("| blind-subset images, BLIND")][0]
        self.assertIn("| 4 | 4 | 0 | 4 |", line)
        self.assertIn("the model missed 4 (50.0%) - faces found blind but missed by the model", text)

    def test_blind_images_without_assisted_pass_warn(self):
        rows = [row(i, f"{i}_0", [0, 0, 50, 50]) for i in self.ids if i not in self.blind]
        (self.d / "a.csv").write_text(annotate.encode_rows(rows, [("mode", "assisted"), ("box_set_sha256", self.fp), ("policy_sha256", self.pol)]))
        rc, out, _, err = self.run_script(self.d / "a.csv", self.blind_csv())
        self.assertEqual(rc, 0, err)
        self.assertIn("4 blind image(s) have no finished assisted pass", err)

    def test_refuses_stale_detections_and_force_overrides(self):
        csvp = self.assisted_csv(fp="0" * 64)
        rc, out, _, err = self.run_script(csvp)
        self.assertEqual(rc, 3)
        self.assertIn("differ from the boxes the annotator saw", err)
        self.assertFalse(out.exists())
        rc, out, _, err = self.run_script(csvp, extra=["--force"])
        self.assertEqual(rc, 0, err)
        self.assertIn("--force used", out.read_text())

    def test_detection_change_after_annotation_is_caught(self):
        csvp = self.assisted_csv()
        (self.d / "det" / f"{self.ids[3]}.json").write_text(json.dumps(det(self.ids[3], [([1, 0, 50, 50], .9)])))
        self.assertEqual(self.run_script(csvp)[0], 3)

    def test_policy_missing_and_changed_warn(self):
        csvp = self.assisted_csv()
        (self.d / "policy.md").unlink()
        rc, out, _, err = self.run_script(csvp)
        self.assertEqual(rc, 0)
        self.assertIn("policy file", err)
        self.assertIn("is missing", err)
        (self.d / "policy.md").write_text("changed policy\n")
        rc, out, _, err = self.run_script(csvp)
        self.assertIn("different annotation_policy.md", err)

    def test_skip_warning_above_ten_percent(self):
        rc, out, _, err = self.run_script(self.assisted_csv(skip=5), extra=["--min-done", "5"])
        self.assertEqual(rc, 0, err)
        self.assertIn("5 of 24 finished images skipped", err)
        self.assertIn("hard: 5", out.read_text())
        self.assertIn("19", out.read_text())  # 19 done images scored
        rc, out, _, err = self.run_script(self.assisted_csv(skip=1), extra=["--min-done", "5"])
        self.assertNotIn("images skipped", err)

    def test_mixed_case_status_does_not_drop_ground_truth(self):
        rows = [row(i, f"{i}_0", [0, 0, 50, 50], status="  Accepted") for i in self.ids]
        (self.d / "a.csv").write_text(annotate.encode_rows(rows, [("mode", "assisted"), ("box_set_sha256", self.fp), ("policy_sha256", self.pol)]))
        rc, out, *_ = self.run_script(self.d / "a.csv")
        self.assertIn("| all | 24 | 24 | 0 | 0 |", out.read_text())

    def test_two_csvs_same_mode_rejected(self):
        a = self.assisted_csv()
        rc, *_ = self.run_script(a, a)
        self.assertEqual(rc, 2)


class TestBuildPages(unittest.TestCase):
    def build(self, d, n_blind=3):
        for i in range(8):
            Image.new("RGB", (200, 100), (i * 20, 0, 0)).save(d / f"{i}.jpg")
        ids = [f"id{i}" for i in range(8)]
        with open(d / "manifest.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["image_id", "category", "album", "path", "width", "height"])
            for i, iid in enumerate(ids):
                w.writerow([iid, "album", "", str(d / f"{i}.jpg"), 200, 100])
        (d / "det").mkdir(exist_ok=True)
        for iid in ids:
            (d / "det" / f"{iid}.json").write_text(json.dumps(det(iid, [([10, 10, 30, 30], .93)])))
        (d / "pilot.csv").write_text("image_id,stratum,reason\n" + "".join(f"{i},s,r\n" for i in ids))
        (d / "policy.md").write_text("## One-line reminder\nBox tight.\n")
        mod = load_script("build_annotation_page")
        args = ["--pilot", str(d / "pilot.csv"), "--manifest", str(d / "manifest.csv"), "--detections", str(d / "det"),
                "--leads", str(d / "none.csv"), "--out-dir", str(d / "out"), "--blind", str(n_blind),
                "--blind-file", str(d / "blind.csv"), "--policy", str(d / "policy.md")]
        with redirect_stdout(io.StringIO()):
            mod.main(args)
        return ids, args, mod

    @staticmethod
    def payload(path):
        from tests.test_annotate import Collect
        p = Collect(); p.feed(Path(path).read_text())
        return json.loads([s for t, s in p.scripts if t == "application/json"][0])

    def test_blind_page_has_no_boxes_and_separate_state(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            ids, args, mod = self.build(d)
            a, b = self.payload(d / "out" / "index.html"), self.payload(d / "out" / "blind.html")
            self.assertEqual((a["mode"], b["mode"]), ("assisted", "blind"))
            self.assertEqual(len(b["images"]), 3)
            self.assertTrue(all(m["faces"] == [] for m in b["images"]))
            self.assertNotIn("0.93", (d / "out" / "blind.html").read_text())      # no model score anywhere in the blind page
            self.assertNotEqual(a["box_set_hash"], b["box_set_hash"])
            self.assertNotEqual(a["page_id"], b["page_id"])
            self.assertEqual(sorted(m["id"] for m in a["images"] if m.get("blind")), sorted(m["id"] for m in b["images"]))
            self.assertEqual(a["blind_box_set_hash"], b["box_set_hash"])
            self.assertEqual(a["policy_line"], "Box tight.")
            self.assertEqual(a["policy_sha256"], annotate.file_sha256(d / "policy.md"))
            stored = [r["image_id"] for r in csv.DictReader(open(d / "blind.csv", newline=""))]
            self.assertEqual(sorted(stored), sorted(m["id"] for m in b["images"]))
            # rebuilding reuses the stored subset (never reshuffles) and refuses a different N
            with redirect_stdout(io.StringIO()):
                mod.main(args)
            self.assertEqual([r["image_id"] for r in csv.DictReader(open(d / "blind.csv", newline=""))], stored)
            with self.assertRaises(SystemExit):
                mod.main(args[:args.index("--blind") + 1] + ["5"] + args[args.index("--blind") + 2:])

    def test_changed_detections_change_the_box_set_hash(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            ids, args, mod = self.build(d)
            h1 = self.payload(d / "out" / "index.html")["box_set_hash"]
            (d / "det" / f"{ids[0]}.json").write_text(json.dumps(det(ids[0], [([11, 10, 30, 30], .93)])))
            with redirect_stdout(io.StringIO()):
                mod.main(args)
            self.assertNotEqual(h1, self.payload(d / "out" / "index.html")["box_set_hash"])

    def test_blind_zero_builds_no_blind_page(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            ids, args, mod = self.build(d, n_blind=0)
            self.assertFalse((d / "out" / "blind.html").exists())
            self.assertFalse(any(m.get("blind") for m in self.payload(d / "out" / "index.html")["images"]))


if __name__ == "__main__":
    unittest.main()
