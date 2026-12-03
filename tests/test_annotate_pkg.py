"""Annotate section of the review package: builder (cv_experiments/annotate_pkg.py + scripts/pipeline/build_review_package.py), album leads in
the label task, album-folder context, exclusion of the blind subset from the review tasks, and import of the builder's output
by the server. Synthetic data only."""
import contextlib
import csv
import hashlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import review_synth as S
from cv_experiments import annotate, annotate_pkg as AP, review_build as RB

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, script_path(name))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


BUILD = load_script("build_review_package")


def row(iid, cat="identified", lead="", album="", unc=0):
    return dict(image_id=iid, category=cat, album=album, name_lead=lead, name_lead_uncertain=unc)


class TestLabelsAndContext(unittest.TestCase):
    def test_label_items_cover_album_leads_with_folder_name(self):
        rows = [row("i1", "identified", "Mary Moody"), row("a1", "album", "Rob Coleman", "Lord Family 5465"),
                row("a2", "album", "Will Annie Mary Hackett", "Lord Family 5465"),     # 4 name tokens in an album = group caption
                row("a3", "album", "image00022", "Lord Family 5465"),                   # no usable lead
                row("a4", "album", "", "Lord Family 5465"), row("u1", "unidentified", "Nobody Here"),
                row("i2", "identified", "Ann Example"), row("a5", "album", "Maybe Ann Example", "Titcomb Family", unc=1)]
        out = RB.build_label_items(rows, {"i1": [1], "a1": [1, 2]}, 0.0, 0, exclude={"i2"})
        by = {x["id"]: x for x in out}
        self.assertEqual(sorted(by), ["a1", "a2", "a5", "i1"])
        self.assertEqual((by["a1"]["src"], by["a1"]["album"], by["a1"]["kind"], by["a1"]["nf"]), ("album", "Lord Family 5465", "single", 2))
        self.assertEqual(by["a2"]["kind"], "group")
        self.assertEqual((by["a5"]["kind"], by["a5"]["unc"]), ("uncertain", 1))
        self.assertNotIn("album", by["i1"])
        self.assertEqual(by["i1"]["src"], "identified")

    def test_identified_only_behaviour_unchanged(self):
        rows = [row("i%d" % k, "identified", "Name%d Surname%d" % (k, k)) for k in range(5)]
        old = [x["id"] for x in RB.build_label_items(rows, {}, 0.25, 0)]
        self.assertEqual(old, sorted(old))
        self.assertEqual(len(old), 5)

    def test_album_context(self):
        pairs = [dict(ia="a", ib="b"), dict(ia="b", ib="b")]
        dups = [dict(a="a", b="c")]
        aliases = [dict(ia=["a", "b"], ib=["b"]), dict(ia=["b"], ib=["b"])]
        alb = {"a": "Album One"}
        RB.add_album_context(pairs, dups, aliases, lambda i: alb.get(i, ""))
        self.assertEqual(pairs, [dict(ia="a", ib="b", aa="Album One"), dict(ia="b", ib="b")])
        self.assertEqual(dups, [dict(a="a", b="c", aa="Album One")])
        self.assertEqual(aliases[0]["aa"], ["Album One", ""])
        self.assertNotIn("ab", aliases[0])
        self.assertNotIn("aa", aliases[1])


