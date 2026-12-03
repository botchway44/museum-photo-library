"""Synthetic-data tests for cv_experiments/adapt.py and scripts/experiments/train_adapter.py / eval_adapter.py.
No real data is read."""
import contextlib
import csv
import io
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from cv_experiments import adapt as A
from cv_experiments import linking as L

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, script_path(name))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def letters(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = "abcdefghijklmnopqrstuvwxyz"[r] + s
    return s


def write_csv(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def make_world(root, n_people=40, imgs=3, dim=64, seed=0, n_nuis=6, extra_unlabelled=10):
    """Planted identities plus a shared nuisance subspace that whitening can remove. Writes the
    file set the scripts expect into root and returns useful ids."""
    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(n_people, dim))
    centers[:, :n_nuis] = 0
    manifest, index, embs = [], [], []
    persons = {}
    for p in range(n_people):
        name = "Zq%s Yx%s" % (letters(p), letters(p + 3))
        persons[p] = name
        for j in range(imgs):
            iid = "img%03d_%d" % (p, j)
            e = centers[p] * 1.0 + rng.normal(size=dim) * 0.5
            e[:n_nuis] = rng.normal(size=n_nuis) * 6.0  # big nuisance
            manifest.append([iid, "Identified/%04d %s (800x600).jpg" % (p * 10 + j, name), "[]", "identified", "", name, "0"])
            index.append((len(embs), iid + "_0", iid))
            embs.append(e)
    for u in range(extra_unlabelled):
        iid = "unl%03d" % u
        e = rng.normal(size=dim)
        e[:n_nuis] = rng.normal(size=n_nuis) * 6.0
        manifest.append([iid, "Unidentified/scan%d.jpg" % u, "[]", "unidentified", "", "", "0"])
        index.append((len(embs), iid + "_0", iid))
        embs.append(e)
    emb = np.array(embs, dtype=np.float32)
    emb /= np.linalg.norm(emb, axis=1, keepdims=True)
    write_csv(root / "manifest.csv", ["image_id", "path", "aliases", "category", "album", "name_lead", "name_lead_uncertain"], manifest)
    write_csv(root / "embeddings_index.csv", ["embedding_index", "face_id", "image_id"], index)
    np.save(root / "embeddings.npy", emb)
    write_csv(root / "same_photo_pairs.csv", ["image_a", "image_b", "kind"], [])
    write_csv(root / "pilot.csv", ["image_id", "stratum", "reason"], [["img001_0", "", ""]])
    write_csv(root / "blind.csv", ["image_id", "seed", "n"], [["img002_1", "0", "1"]])
    write_csv(root / "aliases_auto.csv", ["alias_key", "canonical_key", "note"], [])
    return persons


def argv_common(root):
    return ["--manifest", str(root / "manifest.csv"), "--embeddings", str(root / "embeddings.npy"), "--index", str(root / "embeddings_index.csv"),
            "--same-photo", str(root / "same_photo_pairs.csv"), "--dup-candidates", str(root / "none.csv"), "--dup-decisions", str(root / "none2.csv"),
            "--source-groups", str(root / "none3.csv"), "--alias-files", str(root / "aliases_auto.csv"),
            "--pilot", str(root / "pilot.csv"), "--blind", str(root / "blind.csv")]


def load(root, alias_files=None):
    return A.load_project(root / "manifest.csv", root / "embeddings.npy", root / "embeddings_index.csv", root / "same_photo_pairs.csv",
                          root / "none.csv", root / "none2.csv", root / "none3.csv", alias_files or [root / "aliases_auto.csv"],
                          root / "pilot.csv", root / "blind.csv")


class AdaptTests(unittest.TestCase):
    def setUp(self):
        so = contextlib.redirect_stdout(io.StringIO())
        so.__enter__()
        self.addCleanup(so.__exit__, None, None, None)
        se = contextlib.redirect_stderr(io.StringIO())
        se.__enter__()
        self.addCleanup(se.__exit__, None, None, None)
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.persons = make_world(self.root)

    def tearDown(self):
        self.td.cleanup()

    def test_split_disjoint_and_deterministic(self):
        proj = load(self.root)
        ctx = proj["ctx"]
        s1 = A.make_three_way_split(ctx["gallery"], ctx["units"], seed=3)
        s2 = A.make_three_way_split(ctx["gallery"], ctx["units"], seed=3)
        s3 = A.make_three_way_split(ctx["gallery"], ctx["units"], seed=4)
        self.assertEqual(s1, s2)
        self.assertNotEqual(s1, s3)
        allp = [p for k in ("train", "validation", "test") for p in s1[k]]
        self.assertEqual(len(allp), len(set(allp)))
        self.assertEqual(set(allp), {p for _, p in ctx["gallery"]})
        self.assertTrue(A.assert_three_way(s1, ctx["units"]))

    def test_leakage_controls(self):
        proj = load(self.root)
        ctx, fim = proj["ctx"], proj["face_images"]
        split = A.make_three_way_split(ctx["gallery"], ctx["units"], 0)
        # a same-photograph pair joins an unlabelled image to every held-out person's first image and to a train person's image
        held = sorted(set(split["validation"]) | set(split["test"]))
        held_img = next(im for im, p in ctx["image_labels"].items() if p == held[0])
        write_csv(self.root / "same_photo_pairs.csv", ["image_a", "image_b", "kind"], [[held_img, "unl000", "same_photo"]])
        proj = load(self.root)
        ctx = proj["ctx"]
        split = A.make_three_way_split(ctx["gallery"], ctx["units"], 0)
        held = set(split["validation"]) | set(split["test"])
        lab, pool, ex = A.training_sets(ctx, split, fim)
        A.assert_no_leakage(ctx, split, lab, pool, fim)
        lab_imgs = {fim[f] for f, _ in lab}
        pool_imgs = {fim[i] for i in pool}
        for im, p in ctx["image_labels"].items():
            if p in held:
                self.assertNotIn(im, lab_imgs | pool_imgs)
        if ctx["image_labels"].get(held_img) in held:
            self.assertNotIn("unl000", pool_imgs)  # same-photograph mate of a held-out image
        # pilot and blind images (and any same-photograph mate) are out of training
        self.assertNotIn("img001_0", lab_imgs | pool_imgs)
        self.assertNotIn("img002_1", lab_imgs | pool_imgs)
        # the checker itself fires on an injected violation
        bad = [(f, p) for f, p in ctx["gallery"] if p in held][:1]
        with self.assertRaises(AssertionError):
            A.assert_no_leakage(ctx, split, lab + bad, pool, fim)
        pil = [i for i, im in enumerate(fim) if im == "img001_0"]
        with self.assertRaises(AssertionError):
            A.assert_no_leakage(ctx, split, lab, pool + pil, fim)

    def test_pilot_group_mates_barred(self):
        write_csv(self.root / "same_photo_pairs.csv", ["image_a", "image_b", "kind"], [["img001_0", "img050_0", "same_photo"]])
        proj = load(self.root)
        ctx, fim = proj["ctx"], proj["face_images"]
        split = A.make_three_way_split(ctx["gallery"], ctx["units"], 0)
        lab, pool, _ = A.training_sets(ctx, split, fim)
        self.assertNotIn("img050_0", {fim[f] for f, _ in lab} | {fim[i] for i in pool})

    def test_alias_merges_not_used_for_labels(self):
        a, b = self.persons[0].lower(), self.persons[1].lower()
        write_csv(self.root / "aliases_auto.csv", ["alias_key", "canonical_key", "note"], [[a, b, "auto"]])
        proj = load(self.root)
        keys = {p for _, p in proj["ctx"]["gallery"]}
        self.assertIn(a, keys)
        self.assertIn(b, keys)  # not merged into one key
        # alias pairs only keep the two people in one unit (same side of the split)
        units = proj["ctx"]["units"]
        self.assertEqual(units[a], units[b])
        split = A.make_three_way_split(proj["ctx"]["gallery"], units, 0)
        side = {p: k for k in ("train", "validation", "test") for p in split[k]}
        self.assertEqual(side[a], side[b])

    def test_adapter_properties_and_determinism(self):
        proj = load(self.root)
        ctx, emb, fim = proj["ctx"], proj["emb"], proj["face_images"]
        split = A.make_three_way_split(ctx["gallery"], ctx["units"], 0)
        lab, pool, _ = A.training_sets(ctx, split, fim)
        grid = A.candidate_grid(small=True)
        b1, c1, rows1, bv1, _ = A.select_adapter(emb, ctx, split, lab, pool, grid)
        b2, c2, rows2, bv2, _ = A.select_adapter(emb, ctx, split, lab, pool, grid)
        self.assertEqual(c1, c2)
        self.assertTrue(np.array_equal(b1.W, b2.W))
        out = b1.transform(emb)
        self.assertEqual(out.shape[0], emb.shape[0])
        self.assertLessEqual(out.shape[1], 512)
        np.testing.assert_allclose(np.linalg.norm(out, axis=1), 1.0, atol=1e-5)
        p = self.root / "a.npz"
        b1.save(p)
        np.testing.assert_allclose(A.Adapter.load(p).transform(emb), out, atol=1e-6)
        # planted nuisance subspace: held-out pair AUC should not get worse
        test = set(split["test"])
        tg = [g for g in ctx["gallery"] if g[1] in test]
        e0 = A.eval_system(emb, tg, ctx["face_group"])
        e1 = A.eval_system(out, tg, ctx["face_group"])
        self.assertGreaterEqual(A.metrics(e1)["auc"], A.metrics(e0)["auc"] - 0.01)

    def test_metrics_and_bootstrap(self):
        score = np.array([0.9, 0.8, 0.3, 0.5, 0.1, 0.7])
        same = np.array([True, True, False, False, False, False])
        w = np.ones(6)
        r = A._wauc_tpr(score, same, w, w, (0.25,))
        self.assertAlmostEqual(r["auc"], 1.0)
        score2 = np.array([0.9, 0.2, 0.3, 0.5, 0.1, 0.7])
        r2 = A._wauc_tpr(score2, same, w, w, (0.25,))
        # same scores 0.9 (beats all 4) and 0.2 (beats 0.1 only): (4+1)/8
        self.assertAlmostEqual(r2["auc"], 5 / 8)
        proj = load(self.root)
        ctx = proj["ctx"]
        gal = ctx["gallery"]
        ev = A.eval_system(proj["emb"], gal, ctx["face_group"])
        r1 = A.paired_bootstrap(ev, ev, 50, 1)
        r2 = A.paired_bootstrap(ev, ev, 50, 1)
        self.assertEqual(r1["auc"]["diff_ci"], r2["auc"]["diff_ci"])
        self.assertEqual(r1["top1"]["diff"], 0.0)
        self.assertEqual(r1["top1"]["diff_ci"], (0.0, 0.0))
        rel = A.reliability(A.eval_system(proj["emb"], gal[:12], ctx["face_group"]))
        self.assertTrue(rel["insufficient"])

    def run_train(self, extra=()):
        tr = load_script("train_adapter")
        out = self.root / "adapter"
        rc = tr.main(argv_common(self.root) + ["--out-dir", str(out), "--split-out", str(self.root / "split.json"), "--small-grid", "--seed", "1"] + list(extra))
        return rc, out

    def test_train_eval_scripts_smoke_and_test_once(self):
        rc, out = self.run_train()
        self.assertEqual(rc, 0)
        self.assertTrue((out / "adapter.npz.config.json").exists())
        cfg = json.loads((out / "adapter.npz.config.json").read_text())
        self.assertEqual(cfg["label_source"], "filename leads, aliases NOT applied")
        ev = load_script("eval_adapter")
        base = argv_common(self.root) + ["--adapter", str(out / "adapter.npz"), "--split", str(self.root / "split.json"),
                                         "--report", str(self.root / "rep.md"), "--n-boot", "30"]
        self.assertEqual(ev.main(base), 0)
        text = (self.root / "rep.md").read_text()
        self.assertIn("WEAK labels", text)
        self.assertIn("dry run", text)
        self.assertIn("Held-out persons contributing queries", text)
        self.assertEqual(ev.main(base), 3)  # test split already used
        self.assertEqual(ev.main(base + ["--allow-retest"]), 0)
        self.assertIn("RETEST", (self.root / "rep.md").read_text())
        for name in self.persons.values():
            self.assertNotIn(name.lower(), text.lower())

    def test_train_deterministic_bytes(self):
        rc, out = self.run_train()
        a = (out / "adapter.npz.config.json").read_text()
        w1 = np.load(out / "adapter.npz")["W"]
        rc2, out2 = self.run_train()
        np.testing.assert_array_equal(w1, np.load(out2 / "adapter.npz")["W"])
        self.assertEqual(a, (out2 / "adapter.npz.config.json").read_text())

    def test_stage2_flag_not_implemented(self):
        tr = load_script("train_adapter")
        self.assertEqual(tr.main(["--stage2-augment"]), 2)

    def test_verified_mode(self):
        proj = load(self.root)
        fids = proj["face_ids"]
        cols = ["face_id", "image_id", "person_key", "status", "independent_status"]
        rows = []
        for p in range(30, 40):  # persons the verified set holds out
            for j in range(3):
                iid = "img%03d_%d" % (p, j)
                rows.append(["%s_0" % iid, iid, self.persons[p].lower(), "verified", "verified"])
        rows.append(["img010_0_0", "img010_0", "x", "single_reviewer", "unverified"])
        rows.append(["img011_0_0", "img011_0", "y", "verified", "single_reviewer"])
        rows.append(["handdrawn@reviewer_01", "img012_0", "z", "verified", "verified"])
        write_csv(self.root / "verified_faces.csv", cols, rows)
        gal, skipped, vimg, vper = A.read_verified_faces(self.root / "verified_faces.csv", fids)
        self.assertEqual(len(gal), 30)
        self.assertEqual(skipped, {"status_not_verified": 1, "not_model_independent": 1, "face_not_in_index": 1})
        ev = load_script("eval_adapter")
        # an adapter trained without --verified-labels is refused in verified mode
        rc, out = self.run_train()
        base = argv_common(self.root) + ["--adapter", str(out / "adapter.npz"), "--verified-labels", str(self.root / "verified_faces.csv"),
                                         "--report", str(self.root / "v.md"), "--n-boot", "20"]
        self.assertEqual(ev.main(base), 3)
        rc, out = self.run_train(["--verified-labels", str(self.root / "verified_faces.csv")])
        self.assertEqual(ev.main(base), 0)
        text = (self.root / "v.md").read_text()
        self.assertIn("VERIFIED", text)
        # verified images/people really were barred
        cfg = json.loads((out / "adapter.npz.config.json").read_text())
        self.assertTrue(cfg["verified_excluded"])
        split = json.loads((self.root / "split.json").read_text())
        ctx = proj["ctx"]
        lab, pool, _ = A.training_sets(ctx, split, proj["face_images"], vimg, vper)
        self.assertFalse({proj["face_images"][f] for f, _ in lab} & vimg)
        self.assertFalse({proj["face_images"][i] for i in pool} & vimg)


if __name__ == "__main__":
    unittest.main()
