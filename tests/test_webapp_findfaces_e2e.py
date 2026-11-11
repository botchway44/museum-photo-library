"""End-to-end: headless Chrome against the REAL review_server (fake face engine, synthetic gallery) serving webapp/dist: the React Find faces screen, off by default, switched on
by an administrator, used by a reviewer (scenario in web_cdp_findfaces_react.py)."""
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
try:
    import websocket  # noqa: F401
    import fastapi, uvicorn, argon2  # noqa: F401
    from PIL import Image
    HAVE = True
except ImportError:
    HAVE = False
import web_cdp as W
if HAVE:
    from webapp_rig import PhotoRig
    import web_cdp_findfaces_react as WF

BUILT = (ROOT / "webapp" / "dist" / "index.html").is_file()


@unittest.skipUnless(HAVE and BUILT and Path(W.CHROME).exists(), "needs the server dependencies, Chrome, Pillow, websocket-client and a built webapp/dist")
class TestWebappFindFacesEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rig = PhotoRig().start()
        cls.chrome = W.Chrome(size=(1366, 768))
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        cls.picture = t / "upload-test.jpg"
        im = Image.new("RGB", (480, 320), (80, 120, 160))
        for x in range(0, 480, 9):
            for y in range(0, 320, 7):
                im.putpixel((x, y), ((x * 2) % 256, (y * 3) % 256, 200))
        im.save(cls.picture, "JPEG")
        cls.textfile = t / "notes.txt"
        cls.textfile.write_text("not a picture")

    @classmethod
    def tearDownClass(cls):
        cls.chrome.close()
        cls.rig.stop()
        cls.tmp.cleanup()

    def test_findfaces_scenario(self):
        results = []

        def check(name, ok, detail=""):
            results.append((name, bool(ok), detail))
        summary = {}
        try:
            summary = WF.run(self.chrome, self.rig, self.picture, self.textfile, check)
        except Exception as e:
            import traceback
            check("scenario aborted: %r" % (e,), False, traceback.format_exc()[-1800:])
        bad = [r for r in results if not r[1]]
        for r in bad:
            print("FAILED:", r[0], "|", str(r[2])[:300])
        print("\nreal-server Chrome React Find faces scenario: %d checks, %d failed; %s" % (len(results), len(bad), summary))
        self.assertEqual(bad, [], "failed checks: %s\nserver log tail: %s" % (bad, self.rig.log.read_text()[-1500:] if bad else ""))
        self.assertEqual(summary.get("csp_violations"), 0, summary)
        self.assertEqual(summary.get("page_errors"), 0, summary)


if __name__ == "__main__":
    unittest.main()
