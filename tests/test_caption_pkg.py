"""Caption names and caption crops (task A6): the strict typed-name rule, one best caption per face, crop geometry and files, the names CSV,
the groups-set rule with captions, and read_captions --all. Synthetic data only."""
import contextlib
import csv
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from cv_experiments import caption_pkg as CP
from cv_experiments import captions as C
from cv_experiments import suggest_pkg as SP

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, script_path(name))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def row(image_id, face_id, **kw):
    r = dict(image_id=image_id, face_id=face_id, caption_text="Joseph Dane", parsed_name="Joseph Dane", aliases="[]", notes="", kind="single",
             ocr_confidence="1.0", link_confidence="0.9", bbox="[100.0, 200.0, 300.0, 40.0]", link_status="linked", block_id="b0",
             category="identified", album="", label_rect="1", text_class="typed_label")
    r.update(kw)
    return r


def write_leads(path, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, C.CSV_COLUMNS)
        w.writeheader()
        w.writerows(rows)


class TestRules(unittest.TestCase):
    def test_strict_typed_name_rule(self):
        ok = row("i1", "i1_0")
        self.assertTrue(CP.is_typed_name_row(ok))
        self.assertTrue(CP.is_typed_name_row(row("i1", "i1_0", link_status="group")))
        for bad in (dict(text_class="light_region"), dict(text_class="unlabelled"), dict(link_status="ambiguous"), dict(link_status="unlinked"),
                    dict(kind="group"), dict(kind="uncertain"), dict(parsed_name=""), dict(parsed_name="  ")):
            self.assertFalse(CP.is_typed_name_row(row("i1", "i1_0", **bad)), bad)

    def test_one_best_caption_per_face_and_no_unlinked_rows(self):
        rows = [row("i1", "i1_0", link_status="ambiguous", block_id="b0", parsed_name="Wrong Name", link_confidence="0.99"),
                row("i1", "i1_0", link_status="linked", block_id="b1", parsed_name="Right Name", link_confidence="0.5"),
                row("i1", "", link_status="unlinked", block_id="b2"),
                row("i2", "i2_0", link_status="group", block_id="b3", link_confidence="0.7")]
        best = CP.best_rows(rows)
        self.assertEqual({f: r["block_id"] for f, r in best.items()}, {"i1_0": "b1", "i2_0": "b3"})   # linked beats ambiguous even at lower confidence
        self.assertEqual([r["caption_name"] for r in CP.write_caption_names(rows, Path(tempfile.mkdtemp()) / "n.csv")], ["Right Name", "Joseph Dane"])

    def test_a_typed_row_that_is_not_the_faces_best_caption_gives_no_name(self):
        rows = [row("i1", "i1_0", text_class="unlabelled", link_status="linked", block_id="b0", link_confidence="0.9"),
                row("i1", "i1_0", text_class="typed_label", link_status="ambiguous", block_id="b1", link_confidence="0.9")]
        self.assertEqual(CP.typed_name_rows(rows), [])    # best = the linked handwriting; the ambiguous typed one never becomes text

    def test_keys(self):
        self.assertEqual(CP.caption_key("abc123", "b7"), "abc123_cap7")
        self.assertEqual(CP.key_image_id("abc123_cap7"), "abc123")
        self.assertEqual(CP.key_image_id("a_b_cap12"), "a_b")
        for bad in ("abc_cap", "abc_capx", "abc_cap1234", "../x_cap1", "_cap1", "abc", ""):
            self.assertIsNone(CP.key_image_id(bad), bad)
        with self.assertRaises(ValueError):
            CP.caption_key("a", "x")

    def test_captioned_faces_cover_every_class(self):
        rows = [row("i1", "i1_%d" % k, text_class=c, block_id="b%d" % k) for k, c in enumerate(CP.CAP_CLASSES)] + [row("i1", "i1_9", link_status="ambiguous", text_class="unlabelled", block_id="b4")]
        cf = CP.captioned_faces(rows)
        self.assertEqual(sorted(cf), ["i1_0", "i1_1", "i1_2", "i1_9"])
        self.assertEqual(cf["i1_9"]["link"], "ambiguous")
        self.assertEqual(sorted(CP.captioned_faces(rows, {"i1_1"})), ["i1_1"])


