"""Accessibility scan of every screen and dialog of the React app (axe-core plus scripted checks, see web_cdp_a11y.py and docs/reference/ACCESSIBILITY.md), landscape 1024x768 and
portrait 768x1024, headless Chrome against the REAL review server with a synthetic package. Fails on any axe violation, an unnamed control, a target under 48 px, a control
without a visible focus indicator, a toast without a live region, state shown by colour alone, a dialog that traps or loses focus, or an animation under reduced motion.
Skipped without a built webapp/dist or webapp/node_modules/axe-core. Takes a few minutes; `A11Y_ONLY="Home,Browse"` limits it to screens whose name contains those words."""
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
try:
    import websocket  # noqa: F401
    import fastapi, uvicorn, argon2  # noqa: F401
    HAVE = True
except ImportError:
    HAVE = False
import web_cdp as W
if HAVE:
    from webapp_rig import PhotoRig
    import web_cdp_a11y as A

BUILT = (ROOT / "webapp" / "dist" / "index.html").is_file() and (ROOT / "webapp" / "node_modules" / "axe-core" / "axe.min.js").is_file()

# things the scan reports but that are decided, not defects (each is explained in docs/reference/ACCESSIBILITY.md)
# the combobox caret: the list opens with the arrow keys (ARIA combobox pattern); the tile-size switch is a radio group: Tab reaches the chosen size, the arrow keys move to the other one
KNOWN_NOT_IN_TAB_ORDER = {"BUTTON:Show known names", "BUTTON:Smaller tiles, more on the", "BUTTON:Larger tiles, fewer on the"}


@unittest.skipUnless(HAVE and BUILT and Path(W.CHROME).exists(), "needs the server dependencies, Chrome, websocket-client, a built webapp/dist and axe-core in webapp/node_modules")
class TestWebappAccessibility(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rig = PhotoRig().start()
        cls.chrome = W.Chrome(size=(1024, 768))

    @classmethod
    def tearDownClass(cls):
        cls.chrome.close()
        cls.rig.stop()

    def test_every_screen_and_dialog(self):
        out = Path(tempfile.mkdtemp()) / "a11y.json"
        res = A.run(self.chrome, self.rig, str(out))["results"]
        problems = []
        for r in res:
            where = "%s [%s]" % (r["stop"], r["viewport"].split()[0])
            if "error" in r:
                problems.append("%s: could not be scanned: %s" % (where, r["error"][:200]))
                continue
            for v in r["axe"]["violations"]:
                problems.append("%s: axe %s (%s) on %d elements, e.g. %s" % (where, v["id"], v["impact"], v["count"], v["nodes"][0]["t"]))
            if r["names"]["bad"]:
                problems.append("%s: controls without a name: %s" % (where, r["names"]["bad"][:3]))
            if r["targets"]["bad"]:
                problems.append("%s: targets under 48 px: %s" % (where, r["targets"]["bad"][:3]))
            if r["live"]["bad"]:
                problems.append("%s: toast or notice without a live region: %s" % (where, r["live"]["bad"][:3]))
            if r.get("focus_problems"):
                problems.append("%s: no visible focus on: %s" % (where, r["focus_problems"][:3]))
            miss = [x for x in r.get("not_reached_by_tab") or [] if x not in KNOWN_NOT_IN_TAB_ORDER]
            if miss:
                problems.append("%s: Tab never reaches: %s" % (where, miss[:3]))
            if r["colour_only"]["candidates"]:
                problems.append("%s: state by colour alone (candidates): %s" % (where, r["colour_only"]["candidates"][:3]))
            b = r.get("dialog_behaviour")
            if b:
                bad = [k for k in ("focus_moved_in", "tab_stays_inside", "esc_closes") if not b[k]]
                if not b["focus_returns"] and not (b.get("chained") and b.get("focus_after", "").startswith(("BUTTON", "A:", "MAIN"))):
                    bad.append("focus_returns")
                if b["esc_presses"] > 2:
                    bad.append("needs more than two Escape presses")
                if bad:
                    problems.append("%s: dialog keyboard behaviour: %s %s" % (where, bad, b))
            m = r.get("motion_reduce")
            if m and (m["running"] or m["animated"]):
                problems.append("%s: still animating under reduced motion: %s" % (where, m))
            z = r.get("zoom200")
            if z and (z["unreachable"] or z["hscroll"]):
                problems.append("%s: at 200%% text a control cannot be reached or the page scrolls sideways: %s" % (where, z))
        # at least the whole list was scanned
        self.assertGreaterEqual(len(res), 2 * (40 if not os.environ.get("A11Y_ONLY") else 1))
        self.assertEqual(problems, [], "\n".join(problems[:40]))


if __name__ == "__main__":
    unittest.main()
