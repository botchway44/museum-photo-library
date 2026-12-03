import contextlib
import hashlib
import io
import importlib.util
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import review_synth as S
from cv_experiments import linking as L
from cv_experiments import review_build as RB

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, script_path(name))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


BUILD = load_script("build_review_package")


def build(world, out, extra=()):
    with contextlib.redirect_stdout(io.StringIO()):
        return BUILD.main(world["args"] + ["--out", str(out), "--zip-dir", str(out) + "_zip"] + list(extra))


class TestBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.world = S.make_world(Path(cls.tmp.name) / "w")
        cls.src_hash = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in cls.world["imgdir"].glob("*.jpg")}
        cls.out = Path(cls.tmp.name) / "pkg"
        cls.summary = build(cls.world, cls.out)
        cls.data = json.loads((cls.out / "data.json").read_text())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_counts_and_controls_share(self):
        d = self.data
        n = len(d["pairs"])
        kinds = {k: sum(1 for p in d["pairs"] if p["prov"] == k) for k in RB.PAIR_KINDS}
        real = kinds["sug_unid"] + kinds["sug_ident"]
        ctrl = kinds["ctrl_low"] + kinds["ctrl_name"]
        self.assertEqual(real + ctrl, n)
        self.assertGreater(kinds["sug_unid"], 0)
        self.assertGreater(kinds["sug_ident"], 0)
        self.assertGreater(kinds["ctrl_low"], 0)
        self.assertGreater(kinds["ctrl_name"], 0)
        self.assertAlmostEqual(ctrl / n, 0.20, delta=0.04)
        self.assertEqual(len(d["labels"]), 2 * 0 + sum(1 for r in self.world["manifest"] if r["category"] == "identified" and r["name_lead"]))
        self.assertEqual(len(d["aliases"]), 3)
        self.assertEqual(self.summary["items"]["pairs"], n)

    def test_pairs_never_same_image_or_group_or_same_photo(self):
        rows = self.world["manifest"]
        dup_pairs = L.read_dup_pairs(self.world["root"] / "dupc.csv", self.world["root"] / "dupd.csv")
        sp = L.read_rows(self.world["root"] / "spp.csv")
        _, gp = L.same_photo_groups(sp)
        groups = L.build_image_groups(rows, dup_pairs, gp)
        for p in self.data["pairs"]:
            self.assertNotEqual(p["ia"], p["ib"])
            self.assertNotEqual(p["fa"], p["fb"])
            self.assertNotEqual(groups[p["ia"]], groups[p["ib"]], p)
            self.assertFalse({p["ia"], p["ib"]} == {self.world["spa"], self.world["spb"]})
        self.assertEqual(len({p["id"] for p in self.data["pairs"]}), len(self.data["pairs"]))
        # the planted bad suggestion (same photograph copies) must have been filtered out
        self.assertFalse(any({p["fa"], p["fb"]} == {self.world["spa"] + "_0", self.world["spb"] + "_0"} for p in self.data["pairs"]))

    def test_controls_have_the_claimed_property(self):
        lead = {r["image_id"]: r["name_lead"] for r in self.world["manifest"]}
        for p in self.data["pairs"]:
            if p["prov"] == "ctrl_name":
                self.assertTrue(lead[p["ia"]] and lead[p["ib"]] and lead[p["ia"]] != lead[p["ib"]])
            if p["prov"] == "ctrl_low":
                self.assertLessEqual(p["score"], 0.10 + 1e-6)

    def test_faces_big_enough_and_scores_match_embeddings(self):
        idx = {f: i for i, f in enumerate(self.world["face_ids"])}
        emb = self.world["emb"]
        for p in self.data["pairs"]:
            s = float(emb[idx[p["fa"]]] @ emb[idx[p["fb"]]])
            self.assertAlmostEqual(s, p["score"], places=3)

    def test_doubly_reviewed_fraction_exact(self):
        for k in ("pairs", "labels", "dups", "aliases"):
            n = len(self.data[k])
            self.assertEqual(sum(x["dbl"] for x in self.data[k]), round(0.25 * n), k)

    def test_ids_stable_and_unique(self):
        p = self.data["pairs"][0]
        self.assertEqual(p["id"], RB.pair_id(p["fb"], p["fa"]))
        for k in ("labels", "dups", "aliases"):
            ids = [x["id"] for x in self.data[k]]
            self.assertEqual(len(ids), len(set(ids)))

    def test_deterministic_rebuild_and_seed_sensitivity(self):
        out2 = Path(self.tmp.name) / "pkg2"
        build(self.world, out2)
        self.assertEqual((out2 / "data.json").read_text(), (self.out / "data.json").read_text())
        self.assertEqual((out2 / "data.js").read_text(), (self.out / "data.js").read_text())
        out3 = Path(self.tmp.name) / "pkg3"
        build(self.world, out3, ["--seed", "7"])
        self.assertNotEqual(json.loads((out3 / "data.json").read_text())["package_id"], self.data["package_id"])

    def test_queue_order_deterministic_per_reviewer_and_overlap(self):
        items = self.data["pairs"]
        a1 = [x["id"] for x in RB.queue_order(items, "Alice Smith")]
        a2 = [x["id"] for x in RB.queue_order(items, "  alice   SMITH")]
        b = [x["id"] for x in RB.queue_order(items, "Bob Jones")]
        self.assertEqual(a1, a2)
        self.assertNotEqual(a1, b)
        dbl = [x["id"] for x in items if x["dbl"]]
        self.assertEqual([i for i in a1 if i in set(dbl)], [i for i in b if i in set(dbl)])
        # every reviewer's first 60% of the queue contains most doubly reviewed pairs
        cut = int(0.6 * len(a1))
        for q in (a1, b):
            self.assertGreaterEqual(len(set(q[:cut]) & set(dbl)), int(0.4 * len(dbl)))
        # non-doubly reviewed pairs differ between reviewers at the start
        self.assertNotEqual([i for i in a1[:30] if i not in set(dbl)], [i for i in b[:30] if i not in set(dbl)])

    def test_controls_interleaved_not_clustered(self):
        order = RB.queue_order(self.data["pairs"], "Alice Smith")
        is_c = [x["prov"].startswith("ctrl") for x in order]
        half = len(order) // 2
        self.assertTrue(0 < sum(is_c[:half]) < sum(is_c), "controls appear in both halves of the queue")

    def test_package_files(self):
        out = self.out
        for f in ("index.html", "data.js", "data.json", "README_FOR_REVIEWERS.txt"):
            self.assertTrue((out / f).exists(), f)
        for im in self.data["images"]:
            self.assertTrue((out / "thumbs" / (im["id"] + ".jpg")).exists())
        for p in self.data["pairs"]:
            for f in (p["fa"], p["fb"]):
                self.assertTrue((out / "crops" / (f + ".jpg")).exists())
        html = (out / "index.html").read_text()
        self.assertIn("Private museum collection - do not share outside the team.", html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("/*__", html)
        readme = (out / "README_FOR_REVIEWERS.txt").read_text()
        for w in ("index.html", "Chrome", "Export my progress", "PRIVATE"):
            self.assertIn(w, readme)
        self.assertLess(len(readme.splitlines()), 90)
        # the version record is outside the zipped folder
        self.assertTrue((Path(str(out) + "_zip") / "review_package.config.json").exists())

    def test_thumb_sizes_and_crops(self):
        from PIL import Image
        big = {p["ia"] for p in self.data["pairs"]}
        iid = sorted(big)[0]
        with Image.open(self.out / "thumbs" / (iid + ".jpg")) as im:
            self.assertLessEqual(max(im.size), 800)
        f = self.data["pairs"][0]["fa"]
        with Image.open(self.out / "crops" / (f + ".jpg")) as im:
            self.assertEqual(im.size, (160, 160))

    def test_zip_contents_and_budget(self):
        zp = Path(self.summary["zip"])
        self.assertEqual(zp.name, "museum-review-20260101.zip")
        with zipfile.ZipFile(zp) as z:
            names = z.namelist()
            self.assertEqual(z.testzip(), None)
        self.assertIn("museum-review/index.html", names)
        self.assertIn("museum-review/README_FOR_REVIEWERS.txt", names)
        self.assertTrue(any(n.startswith("museum-review/crops/") for n in names))
        self.assertLess(zp.stat().st_size, 200 * 1e6)

    def test_source_images_untouched(self):
        now = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.world["imgdir"].glob("*.jpg")}
        self.assertEqual(now, self.src_hash)

    def test_dup_items(self):
        d = self.data["dups"]
        srcs = [x["src"].split(":")[0] for x in d]
        self.assertEqual(srcs.count("dup_candidate"), 1)  # the confirmed pair is already decided
        self.assertEqual(srcs.count("same_photo"), 1)
        self.assertEqual(srcs.count("adjacent_exposure"), 5)  # sampled to --n-adjacent

    def test_aliases_carry_photos(self):
        for a in self.data["aliases"]:
            self.assertLessEqual(len(a["ia"]), 4)
        self.assertTrue(any(a["ia"] and a["ib"] for a in self.data["aliases"]))

    def test_hash_contract_vectors(self):
        self.assertEqual(RB.hash32("hello"), 2290972270)
        self.assertEqual(RB.hash32("ünï|名前"), 1098447919)


if __name__ == "__main__":
    unittest.main()
