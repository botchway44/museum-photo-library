"""End-to-end: headless Chrome (CDP) against the REAL review_server with a synthetic package (review tasks + face-labelling section with suggestions
and one control face). Covers sign-in -> home -> a task -> back with progress updated, the guided tour, zoom, the cheat sheet, undo and the Saved
feedback, the done state, Help, dark mode, tablet width, reviewer isolation, the admin team page, and zero CSP violations. Synthetic data only."""
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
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
    from annotate_helpers import annotate_images, make_annotate_package
    import web_cdp_home as WH


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@unittest.skipUnless(HAVE and Path(W.CHROME).exists(), "needs the server dependencies (fastapi, uvicorn, argon2), Chrome and websocket-client")
class TestHomeEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        cls.data = t / "data"
        cls.pkg = t / "pkg"
        imgs = annotate_images(3, 3, None, 2)
        cls.control_face = "ann04_0"
        cls.package, cls.section = make_annotate_package(cls.pkg, imgs, suggest={"controls": [cls.control_face]})
        cls.env = dict(os.environ, REVIEW_INSECURE_COOKIES="1", REVIEW_SECRET_KEY="k" * 40, REVIEW_DATA_DIR=str(cls.data), REVIEW_ENV="dev",
                       REVIEW_HELP_CONTACT="Pat Example, pat@example.org")
        cls.pw = dict(admin="Violet-tractor-lantern-9", r1="Initial-pass-1234", r2="Second-initial-1234")

        def cli(*args, **env):
            r = subprocess.run([sys.executable, "-m", "review_server", "--data-dir", str(cls.data)] + list(args), cwd=ROOT,
                               env=dict(cls.env, **env), capture_output=True, text=True)
            assert r.returncode == 0, r.stdout + r.stderr
        cli("create-admin", "boss", "--display-name", "The Boss", REVIEW_ADMIN_PASSWORD=cls.pw["admin"])
        cli("create-user", "review1", "--display-name", "Reviewer One", REVIEW_USER_PASSWORD=cls.pw["r1"])
        cli("create-user", "review2", "--display-name", W.HOSTILE, REVIEW_USER_PASSWORD=cls.pw["r2"])
        cli("import-package", str(cls.pkg))
        port = free_port()
        cls.base = "http://127.0.0.1:%d" % port
        cls.log = t / "server.log"
        cls.srv = subprocess.Popen([sys.executable, "-m", "review_server", "--data-dir", str(cls.data), "serve", "--port", str(port)],
                                   cwd=ROOT, env=cls.env, stdout=subprocess.DEVNULL, stderr=open(cls.log, "wb"))
        for _ in range(100):
            try:
                urllib.request.urlopen(cls.base + "/healthz", timeout=1)
                break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("server did not start")
        cls.chrome = W.Chrome(size=(1280, 900))

    @classmethod
    def tearDownClass(cls):
        cls.chrome.close()
        cls.srv.terminate()
        cls.srv.wait(10)
        cls.tmp.cleanup()

    def test_home_scenario(self):
        results = []

        def check(name, ok, detail=""):
            results.append((name, bool(ok), detail))
        cfg = dict(r1=("review1", self.pw["r1"]), r2=("review2", self.pw["r2"]), admin=("boss", self.pw["admin"]), newpw="Brand-new-passphrase-77",
                   control_face=self.control_face, n_alias=len(self.package["aliases"]))
        summary = None
        try:
            W.csp_canary(self.chrome, self.base, check)
            summary = WH.run(self.chrome, self.base, cfg, check)
        except Exception as e:
            import traceback
            check("scenario aborted: %r" % (e,), False, traceback.format_exc()[-1500:])
        bad = [r for r in results if not r[1]]
        if bad:
            print("last passing checks:", [r[0] for r in results[-6:]])
        print("\nreal-server Chrome home scenario: %d checks, %d failed; %s" % (len(results), len(bad), summary))
        self.assertEqual(bad, [], "failed checks: %s\nserver log tail: %s" % (bad, self.log.read_text()[-1500:] if bad else ""))
        self.assertEqual(summary["csp_violations"], 0)
        self.assertEqual(summary["page_errors"], 0)


if __name__ == "__main__":
    unittest.main()