class TestBuilder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        cls.t = t
        cls.world = S.make_world(t / "w")
        root = cls.world["root"]
        # give the album images folder names and two of them name leads
        with open(root / "manifest.csv") as f0:
            man = list(csv.DictReader(f0))
        alb = [r for r in man if r["category"] == "album"]
        for k, r in enumerate(alb):
            r["album"] = "Album Folder %s" % "AB"[k % 2]
        alb[0]["name_lead"] = "Maria Albumson"
        alb[1]["name_lead"] = "Albert Albumson"
        with open(root / "manifest.csv", "w", newline="") as f:
            w = csv.DictWriter(f, list(man[0].keys()))
            w.writeheader()
            w.writerows(man)
        cls.man = man
        ident = [r for r in man if r["category"] == "identified" and r["name_lead"] and int(r["width"]) == 240]
        cls.pilot = [r["image_id"] for r in (ident[:6] + alb[:2])]
        cls.blind = sorted(cls.pilot[:2] + [alb[0]["image_id"]])
        cls.alb_ids = [r["image_id"] for r in alb]
        (t / "pilot.csv").write_text("image_id,stratum,reason\n" + "".join("%s,s,r\n" % i for i in cls.pilot))
        (t / "blind.csv").write_text("image_id,seed,n\n" + "".join("%s,0,3\n" % i for i in cls.blind))
        (t / "policy.md").write_text("# Policy\n\n## One-line reminder\n\nTight box.\n", encoding="utf-8")
        (t / "leads.csv").write_text("person_key,display_name,kind,image_ids,source,album\nk1,Zed Name,single,[],identified,\nk2,Two Names,group,[],identified,\nk3,Maybe Name,uncertain,[],identified,\n")
        (t / "disp").mkdir()
        for i in cls.pilot:
            Image.new("RGB", (120, 90), (10, 20, 30)).save(t / "disp" / (i + ".jpg"), "JPEG")
        cls.extra = ["--pilot", str(t / "pilot.csv"), "--blind-file", str(t / "blind.csv"), "--exclude-images", str(t / "blind.csv"),
                     "--annotate-images", str(t / "disp"), "--policy", str(t / "policy.md"), "--leads", str(t / "leads.csv"),
                     "--groups", str(t / "no_groups.csv"), "--caption-names", str(t / "no_captions.csv")]  # never the real data/private files

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def build(self, name, extra=None, policy=None):
        if policy is not None:
            (self.t / "policy.md").write_text(policy, encoding="utf-8")
        out = self.t / name
        with contextlib.redirect_stdout(io.StringIO()):
            summary = BUILD.main(self.world["args"] + ["--out", str(out), "--zip-dir", str(out) + "_zip"] + (self.extra if extra is None else extra))
        return out, summary

    def test_annotate_section_content(self):
        out, summary = self.build("pkg_a", policy="# Policy\n\n## One-line reminder\n\nTight box.\n")
        sec = json.loads((out / "annotate" / "annotate.json").read_text())
        self.assertEqual(sec["format"], "museum-annotate-v1")
        self.assertEqual([i["id"] for i in sec["images"]], self.pilot)  # pilot order
        self.assertEqual(sorted(i["id"] for i in sec["images"] if i["blind"]), self.blind)
        self.assertEqual(sec["policy"]["sha256"], hashlib.sha256((self.t / "policy.md").read_bytes()).hexdigest())
        self.assertEqual(sec["policy"]["line"], "Tight box.")
        self.assertEqual(sec["names"], ["Maybe Name", "Zed Name"])  # single + uncertain leads only
        # fingerprints equal what the local page / scorer compute from the detections directory
        det_dir = self.world["root"] / "det"
        self.assertEqual(sec["detections_fingerprint"], annotate.fingerprint_from_detection_dir(det_dir, self.pilot))
        self.assertEqual(sec["blind_fingerprint"], annotate.blind_fingerprint(self.blind))
        for im in sec["images"]:
            self.assertTrue((out / im["file"]).is_file())
            self.assertEqual((im["w"], im["h"], im["dw"], im["dh"], im["scale"]), (240, 180, 120, 90, 0.5))
            d = json.loads((det_dir / (im["id"] + ".json")).read_text())
            self.assertEqual([(f["id"], f["box"]) for f in im["faces"]], [(f["face_id"], [round(v, 2) for v in f["box"]]) for f in d["faces"]])
        self.assertEqual(summary["annotate"]["images"], len(self.pilot))
        # the offline page and data.json never carry the section (blind boxes!)
        for name in ("data.js", "data.json", "index.html"):
            txt = (out / name).read_text()
            self.assertNotIn("detections_fingerprint", txt, name)
            self.assertNotIn("museum-annotate-v1", txt, name)
        self.assertNotIn("annotate", json.loads((out / "data.json").read_text()))
        with __import__("zipfile").ZipFile(next(Path(str(out) + "_zip").glob("museum-review-*.zip"))) as z:
            names = z.namelist()
        self.assertIn("museum-review/annotate/annotate.json", names)
        self.assertEqual(sum(1 for n in names if n.startswith("museum-review/annotate/images/")), len(self.pilot))

    def test_deterministic_and_package_id_covers_the_annotate_section(self):
        a, _ = self.build("pkg_d1", policy="# Policy\n\n## One-line reminder\n\nTight box.\n")
        b, _ = self.build("pkg_d2")
        self.assertEqual((a / "annotate" / "annotate.json").read_bytes(), (b / "annotate" / "annotate.json").read_bytes())
        ida = json.loads((a / "data.json").read_text())["package_id"]
        self.assertEqual(ida, json.loads((b / "data.json").read_text())["package_id"])
        c, _ = self.build("pkg_d3", policy="# Policy\n\n## One-line reminder\n\nA different policy.\n")
        self.assertNotEqual(ida, json.loads((c / "data.json").read_text())["package_id"])
        n, _ = self.build("pkg_d4", extra=["--no-annotate"])
        self.assertFalse((n / "annotate").exists())

    def test_blind_images_are_left_out_of_every_review_task(self):
        with_ex, s1 = self.build("pkg_ex", policy="# Policy\n\n## One-line reminder\n\nTight box.\n")
        no_ex_args = [x for k, x in enumerate(self.extra) if not (x == "--exclude-images" or (k and self.extra[k - 1] == "--exclude-images"))]
        without, s2 = self.build("pkg_noex", extra=no_ex_args + ["--no-annotate"])
        blind = set(self.blind)

        def used(d):
            u = set()
            for p in d["pairs"]:
                u.update((p["ia"], p["ib"]))
            u.update(x["id"] for x in d["labels"])
            for x in d["dups"]:
                u.update((x["a"], x["b"]))
            for x in d["aliases"]:
                u.update(x["ia"] + x["ib"])
            return u
        d1 = json.loads((with_ex / "data.json").read_text())
        d2 = json.loads((without / "data.json").read_text())
        self.assertEqual(used(d1) & blind, set())
        self.assertTrue(used(d2) & blind, "the control build must show that blind images WOULD have been used")
        self.assertEqual(s1["excluded_blind_from_tasks"], len(blind))
        # they stay in Browse
        self.assertTrue(blind <= {i["id"] for i in d1["images"]})
        # no crop of a blind image
        self.assertFalse([p for p in (with_ex / "crops").glob("*.jpg") if p.stem.rsplit("_", 1)[0] in blind])

    def test_album_labels_and_context_in_the_package(self):
        out, _ = self.build("pkg_alb", policy="# Policy\n\n## One-line reminder\n\nTight box.\n")
        d = json.loads((out / "data.json").read_text())
        alb_labels = [x for x in d["labels"] if x["src"] == "album"]
        # alb[0] is blind (excluded), alb[1] has a lead
        self.assertEqual([(x["name"], x["album"]) for x in alb_labels], [("Albert Albumson", "Album Folder B")])
        in_album = [p for p in d["pairs"] if p["ia"] in self.alb_ids or p["ib"] in self.alb_ids]
        for p in d["pairs"]:
            for side, key in (("ia", "aa"), ("ib", "ab")):
                self.assertEqual(p.get(key, ""), "Album Folder %s" % "AB"[self.alb_ids.index(p[side]) % 2] if p[side] in self.alb_ids else "")
        self.assertTrue(in_album, "synthetic world should pair album faces")
        browse = {i["id"]: i for i in d["images"]}
        self.assertEqual(browse[self.alb_ids[2]]["album"], "Album Folder A")
        self.assertNotIn("album", browse[[r["image_id"] for r in self.man if r["category"] == "identified"][0]])

    def test_explicit_annotate_with_missing_inputs_fails_and_auto_skips(self):
        bad = self.extra + ["--annotate-images", str(self.t / "nodisp")]
        with self.assertRaises(ValueError):
            self.build("pkg_bad", extra=bad + ["--annotate"])
        out, summary = self.build("pkg_auto", extra=bad)  # auto mode: note on stderr, no section
        self.assertIsNone(summary["annotate"])
        self.assertFalse((out / "annotate").exists())

    def test_builder_output_imports_into_the_server(self):
        from review_server import packages
        from server_helpers import test_settings
        out, _ = self.build("pkg_imp", policy="# Policy\n\n## One-line reminder\n\nTight box.\n")
        s = test_settings(self.t / "data_imp")
        from review_server import db
        db.init_db(s.data_dir)
        r = packages.import_package(s, out, "t")
        self.assertEqual((r["counts"]["annotate"], r["display"]), (len(self.pilot), len(self.pilot)))
        r2 = packages.import_package(s, next(Path(str(out) + "_zip").glob("museum-review-*.zip")), "t", force=True)
        self.assertEqual(r2["package_id"], r["package_id"])


