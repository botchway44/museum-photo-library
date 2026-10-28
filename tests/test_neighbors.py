"""'Looks like' neighbours (neighbors.json): the pure builder on synthetic embeddings and the build script on the synthetic world.
Blind-subset faces must be neither a source nor a target; copies of the same photograph are never neighbours."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

import review_synth as S
from cv_experiments import review_build as RB
from test_review_build import BUILD


def tiny(n_img=8, per=2, seed=1, dim=16):
    rng = np.random.RandomState(seed)
    ids, imgs, groups, emb = [], [], [], []
    for i in range(n_img):
        for k in range(per):
            ids.append("im%02d_%d" % (i, k))
            imgs.append("im%02d" % i)
            groups.append("g%d" % (i // 2 if i < 2 else i))   # im00 and im01 are the same photograph (one group)
            v = rng.randn(dim)
            emb.append(v / np.linalg.norm(v))
    return ids, imgs, groups, np.array(emb, dtype=np.float32)


class TestBuildNeighbors(unittest.TestCase):
    def test_top_k_best_first_from_other_photographs_only(self):
        ids, imgs, groups, emb = tiny()
        out = RB.build_neighbors(ids, imgs, groups, emb, k=5)
        self.assertEqual(set(out), set(ids))
        idx = {f: i for i, f in enumerate(ids)}
        for f, lst in out.items():
            self.assertEqual(len(lst), 5)
            self.assertEqual([c for _, c in lst], sorted((c for _, c in lst), reverse=True))
            self.assertEqual(len({n for n, _ in lst}), 5)
            for n, c in lst:
                self.assertNotEqual(imgs[idx[n]], imgs[idx[f]], "never a face of the same photograph")
                self.assertNotEqual(groups[idx[n]], groups[idx[f]], "never a copy / near-duplicate group member")
                self.assertAlmostEqual(c, float(emb[idx[f]] @ emb[idx[n]]), places=3)
            # really the best five: nothing eligible scores higher than the fifth
            elig = [float(emb[idx[f]] @ emb[j]) for j in range(len(ids)) if groups[j] != groups[idx[f]]]
            self.assertAlmostEqual(lst[-1][1], sorted(elig, reverse=True)[4], places=3)

    def test_same_photograph_group_is_excluded(self):
        ids, imgs, groups, emb = tiny()
        emb = emb.copy()
        emb[ids.index("im01_0")] = emb[ids.index("im00_0")]        # a perfect copy in the same group
        out = RB.build_neighbors(ids, imgs, groups, emb, k=8)
        self.assertNotIn("im01_0", [n for n, _ in out["im00_0"]])
        self.assertNotIn("im00_0", [n for n, _ in out["im01_0"]])

    def test_blind_images_are_neither_source_nor_target(self):
        ids, imgs, groups, emb = tiny()
        blind = {"im03", "im05"}
        out = RB.build_neighbors(ids, imgs, groups, emb, k=8, blocked_images=blind)
        self.assertTrue(out)
        for f, lst in out.items():
            self.assertNotIn(f.rsplit("_", 1)[0], blind)
            for n, _ in lst:
                self.assertNotIn(n.rsplit("_", 1)[0], blind)
        self.assertNotIn("im03_0", json.dumps(out))

    def test_small_faces_are_left_out_and_result_is_deterministic(self):
        ids, imgs, groups, emb = tiny()
        width = [10.0 if i.startswith("im04") else 60.0 for i in ids]
        out = RB.build_neighbors(ids, imgs, groups, emb, width, k=8, min_face_px=40)
        self.assertNotIn("im04_0", out)
        self.assertNotIn("im04_1", json.dumps(out))
        self.assertEqual(out, RB.build_neighbors(ids, imgs, groups, emb, width, k=8, min_face_px=40))
        perm = list(reversed(range(len(ids))))
        again = RB.build_neighbors([ids[i] for i in perm], [imgs[i] for i in perm], [groups[i] for i in perm], emb[perm], [width[i] for i in perm], k=8, min_face_px=40)
        self.assertEqual(out, again, "input order does not matter")

    def test_ties_break_by_face_id_and_few_faces_are_fine(self):
        emb = np.array([[1, 0], [1, 0], [1, 0], [0, 1]], dtype=np.float32)
        out = RB.build_neighbors(["a_0", "b_0", "c_0", "d_0"], ["a", "b", "c", "d"], ["a", "b", "c", "d"], emb, k=2)
        self.assertEqual([n for n, _ in out["a_0"]], ["b_0", "c_0"])
        self.assertEqual(RB.build_neighbors(["a_0"], ["a"], ["a"], emb[:1]), {})
        self.assertEqual(RB.build_neighbors(["a_0", "b_0"], ["a", "b"], ["g", "g"], emb[:2]), {}, "everything is the same photograph")

    def test_section_has_ids_and_cosines_only(self):
        ids, imgs, groups, emb = tiny()
        sec = RB.neighbors_section(RB.build_neighbors(ids, imgs, groups, emb, k=3), 3, 0)
        self.assertEqual(sorted(sec), ["faces", "format", "k", "min_face_px"])
        for lst in sec["faces"].values():
            for n, c in lst:
                self.assertIsInstance(n, str)
                self.assertIsInstance(c, float)
        self.assertEqual(RB.neighbors_bytes(sec), RB.neighbors_bytes(json.loads(json.dumps(sec))))


class TestBuildScriptNeighbors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.t = Path(cls.tmp.name)
        cls.world = S.make_world(cls.t / "w")
        w = cls.world
        cls.blind = sorted(w["un"][:3]) + [w["multi"]]          # four images of the synthetic collection play the blind subset
        (cls.t / "blind.csv").write_text("image_id\n" + "\n".join(cls.blind) + "\n")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_build(self, extra, name):
        out = self.t / name
        zdir = self.t / (name + "_zip")
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            BUILD.main(self.world["args"] + ["--zip-dir", str(zdir), "--date", "20261101", "--exclude-images", str(self.t / "blind.csv"),
                                             "--blind-file", str(self.t / "blind.csv")] + list(extra) + ["--out", str(out)])
        return out, zdir, json.loads(buf.getvalue())

    def test_neighbors_file_blind_exclusion_and_new_names(self):
        out, zdir, summ = self.run_build(["--neighbors"], "nb")
        nb = json.loads((out / "neighbors.json").read_text())
        self.assertEqual((nb["format"], nb["k"]), ("museum-neighbors-v1", 8))
        self.assertTrue(nb["faces"])
        w = self.world
        blind = set(self.blind)
        copies = {w["spa"], w["spb"]}
        for f, lst in nb["faces"].items():
            src = f.rsplit("_", 1)[0]
            self.assertNotIn(src, blind)
            self.assertLessEqual(len(lst), 8)
            for n, c in lst:
                tgt = n.rsplit("_", 1)[0]
                self.assertNotIn(tgt, blind)
                self.assertNotEqual(tgt, src)
                self.assertTrue(-1 <= c <= 1)
            if src in copies:
                self.assertFalse({n.rsplit("_", 1)[0] for n, _ in lst} & copies, "same-photograph copies are not each other's neighbours")
        text = (out / "neighbors.json").read_text()
        for b in blind:
            self.assertNotIn(b, text)
        # new names, nothing written under the normal package names
        self.assertTrue((zdir / "museum-review-nb-20261101.zip").is_file())
        self.assertTrue((zdir / "review_package_nb_20261101.config.json").is_file())
        self.assertFalse((zdir / "review_package.config.json").exists() or (zdir / "museum-review-20261101.zip").exists())
        self.assertEqual(summ["neighbors"]["source_faces"], len(nb["faces"]))
        self.assertEqual(summ["neighbors"]["links"], sum(len(v) for v in nb["faces"].values()))
        import zipfile
        with zipfile.ZipFile(zdir / "museum-review-nb-20261101.zip") as z:
            self.assertIn("museum-review/neighbors.json", z.namelist())

    def test_default_build_has_no_neighbors_and_keeps_its_id(self):
        out, zdir, summ = self.run_build([], "plain")
        self.assertFalse((out / "neighbors.json").exists())
        self.assertIsNone(summ["neighbors"])
        nb_out, _, nb_summ = self.run_build(["--neighbors"], "nb2")
        self.assertNotEqual(summ["package_id"], nb_summ["package_id"], "the neighbours are part of the package id")
        a, b = json.loads((out / "data.json").read_text()), json.loads((nb_out / "data.json").read_text())
        a.pop("package_id"); b.pop("package_id")
        self.assertEqual(a, b, "data.json is otherwise identical: the offline page is unchanged")

    def test_small_and_neighbors_names_and_no_overwrite(self):
        out, zdir, summ = self.run_build(["--small-first-ask", "--neighbors"], "snb")
        self.assertTrue((zdir / "museum-review-small-nb-20261101.zip").is_file())
        self.assertTrue((zdir / "review_package_small_nb_20261101.config.json").is_file())
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            self.run_build(["--small-first-ask", "--neighbors"], "snb")
        self.assertIn("refusing to overwrite", err.getvalue())

    def test_deterministic(self):
        a, _, sa = self.run_build(["--neighbors"], "d1")
        b, _, sb = self.run_build(["--neighbors"], "d2")
        self.assertEqual((a / "neighbors.json").read_bytes(), (b / "neighbors.json").read_bytes())
        self.assertEqual(sa["package_id"], sb["package_id"])


if __name__ == "__main__":
    unittest.main()
