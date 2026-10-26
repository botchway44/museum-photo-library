import json
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from cv_experiments import captions as C

ROOT = Path(__file__).resolve().parent.parent


def font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # old Pillow
        return ImageFont.load_default()


def make_page(W=1400, H=1000):
    """Dark album page with two portraits, each with a white typed label under it.
    Returns (image, ocr_lines (stub), faces)."""
    im = Image.new("RGB", (W, H), (60, 50, 45))
    d = ImageDraw.Draw(im)
    f = font(28)
    lines, faces = [], []
    specs = [(100, ["Mr. Joseph Dane - brother of", "Walter Dane's grandfather."]),
             (760, ["Mrs. Joseph Dane (Louise Lord)", "(daughter of Ivory Lord)."])]
    for k, (x0, txt) in enumerate(specs):
        d.rectangle([x0, 80, x0 + 500, 700], fill=(150, 130, 110))          # the card
        d.ellipse([x0 + 170, 150, x0 + 330, 360], fill=(200, 170, 150))      # the "face"
        faces.append(dict(face_id="img_%d" % k, box=[x0 + 170, 150, 160, 210]))
        d.rectangle([x0 - 20, 760, x0 + 520, 880], fill=(250, 250, 245))     # white label
        y = 780
        for t in txt:
            bb = d.textbbox((x0, y), t, font=f)
            d.text((x0, y), t, fill=(10, 10, 10), font=f)
            lines.append(dict(text=t, confidence=0.99, box=[bb[0], bb[1], bb[2] - bb[0], bb[3] - bb[1]]))
            y += 42
    return im, lines, faces


class TestParse(unittest.TestCase):
    def test_brother_note_not_name(self):
        p = C.parse_caption("Mr. Joseph Dane - brother of Walter Dane's grandfather.")
        self.assertEqual(p["parsed_name"], "Joseph Dane")
        self.assertEqual(p["kind"], "single")
        self.assertEqual(p["notes"], ["rel:brother of Walter Dane's grandfather"])

    def test_maiden_alias(self):
        p = C.parse_caption("Mrs. Joseph Dane (Louise Lord) (daughter of Ivory Lord).")
        self.assertEqual(p["parsed_name"], "Louise Lord Dane")
        self.assertEqual(p["aliases"], ["Louise Lord"])
        self.assertIn("rel:daughter of Ivory Lord", p["notes"])
        self.assertIn("printed:Mrs. Joseph Dane", p["notes"])
        self.assertNotEqual(p["parsed_name"], "Joseph Dane")

    def test_mrs_without_maiden_keeps_title(self):
        self.assertEqual(C.parse_caption("Mrs. Joseph Dane")["parsed_name"], "Mrs Joseph Dane")

    def test_group_and_uncertain(self):
        self.assertEqual(C.parse_caption("Mr. and Mrs. Ivory Lord")["kind"], "group")
        self.assertEqual(C.parse_caption("Bennet")["kind"], "uncertain")
        self.assertEqual(C.parse_caption("Mrs. Joseph Dane (Louise)")["parsed_name"], "")
        self.assertEqual(C.parse_caption("Joseph Dane?")["kind"], "uncertain")

    def test_dates_and_caps(self):
        p = C.parse_caption("CAPT. IVORY LORD, born 1820 died 1890")
        self.assertEqual((p["parsed_name"], p["kind"]), ("Ivory Lord", "single"))
        self.assertTrue(any(n.startswith("dates:") for n in p["notes"]))


class TestLines(unittest.TestCase):
    def test_line_rules(self):
        ok = dict(text="Joseph Dane", confidence=0.9, box=[10, 10, 300, 30])
        self.assertTrue(C.line_ok(ok, 1000, 1000)[0])
        self.assertEqual(C.line_ok(dict(ok, confidence=0.3), 1000, 1000)[1], "low_confidence")
        self.assertEqual(C.line_ok(dict(ok, text="12 34 56"), 1000, 1000)[1], "too_few_letters")
        self.assertEqual(C.line_ok(dict(ok, box=[10, 10, 20, 90]), 1000, 1000)[1], "vertical")

    def test_group_lines_stacked_vs_far(self):
        ls = [dict(box=[100, 100, 400, 30]), dict(box=[100, 135, 380, 30]), dict(box=[100, 600, 400, 30])]
        self.assertEqual(C.group_lines(ls), [[0, 1], [2]])

    def test_label_rect_found_and_absent(self):
        im, lines, _ = make_page()
        gray = np.asarray(im.convert("L"))
        box = C.union_box([l["box"] for l in lines[:2]])
        r = C.light_label_rect(gray, box)
        self.assertTrue(r["is_label"])
        self.assertGreater(r["rect"][2], box[2])
        plain = np.full((600, 600), 240, np.uint8)  # text on an unbounded white page: no label
        self.assertFalse(C.light_label_rect(plain, [100, 100, 300, 30])["is_label"])
        dark = np.full((600, 600), 40, np.uint8)
        self.assertFalse(C.light_label_rect(dark, [100, 100, 300, 30])["is_label"])