class TestSectionChecks(unittest.TestCase):
    def test_inconsistent_inputs_are_refused(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "d").mkdir()
            (t / "det").mkdir()
            (t / "p.md").write_text("x")
            Image.new("RGB", (100, 50), "red").save(t / "d" / "a.jpg", "JPEG")
            (t / "det" / "a.json").write_text(json.dumps({"image_id": "a", "faces": [{"face_id": "a_0", "box": [1, 2, 3, 4], "score": 0.5}]}))
            man = [dict(image_id="a", category="album", album="X", width="200", height="100")]
            sec, files = AP.build_section(["a"], man, t / "det", t / "d", [], t / "p.md")
            self.assertEqual((sec["images"][0]["scale"], sec["blind_fingerprint"]), (0.5, ""))
            with self.assertRaises(ValueError):
                AP.build_section(["a"], man, t / "det", t / "d", ["b"], t / "p.md")              # blind image not in the pilot
            with self.assertRaises(ValueError):
                AP.build_section(["a"], [dict(man[0], width="300")], t / "det", t / "d", [], t / "p.md")  # size does not match the manifest
            with self.assertRaises(ValueError):
                AP.build_section(["a"], man, t / "det", t / "d", [], t / "p.md", max_display=80)         # larger than allowed
            (t / "d" / "a.jpg").unlink()
            with self.assertRaises(ValueError):
                AP.build_section(["a"], man, t / "det", t / "d", [], t / "p.md")


if __name__ == "__main__":
    unittest.main()