class TestCrops(unittest.TestCase):
    def test_crop_box_margin_and_clamp(self):
        l, t, r, b = CP.crop_box([100, 200, 300, 40], 1000, 800)
        self.assertEqual((l, t), (100 - 24, 200 - 24))
        self.assertEqual((r, b), (424, 264))
        self.assertEqual(CP.crop_box([100, 200, 300, 40], 1000, 800), (76, 176, 424, 264))
        self.assertEqual(CP.crop_box([0, 0, 50, 10], 60, 40), (0, 0, 60, 22))       # clamped to the frame
        self.assertEqual(CP.crop_box([5, 5, 10, 10], 100, 100)[:2], (0, 0))
        l, t, r, b = CP.crop_box([10, 10, 5000, 5000], 100, 100)
        self.assertEqual((r, b), (100, 100))

    def test_write_crops_files_sizes_and_failures(self):
        d = Path(tempfile.mkdtemp())
        im = Image.new("RGB", (2400, 1200), (200, 200, 200))
        im.save(d / "i1.jpg")
        Image.new("RGB", (300, 200), (100, 100, 100)).save(d / "i2.jpg")
        faces = {"i1_0": dict(key="i1_cap0", link="linked", cls="unlabelled", image_id="i1", bbox=[100, 100, 2000, 300]),
                 "i1_1": dict(key="i1_cap0", link="group", cls="unlabelled", image_id="i1", bbox=[100, 100, 2000, 300]),   # same block: one file
                 "i2_0": dict(key="i2_cap1", link="linked", cls="typed_label", image_id="i2", bbox=[10, 150, 100, 30]),
                 "i3_0": dict(key="i3_cap0", link="linked", cls="typed_label", image_id="i3", bbox=[1, 1, 5, 5])}           # image missing
        sizes = {"i1": (2400, 1200), "i2": (999, 200), "i3": (10, 10)}
        w, f = CP.write_crops(faces, lambda i: d / (i + ".jpg"), d / "out", sizes.get)
        self.assertEqual(w, ["i1_cap0"])
        self.assertEqual(f, ["i2_cap1", "i3_cap0"])      # manifest size mismatch and unreadable image are reported, not guessed
        with Image.open(d / "out" / "i1_cap0.jpg") as c:
            self.assertEqual(c.format, "JPEG")
            self.assertLessEqual(c.width, 700)
            self.assertLessEqual(c.height, 500)
            self.assertGreater(c.width, 600)              # 2000 px of caption shrunk to <= 700 px wide
        w, f = CP.write_crops(faces, lambda i: d / (i + ".jpg"), d / "out2", lambda i: sizes[i] if i != "i2" else (300, 200))
        self.assertEqual((w, f), (["i1_cap0", "i2_cap1"], ["i3_cap0"]))
        with Image.open(d / "out2" / "i2_cap1.jpg") as c:
            self.assertLessEqual(c.width, 300)            # never enlarged
        a = (d / "out2" / "i1_cap0.jpg").read_bytes()
        CP.write_crops(faces, lambda i: d / (i + ".jpg"), d / "out3", lambda i: sizes[i] if i != "i2" else (300, 200))
        self.assertEqual(a, (d / "out3" / "i1_cap0.jpg").read_bytes())    # deterministic

    def test_exif_oriented_frame(self):
        d = Path(tempfile.mkdtemp())
        im = Image.new("RGB", (200, 100), (255, 255, 255))
        for x in range(10, 60):                           # a black bar near the top-left of the STORED frame
            for y in range(5, 15):
                im.putpixel((x, y), (0, 0, 0))
        ex = Image.Exif()
        ex[0x0112] = 6                                    # rotate 90 deg clockwise to display: oriented frame is 100 x 200
        im.save(d / "r.jpg", exif=ex.tobytes())
        faces = {"r_0": dict(key="r_cap0", link="linked", cls="unlabelled", image_id="r", bbox=[85, 10, 10, 50])}   # the bar in ORIENTED pixels
        w, f = CP.write_crops(faces, lambda i: d / "r.jpg", d / "o", lambda i: (100, 200))
        self.assertEqual((w, f), (["r_cap0"], []))
        with Image.open(d / "o" / "r_cap0.jpg") as c:
            px = c.convert("L").getpixel((c.width // 2, c.height // 2))
            self.assertLess(px, 80)                       # the dark bar is in the middle of the crop


class TestScripts(unittest.TestCase):
    def test_caption_names_script_writes_only_typed_and_config(self):
        d = Path(tempfile.mkdtemp())
        rows = [row("i1", "i1_0"), row("i2", "i2_0", text_class="unlabelled"), row("i3", "i3_0", link_status="ambiguous"),
                row("i4", "i4_0", kind="uncertain", parsed_name=""), row("i5", "i5_0", text_class="light_region")]
        write_leads(d / "leads.csv", rows)
        with contextlib.redirect_stdout(io.StringIO()):
            out = load_script("build_caption_names").main(["--leads", str(d / "leads.csv"), "--out", str(d / "caption_names.csv")])
        self.assertEqual([r["face_id"] for r in out], ["i1_0"])
        with open(d / "caption_names.csv", newline="") as f:
            got = list(csv.DictReader(f))
        self.assertEqual(list(got[0].keys()), CP.NAMES_COLUMNS)
        self.assertEqual((got[0]["caption_name"], got[0]["source"]), ("Joseph Dane", "caption"))
        cfg = json.loads((d / "caption_names.csv.config.json").read_text())
        self.assertEqual((cfg["n_faces"], cfg["n_images"], cfg["n_captioned_faces_any_class"]), (1, 1, 5))
        self.assertNotIn("Joseph", json.dumps(cfg))        # aggregate only
        # the file is a valid hook for the package builder
        self.assertEqual(SP.read_caption_names(d / "caption_names.csv"), {("i1", "i1_0"): "Joseph Dane"})

    def test_select_images_all_vs_sample(self):
        rows = [{"image_id": "u%03d" % i, "category": "unidentified"} for i in range(40)] + [{"image_id": "a1", "category": "album"}, {"image_id": "i1", "category": "identified"}]
        self.assertEqual(len(C.select_images(rows, True)), 42)
        self.assertEqual([r["image_id"] for r in C.select_images(rows, True)], sorted(r["image_id"] for r in rows))
        self.assertEqual(len(C.select_images(rows, False, 5, 0)), 7)
        self.assertEqual(C.select_images(rows, False, 5, 0), C.select_images(rows, False, 5, 0))

    def test_groups_rule_with_captions(self):
        class Lead:
            def __init__(self, kind):
                self.kind = kind
        leads = {"a": Lead("single"), "b": Lead("none"), "c": Lead("none"), "d": Lead("single"), "e": Lead("none"), "f": Lead("single")}
        nf = {"a": 2, "b": 2, "c": 1, "d": 3, "e": 2, "f": 2}
        cat = {"a": "album", "b": "album", "c": "album", "d": "identified", "e": "unidentified", "f": "unidentified"}
        out = SP.select_groups(leads, nf, ["d"], category_of=cat, caption_images={"b", "c", "d", "e", "zz"})
        # a: lead rule; b: caption only (lead none); c: one face; d: pilot; e: unidentified but captioned; f: unidentified lead only (no); zz: no detections
        self.assertEqual(out, ["a", "b", "e"])
        self.assertEqual(SP.select_groups(leads, nf, ["d"], category_of=cat), ["a"])           # the task A5 rule is unchanged without captions
        nf["zz"] = 2
        self.assertEqual(SP.select_groups(leads, nf, ["d"], category_of=cat, caption_images={"zz"}), ["a", "zz"])  # a captioned image with no lead entry

    def test_build_groups_set_reports_source(self):
        g = load_script("build_groups_set")
        d = Path(tempfile.mkdtemp())
        man = [{"image_id": i, "category": c, "name_lead": n, "name_lead_uncertain": "0", "path": "x.jpg", "album": ""} for i, c, n in
               (("p1", "identified", "Ann Smith"), ("g1", "identified", "Ann Smith"), ("g2", "album", ""), ("g3", "identified", "Bo Jones"), ("g4", "unidentified", ""))]
        (d / "det").mkdir()
        for i in ("p1", "g1", "g2", "g3", "g4"):
            (d / "det" / (i + ".json")).write_text(json.dumps({"faces": [{"face_id": i + "_0"}, {"face_id": i + "_1"}]}))
        got = g.choose(man, d / "det", ["p1"], {}, {"g2", "g3", "g4", "p1"})
        self.assertEqual([(x[0], x[4]) for x in got], [("g1", "lead"), ("g2", "caption"), ("g3", "both"), ("g4", "caption")])
        write_leads(d / "leads.csv", [row("g2", "g2_0"), row("g2", "", link_status="unlinked", block_id="b1")])
        self.assertEqual(g.caption_image_ids(d / "leads.csv"), {"g2"})       # an unlinked caption (no face, no crop) does not count
        self.assertEqual(g.caption_image_ids(d / "none.csv"), set())


if __name__ == "__main__":
    unittest.main()