class TestPipeline(unittest.TestCase):
    def test_two_columns_one_caption_each(self):
        im, lines, faces = make_page()
        gray = np.asarray(im.convert("L"))
        image = dict(image_id="img", category="album", album="A")
        rows, blocks, parsed, links, _ = C.process_image(image, dict(lines=lines), gray, faces)
        self.assertEqual(len(blocks), 2)
        by_face = {r["face_id"]: r for r in rows}
        self.assertEqual(set(by_face), {"img_0", "img_1"})
        self.assertEqual(by_face["img_0"]["parsed_name"], "Joseph Dane")
        self.assertEqual(by_face["img_1"]["parsed_name"], "Louise Lord Dane")
        self.assertTrue(all(r["link_status"] == "linked" for r in rows))
        self.assertEqual(rows[0]["label_rect"], 1)

    def test_noise_rejected(self):
        im, lines, faces = make_page()
        gray = np.asarray(im.convert("L"))
        junk = [dict(text="x7", confidence=0.9, box=[5, 5, 40, 20]),
                dict(text="Blurry smudge", confidence=0.2, box=[200, 300, 200, 30]),
                dict(text="Joseph Dane", confidence=0.7, box=[300, 400, 250, 30])]  # dark background, not confident enough
        blocks, rej = C.detect_blocks(junk, gray)
        self.assertEqual(blocks, [])
        self.assertEqual(len(rej), 3)

    def test_group_caption_under_two_faces(self):
        faces = [dict(face_id="a", box=[200, 100, 100, 130]), dict(face_id="b", box=[420, 105, 100, 130])]
        blk = [dict(block_id="b0", bbox=[150, 500, 450, 60], kind="group")]
        links = C.link_blocks(blk, faces)
        self.assertEqual({(l["face_id"], l["status"]) for l in links}, {("a", "group"), ("b", "group")})

    def test_single_name_two_similar_faces_is_ambiguous(self):
        faces = [dict(face_id="a", box=[200, 100, 100, 130]), dict(face_id="b", box=[420, 105, 100, 130])]
        blk = [dict(block_id="b0", bbox=[150, 500, 450, 60], kind="single")]
        links = C.link_blocks(blk, faces)
        self.assertEqual({l["status"] for l in links}, {"ambiguous"})

    def test_dominant_face_linked(self):
        faces = [dict(face_id="big", box=[200, 100, 160, 210]), dict(face_id="tiny", box=[420, 150, 40, 50])]
        blk = [dict(block_id="b0", bbox=[150, 500, 450, 60], kind="single")]
        links = C.link_blocks(blk, faces)
        self.assertEqual([(l["face_id"], l["status"]) for l in links], [("big", "linked")])

    def test_too_far_or_below_not_linked(self):
        faces = [dict(face_id="a", box=[200, 100, 100, 130])]
        far = C.link_blocks([dict(block_id="b0", bbox=[150, 5000, 300, 40], kind="single")], faces)
        self.assertEqual(far[0]["face_id"], "")
        above = C.link_blocks([dict(block_id="b0", bbox=[150, 20, 300, 40], kind="single")], faces)
        self.assertEqual(above[0]["face_id"], "")
        side = C.link_blocks([dict(block_id="b0", bbox=[900, 400, 300, 40], kind="single")], faces)
        self.assertEqual(side[0]["face_id"], "")

    def test_contested_face_is_ambiguous(self):
        faces = [dict(face_id="a", box=[200, 100, 100, 130])]
        blks = [dict(block_id="b0", bbox=[150, 300, 300, 15], kind="single"),
                dict(block_id="b1", bbox=[150, 320, 300, 15], kind="single")]
        st = {l["block_id"]: l for l in C.link_blocks(blks, faces)}
        self.assertEqual(st["b0"]["status"], "ambiguous")
        self.assertEqual(st["b1"]["face_id"], "")


