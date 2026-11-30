"""Small first package: the selection rule (pure, synthetic pairs) and the build script's --pairs-limit / --small-first-ask (synthetic world)."""
import contextlib
import io
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

import review_synth as S
from cv_experiments import review_build as RB
from test_review_build import BUILD

CUT = 0.277


def synth_pairs(n_sug=200, n_low=30, n_name=20):
    out = []
    for k in range(n_sug):
        out.append(dict(id="S%04d" % k, fa="i%03d_0" % k, fb="j%03d_0" % k, ia="i%03d" % k, ib="j%03d" % k, prov="sug_unid" if k % 3 else "sug_ident",
                        rank=1, score=round(0.10 + 0.5 * k / n_sug, 4), bin="x", sn=0, dbl=0))
    for k in range(n_low):
        out.append(dict(id="L%04d" % k, fa="l%03d_0" % k, fb="m%03d_0" % k, ia="l%03d" % k, ib="m%03d" % k, prov="ctrl_low", rank=0, score=round(-0.05 + k / 400, 4), bin="x", sn=0, dbl=0))
    for k in range(n_name):
        out.append(dict(id="N%04d" % k, fa="n%03d_0" % k, fb="o%03d_0" % k, ia="n%03d" % k, ib="o%03d" % k, prov="ctrl_name", rank=0, score=round(0.05 + k / 200, 4), bin="x", sn=0, dbl=0))
    return out


class TestSelectSmallPairs(unittest.TestCase):
    def setUp(self):
        self.pairs = synth_pairs()
        self.sel, self.rep = RB.select_small_pairs(self.pairs, 50, CUT, 0)

    def test_size_anchors_and_the_rest_near_the_cutoff(self):
        self.assertEqual(len(self.sel), 50)
        pos = [p for p in self.sel if p["prov"].startswith("sug") and p["score"] >= CUT + 0.10]
        neg = [p for p in self.sel if p["prov"].startswith("ctrl")]
        unc = [p for p in self.sel if p["prov"].startswith("sug") and p["score"] < CUT + 0.10]
        self.assertEqual((len(pos), len(neg), len(unc)), (10, 10, 30))
        self.assertTrue(all(abs(p["score"] - CUT) <= 0.10 for p in unc), "uncertain pairs lie near the cutoff")
        self.assertEqual((self.rep["anchors_positive"], self.rep["anchors_negative"], self.rep["uncertain"]), (10, 10, 30))
        self.assertEqual(self.rep["selected"], 50)
        self.assertIn("anchors", self.rep["rule"])

    def test_review_order_most_informative_first_with_anchors_spread(self):
        self.assertEqual([p["pri"] for p in self.sel], list(range(1, 51)))
        dist = [abs(p["score"] - CUT) for p in self.sel if p["prov"].startswith("sug") and p["score"] < CUT + 0.10]
        self.assertEqual(dist, sorted(dist), "uncertain pairs are listed nearest the cutoff first")
        self.assertFalse(self.sel[0]["prov"].startswith("ctrl"))
        n_anchor_first20 = self.rep["anchor_slots_in_first_20"]
        self.assertTrue(6 <= n_anchor_first20 <= 10, n_anchor_first20)   # the shared core of 20 holds both kinds of anchor
        kinds = {("pos" if p["score"] >= CUT + 0.10 and p["prov"].startswith("sug") else "neg") for p in self.sel[:20] if p["prov"].startswith("ctrl") or p["score"] >= CUT + 0.10}
        self.assertEqual(kinds, {"pos", "neg"})

    def test_deterministic_and_seed_changes_the_anchors(self):
        again, _ = RB.select_small_pairs(list(reversed(self.pairs)), 50, CUT, 0)
        self.assertEqual([p["id"] for p in again], [p["id"] for p in self.sel])
        other, _ = RB.select_small_pairs(self.pairs, 50, CUT, 1)
        self.assertNotEqual([p["id"] for p in other], [p["id"] for p in self.sel])

    def test_photograph_cap(self):
        use = Counter(i for p in self.sel for i in (p["ia"], p["ib"]))
        self.assertLessEqual(max(use.values()), RB.SMALL_IMAGE_CAP)

    def test_never_blind_or_same_photograph(self):
        blind = {p["ia"] for p in self.pairs[100:120]}
        same = {p["id"] for p in self.pairs[60:100]}
        sel, rep = RB.select_small_pairs(self.pairs, 50, CUT, 0, blocked_images=blind, same_group=lambda p: p["id"] in same)
        ids = {p["id"] for p in sel}
        self.assertFalse(ids & same)
        self.assertFalse({p["ia"] for p in sel} & blind or {p["ib"] for p in sel} & blind)
        self.assertEqual(len(sel), 50)
        self.assertGreater(rep["excluded_blind_or_same_photograph"], 0)

    def test_short_pools_report_instead_of_inventing(self):
        pairs = [p for p in self.pairs if p["prov"] != "ctrl_low"][:60]
        sel, rep = RB.select_small_pairs(pairs, 50, CUT, 0)
        self.assertLessEqual(len(sel), 50)
        self.assertEqual(rep["anchors_negative"], sum(1 for p in sel if p["prov"] == "ctrl_name"))
        tiny, _ = RB.select_small_pairs(self.pairs[:5], 50, CUT, 0)
        self.assertLessEqual(len(tiny), 5)

    def test_random_strategy_and_unknown_strategy(self):
        r, rep = RB.select_small_pairs(self.pairs, 40, CUT, 3, strategy="random")
        self.assertEqual((len(r), rep["anchors_positive"]), (40, 0))
        self.assertEqual([p["id"] for p in r], [p["id"] for p in RB.select_small_pairs(self.pairs, 40, CUT, 3, strategy="random")[0]])
        with self.assertRaises(ValueError):
            RB.select_small_pairs(self.pairs, 40, CUT, 3, strategy="best")

    def test_other_tasks_samples(self):
        items = [dict(id="X%03d" % k, kind="single" if k % 2 else "group", unc=0, nf=k % 3, src="dup_candidate:a" if k % 3 == 0 else "same_photo:c1") for k in range(60)]
        sel, rep = RB.select_small_items(items, 10, 0, "label", prefer=lambda x: 0 if (x["kind"] == "single" and x["nf"] == 1) else 1)
        self.assertEqual((len(sel), rep["selected"]), (10, 10))
        self.assertEqual([x["id"] for x in sel], sorted(x["id"] for x in sel))
        self.assertTrue(all(x["kind"] == "single" and x["nf"] == 1 for x in sel), "easiest items first")
        mix, _ = RB.select_small_items(items, 10, 0, "dup", family=lambda x: x["src"].split(":")[0])
        self.assertEqual(Counter(x["src"].split(":")[0] for x in mix), Counter({"dup_candidate": 5, "same_photo": 5}))
        self.assertEqual(sel, RB.select_small_items(list(reversed(items)), 10, 0, "label", prefer=lambda x: 0 if (x["kind"] == "single" and x["nf"] == 1) else 1)[0])
        ids = ["g%02d" % k for k in range(30)]
        g = RB.select_small_ids(ids, 7, 0, "groups")
        self.assertEqual((len(g), g == sorted(g), g == RB.select_small_ids(ids, 7, 0, "groups")), (7, True, True))


