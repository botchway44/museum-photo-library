"""Open dropdown lists: plain rows, one panel (see web_cdp_dropdowns.py). Skipped without a built webapp/dist."""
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
    import web_cdp_dropdowns as M

BUILT = (ROOT / "webapp" / "dist" / "index.html").is_file()


@unittest.skipUnless(HAVE and BUILT and Path(W.CHROME).exists(), "needs the server dependencies, Chrome, websocket-client and a built webapp/dist")
class TestWebappDropdowns(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rig = PhotoRig().start()
        cls.chrome = W.Chrome(size=(1024, 768))

    @classmethod
    def tearDownClass(cls):
        cls.chrome.close()
        cls.rig.stop()

    def test_dropdowns(self):
        res = M.run(self.chrome, self.rig)
        failed = ["%s -> %s" % (n, d) for n, ok, d in res if not ok]
        self.assertFalse(failed, "\n".join(failed))
        self.assertGreaterEqual(len(res), 22)
        self.assertEqual(self.chrome.diag(), [], "CSP violations or page errors")