class TestCompare(unittest.TestCase):
    def test_categories(self):
        p = C.parse_caption("Mr. Joseph Dane - brother")
        self.assertEqual(C.compare_to_lead(p, "Joseph Dane"), "agree_exact")
        self.assertEqual(C.compare_to_lead(p, "Joseph Warren Dane"), "agree_overlap")
        self.assertEqual(C.compare_to_lead(p, "Walter Dane"), "conflict")
        self.assertEqual(C.compare_to_lead(p, ""), "adds_name")
        self.assertEqual(C.compare_to_lead(p, "Dane"), "adds_name")
        self.assertEqual(C.compare_to_lead(p, "Dane Family"), "lead_group")
        self.assertEqual(C.compare_to_lead(C.parse_caption("Bennet"), "Joseph Dane"), "no_name")
        q = C.parse_caption("Mrs. Joseph Dane (Louise Lord)")
        self.assertEqual(C.compare_to_lead(q, "Mrs Joseph Dane (Louise Lord)"), "agree_exact")


class TestSampleAndTool(unittest.TestCase):
    def test_sample_deterministic(self):
        rows = [dict(image_id="%04d" % i, category=c) for i, c in
                enumerate(["identified"] * 3 + ["album"] * 4 + ["unidentified"] * 30)]
        a = C.stratified_sample(rows, 5, 0)
        b = C.stratified_sample(rows, 5, 0)
        self.assertEqual(a, b)
        self.assertEqual(len(a), 12)
        self.assertNotEqual([r["image_id"] for r in a], [r["image_id"] for r in C.stratified_sample(rows, 5, 1)])

    def test_missing_tool_is_clear_error(self):
        with self.assertRaises(C.OcrUnavailable) as cm:
            C.run_ocr_tool("/nonexistent/ocr", ["x.jpg"])
        self.assertIn("not built", str(cm.exception))

    def test_oriented_copy_does_not_touch_source(self):
        with tempfile.TemporaryDirectory() as t:
            src = Path(t) / "a.jpg"
            im = Image.new("RGB", (200, 100), "white")
            exif = im.getexif()
            exif[0x0112] = 6
            im.save(src, exif=exif)
            before = src.read_bytes()
            w, h, s = C.oriented_copy(src, Path(t) / "o" / "a.jpg")
            self.assertEqual((w, h, s), (100, 200, 1.0))
            with Image.open(Path(t) / "o" / "a.jpg") as o:
                self.assertEqual(o.size, (100, 200))
            self.assertEqual(src.read_bytes(), before)

    def test_raw_record_scales_boxes(self):
        r = C.raw_record("i", dict(lines=[dict(text="a", confidence=0.5, box=[10, 20, 30, 40])]), 200, 100, 0.5)
        self.assertEqual(r["lines"][0]["box"], [20.0, 40.0, 60.0, 80.0])


@unittest.skipUnless(shutil.which("swiftc"), "swiftc not available")
class TestSwiftIntegration(unittest.TestCase):
    def test_reads_typed_text(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            tool = C.build_tool(ROOT / "tools/ocr/ocr.swift", t / "ocr")
            im = Image.new("RGB", (1200, 300), "white")
            ImageDraw.Draw(im).text((40, 100), "Joseph Dane", fill="black", font=font(80))
            im.save(t / "p.jpg", quality=95)
            res = C.run_ocr_tool(tool, [t / "p.jpg"])
            rec = res[str(t / "p.jpg")]
            self.assertNotIn("error", rec)
            self.assertEqual((rec["width"], rec["height"]), (1200, 300))
            texts = " ".join(l["text"] for l in rec["lines"]).lower()
            self.assertIn("joseph", texts)
            x, y, w, h = rec["lines"][0]["box"]
            self.assertTrue(0 <= x < 1200 and 0 <= y < 300 and y > 50)  # top-left origin: text is mid-image


if __name__ == "__main__":
    unittest.main()


class TestParseBlock(unittest.TestCase):
    def test_first_line_name_rest_is_note(self):
        b = dict(text="Elizabeth Grace Huff 2nd married Joseph Porter of Kennebunk",
                 lines=["Elizabeth Grace Huff", "2nd married Joseph Porter of Kennebunk"])
        p = C.parse_block(b)
        self.assertEqual((p["parsed_name"], p["kind"]), ("Elizabeth Grace Huff", "single"))
        self.assertTrue(p["notes"][0].startswith("rest:2nd married"))

    def test_no_first_line_fallback_for_garbage(self):
        b = dict(text="Births recorded here", lines=["Births", "recorded here"])
        self.assertEqual(C.parse_block(b)["kind"], "uncertain")
