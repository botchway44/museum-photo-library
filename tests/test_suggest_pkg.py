"""Builder side of the 'looks like' suggestions and the groups set (task A5): cv_experiments/suggest_pkg.py, scripts/pipeline/build_groups_set.py and
the package builder, on the synthetic world of tests/review_synth.py. No real data."""
import contextlib
import csv
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

import review_synth as S
from cv_experiments import annotate, linking as L, people as P, suggest_pkg as SP

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, script_path(name))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class TestPieces(unittest.TestCase):
    def test_control_draw_is_deterministic_and_uniform(self):
        a = [SP.control_draw(0, "pg", "f%d" % i) for i in range(2000)]
        self.assertEqual(a, [SP.control_draw(0, "pg", "f%d" % i) for i in range(2000)])
        self.assertNotEqual(a[:20], [SP.control_draw(1, "pg", "f%d" % i) for i in range(20)])      # seed matters
        self.assertNotEqual(a[:20], [SP.control_draw(0, "pg2", "f%d" % i) for i in range(20)])     # package matters
        self.assertTrue(all(0 <= v < 1 for v in a))
        self.assertAlmostEqual(sum(1 for v in a if v < 0.15) / 2000, 0.15, delta=0.03)

    def test_band_of(self):
        e = [0.2, 0.3, 0.4, 0.6]
        self.assertEqual([SP.band_of(v, e) for v in (-0.1, 0.19, 0.2, 0.29, 0.3, 0.55, 0.6, 0.99, None)],
                         ["<0.20", "<0.20", "0.20-0.30", "0.20-0.30", "0.30-0.40", "0.40-0.60", ">=0.60", ">=0.60", ""])

    def test_select_groups_rule(self):
        class Lead:
            def __init__(self, kind):
                self.kind = kind
        leads = {"a": Lead("single"), "b": Lead("group"), "c": Lead("surname_only"), "d": Lead("uncertain"), "e": Lead("none"), "f": Lead("single"),
                 "g": Lead("single"), "h": Lead("single")}
        nf = {"a": 2, "b": 3, "c": 2, "d": 5, "e": 4, "f": 1, "g": 2, "h": 2}
        cat = {i: "album" for i in leads}
        cat["h"] = "unidentified"
        out = SP.select_groups(leads, nf, pilot_ids=["g"], category_of=cat)
        self.assertEqual(out, ["a", "b", "c", "d"])  # not none-kind, not one face, not in the pilot, not unidentified

    def _pool(self):
        # 6 persons at known similarity to the query: person p has score 0.9 - 0.15 p
        return [("p%d" % p, round(0.9 - 0.15 * p, 4), "sup%d_0" % p) for p in range(6)]

    def test_weak_candidate_rules(self):
        plist = self._pool()                                  # scores .9 .75 .6 .45 .3 .15 ; 20th percentile = .3
        names = {k: k.upper() for k, _, _ in plist}
        w = SP._pick_weak(plist, own_keys=set(), already=set(), names=names, seed=0, page_id="pg", face_id="f0")
        self.assertEqual(w["k"], "p5")                        # only p5 (.15) is below the cut
        self.assertEqual(w, SP._pick_weak(plist, set(), set(), names, 0, "pg", "f0"))
        self.assertIsNone(SP._pick_weak(plist, own_keys={"p5"}, already=set(), names=names, seed=0, page_id="pg", face_id="f0"))   # same person per the leads
        self.assertIsNone(SP._pick_weak(plist, set(), {"p5"}, names, 0, "pg", "f0"))                                                  # already among the candidates
        self.assertIsNone(SP._pick_weak([], set(), set(), names, 0, "pg", "f0"))
        big = [("q%d" % i, i / 100.0, "s%d_0" % i) for i in range(100)]
        nm = {k: k for k, _, _ in big}
        picks = {SP._pick_weak(big, set(), set(), nm, 0, "pg", "face%d" % i)["k"] for i in range(30)}
        self.assertTrue(all(int(k[1:]) < 20 for k in picks))
        self.assertGreater(len(picks), 3)                      # spread over the weak persons, not always the same one

    def test_build_suggest_rules(self):
        faces = {"i1_0": "i1", "i2_0": "i2", "i2_1": "i2", "b1_0": "b1"}
        names = {"k1": "K One", "k2": "K Two", "k3": "K Three", "k4": "K Four", "k5": "K Five", "kw": "K Weak", "kf": "K File"}
        rows = []
        for f in faces:
            for rk, (k, img) in enumerate([("k1", "s1"), ("k2", "s2"), ("k3", "bX"), ("k4", "s4"), ("k5", "s5")], 1):
                rows.append(dict(face_id=f, rank=str(rk), person_key=k, score="%.4f" % (0.9 - rk / 10), supporting_face_id=img + "_0", supporting_image_id=img))
        blind = {"b1", "bX"}
        one = [("kw", -0.2, "supw_0")] + [("k%d" % i, 0.1 * i, "s%d_0" % i) for i in range(1, 6)]   # kw is the only person below the 20th percentile
        pool = {0: one, 1: one, 2: one, 3: one}
        fidx = {"i1_0": 0, "i2_0": 1, "i2_1": 2, "b1_0": 3}
        sec, crops = SP.build_suggest(faces, rows, names, {"i1": {"kx"}, "i2": {"kx"}}, {"i1": "kf", "i2": "kf"}, blind, pool, fidx, 0, "pg", control_frac=0.0,
                                      caption_names={("i1", ""): "Cap Name", ("i2", "i2_1"): "Cap Two", ("i2", "i2_0"): "Cap Three"},
                                      captions={"i1_0": {"key": "i1_cap0", "link": "linked", "cls": "typed_label"},
                                                "i2_1": {"key": "i2_cap0", "link": "ambiguous", "cls": "typed_label"},
                                                "i2_0": {"key": "i2_cap1", "link": "linked", "cls": "unlabelled"}})
        # candidates: top 3 distinct persons, never a reference from a blind-subset image (k3's only supporter is blind)
        self.assertEqual([c["k"] for c in sec["faces"]["i1_0"]["c"]], ["k1", "k2", "k4"])
        self.assertEqual(sec["controls"], [])
        # the museum's file-name name (one clean lead) is offered on EVERY face of the photograph: with several faces the reviewer taps the face it belongs to
        self.assertEqual((sec["faces"]["i1_0"]["file"], sec["faces"]["i2_0"]["file"]), ("kf", "kf"))
        # caption hook: empty face id applies to a single-face image only. A name is kept only with a caption crop whose link is linked/group:
        # i2_1 is ambiguous (crop, no name), i2_0 has a crop but its name comes with a link we do not doubt (kept: the CSV only lists typed captions)
        self.assertEqual((sec["faces"]["i1_0"]["caption_name"], sec["faces"]["i2_1"]["caption_name"], sec["faces"]["i2_0"]["caption_name"]), ("Cap Name", "", "Cap Three"))
        self.assertEqual({f: (e.get("cap"), e.get("cap_link")) for f, e in sec["faces"].items() if e.get("cap")},
                         {"i1_0": ("i1_cap0", "linked"), "i2_1": ("i2_cap0", "ambiguous"), "i2_0": ("i2_cap1", "linked")})
        self.assertNotIn("cap", sec["faces"]["b1_0"])
        # a caption name without a caption crop is never delivered; a crop alone (handwriting) makes an entry even without candidates
        sec2, _ = SP.build_suggest({"i1_0": "i1"}, [], names, {}, {}, blind, {}, {"i1_0": 0}, 0, "pg", control_frac=0.0,
                                   caption_names={("i1", ""): "Cap Name"})
        self.assertEqual(sec2["faces"], {})
        sec3, _ = SP.build_suggest({"i1_0": "i1"}, [], names, {}, {}, blind, {}, {"i1_0": 0}, 0, "pg", control_frac=0.0,
                                   captions={"i1_0": {"key": "i1_cap0", "link": "linked", "cls": "unlabelled"}})
        self.assertEqual(sec3["faces"], {"i1_0": {"c": [], "file": "", "caption_name": "", "cap": "i1_cap0", "cap_link": "linked", "cap_cls": "unlabelled"}})
        self.assertEqual(SP.section_stats(sec3)["caption_crops"], 1)
        self.assertTrue(all(c.rsplit("_", 1)[0] not in blind for c in crops))
        # every control face has the weak candidate first, never the same key twice
        sec1, _ = SP.build_suggest(faces, rows, names, {"i1": {"kx"}}, {}, blind, pool, fidx, 0, "pg", control_frac=1.0)
        self.assertEqual(sorted(sec1["controls"]), sorted(sec1["faces"]))
        for fid, e in sec1["faces"].items():
            self.assertEqual(e["c"][0]["k"], "kw")
            self.assertEqual(len({c["k"] for c in e["c"]}), len(e["c"]))
        # deterministic
        sec2, _ = SP.build_suggest(faces, rows, names, {"i1": {"kx"}}, {}, blind, pool, fidx, 0, "pg", control_frac=1.0)
        self.assertEqual(SP.dumps(sec1), SP.dumps(sec2))
        self.assertEqual(SP.section_stats(sec1)["controls"], 4)

    def test_weak_pool_never_uses_blind_images_as_references(self):
        rng = np.random.RandomState(0)
        emb = L.l2norm(rng.randn(8, 16))
        fids = ["a_0", "b_0", "c_0", "d_0", "q_0", "q_1", "e_0", "f_0"]
        fimg = ["a", "b", "c", "d", "q", "q", "e", "f"]
        gallery = [(0, "ka"), (1, "kb"), (2, "kc"), (3, "kd"), (6, "ke")]
        pool = SP.weak_pool(emb, fids, fimg, fimg, gallery, [4, 5], blind_ids={"c", "e"})
        for q in (4, 5):
            keys = {k for k, _, _ in pool[q]}
            self.assertEqual(keys, {"ka", "kb", "kd"})        # kc and ke only had faces in blind images
            self.assertTrue(all(sup.split("_")[0] not in ("c", "e") for _, _, sup in pool[q]))


class TestBuilderIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        cls.t = t
        cls.world = S.make_world(t / "w")
        w = cls.world
        man = w["manifest"]
        ident1 = [r for r in man if r["category"] == "identified" and r["name_lead"] and int(r["width"]) == 240 and r["image_id"] not in (w["multi"], w["group"])]
        cls.pilot = [r["image_id"] for r in ident1[:8]]
        cls.blind = sorted(cls.pilot[:2])
        cls.groups = sorted([w["multi"], w["group"]])
        (t / "pilot.csv").write_text("image_id,stratum,reason\n" + "".join("%s,s,r\n" % i for i in cls.pilot))
        (t / "blind.csv").write_text("image_id,seed,n\n" + "".join("%s,0,2\n" % i for i in cls.blind))
        (t / "groups.csv").write_text("image_id,category,lead_kind,n_faces\n" + "".join("%s,identified,single,2\n" % i for i in cls.groups))
        (t / "policy.md").write_text("# Policy\n\n## One-line reminder\n\nTight box.\n", encoding="utf-8")
        (t / "disp").mkdir()
        for i in cls.pilot + cls.groups:
            Image.new("RGB", (120, 90), (10, 20, 30)).save(t / "disp" / (i + ".jpg"), "JPEG")
        cls.extra = ["--caption-leads", str(t / "no_caption_leads.csv"), "--pilot", str(t / "pilot.csv"), "--blind-file", str(t / "blind.csv"), "--exclude-images", str(t / "blind.csv"),
                     "--annotate-images", str(t / "disp"), "--policy", str(t / "policy.md"), "--leads", str(t / "no_leads.csv"),
                     "--groups", str(t / "groups.csv"), "--caption-names", str(t / "no_captions.csv"), "--annotate"]
        cls.build_mod = load_script("build_review_package")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def build(self, name, extra=()):
        out = self.t / name
        with contextlib.redirect_stdout(io.StringIO()):
            summary = self.build_mod.main(self.world["args"] + ["--out", str(out), "--zip-dir", str(out) + "_zip", "--no-zip"] + self.extra + list(extra))
        return out, summary

    def section(self, out):
        return json.loads((out / "annotate" / "annotate.json").read_text())

    def test_groups_set_and_suggestions_in_the_section(self):
        out, summary = self.build("a", ["--suggest-control-frac", "0.5"])
        sec = self.section(out)
        sets = {i["id"]: i["set"] for i in sec["images"]}
        self.assertEqual([i for i in sets if sets[i] == "pilot"], self.pilot)  # pilot order, untouched
        self.assertEqual(sorted(i for i in sets if sets[i] == "groups"), self.groups)
        self.assertFalse(any(i["blind"] for i in sec["images"] if i["set"] == "groups"))
        det_dir = self.world["root"] / "det"
        self.assertEqual(sec["detections_fingerprint"], annotate.fingerprint_from_detection_dir(det_dir, self.pilot))      # pilot fingerprint = pilot only
        self.assertEqual(sec["groups_fingerprint"], annotate.fingerprint_from_detection_dir(det_dir, self.groups))
        self.assertEqual(sec["page_id"], annotate.page_id(self.pilot))
        self.assertEqual(summary["annotate"]["sets"], {"pilot": len(self.pilot), "groups": 2})
        sg = sec["suggest"]
        model_faces = {f["id"] for i in sec["images"] for f in i["faces"]}
        self.assertTrue(set(sg["faces"]) <= model_faces)
        # no reference crop of a blind-subset image; every reference crop is a file of the package
        for e in sg["faces"].values():
            self.assertLessEqual(len(e["c"]), 3)
            for c in e["c"]:
                self.assertNotIn(c["crop"].rsplit("_", 1)[0], self.blind)
                self.assertTrue((out / "crops" / (c["crop"] + ".jpg")).is_file(), c)
        self.assertTrue(sg["controls"], "50% control fraction on this world must produce controls")
        lead_key = {im: ld.person_key for im, ld in P.build_people_leads(self.world["manifest"])[1].items()}
        for fid in sg["controls"]:
            first = sg["faces"][fid]["c"][0]
            self.assertNotEqual(first["k"], lead_key.get(fid.rsplit("_", 1)[0]))  # the weak candidate is not the person the file name says
            self.assertEqual(len({c["k"] for c in sg["faces"][fid]["c"]}), len(sg["faces"][fid]["c"]))
        # filename suggestions: images with a clean single lead (any number of faces: the reviewer taps the face), and only those
        for fid, e in sg["faces"].items():
            if e["file"]:
                im = next(i for i in sec["images"] if i["id"] == fid.rsplit("_", 1)[0])
                self.assertEqual(e["file"], lead_key.get(im["id"]))
        # caption hook exists and is empty (no caption leads in this world)
        self.assertTrue(all(e["caption_name"] == "" and "cap" not in e for e in sg["faces"].values()))
        self.assertFalse((out / "annotate" / "captions").exists())
        # the offline page and data.json never carry any of it
        for name in ("data.js", "data.json", "index.html"):
            self.assertNotIn("museum-suggest-v1", (out / name).read_text())

    def test_deterministic_and_seed_changes_controls(self):
        a, _ = self.build("d1", ["--suggest-control-frac", "0.5"])
        b, _ = self.build("d2", ["--suggest-control-frac", "0.5"])
        self.assertEqual((a / "annotate" / "annotate.json").read_bytes(), (b / "annotate" / "annotate.json").read_bytes())
        c, _ = self.build("d3", ["--suggest-control-frac", "0.5", "--seed", "7"])
        self.assertNotEqual(self.section(a)["suggest"]["controls"], self.section(c)["suggest"]["controls"])
        n, s = self.build("d4", ["--no-suggest"])
        self.assertNotIn("suggest", self.section(n))
        self.assertIsNone(s["annotate"]["suggestions"])

    def _caption_world(self):
        """Caption leads for three faces of annotate images: a typed caption (name in the hook CSV), a handwritten one (crop only) and an
        ambiguous typed one (crop, never a name). Written with the columns of data/private/caption_leads.csv."""
        sec0 = self.section(self.build("c0")[0])
        pilot_faces = sorted(f for f, e in sec0["suggest"]["faces"].items() if f.rsplit("_", 1)[0] in self.pilot[2:])
        f_typed, f_hand, f_amb = pilot_faces[0], pilot_faces[1], pilot_faces[2]
        base = dict(caption_text="Cora Caption", parsed_name="Cora Caption", aliases="[]", notes="", kind="single", ocr_confidence="1.0", link_confidence="0.9",
                    bbox="[10.0, 150.0, 120.0, 20.0]", link_status="linked", block_id="b0", category="identified", album="", label_rect="1", text_class="typed_label")
        rows = [dict(base, image_id=f_typed.rsplit("_", 1)[0], face_id=f_typed),
                dict(base, image_id=f_hand.rsplit("_", 1)[0], face_id=f_hand, text_class="unlabelled", caption_text="Hand Written", parsed_name="Hand Written"),
                dict(base, image_id=f_amb.rsplit("_", 1)[0], face_id=f_amb, link_status="ambiguous", block_id="b2")]
        cols = list(base) + ["image_id", "face_id"]
        with open(self.t / "caption_leads.csv", "w", newline="") as f:
            w = csv.DictWriter(f, cols)
            w.writeheader()
            w.writerows(rows)
        with contextlib.redirect_stdout(io.StringIO()):
            names = load_script("build_caption_names").main(["--leads", str(self.t / "caption_leads.csv"), "--out", str(self.t / "caps.csv")])
        return f_typed, f_hand, f_amb, names

    def test_caption_names_and_crops(self):
        f_typed, f_hand, f_amb, names = self._caption_world()
        self.assertEqual([(r["face_id"], r["source"]) for r in names], [(f_typed, "caption")])  # only the typed caption becomes a name
        out, summary = self.build("c1", ["--caption-names", str(self.t / "caps.csv"), "--caption-leads", str(self.t / "caption_leads.csv")])
        sec = self.section(out)
        e = sec["suggest"]["faces"]
        self.assertEqual((e[f_typed]["caption_name"], e[f_typed]["cap_link"], e[f_typed]["cap_cls"]), ("Cora Caption", "linked", "typed_label"))
        self.assertEqual((e[f_hand]["caption_name"], e[f_hand]["cap_cls"]), ("", "unlabelled"))   # handwriting: the crop, never text
        self.assertEqual((e[f_amb]["caption_name"], e[f_amb]["cap_link"]), ("", "ambiguous"))
        keys = {x["cap"] for x in e.values() if x.get("cap")}
        self.assertEqual(keys, {f.rsplit("_", 1)[0] + "_cap" + b for f, b in ((f_typed, "0"), (f_hand, "0"), (f_amb, "2"))})
        files = sorted(p.stem for p in (out / "annotate" / "captions").glob("*.jpg"))
        self.assertEqual(files, sorted(keys))
        from PIL import Image
        for k in keys:
            with Image.open(out / "annotate" / "captions" / (k + ".jpg")) as im:
                self.assertLessEqual(im.width, 700)
                self.assertEqual(im.format, "JPEG")
        st = summary["annotate"]["captions"]
        self.assertEqual((st["faces"], st["crop_files"], st["failed"]), (3, 3, 0))
        self.assertEqual(st["by_link"], {"linked": 2, "group": 0, "ambiguous": 1})
        # deterministic, and the package id covers the crops
        out2, _ = self.build("c2", ["--caption-names", str(self.t / "caps.csv"), "--caption-leads", str(self.t / "caption_leads.csv")])
        self.assertEqual([p.read_bytes() for p in sorted((out / "annotate" / "captions").glob("*.jpg"))], [p.read_bytes() for p in sorted((out2 / "annotate" / "captions").glob("*.jpg"))])
        self.assertEqual(json.loads((out / "data.json").read_text())["package_id"], json.loads((out2 / "data.json").read_text())["package_id"])
        # a name in the hook CSV for a face WITHOUT a caption crop is dropped (never a machine reading without the picture)
        out3, _ = self.build("c3", ["--caption-names", str(self.t / "caps.csv")])
        self.assertTrue(all(x["caption_name"] == "" for x in self.section(out3)["suggest"]["faces"].values()))
        self.assertFalse((out3 / "annotate" / "captions").exists())
        # the offline page never carries it
        for name in ("data.js", "data.json", "index.html"):
            self.assertNotIn("_cap", (out / name).read_text())

    def test_import_into_the_server_and_blind_rule_on_the_builder_output(self):
        from review_server import packages
        from server_helpers import ServerCase, test_settings
        out, _ = self.build("imp", ["--suggest-control-frac", "0.5"])
        s = test_settings(self.t / "data_imp")
        from review_server import db
        db.init_db(s.data_dir)
        r = packages.import_package(s, out, "t")
        self.assertEqual(r["counts"]["annotate"], len(self.pilot) + 2)
        self.assertEqual(r["counts"]["annotate_groups"], 2)
        sec = self.section(out)
        self.assertEqual(r["counts"]["suggestions"], len(sec["suggest"]["faces"]))
        c = db.connect(s.data_dir / "review.sqlite3")
        try:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM annotate_suggest WHERE control=1").fetchone()[0], len(sec["suggest"]["controls"]))
            self.assertEqual(c.execute("SELECT COUNT(*) FROM media WHERE kind='crop'").fetchone()[0], len(list((out / "crops").glob("*.jpg"))))
        finally:
            c.close()


if __name__ == "__main__":
    unittest.main()
