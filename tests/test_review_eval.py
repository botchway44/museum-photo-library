import contextlib
import csv
import importlib.util
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

import numpy as np

import review_synth as S
from review_exports import rec, write_csv_export
from cv_experiments import review_eval as RE
from cv_experiments import review_merge as RM

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent
EDGES = [0.20, 0.25, 0.30, 0.40]


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, script_path(name))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def read(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def meta(pid, prov, rank, bin_):
    return dict(id=pid, prov=prov, rank=rank, bin=bin_, score=0.3)


def near(t, a, b, tol=0.001):
    t.assertAlmostEqual(a, b, delta=tol)


class TestHandComputed(unittest.TestCase):
    def setUp(self):
        self.meta = {}
        self.dec = []

        def add(n, prov, rank, bin_, same, diff, reviewer="R"):
            for i in range(same + diff):
                pid = "%s_%s_%d_%d" % (prov, bin_, rank, i)
                self.meta[pid] = meta(pid, prov, rank, bin_)
                self.dec.append(rec(reviewer, "pair", pid, "same" if i < same else "different"))
        add(1, "sug_unid", 1, "0.30-0.40", 8, 2)       # 8/10
        add(1, "sug_unid", 2, "<0.20", 2, 8)           # 2/10
        add(1, "ctrl_low", 0, "<0.20", 0, 10)          # 0/10 false accepts
        add(1, "ctrl_name", 0, "<0.20", 1, 9)          # 1/10 false accepts
        self.dec += [rec("R", "pair", "sug_unid_0.30-0.40_1_0x", "same")]  # unknown pair id: ignored
        # excluded: can't tell, skip, details opened
        pid = "sug_unid_0.30-0.40_1_0"
        self.dec += [rec("Q", "pair", pid, "cant_tell"), rec("Q", "pair", pid, "skip"), rec("P", "pair", pid, "same", details_used="1")]
        self.j = RE.pair_judgments(self.dec, self.meta)

    def test_excluded_judgments(self):
        self.assertEqual(len(self.j), 40)

    def test_precision_by_bin_rank_and_wilson(self):
        t = RE.precision_tables(self.j, EDGES)
        o = t["overall"]
        self.assertEqual((o["k"], o["n"]), (10, 20))
        near(self, o["lo"], 0.299)
        near(self, o["hi"], 0.701)
        hi, lo = t["by_bin"]["0.30-0.40"], t["by_bin"]["<0.20"]
        self.assertEqual((hi["k"], hi["n"], hi["p"]), (8, 10, 0.8))
        near(self, hi["lo"], 0.490)
        near(self, hi["hi"], 0.943)
        self.assertEqual((lo["k"], lo["n"]), (2, 10))
        near(self, lo["lo"], 0.057)
        near(self, lo["hi"], 0.510)
        self.assertEqual(t["by_bin"]["0.25-0.30"]["n"], 0)
        self.assertEqual([(r, v["k"], v["n"]) for r, v in sorted(t["by_rank"].items())], [(1, 8, 10), (2, 2, 10)])
        self.assertEqual(t["by_prov"]["sug_unid"]["n"], 20)
        self.assertEqual(t["by_prov"]["sug_ident"]["n"], 0)

    def test_control_false_accept(self):
        c = RE.control_false_accept(self.j)
        self.assertEqual((c["ctrl_low"]["k"], c["ctrl_low"]["n"]), (0, 10))
        near(self, c["ctrl_low"]["hi"], 0.278)
        self.assertEqual((c["ctrl_name"]["k"], c["ctrl_name"]["n"]), (1, 10))
        near(self, c["ctrl_name"]["lo"], 0.018)
        near(self, c["ctrl_name"]["hi"], 0.404)
        self.assertEqual((c["all_controls"]["k"], c["all_controls"]["n"]), (1, 20))

    def test_label_error_rate(self):
        d = [rec("A", "label", "i%d" % i, "wrong" if i < 3 else "correct", extra="single") for i in range(20)]
        d += [rec("A", "label", "g%d" % i, "correct", extra="group") for i in range(5)]
        d += [rec("A", "label", "u1", "unsure", extra="single"), rec("A", "label", "s1", "skip"), rec("B", "label", "i0", "wrong", extra="single", details_used="1")]
        e = RE.label_error(d)
        self.assertEqual((e["all"]["k"], e["all"]["n"]), (3, 25))
        self.assertEqual((e["single_lead"]["k"], e["single_lead"]["n"]), (3, 20))
        near(self, e["single_lead"]["lo"], 0.052)
        near(self, e["single_lead"]["hi"], 0.360)
        self.assertEqual(e["n_unsure"], 1)

    def test_pair_level_uses_only_agreeing_pairs(self):
        recs = []
        for i in range(4):
            pid = "q%d" % i
            self.meta[pid] = meta(pid, "sug_ident", 1, "0.20-0.25")
            recs += [rec("A", "pair", pid, "same" if i < 3 else "different"), rec("B", "pair", pid, "same" if i < 3 else "same")]
        pl = RE.pair_level(RM.consensus(recs), self.meta)
        self.assertEqual((pl["suggestions"]["k"], pl["suggestions"]["n"]), (3, 3))  # the disagreeing pair is not used

    def test_recognition_unsupported_then_supported(self):
        rng = np.random.RandomState(1)

        def world(n_people):
            ids, imgs, emb, ver = [], [], [], []
            for p in range(n_people):
                c = rng.randn(16)
                c /= np.linalg.norm(c)
                for k in range(2):
                    f = "p%d_%d_0" % (p, k)
                    v = c + 0.05 * rng.randn(16)
                    ids.append(f)
                    imgs.append("p%d_%d" % (p, k))
                    emb.append(v / np.linalg.norm(v))
                    ver.append(dict(face_id=f, person_key="person%d" % p))
            return ids, imgs, np.array(emb, dtype=np.float32), ver
        ids, imgs, emb, ver = world(19)
        r = RE.recognition(emb, ids, imgs, imgs, ver, 5, 20)
        self.assertFalse(r["supported"])
        self.assertEqual((r["n_verified_people"], r["n_people_2plus_photos"]), (19, 19))
        self.assertNotIn("top1", r)
        ids, imgs, emb, ver = world(25)
        r = RE.recognition(emb, ids, imgs, imgs, ver, 5, 20)
        self.assertTrue(r["supported"])
        self.assertEqual((r["top1"]["k"], r["top1"]["n"]), (50, 50))
        # same photograph groups remove the only other photograph: people with one distinct photo are excluded
        grp = [i.rsplit("_", 1)[0].split("_")[0] for i in imgs]  # both photos of a person share a group
        r2 = RE.recognition(emb, ids, imgs, grp, ver, 5, 20)
        self.assertFalse(r2["supported"])
        self.assertEqual(r2["n_people_2plus_photos"], 0)

    def test_report_text_claims_and_no_names(self):
        t = RE.precision_tables(self.j, EDGES)
        rec_ = dict(n_verified_faces=0, n_verified_people=0, n_people_2plus_photos=0, supported=False, min_people=20)
        md = RE.render_report(t, RE.control_false_accept(self.j), RE.pair_level([], self.meta), RE.label_error([]), rec_,
                              {"reviewers": 3}, ["pair: x"], EDGES)
        self.assertIn("SAMPLE", md)
        self.assertIn("not ground truth", md)
        self.assertIn("Unsupported", md)
        self.assertIn("8/10 = 0.800 [0.490, 0.943]", md)
        self.assertNotIn("/Users", md)


class TestPipelineSimulation(unittest.TestCase):
    """Three synthetic reviewers with planted behaviour over a synthetic package; full merge + eval via the scripts."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        cls.world = S.make_world(t / "w")
        cls.build = load_script("build_review_package")
        with contextlib.redirect_stdout(io.StringIO()):
            cls.build.main(cls.world["args"] + ["--out", str(t / "pkg"), "--zip-dir", str(t / "z"), "--n-unid-top", "30", "--n-ident-top", "15"])
        cls.data = json.loads((t / "pkg" / "data.json").read_text())
        cls.inp = t / "in"
        cls.inp.mkdir()
        cls.priv = t / "priv"
        cls.priv.mkdir()
        pof = cls.world["pof"]
        cls.truth = {}
        for p in cls.data["pairs"]:
            a, b = pof[p["fa"]], pof[p["fb"]]
            cls.truth[p["id"]] = "same" if (a is not None and a == b) else "different"
        pairs = sorted(p["id"] for p in cls.data["pairs"])
        cls.flipB = {pid for i, pid in enumerate(pairs) if i % 10 == 0}
        cls.flipC = {pid for i, pid in enumerate(pairs) if i % 10 == 5}

        def ans(pid, flips):
            t_ = cls.truth[pid]
            return ("different" if t_ == "same" else "same") if pid in flips else t_
        pmap = {p["id"]: p for p in cls.data["pairs"]}
        labels = cls.data["labels"]
        cls.wrong_item = [x for x in labels if x["kind"] == "single" and x["nf"] == 1][0]
        for who, flips in (("Alice A", set()), ("Bob B", cls.flipB), ("Cara C", cls.flipC)):
            recs = [rec(who, "pair", pid, ans(pid, flips), ref_a=pmap[pid]["fa"], ref_b=pmap[pid]["fb"], package_id=cls.data["package_id"]) for pid in pairs]
            for x in labels:
                im = next(i for i in cls.data["images"] if i["id"] == x["id"])
                face = im["faces"][0]["id"] if im["faces"] else ""
                if x["id"] == cls.wrong_item["id"]:
                    recs.append(rec(who, "label", x["id"], "wrong", face_id=face, corrected_name="Zed Replacement", extra=x["kind"], ref_a=x["id"], ref_b=x["key"]))
                elif x["nf"] == 1:
                    recs.append(rec(who, "label", x["id"], "correct", face_id=face, extra=x["kind"], ref_a=x["id"], ref_b=x["key"]))
            write_csv_export(cls.inp / (who.split()[0] + ".csv"), recs)
        cls.merge = load_script("merge_reviews")
        cls.evals = load_script("eval_reviews")
        cls.buf = io.StringIO()
        with contextlib.redirect_stdout(cls.buf):
            cls.rep = cls.merge.main(["--in-dir", str(cls.inp), "--out-dir", str(cls.priv)])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_agreement_matches_planted_flips(self):
        ag = {(r["reviewer_a"][0], r["reviewer_b"][0]): r for r in self.rep["agreement"] if r["task"] == "pair"}
        n = len(self.data["pairs"])
        fb, fc = len(self.flipB), len(self.flipC)
        self.assertEqual(ag[("A", "B")]["n_agree"], n - fb)
        self.assertEqual(ag[("A", "C")]["n_agree"], n - fc)
        self.assertEqual(ag[("B", "C")]["n_agree"], n - fb - fc)  # flip sets are disjoint
        # kappa recomputed independently from the planted answers
        pairs = sorted(self.truth)

        def kappa(x, y):
            po = sum(a == b for a, b in zip(x, y)) / len(x)
            pe = sum((x.count(c) / len(x)) * (y.count(c) / len(y)) for c in ("same", "different"))
            return (po - pe) / (1 - pe)
        a = [self.truth[p] for p in pairs]
        b = [("different" if self.truth[p] == "same" else "same") if p in self.flipB else self.truth[p] for p in pairs]
        near(self, ag[("A", "B")]["kappa"], kappa(a, b), 0.001)
        self.assertIn("kappa", self.buf.getvalue())

    def test_verified_identities_from_unanimous_labels(self):
        ver = read(self.priv / "verified_identities.csv")
        got = {r["face_id"]: r for r in ver}
        self.assertTrue(len(got) > 20)
        w = self.wrong_item
        im = next(i for i in self.data["images"] if i["id"] == w["id"])
        self.assertEqual(got[im["faces"][0]["id"]]["source"], "reviewer corrected")
        self.assertEqual(got[im["faces"][0]["id"]]["person_key"], "zed replacement")
        self.assertEqual({r["n_reviewers"] for r in ver}, {"3"})
        self.assertTrue(all(r["source"] in ("filename+reviewer confirmed", "reviewer corrected") for r in ver))

    def test_eval_report_hand_checked(self):
        out = Path(self.tmp.name) / "review_feedback.md"
        args = ["--decisions", str(self.priv / "review_decisions.csv"), "--consensus", str(self.priv / "review_consensus.csv"),
                "--verified", str(self.priv / "verified_identities.csv"), "--agreement", str(self.priv / "review_agreement.csv"),
                "--package-data", str(Path(self.tmp.name) / "pkg" / "data.json"), "--manifest", str(self.world["root"] / "manifest.csv"),
                "--embeddings", str(self.world["root"] / "emb.npy"), "--index", str(self.world["root"] / "emb_index.csv"),
                "--dup-candidates", str(self.world["root"] / "dupc.csv"), "--dup-decisions", str(self.world["root"] / "dupd.csv"),
                "--same-photo", str(self.world["root"] / "spp.csv"), "--same-photo-confirmed", str(self.priv / "same_photo_confirmed.csv"),
                "--out", str(out)]
        with contextlib.redirect_stdout(io.StringIO()):
            md = self.evals.main(args)
        self.assertEqual(md, out.read_text())
        # independent recomputation of suggestion precision from the planted answers (3 reviewers x every pair)
        k = n = 0
        for who, flips in (("A", set()), ("B", self.flipB), ("C", self.flipC)):
            for p in self.data["pairs"]:
                if not p["prov"].startswith("sug"):
                    continue
                a = self.truth[p["id"]]
                a = ("different" if a == "same" else "same") if p["id"] in flips else a
                n += 1
                k += a == "same"
        self.assertIn("%d/%d = " % (k, n), md)
        ctrl = [p for p in self.data["pairs"] if p["prov"].startswith("ctrl")]
        kc = sum(1 for who, flips in (("A", set()), ("B", self.flipB), ("C", self.flipC)) for p in ctrl
                 if ((self.truth[p["id"]] == "same") != (p["id"] in flips)))
        self.assertIn("all controls | %d/%d" % (kc, 3 * len(ctrl)), md)
        self.assertIn("Unsupported", md)       # only 12 verified people with 2+ photographs (< 20)
        self.assertIn("SAMPLE", md)
        for name in self.world["names"].values():
            self.assertNotIn(name, md)
        self.assertNotIn(self.tmp.name, md)
        self.assertIsNone(re.search(r"[0-9a-f]{16}", md))   # no image ids
        # label error: planted 1 wrong label judged by all 3 reviewers
        nlab = sum(1 for x in self.data["labels"] if x["nf"] == 1)
        self.assertIn("3/%d = " % (3 * nlab), md)

    def test_recognition_supported_with_lower_threshold(self):
        args = ["--decisions", str(self.priv / "review_decisions.csv"), "--consensus", str(self.priv / "review_consensus.csv"),
                "--verified", str(self.priv / "verified_identities.csv"), "--agreement", str(self.priv / "review_agreement.csv"),
                "--package-data", str(Path(self.tmp.name) / "pkg" / "data.json"), "--manifest", str(self.world["root"] / "manifest.csv"),
                "--embeddings", str(self.world["root"] / "emb.npy"), "--index", str(self.world["root"] / "emb_index.csv"),
                "--dup-candidates", str(self.world["root"] / "dupc.csv"), "--dup-decisions", str(self.world["root"] / "dupd.csv"),
                "--same-photo", str(self.world["root"] / "spp.csv"), "--same-photo-confirmed", str(self.priv / "same_photo_confirmed.csv"),
                "--min-people", "5", "--out", str(Path(self.tmp.name) / "fb2.md")]
        with contextlib.redirect_stdout(io.StringIO()):
            md = self.evals.main(args)
        self.assertIn("| top-1 |", md)
        self.assertIn("| top-5 |", md)
        self.assertNotIn("Unsupported", md)

    def test_eval_with_no_decisions_is_graceful(self):
        t = Path(self.tmp.name)
        empty = t / "empty.csv"
        empty.write_text("task,item_id,decision\n")
        with contextlib.redirect_stdout(io.StringIO()):
            md = self.evals.main(["--decisions", str(empty), "--consensus", str(empty), "--verified", str(t / "nope.csv"),
                                  "--agreement", str(t / "nope2.csv"), "--package-data", str(t / "pkg" / "data.json"), "--out", str(t / "e.md")])
        self.assertIn("n/a (0 judgments)", md)
        self.assertIn("Unsupported", md)


if __name__ == "__main__":
    unittest.main()
