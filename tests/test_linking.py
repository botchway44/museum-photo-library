import csv
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from cv_experiments import linking as L
from cv_experiments.people import Lead, normalize_lead
import importlib.util
import sys

ROOT = Path(__file__).resolve().parent.parent


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / (name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def unit(v):
    v = np.asarray(v, dtype=np.float32)
    return v / np.linalg.norm(v)


def make_world(n_people=6, imgs_per=3, dim=64, noise=0.15, seed=0):
    """Planted identities: person p has imgs_per single-face identified images, plus
    unrelated unidentified faces. Returns manifest rows, face arrays, leads."""
    rng = np.random.default_rng(seed)
    centers = [unit(rng.normal(size=dim)) for _ in range(n_people)]
    rows, face_ids, face_images, embs, truth = [], [], [], [], []
    for p in range(n_people):
        for j in range(imgs_per):
            iid = "p%d_%d" % (p, j)
            rows.append(dict(image_id=iid, path="Identified/%d_%d unique%d%d.jpg" % (p, j, p, j),
                             aliases="[]", category="identified", name_lead="Person%s Name%s" % ("ABCDEFGH"[p], "ABCDEFGH"[p]),
                             name_lead_uncertain="0", width="100", height="100"))
            face_ids.append(iid + "_0"); face_images.append(iid)
            embs.append(unit(centers[p] + noise * unit(rng.normal(size=dim)))); truth.append(p)
    for u in range(8):
        iid = "u%d" % u
        rows.append(dict(image_id=iid, path="Unid/zz%d.jpg" % u, aliases="[]", category="unidentified",
                         name_lead="", name_lead_uncertain="1", width="100", height="100"))
        face_ids.append(iid + "_0"); face_images.append(iid)
        embs.append(unit(rng.normal(size=dim))); truth.append(-1)
    return rows, face_ids, face_images, np.stack(embs), truth


def leads_for(rows):
    return {r["image_id"]: normalize_lead(r["name_lead"]) for r in rows if r["category"] == "identified"}


class TestExclusions(unittest.TestCase):
    def test_same_image_and_group_excluded(self):
        e = np.stack([unit([1, 0, 0]), unit([1, 0.01, 0]), unit([1, 0.02, 0]), unit([0, 1, 0])])
        # faces 0,1 same image (A); face 2 in image B (dup of A); face 3 image C. Gallery: 1->P, 2->P, 3->Q
        fg = ["g1", "g1", "g1", "g2"]
        sug = L.suggest(e, fg, [(1, "P"), (2, "P"), (3, "Q")], k=5, queries=[0])
        self.assertEqual([s[0] for s in sug[0]], ["Q"])  # P entirely excluded via group

    def test_not_excluded_without_group(self):
        e = np.stack([unit([1, 0, 0]), unit([1, 0.01, 0]), unit([0, 1, 0])])
        sug = L.suggest(e, ["a", "b", "c"], [(1, "P"), (2, "Q")], k=5, queries=[0])
        self.assertEqual(sug[0][0][0], "P")
        self.assertEqual(sug[0][0][2], 1)

    def test_groups_from_dups_stems_sources(self):
        rows = [dict(image_id=i, path=p, aliases="[]") for i, p in
                [("a", "X/1094 Lizzie Bourne (1024x683).jpg"), ("b", "Y/1094 Lizzie Bourne (800x600).jpg"),
                 ("c", "Z/other.jpg"), ("d", "Z/another.jpg"), ("e", "Z/third.jpg"), ("f", "Z/12.jpg"), ("g", "Z/12.png")]]
        g = L.build_image_groups(rows, dup_pairs=[("c", "d")], group_pairs=[("d", "e")])
        self.assertEqual(g["a"], g["b"])
        self.assertEqual(g["c"], g["d"]); self.assertEqual(g["d"], g["e"])
        self.assertNotEqual(g["a"], g["c"])
        self.assertNotEqual(g["f"], g["g"])  # purely numeric stems are too generic

    def test_optional_files_missing_and_rejects(self):
        self.assertEqual(L.read_dup_pairs("/nonexistent.csv"), [])
        self.assertEqual(L.read_source_groups("/nonexistent.csv"), [])
        with tempfile.TemporaryDirectory() as t:
            c, d = Path(t) / "c.csv", Path(t) / "d.csv"
            c.write_text("image_id_a,image_id_b\na,b\nc,d\n")
            d.write_text("image_id_a,image_id_b,decision\na,b,reject\nc,d,confirm\n")
            self.assertEqual(L.read_dup_pairs(c, d), [("c", "d")])
            s = Path(t) / "s.csv"
            s.write_text("image_id,source_group\na,1\nb,1\nc,2\n")
            self.assertEqual(L.read_source_groups(s), [("a", "b")])


class TestAggregation(unittest.TestCase):
    def test_max_per_person_distinct(self):
        e = np.stack([unit([1, 0]), unit([1, 0.1]), unit([1, 0.2]), unit([1, 0.3]), unit([0.2, 1])])
        gal = [(1, "P"), (2, "P"), (3, "P"), (4, "Q")]
        sug = L.suggest(e, list("abcde"), gal, k=5, queries=[0])[0]
        self.assertEqual([s[0] for s in sug], ["P", "Q"])  # distinct, not 3x P
        self.assertEqual(sug[0][2], 1)  # supporting = max-similarity face
        self.assertAlmostEqual(sug[0][1], float(e[0] @ e[1]), places=5)

    def test_gallery_multi_face_not_assigned(self):
        ids = ["i1_0", "i2_0", "i2_1", "i3_0"]
        imgs = ["i1", "i2", "i2", "i3"]
        leads = {"i1": Lead("a b", "A B", "single"), "i2": Lead("c d", "C D", "single"),
                 "i3": Lead("group:x", "X", "group")}
        gal, il = L.build_gallery(ids, imgs, leads)
        self.assertEqual(gal, [(0, "a b")])
        self.assertEqual(il, {"i2": "c d"})  # image-level lead only, no face labelled


class TestGraph(unittest.TestCase):
    EDGES = {("a", "b"): 0.9, ("b", "c"): 0.8, ("c", "d"): 0.7, ("d", "e"): 0.3}

    def test_components_min_score(self):
        nodes = list("abcdefg")
        self.assertEqual(L.component_sizes(L.components(self.EDGES, nodes, 0.0))[:2], [5, 1])
        self.assertEqual(L.component_sizes(L.components(self.EDGES, nodes, 0.75))[:2], [3, 1])
        c = L.components(self.EDGES, nodes, 0.75)
        self.assertEqual(c["a"], c["c"]); self.assertNotEqual(c["a"], c["d"])

    def test_hop_limit_and_min_score(self):
        h1 = L.neighbourhood(self.EDGES, "a", 1)
        self.assertEqual(set(h1), {"b"})
        h2 = L.neighbourhood(self.EDGES, "a", 2)
        self.assertEqual(set(h2), {"b", "c"})
        self.assertEqual(h2["c"][0], 2); self.assertEqual(h2["c"][2], "b")
        self.assertEqual(set(L.neighbourhood(self.EDGES, "a", 5, min_score=0.75)), {"b", "c"})

    def test_face_links_threshold_and_images(self):
        e = np.stack([unit([1, 0]), unit([1, 0.01]), unit([1, 0.02]), unit([0, 1])])
        imgs = ["A", "A", "B", "C"]
        grp = ["A", "A", "B", "C"]
        links = L.face_links(e, imgs, grp, 0.9)
        pairs = {(a, b) for a, b, _, _ in links}
        self.assertEqual(pairs, {(0, 2), (1, 2)})  # same-image pair 0-1 excluded
        self.assertEqual(L.face_links(e, imgs, grp, 0.9999999), [])
        # same group dropped by default
        self.assertEqual(L.face_links(e, imgs, ["A", "A", "A", "C"], 0.9), [])
        kept = L.face_links(e, imgs, ["A", "A", "A", "C"], 0.9, keep_same_group=True)
        self.assertTrue(all(n == "same_group" for *_, n in kept))
        edges = L.image_edges(links, imgs)
        self.assertEqual(set(edges), {("A", "B")})

    def test_wilson(self):
        lo, hi = L.wilson(8, 10)
        self.assertTrue(lo < 0.8 < hi)
        self.assertTrue(np.isnan(L.wilson(0, 0)[0]))


class TestEndToEnd(unittest.TestCase):
    def test_planted_recovered_unrelated_not(self):
        rows, fids, fimgs, emb, truth = make_world()
        res = L.run_link_pipeline(emb, fids, fimgs, rows, leads_for(rows), threshold=0.6, k=5)
        self.assertEqual(len(res["gallery"]), 18)
        pk = {i: normalize_lead(r["name_lead"]).person_key for i, r in enumerate(rows) if r["category"] == "identified"}
        for q, t in enumerate(truth):
            s = res["suggestions"][q]
            if t >= 0:
                self.assertEqual(s[0][0], pk[q], "planted identity recovered at rank 1")
                self.assertEqual(truth[s[0][2]], t)
                self.assertNotEqual(fimgs[s[0][2]], fimgs[q])
                self.assertEqual(len({x[0] for x in s}), len(s))
        # unrelated random faces: low scores, not linked
        for q, t in enumerate(truth):
            if t < 0:
                self.assertLess(res["suggestions"][q][0][1], 0.6)
        for a, b, c, _ in res["links"]:
            self.assertEqual(truth[a], truth[b])
            self.assertGreaterEqual(truth[a], 0)
        comp = L.components(res["edges"], [r["image_id"] for r in rows], 0.6)
        multi = [s for s in L.component_sizes(comp) if s > 1]
        self.assertEqual(multi, [3] * 6)

    def test_weak_eval(self):
        rows, fids, fimgs, emb, truth = make_world()
        res = L.run_link_pipeline(emb, fids, fimgs, rows, leads_for(rows), threshold=0.6)
        labels = {im: l.person_key for im, l in leads_for(rows).items()}
        ev = L.evaluate_weak(emb, fimgs, res["face_group"], res["gallery"], labels, k=5, far=0.01)
        self.assertEqual(ev["loo"]["n_queries"], 18)
        self.assertEqual(ev["loo"]["top1"], 18)
        self.assertEqual(ev["loo"]["n_people"], 6)
        self.assertEqual(ev["hide_single"]["n_queries"], 18)
        self.assertEqual(ev["hide_single"]["topk"], 18)
        self.assertEqual(ev["hide_multi"]["n_queries"], 0)
        self.assertGreater(ev["pairs"]["same_mean"], ev["pairs"]["diff_mean"] + 0.5)
        self.assertGreater(ev["threshold"]["tar"], 0.99)

    def test_hide_the_lead_with_multi_face_image(self):
        rows, fids, fimgs, emb, truth = make_world()
        # add a second face (noise) to the first image of person 0 -> multi-face, leaves gallery
        rng = np.random.default_rng(5)
        fids = fids + ["p0_0_1"]; fimgs = fimgs + ["p0_0"]
        emb = np.vstack([emb, unit(rng.normal(size=emb.shape[1]))[None]])
        res = L.run_link_pipeline(emb, fids, fimgs, rows, leads_for(rows), threshold=0.6)
        self.assertEqual(len(res["gallery"]), 17)  # p0_0 dropped from gallery
        self.assertEqual(res["image_level"], {"p0_0": "persona namea"})
        labels = {im: l.person_key for im, l in leads_for(rows).items()}
        ev = L.evaluate_weak(emb, fimgs, res["face_group"], res["gallery"], labels)
        self.assertEqual(ev["hide_multi"]["n_queries"], 1)
        self.assertEqual(ev["hide_multi"]["top1"], 1)  # recovered via the real face


class TestScripts(unittest.TestCase):
    def test_build_and_render_synthetic(self):
        rows, fids, fimgs, emb, truth = make_world()
        for r in rows:
            r.setdefault("sha256", r["image_id"]); r.setdefault("album", ""); r.setdefault("format", "JPEG"); r.setdefault("frames", "1")
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            keys = list(rows[0].keys())
            with open(t / "manifest.csv", "w", newline="") as f:
                w = csv.DictWriter(f, keys); w.writeheader(); w.writerows(rows)
            np.save(t / "emb.npy", emb)
            with open(t / "idx.csv", "w", newline="") as f:
                w = csv.writer(f); w.writerow(["embedding_index", "face_id", "image_id"])
                for i, (a, b) in enumerate(zip(fids, fimgs)):
                    w.writerow([i, a, b])
            (t / "det").mkdir()
            for r in rows:
                fs = [dict(face_id=f, box=[10, 10, 30, 30], score=0.9, landmarks=[], embedding_index=i)
                      for i, (f, im) in enumerate(zip(fids, fimgs)) if im == r["image_id"]]
                (t / "det" / (r["image_id"] + ".json")).write_text(json.dumps(dict(image_id=r["image_id"], faces=fs)))
            bl = load_script("build_links")
            bl.main(["--manifest", str(t / "manifest.csv"), "--embeddings", str(t / "emb.npy"), "--index", str(t / "idx.csv"),
                     "--dup-candidates", str(t / "none.csv"), "--source-groups", str(t / "none2.csv"),
                     "--out-dir", str(t / "out"), "--report", str(t / "rep.md"), "--hist", str(t / "h.png"),
                     "--threshold", "0.6"])
            for f in ["face_suggestions.csv", "face_links.csv", "link_edges.csv", "link_components.csv", "face_links.config.json"]:
                self.assertTrue((t / "out" / f).exists(), f)
            sug = L.read_rows(t / "out" / "face_suggestions.csv")
            self.assertEqual(set(sug[0]), {"face_id", "rank", "person_key", "score", "supporting_face_id", "supporting_image_id"})
            rep = (t / "rep.md").read_text()
            self.assertIn("WEAK", rep); self.assertNotIn("persona", rep.lower())
            self.assertTrue((t / "h.png").exists())
            # people file for the viewer
            with open(t / "people.csv", "w", newline="") as f:
                w = csv.writer(f); w.writerow(["person_key", "display_name", "kind", "image_ids"])
                w.writerow(["persona namea", "Persona Namea", "single", "[]"])
            rl = load_script("render_links")
            rl.main(["--manifest", str(t / "manifest.csv"), "--detections", str(t / "det"),
                     "--suggestions", str(t / "out/face_suggestions.csv"), "--edges", str(t / "out/link_edges.csv"),
                     "--people", str(t / "people.csv"), "--out", str(t / "view"), "--root", str(t), "--skip-thumbs",
                     "--min-score", "0.6"])
            html = (t / "view" / "index.html").read_text()
            self.assertIn("suggestion, not confirmed", html)
            blob = html.split("const DATA=")[1].split(";\nconst byId")[0]
            data = json.loads(blob)
            im = [i for i in data["images"] if i["id"] == "p0_0"][0]
            self.assertEqual(len(im["faces"]), 1)
            self.assertTrue(im["faces"][0]["sug"][0]["name"])
            self.assertEqual({c["img"] for c in im["chain"]}, {"p0_1", "p0_2"})
            self.assertTrue(any(i["cat"] == "unidentified" for i in data["images"]))


if __name__ == "__main__":
    unittest.main()
