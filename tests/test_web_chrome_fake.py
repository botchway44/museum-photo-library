"""Headless Chrome (via CDP) against the Node fake API server (tests/js/web_fake_server.js) serving review_server/static
under the strict CSP. Drives login, forced password change, every task, undo, reload, offline retry, XSS strings, admin pages.
Skipped when Chrome, node or the `websocket` package is missing (set CHROME to override the Chrome path)."""
import os
import shutil
import subprocess
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
try:
    import websocket  # noqa: F401
    HAVE_WS = True
except ImportError:
    HAVE_WS = False
import web_cdp as W


@unittest.skipUnless(NODE and HAVE_WS and Path(W.CHROME).exists(), "needs node, Chrome and the websocket package")
class TestWebAgainstFakeServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.srv = subprocess.Popen([NODE, str(ROOT / "tests" / "js" / "web_fake_server.js"), "0"], stdout=subprocess.PIPE, text=True)
        line = cls.srv.stdout.readline()
        cls.base = "http://127.0.0.1:%s" % line.split()[1]
        z = Path(cls.tmp.name) / "pkg.zip"
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("data.json", "{}")
        cls.zip = str(z)
        cls.chrome = W.Chrome()

    @classmethod
    def tearDownClass(cls):
        cls.chrome.close()
        cls.srv.terminate()
        cls.srv.wait(10)
        cls.tmp.cleanup()

    def test_full_scenario(self):
        results = []

        def check(name, ok, detail=""):
            results.append((name, bool(ok), detail))
        cfg = dict(admin=("admin", "Admin-password-123"), r1=("rev1", "Initial-pass-1234"), r2=(W.HOSTILE, "Hostile-pass-12345"),
                   newpw="Brand-new-passphrase-77", hostile_display=True, expect_multi=True, search="jpg", zip=self.zip)
        summary = None
        try:
            W.csp_canary(self.chrome, self.base, check)
            summary = W.run_scenario(self.chrome, self.base, cfg, check)
        except Exception as e:  # report what passed so far
            check("scenario aborted: %r" % (e,), False)
        bad = [r for r in results if not r[1]]
        if bad:
            print("last passing checks:", [r[0] for r in results[-6:]])
        print("\nfake-server Chrome scenario: %d checks, %d failed; %s" % (len(results), len(bad), summary))
        self.assertEqual(bad, [], "failed checks: %s" % bad)
        self.assertEqual(summary["csp_violations"], 0)

    def test_tablet_layout_has_no_horizontal_scroll_and_large_targets(self):
        c = self.chrome
        c.send("Emulation.setDeviceMetricsOverride", width=820, height=1180, deviceScaleFactor=1, mobile=False)
        try:
            W.login(c, self.base, "rev2", "Second-pass-12345")
            c.wait("location.pathname.endsWith('home.html')", 15)
            self.assertLessEqual(c.ev("document.documentElement.scrollWidth"), c.ev("window.innerWidth"), "home")
            c.goto(self.base + "/review.html")
            c.wait("window.__review && window.__review.ready()", 15)
            for tab in ("pair", "label", "dup", "alias", "browse"):
                c.click("#tab-" + tab)
                time.sleep(0.6)
                self.assertLessEqual(c.ev("document.documentElement.scrollWidth"), c.ev("window.innerWidth"), tab)
            c.click("#tab-pair")
            c.wait("document.querySelector('#btn-same')")
            self.assertGreaterEqual(c.ev("document.querySelector('#btn-same').getBoundingClientRect().height"), 44)
            # every labelled control has a label
            c.click("#tab-label")
            c.wait("document.getElementById('corrected')")
            self.assertTrue(c.ev("!!document.querySelector('label[for=corrected]')"))
            c.click("#btn-note")
            c.wait("document.querySelector('.overlay #note')")
            self.assertTrue(c.ev("!!document.querySelector('label[for=note]')"))
            c.key("Escape")
            self.assertEqual([d for d in c.diag() if d.startswith("csp")], [])
        finally:
            c.send("Emulation.clearDeviceMetricsOverride")


if __name__ == "__main__":
    unittest.main()
