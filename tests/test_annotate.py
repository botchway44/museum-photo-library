import json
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
        self.assertEqual(annotate.FIELDS, ["image_id", "face_id", "x", "y", "w", "h", "source", "model_face_id", "status",
                                           "person_name", "certainty", "evidence", "reviewer", "image_decision"])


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
  const a = M.getImage(st, META[0]); a.decision = 'done';
  Object.assign(a.faces[0], {status:'accepted', x:101.25, person_name:'Mary "May" Smith, Sr.', certainty:'probable', evidence:'caption on\\nback', reviewer:'Rev, One'});
  const f = M.addManual(st, META[0], {x:12345.68, y:0.1, w:33.5, h:40}, 'Rev, One');
  M.getImage(st, META[1]).decision = 'done';
  process.stdout.write(M.encodeCsv(st, META));
} else {
  const text = require('fs').readFileSync(0, 'utf8');
  const res = M.decodeCsv(text, META, M.newState());
  process.stdout.write(M.encodeCsv(res.state, META));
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
        rows = annotate.decode_rows(js_csv)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["person_name"], 'Mary "May" Smith, Sr.')
        self.assertEqual(annotate.encode_rows(rows), js_csv)          # Python re-encodes identically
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

    def test_page_structure_and_script_syntax(self):
        data = {"page_id": "p", "names": ["A </script> B"], "images": [
            {"id": "aaaa", "category": "album", "album": "", "w": 10, "h": 10, "dw": 10, "dh": 10, "scale": 1.0,
             "src": "images/aaaa.jpg", "faces": []}]}
        html = annotate.render_page(data)
        self.assertNotIn("/*DATA*/", html); self.assertNotIn("/*ANNMATH*/", html); self.assertNotIn("/*APP*/", html)
        self.assertNotIn("http://", html.replace("http://www.w3.org/2000/svg", ""))
        self.assertNotIn("https://", html)
        p = Collect(); p.feed(html)
        for need in ("overlay", "pic", "reviewer", "filter", "b-export", "b-import", "importfile", "f-name", "f-cert", "f-evid", "names"):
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
