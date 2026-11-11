"""End-to-end: headless Chrome against the REAL review_server serving webapp/dist: the React Face labelling screen (blind and assisted passes, mouse and touch,
suggestions, conflicts, offline, blind rules in the browser). Skipped without a built webapp/dist."""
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
    import web_cdp_annotate_react as WN

BUILT = (ROOT / "webapp" / "dist" / "index.html").is_file()


@unittest.skipUnless(HAVE and BUILT and Path(W.CHROME).exists(), "needs the server dependencies, Chrome, websocket-client and a built webapp/dist")
class TestWebappAnnotateEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rig = Rig().start()
        cls.chrome = W.Chrome(size=(1366, 768))

    @classmethod
    def tearDownClass(cls):
        cls.chrome.close()
        cls.rig.stop()

    def test_annotate_scenario(self):
        results = []

        def check(name, ok, detail=""):
            results.append((name, bool(ok), detail))
        cfg = dict(user="review1", pw=self.rig.pw["r1"], newpw="Brand-new-passphrase-77", blind=["ann00", "ann01", "ann02"], plain=["ann03", "ann04", "ann05"], groups=["grp00", "grp01"])
        summary = {}
        try:
            summary = WN.run(self.chrome, self.rig.base, cfg, check) or {}
            WN.run_suggest(self.chrome, self.rig.base, cfg, check)
            WN.run_touch(self.chrome, self.rig.base, cfg, check)
        except Exception as e:
            import traceback
            check("scenario aborted: %r" % (e,), False, traceback.format_exc()[-1800:])
        csp = [x for x in self.chrome.diag() if x.startswith("csp:")]
        errs = [x for x in self.chrome.diag() if not x.startswith("csp:")] + WN.console_errors(self.chrome)
        check("no CSP violation on any Face labelling screen", not csp, str(csp[:3]))
        check("no page error, rejection or console error", not errs, str(errs[:5]))
        bad = [r for r in results if not r[1]]
        for r in bad:
            print("FAILED:", r[0], "|", str(r[2])[:300])
        print("\nreal-server Chrome React Face labelling scenario: %d checks, %d failed" % (len(results), len(bad)))
        self.assertEqual(bad, [], "failed checks: %s\nserver log tail: %s" % (bad, self.rig.log.read_text()[-1500:] if bad else ""))


if __name__ == "__main__":
    unittest.main()
