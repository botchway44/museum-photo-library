import json
import re
import shutil
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from PIL import Image

from cv_experiments import annotate

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

ROWS = [
    {"image_id": "aaaa", "face_id": "aaaa_0", "x": 101.25, "y": 50.0, "w": 40.5, "h": 60.0, "source": "model",
     "model_face_id": "aaaa_0", "status": "accepted", "person_name": 'Mary "May" Smith, Sr.', "certainty": "probable",
     "evidence": "caption on\nback, \"Mary\"", "reviewer": "Rev, One", "image_decision": "done"},
    {"image_id": "aaaa", "face_id": "aaaa_m1", "x": 12345.678, "y": 0.1, "w": 33.5, "h": 40.0, "source": "manual",
     "model_face_id": "", "status": "accepted", "person_name": "", "certainty": "", "evidence": "", "reviewer": "Rev, One",
     "image_decision": "done"},
    {"image_id": "bbbb", "face_id": "", "x": None, "y": None, "w": None, "h": None, "source": "", "model_face_id": "",
     "status": "", "person_name": "", "certainty": "", "evidence": "", "reviewer": "Rev, One", "image_decision": "done"},
]


class TestCsv(unittest.TestCase):
    def test_round_trip(self):
        text = annotate.encode_rows(ROWS)
        back = annotate.decode_rows(text)
        self.assertEqual(annotate.encode_rows(back), text)
        self.assertEqual(back[0]["person_name"], 'Mary "May" Smith, Sr.')
        self.assertEqual(back[0]["evidence"], "caption on\nback, \"Mary\"")
        self.assertEqual(back[1]["x"], 12345.68)  # 2-decimal rounding, no exponent/6-digit truncation
        self.assertIsNone(back[2]["x"])
        self.assertEqual(text.splitlines()[0].split(","), annotate.FIELDS)

    def test_missing_column(self):
        with self.assertRaises(ValueError):
            annotate.decode_rows("image_id,x\r\na,1\r\n")

    def test_schema_matches_docs(self):
        """FIELDS (from annotation_schema.json) == the column list in docs/archive/EXPERIMENTS.md == annmath.js FIELDS."""
        docs = (ROOT / "docs" / "archive" / "EXPERIMENTS.md").read_text()
        m = re.search(r"<!-- annotation-csv-columns -->\s*`([^`]+)`\s*<!-- /annotation-csv-columns -->", docs)
        self.assertIsNotNone(m, "schema block missing from docs/archive/EXPERIMENTS.md")
        self.assertEqual(annotate.FIELDS, m.group(1).split(","))
        if NODE:
            r = subprocess.run([NODE, "-e", "console.log(JSON.stringify(require(process.argv[1]).FIELDS))",
                                str(ROOT / "cv_experiments" / "js" / "annmath.js")], capture_output=True, text=True)
            self.assertEqual(json.loads(r.stdout), annotate.FIELDS)

    def test_header_meta_round_trip_and_legacy(self):
        meta = [("mode", "blind"), ("box_set_sha256", "ab12"), ("policy_sha256", "cd34")]
        text = annotate.encode_rows(ROWS, meta)
        self.assertTrue(text.startswith("# mode=blind\r\n# box_set_sha256=ab12\r\n"))
        m, rows = annotate.decode_csv(text)
        self.assertEqual(m, {"mode": "blind", "box_set_sha256": "ab12", "policy_sha256": "cd34"})
        self.assertEqual(annotate.encode_rows(rows, m), text)
        legacy = ",".join(annotate.REQUIRED_FIELDS) + "\r\na,a_0,1,2,3,4,model,a_0,accepted,,,,r,done\r\n"
        m2, r2 = annotate.decode_csv(legacy)
        self.assertEqual((m2, r2[0]["edited"], r2[0]["updated_at"]), ({}, "", ""))

    def test_fingerprint_depends_on_boxes_only_and_is_order_free(self):
        a = annotate.box_fingerprint({"i1": [([1, 2, 3, 4], 0.9), ([5, 6, 7, 8], 0.5)], "i2": []})
        b = annotate.box_fingerprint({"i2": [], "i1": [([5, 6, 7, 8], 0.5), ([1.001, 2, 3, 4], 0.90001)]})
        self.assertEqual(a, b)  # same up to the rounding the page uses
        self.assertNotEqual(a, annotate.box_fingerprint({"i1": [([1, 2, 3, 4.5], 0.9), ([5, 6, 7, 8], 0.5)], "i2": []}))
        self.assertNotEqual(annotate.blind_fingerprint(["a", "b"]), annotate.blind_fingerprint(["a", "c"]))
        metas = [{"id": "i1", "faces": [{"box": [1, 2, 3, 4], "score": 0.9}, {"box": [5, 6, 7, 8], "score": 0.5}]}, {"id": "i2", "faces": []}]
        self.assertEqual(annotate.fingerprint_from_metas(metas), a)

    def test_blind_choice_is_seeded_and_order_independent(self):
        ids = [f"{i:04x}" for i in range(50)]
        a = annotate.choose_blind(ids, 10, 0)
        self.assertEqual(a, annotate.choose_blind(list(reversed(ids)), 10, 0))
        self.assertNotEqual(a, annotate.choose_blind(ids, 10, 1))
        self.assertEqual(len(set(a)), 10)

    def test_policy_helpers(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "pol.md"
            self.assertEqual(annotate.policy_reminder(p), annotate.DEFAULT_POLICY_LINE)
            self.assertIsNone(annotate.file_sha256(p))
            p.write_text("# T\n\n## One-line reminder\n\nTight boxes.\n\n## More\nx\n")
            self.assertEqual(annotate.policy_reminder(p), "Tight boxes.")
            self.assertEqual(len(annotate.file_sha256(p)), 64)


@unittest.skipIf(NODE is None, "node not installed")
class TestJsPythonInterop(unittest.TestCase):
    """CSV produced by the page's JS must be read by Python and re-encoded byte-identically (and vice versa)."""

    JS = """
const M = require(process.argv[2]);
const META = [{id:'aaaa',w:1000,h:800,dw:500,dh:400,scale:.5,faces:[{id:'aaaa_0',box:[100,50,40,60],score:.9}]},
              {id:'bbbb',w:10,h:10,dw:10,dh:10,scale:1,faces:[]}];
const mode = process.argv[3];
if (mode === 'encode') {
  const st = M.newState(); st.reviewer = 'Rev, One';
  const a = M.getImage(st, META[0]); a.decision = 'done'; a.updated_at = '2026-03-01T10:00:00.000Z';
  Object.assign(a.faces[0], {status:'accepted', x:101.25, person_name:'Mary "May" Smith, Sr.', certainty:'probable', evidence:'caption on\\nback', reviewer:'Rev, One'});
  const f = M.addManual(st, META[0], {x:12345.68, y:0.1, w:33.5, h:40}, 'Rev, One');
  M.getImage(st, META[1]).decision = 'done';
  process.stdout.write(M.encodeCsv(st, META, [['mode', 'assisted'], ['box_set_sha256', 'ab12']]));
} else {
  const text = require('fs').readFileSync(0, 'utf8');
  const res = M.decodeCsv(text, META, M.newState());
  process.stdout.write(M.encodeCsv(res.state, META, [['mode', res.meta.mode], ['box_set_sha256', res.meta.box_set_sha256]]));
}
"""

    def run_node(self, mode, stdin=""):
        with tempfile.TemporaryDirectory() as d:
            js = Path(d) / "t.js"
            js.write_text(self.JS)
            r = subprocess.run([NODE, str(js), str(ROOT / "cv_experiments" / "js" / "annmath.js"), mode],
                               input=stdin.encode(), capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        return r.stdout.decode()

    def test_js_to_python_to_js(self):
        js_csv = self.run_node("encode")
        meta, rows = annotate.decode_csv(js_csv)
        self.assertEqual(meta, {"mode": "assisted", "box_set_sha256": "ab12"})
        self.assertEqual([r["edited"] for r in rows], ["1", "1", ""])  # moved model box, manual box, image-level row
        self.assertEqual(rows[0]["updated_at"], "2026-03-01T10:00:00.000Z")
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["person_name"], 'Mary "May" Smith, Sr.')
        self.assertEqual(annotate.encode_rows(rows, meta), js_csv)    # Python re-encodes identically
        self.assertEqual(self.run_node("decode", js_csv), js_csv)     # JS import -> export is stable


class Collect(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts, self.ids, self._cur = [], set(), None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        if tag == "script":
            self._cur = [a.get("type", ""), ""]

    def handle_data(self, data):
        if self._cur is not None:
            self._cur[1] += data

    def handle_endtag(self, tag):
        if tag == "script" and self._cur is not None:
            self.scripts.append(tuple(self._cur))
            self._cur = None


class TestPage(unittest.TestCase):
    def test_display_copy_scale_and_exif(self):
        with tempfile.TemporaryDirectory() as t:
            src = Path(t) / "s.jpg"
            im = Image.new("RGB", (400, 200), (200, 10, 10))
            ex = im.getexif()
            ex[0x0112] = 6  # rotate 90: oriented frame is 200 x 400
            im.save(src, exif=ex)
            size = annotate.make_display_copy(src, Path(t) / "out" / "d.jpg", max_edge=100)
            self.assertEqual(size, (200, 400, 50, 100))
            with Image.open(Path(t) / "out" / "d.jpg") as chk:
                self.assertEqual(chk.size, (50, 100))
            meta = annotate.image_meta("x", {"category": "album", "album": ""},
                                       {"faces": [{"face_id": "x_0", "box": [20.0, 40.0, 10.0, 10.0], "score": 0.9}]}, size, "images/x.jpg")
            self.assertAlmostEqual(meta["scale"], 0.25)
            self.assertEqual(meta["faces"][0]["box"], [20.0, 40.0, 10.0, 10.0])  # stays in original pixels
            small = annotate.make_display_copy(src, Path(t) / "o2.jpg", max_edge=1600)
            self.assertEqual(small, (200, 400, 200, 400))  # never upscaled

    def test_html_comment_and_script_end_in_data_are_valid_json_escapes(self):
        names = ["a <!-- b", "x </script> y", "<!--<script>"]
        data = {"page_id": "p", "names": names, "images": [{"id": "aaaa", "category": "album", "album": "", "w": 10, "h": 10,
                                                           "dw": 10, "dh": 10, "scale": 1.0, "src": "images/aaaa.jpg", "faces": []}]}
        html = annotate.render_page(data)
        p = Collect(); p.feed(html)
        payload = [s for t, s in p.scripts if t == "application/json"][0]
        self.assertNotIn("<!--", payload)
        self.assertNotIn("\\!", payload)           # the old '<\\!--' escape is not valid JSON
        self.assertEqual(json.loads(payload)["names"], names)

    def test_page_structure_and_script_syntax(self):
        data = {"page_id": "p", "names": ["A </script> B"], "images": [
            {"id": "aaaa", "category": "album", "album": "", "w": 10, "h": 10, "dw": 10, "dh": 10, "scale": 1.0,
             "src": "images/aaaa.jpg", "faces": []}]}
        html = annotate.render_page(data)
        self.assertNotIn("/*DATA*/", html); self.assertNotIn("/*ANNMATH*/", html); self.assertNotIn("/*APP*/", html)
        self.assertNotIn("http://", html.replace("http://www.w3.org/2000/svg", ""))
        self.assertNotIn("https://", html)
        p = Collect(); p.feed(html)
        for need in ("overlay", "pic", "reviewer", "filter", "b-export", "b-import", "importfile", "f-name", "f-cert", "f-evid", "names",
                     "policy", "modebar", "skip-reason", "merge", "merge-apply", "b-undo", "f-reset", "lock-note"):
            self.assertIn(need, p.ids)
        payload = [s for t, s in p.scripts if t == "application/json"][0]
        self.assertEqual(json.loads(payload)["names"], ["A </script> B"])  # survived escaping
        code = [s for t, s in p.scripts if t == ""]
        self.assertEqual(len(code), 2)
        if NODE:
            for i, c in enumerate(code):
                with tempfile.TemporaryDirectory() as d:
                    f = Path(d) / f"s{i}.js"
                    f.write_text(c)
                    r = subprocess.run([NODE, "--check", str(f)], capture_output=True, text=True)
                    self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
