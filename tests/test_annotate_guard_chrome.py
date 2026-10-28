"""Headless Chrome (CDP) on a synthetic local annotation page (blind mode, 3 images, file://): the banner, the export guard dialog
(counts, Mark-as-done / No-faces choices, Cancel changes nothing), the leave-page warning on unexported changes, and the CSV (same
header, no row for a never-opened image). Skipped when Chrome or the websocket package is missing."""
import json
import tempfile
import time
import unittest
from pathlib import Path

try:
    import websocket  # noqa: F401
    HAVE_WS = True
except ImportError:
    HAVE_WS = False
import web_cdp as W
from cv_experiments import annotate, detscore


def meta(i):
    return {"id": "img%d" % i, "category": "album", "album": "", "w": 800, "h": 600, "dw": 800, "dh": 600, "scale": 1.0, "src": "img%d.jpg" % i, "faces": []}


def mouse(c, typ, x, y, buttons=0):
    c.send("Input.dispatchMouseEvent", type=typ, x=x, y=y, button="none" if typ == "mouseMoved" else "left", buttons=buttons, clickCount=0 if typ == "mouseMoved" else 1)


def screen_of(c, ox, oy):
    v = c.ev("(function(){var r=document.getElementById('overlay').getBoundingClientRect(),vp=__annotate.view().vp;return [r.left,r.top,vp.s,vp.pan.x,vp.pan.y]})()")
    return v[0] + ox * v[2] + v[3], v[1] + oy * v[2] + v[4]


def draw(c, a, b):
    x0, y0 = screen_of(c, *a)
    x1, y1 = screen_of(c, *b)
    mouse(c, "mouseMoved", x0, y0)
    mouse(c, "mousePressed", x0, y0, 1)
    for k in range(1, 6):
        mouse(c, "mouseMoved", x0 + (x1 - x0) * k / 5, y0 + (y1 - y0) * k / 5, 1)
    mouse(c, "mouseReleased", x1, y1)
    time.sleep(0.1)


@unittest.skipUnless(HAVE_WS and Path(W.CHROME).exists(), "needs Chrome and the websocket package")
class TestLocalPageGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        metas = [meta(i) for i in (1, 2, 3)]
        data = {"page_id": "synthetic0001", "mode": "blind", "images": metas, "box_set_hash": "h" * 64, "blind_box_set_hash": "h" * 64,
                "names": [], "policy_sha256": "p" * 64, "policy_line": "synthetic"}
        cls.page = Path(cls.tmp.name) / "blind.html"
        cls.page.write_text(annotate.render_page(data), encoding="utf-8")
        cls.chrome = W.Chrome()

    @classmethod
    def tearDownClass(cls):
        cls.chrome.close()
        cls.tmp.cleanup()

    def unload_prevented(self):
        return self.c.ev("(function(){var e=new Event('beforeunload',{cancelable:true});window.dispatchEvent(e);return e.defaultPrevented})()")

    def test_guard_flow(self):
        c = self.c = self.chrome
        c.goto(self.page.as_uri())
        c.ev("localStorage.clear()")
        c.goto(self.page.as_uri())
        c.wait("window.__annotate && __annotate.current()", 10)
        banner = lambda: c.ev("document.getElementById('guard-banner').textContent")  # noqa: E731
        self.assertIn("3 of 3 images not marked done or skipped", banner())
        self.assertIn("Last exported: never", banner())
        self.assertFalse(self.unload_prevented())                      # nothing changed yet: no warning
        c.type_into("#reviewer", "tester")
        # img1: draw one box; img2: opened, no boxes; img3: never opened
        draw(c, (100, 100), (200, 220))
        self.assertEqual(c.ev("__annotate.state().images.img1.faces.length"), 1)
        self.assertIn("never, 1 change not exported", banner())
        self.assertEqual(c.ev("document.getElementById('guard-banner').className"), "alert")
        self.assertTrue(self.unload_prevented())                       # unexported changes: leave-page warning, storage working or not
        c.click("#next")
        c.wait("__annotate.current()==='img2'", 5)
        self.assertEqual(c.ev("__annotate.state().images.img2.faces.length"), 0)
        # Export with undecided images: dialog, nothing changed, nothing exported
        c.click("#b-export")
        self.assertFalse(c.ev("document.getElementById('guard').hidden"))
        body = c.ev("document.getElementById('guard-body').textContent")
        self.assertIn("3 of 3 images are not marked done or skipped", body)
        self.assertIn("1 have boxes", body); self.assertIn("1 were opened but have no face boxes", body); self.assertIn("1 were never opened", body)
        self.assertIn("(1)", c.ev("document.getElementById('g-boxes').textContent"))
        self.assertEqual(c.ev("[__annotate.state().images.img1.decision, __annotate.state().images.img2.decision]"), ["", ""])
        c.click("#g-cancel")
        self.assertTrue(c.ev("document.getElementById('guard').hidden"))
        self.assertEqual(c.ev("__annotate.state().images.img1.decision"), "")      # Cancel changed nothing
        self.assertEqual(c.ev("__annotate.changes()"), 1)
        # choose: boxes -> done, no-box image -> skip no-faces-visible, then export
        c.click("#b-export")
        c.click("#g-boxes")
        self.assertEqual(c.ev("__annotate.state().images.img1.decision"), "done")
        self.assertEqual(c.ev("__annotate.state().images.img2.decision"), "")      # a different bucket is untouched
        self.assertFalse(c.ev("document.getElementById('guard').hidden"))          # dialog stays open for the next choice
        self.assertTrue(c.ev("document.getElementById('g-boxes').hidden"))
        c.click("#g-nobox-skip")
        self.assertEqual(c.ev("[__annotate.state().images.img2.decision, __annotate.state().images.img2.skip_reason]"), ["skip", "no-faces-visible"])
        c.click("#g-any")
        self.assertTrue(c.ev("document.getElementById('guard').hidden"))
        self.assertEqual(c.ev("__annotate.changes()"), 0)
        self.assertRegex(banner(), r"1 of 3 images not marked done or skipped.*Last exported: \d\d:\d\d, 0 changes since export")
        self.assertFalse(self.unload_prevented())
        csv_text = c.ev("__annotate.exportText()")
        lines = [ln for ln in csv_text.split("\r\n") if ln and not ln.startswith("#")]
        self.assertEqual(lines[0], ",".join(annotate.FIELDS))
        ids = {ln.split(",")[0] for ln in lines[1:]}
        self.assertEqual(ids, {"img1", "img2"})                                       # the never-opened image has no row (schema and scorer input unchanged)
        parsed = detscore.load_image_annotations(annotate.decode_rows(csv_text))             # what the scorer reads
        self.assertEqual({k: (v["decision"], v["skip_reason"], len(v["gt"])) for k, v in parsed.items()},
                         {"img1": ("done", "", 1), "img2": ("skip", "no-faces-visible", 0)})
        # export state survives a reload; a later edit warns again
        c.goto(self.page.as_uri())
        c.wait("window.__annotate && __annotate.current()", 10)
        self.assertRegex(banner(), r"Last exported: \d\d:\d\d, 0 changes")
        self.assertEqual(c.ev("__annotate.state().images.img1.decision"), "done")
        self.assertEqual(c.diag(), [])                                 # no page errors


if __name__ == "__main__":
    unittest.main()
