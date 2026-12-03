import csv
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from cv_experiments import pilot
from script_path import script_path  # noqa: E402


def synthetic(n=300):
    recs = []
    cats = ["identified", "unidentified", "album"]
    for i in range(n):
        k = i % 11
        scores = [] if k == 0 else [0.65] if k == 1 else [0.9] * (k % 5 + 1)
        recs.append({"image_id": f"{i:04x}", "category": cats[i % 3], "width": [600, 1000, 2500][i % 3 if i % 2 else 1],
                     "height": 700, "scores": scores})
    return recs


class TestPilot(unittest.TestCase):
    def setUp(self):
        self.recs = synthetic()
        # pairs: image i and i+1 are the same photo for i multiple of 10
        self.pairs = [(f"{i:04x}", f"{i + 1:04x}") for i in range(0, 300, 10)]
        self.groups = pilot.build_groups([r["image_id"] for r in self.recs], None, self.pairs)

    def run_sel(self, **kw):
        return pilot.select_pilot(self.recs, self.groups, kw.pop("leads", ()), **{"n": 40, "seed": 3, **kw})

    def test_bins(self):
        self.assertEqual([pilot.face_bin(n) for n in (0, 1, 2, 3, 4, 9)], ["0", "1", "2-3", "2-3", "4+", "4+"])
        self.assertEqual([pilot.size_bin(*s) for s in ((800, 10), (801, 10), (1500, 5), (10, 1501))],
                         ["small", "medium", "medium", "large"])

    def test_deterministic_and_seeded(self):
        a, b = self.run_sel(), self.run_sel()
        self.assertEqual(a, b)
        self.assertNotEqual([x[0] for x in a], [x[0] for x in self.run_sel(seed=4)])
        self.assertEqual(len(a), 40)
        self.assertEqual(len({x[0] for x in a}), 40)

    def test_one_per_source_group(self):
        sel = self.run_sel(n=80)
        g = [self.groups[i] for i, _, _ in sel]
        self.assertEqual(len(g), len(set(g)))

    def test_union_groups_from_pairs_chain(self):
        g = pilot.build_groups(["a", "b", "c", "d"], None, [("a", "b"), ("b", "c")])
        self.assertEqual(g["a"], g["c"])
        self.assertNotEqual(g["a"], g["d"])
        g2 = pilot.build_groups(["a", "b"], {"a": "G", "b": "G"}, [])
        self.assertEqual(g2["a"], g2["b"])

    def test_includes_zero_and_low_score_and_strata(self):
        sel = self.run_sel(min_zero_face=5, min_low_score=4, low_score_max=0.7)
        by = {r["image_id"]: r for r in self.recs}
        self.assertGreaterEqual(sum(1 for i, _, _ in sel if not by[i]["scores"]), 5)
        self.assertGreaterEqual(sum(1 for i, _, _ in sel if by[i]["scores"] and max(by[i]["scores"]) < 0.7), 4)
        cats = Counter(by[i]["category"] for i, _, _ in sel)
        self.assertEqual(set(cats), set(pilot.CATEGORIES))
        self.assertEqual(sum(pilot.stratum_counts(sel).values()), 40)

    def test_prefers_leads(self):
        leads = {r["image_id"] for r in self.recs[::7]}
        with_l = self.run_sel(n=30, leads=leads)
        no_l = self.run_sel(n=30)
        c = lambda s: sum(1 for i, _, _ in s if i in leads)
        self.assertGreater(c(with_l), c(no_l))
        self.assertTrue(all("repeated_lead" in r for i, _, r in with_l if i in leads))

    def test_lead_image_ids(self):
        rows = [{"kind": "single", "image_ids": json.dumps(["a", "b"])}, {"kind": "single", "image_ids": json.dumps(["c"])},
                {"kind": "group", "image_ids": json.dumps(["d", "e"])}]
        self.assertEqual(pilot.lead_image_ids(rows), {"a", "b"})

    def test_csv_writer(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "pilot.csv"
            pilot.write_pilot_csv([("a", "album|small|faces1", "stratum_fill")], p)
            self.assertEqual(pilot.read_pilot_csv(p), [{"image_id": "a", "stratum": "album|small|faces1", "reason": "stratum_fill"}])

    def test_adjacent_exposure_pairs_excluded_unless_criterion_1_2(self):
        rows = [{"image_a": "a", "image_b": "b", "kind": "adjacent_exposure", "criterion": ""},
                {"image_a": "b", "image_b": "c", "kind": "adjacent_exposure", "criterion": ""},
                {"image_a": "c", "image_b": "d", "kind": "same_photo", "criterion": "1"},
                {"image_a": "d", "image_b": "e", "kind": "adjacent_exposure", "criterion": "2"}]
        legacy = pilot.same_photo_pair_list(rows, pilot.POLICY_LEGACY)
        new = pilot.same_photo_pair_list(rows, pilot.POLICY_NO_ADJACENT)
        self.assertEqual(len(legacy), 4)
        self.assertEqual(new, [("c", "d"), ("d", "e")])
        ids = list("abcde")
        self.assertEqual(pilot.component_sizes(ids, legacy), [5])       # the chain merges everything
        self.assertEqual(pilot.component_sizes(ids, new), [3, 1, 1])

    def test_fingerprints_and_drift(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / "m.csv").write_text("x")
            (d / "det").mkdir()
            (d / "det" / "a.json").write_text("{}")
            fp = pilot.fingerprint_inputs({"manifest": d / "m.csv", "dets": d / "det", "gone": d / "nope.csv"})
            self.assertEqual(set(fp), {"manifest", "dets", "gone"})
            self.assertIsNone(fp["gone"])
            self.assertIn("(1 files)", fp["dets"])
            self.assertEqual(pilot.compare_fingerprints(fp, pilot.fingerprint_inputs({"manifest": d / "m.csv", "dets": d / "det", "gone": d / "nope.csv"})), [])
            (d / "det" / "b.json").write_text("{}")
            (d / "m.csv").write_text("y")
            drift = pilot.compare_fingerprints(fp, pilot.fingerprint_inputs({"manifest": d / "m.csv", "dets": d / "det", "gone": d / "nope.csv", "extra": d / "m.csv"}))
            self.assertEqual(len(drift), 3)
            self.assertTrue(any(x.startswith("manifest: CHANGED") for x in drift))
            self.assertTrue(any(x.startswith("dets: CHANGED") for x in drift))
            self.assertTrue(any(x.startswith("extra: not recorded") for x in drift))


class TestSelectPilotScript(unittest.TestCase):
    """--freeze then --check on synthetic inputs: drift is reported and nothing is rewritten."""

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        d = self.d = Path(self.t.name)
        recs = synthetic(60)
        with open(d / "manifest.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["image_id", "category", "width", "height"])
            for r in recs:
                w.writerow([r["image_id"], r["category"], r["width"], r["height"]])
        (d / "det").mkdir()
        for r in recs:
            (d / "det" / f"{r['image_id']}.json").write_text(json.dumps({"faces": [{"score": s} for s in r["scores"]]}))
        with open(d / "same_photo_pairs.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["image_a", "image_b", "kind", "criterion"])
            w.writerow(["0001", "0002", "adjacent_exposure", ""])
            w.writerow(["0002", "0003", "same_photo", "1"])

    def run_script(self, *extra):
        import importlib.util
        import io
        from contextlib import redirect_stderr, redirect_stdout
        from pathlib import Path as P
        spec = importlib.util.spec_from_file_location("select_pilot", script_path("select_pilot.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        d = self.d
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = m.main(["--manifest", str(d / "manifest.csv"), "--detections", str(d / "det"), "--leads", str(d / "leads.csv"),
                         "--source-groups", str(d / "sg.csv"), "--same-photo", str(d / "same_photo_pairs.csv"),
                         "--dup-candidates", str(d / "dc.csv"), "--dup-decisions", str(d / "dd.csv"),
                         "--out", str(d / "pilot.csv"), "--n", "20", "--min-zero-face", "2", "--min-low-score", "2", *extra])
        return rc, out.getvalue(), err.getvalue()

    def test_freeze_check_cycle(self):
        d = self.d
        self.assertEqual(self.run_script()[0], 0)
        cfg = json.loads((d / "pilot.config.json").read_text())
        self.assertEqual(cfg["adjacent_exposure_policy"], pilot.POLICY_NO_ADJACENT)
        for k in ("manifest", "people_leads", "same_photo_pairs", "dup_candidates", "detections_dir_manifest"):
            self.assertIn(k, cfg["inputs_sha256"])
        self.assertEqual(self.run_script("--freeze")[0], 0)
        frozen = (d / "pilot_v1_frozen.csv").read_bytes()
        self.assertEqual(frozen, (d / "pilot.csv").read_bytes())
        # a second plain run must not overwrite pilot.csv now that a frozen v1 exists
        rc, _, err = self.run_script()
        self.assertEqual(rc, 2)
        self.assertIn("frozen", err)
        before = {p.name: p.read_bytes() for p in d.glob("pilot*")}
        rc, out, _ = self.run_script("--check")
        self.assertEqual(rc, 0, out)
        # drift: a detection file changes
        (d / "det" / "0005.json").write_text(json.dumps({"faces": [{"score": 0.99}]}))
        rc, out, _ = self.run_script("--check")
        self.assertEqual(rc, 1)
        self.assertIn("detections_dir_manifest: CHANGED", out)
        # frozen file edited
        (d / "pilot_v1_frozen.csv").write_text(frozen.decode() + "ffff,s,r\n")
        rc, out, _ = self.run_script("--check")
        self.assertIn("MODIFIED after the freeze", out)
        # --check never writes
        after = {p.name: p.read_bytes() for p in d.glob("pilot*") if p.name != "pilot_v1_frozen.csv"}
        self.assertEqual({k: v for k, v in before.items() if k != "pilot_v1_frozen.csv"}, after)
        # freeze refuses to overwrite a different frozen file
        self.assertEqual(self.run_script("--freeze")[0], 2)


if __name__ == "__main__":
    unittest.main()