class TestBuildScriptSmall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.world = S.make_world(Path(cls.tmp.name) / "w")
        cls.t = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_build(self, extra, name="pkg"):
        out = self.t / name
        zdir = self.t / (name + "_zip")
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            BUILD.main(self.world["args"] + ["--zip-dir", str(zdir), "--date", "20261101"] + list(extra) + ["--out", str(out)])
        return out, zdir, json.loads(buf.getvalue())

    def test_default_build_writes_no_file_name_items(self):
        """Owner decision: a file-name name is written on purpose by the museum, so no 'Is the name right?' item is built from it."""
        out = self.t / "nofn"
        args = [a for a in self.world["args"] if a != "--legacy-filename-labels"]
        with contextlib.redirect_stdout(io.StringIO()):
            BUILD.main(args + ["--zip-dir", str(self.t / "nofn_zip"), "--date", "20261103", "--out", str(out)])
        self.assertEqual(json.loads((out / "data.json").read_text())["labels"], [])

    def test_default_build_is_unchanged_and_small_build_uses_new_names(self):
        full, fz, fsum = self.run_build([], "full")
        self.assertFalse(fsum["small"])
        self.assertTrue((fz / "museum-review-20261101.zip").is_file() and (fz / "review_package.config.json").is_file())
        n_pairs = len(json.loads((full / "data.json").read_text())["pairs"])
        out, zdir, summ = self.run_build(["--pairs-limit", "12", "--labels-limit", "3", "--dups-limit", "2", "--aliases-limit", "2", "--seed", "0"], "small")
        data = json.loads((out / "data.json").read_text())
        self.assertTrue(summ["small"])
        self.assertLessEqual(len(data["pairs"]), 12)
        self.assertLess(len(data["pairs"]), n_pairs)
        self.assertEqual([len(data["labels"]), len(data["dups"]) <= 2, len(data["aliases"])], [3, True, 2])
        self.assertEqual([p["pri"] for p in data["pairs"]], list(range(1, len(data["pairs"]) + 1)))
        self.assertTrue((zdir / "museum-review-small-20261101.zip").is_file())
        self.assertTrue((zdir / "review_package_small_20261101.config.json").is_file())
        self.assertFalse((zdir / "museum-review-20261101.zip").exists(), "a small build does not touch the normal package name")
        self.assertFalse((zdir / "review_package.config.json").exists())
        cfg = json.loads((zdir / "review_package_small_20261101.config.json").read_text())
        sel = cfg["summary"]["selection"]
        self.assertEqual(sel["pairs"]["strategy"], "informative")
        self.assertIn("rule", sel["pairs"])
        self.assertEqual(sel["labels"]["selected"], 3)
        self.assertEqual(cfg["summary"]["minutes_if_all_items_at_25s"]["labels"], round(3 * 25 / 60, 1))
        self.assertNotIn("selection", json.dumps(data), "the rule lives in the config, not in what reviewers receive")
        # shown nowhere to reviewers: no anchor flags in the items
        self.assertFalse(any(k in p for p in data["pairs"] for k in ("anchor", "selection")))

    def test_small_build_is_deterministic_and_never_overwrites(self):
        a, _, sa = self.run_build(["--pairs-limit", "10"], "det1")
        b, _, sb = self.run_build(["--pairs-limit", "10"], "det2")
        self.assertEqual((a / "data.json").read_text(), (b / "data.json").read_text())
        self.assertEqual(sa["package_id"], sb["package_id"])
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            self.run_build(["--pairs-limit", "10"], "det1")      # same out, zip and config names already exist
        self.assertIn("refusing to overwrite", err.getvalue())

    def test_a_clash_on_the_zip_name_alone_stops_before_anything_is_built(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            zdir = self.t / "z3"
            zdir.mkdir()
            (zdir / "museum-review-small-20261102.zip").write_bytes(b"x")
            BUILD.main(self.world["args"] + ["--zip-dir", str(zdir), "--date", "20261102", "--out", str(self.t / "o3"), "--pairs-limit", "5"])
        self.assertFalse((self.t / "o3").exists())


if __name__ == "__main__":
    unittest.main()
