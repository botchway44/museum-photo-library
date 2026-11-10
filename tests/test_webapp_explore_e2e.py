"""End-to-end: headless Chrome against the REAL review_server serving webapp/dist: the React Browse, Photo, map and Family screens (+ blind canary)."""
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
    from webapp_rig import Rig
    import web_cdp_explore_react as WX

BUILT = (ROOT / "webapp" / "dist" / "index.html").is_file()


@unittest.skipUnless(HAVE and BUILT and Path(W.CHROME).exists(), "needs the server dependencies, Chrome, websocket-client and a built webapp/dist")
class TestWebappExploreEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rig = Rig().start()
        cls.chrome = W.Chrome(size=(1366, 768))

    @classmethod
    def tearDownClass(cls):
        cls.chrome.close()
        cls.rig.stop()

    def test_explore_scenario(self):
        results = []

        def check(name, ok, detail=""):
            results.append((name, bool(ok), detail))
        blind = sorted(i["id"] for i in self.rig.section["images"] if i.get("blind")) if isinstance(self.rig.section, dict) and "images" in self.rig.section else ["ann00", "ann01", "ann02"]
        cfg = dict(user="review1", pw=self.rig.pw["r1"], newpw="Brand-new-passphrase-77", package=self.rig.package, blind=blind,
                   r2=("review2", self.rig.pw["r2"], "Another-new-passphrase-88"))
        summary = None
        try:
            summary = WX.run(self.chrome, self.rig.base, cfg, check)
        except Exception as e:
            import traceback
            check("scenario aborted: %r" % (e,), False, traceback.format_exc()[-1800:])
        bad = [r for r in results if not r[1]]
        for r in bad:
            print("FAILED:", r[0], "|", str(r[2])[:300])
        print("\nreal-server Chrome React explore scenario: %d checks, %d failed; %s" % (len(results), len(bad), summary))
        self.assertEqual(bad, [], "failed checks: %s\nserver log tail: %s" % (bad, self.rig.log.read_text()[-1500:] if bad else ""))
        self.assertEqual(summary["csp_violations"], 0, summary)
        self.assertEqual(summary["page_errors"], 0, summary)


if __name__ == "__main__":
    unittest.main()
