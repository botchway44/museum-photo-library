"""End-to-end: headless Chrome (CDP) against the REAL review_server (python -m review_server serve) on a random port with a
temp data dir, a synthetic package, an admin and two reviewers. Skipped if the server's dependencies, Chrome or node-free
prerequisites are missing."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import zipfile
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
    from server_helpers import make_package


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def zip_dir(folder, out):
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(Path(folder).rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(folder).as_posix())


@unittest.skipUnless(HAVE and Path(W.CHROME).exists(), "needs the server dependencies (fastapi, uvicorn, argon2), Chrome and websocket-client")
class TestWebEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        cls.data = t / "data"
        pkg = t / "pkg"
        d = make_package(pkg, n=12)
        # give the first photo a second face so the multi-face label flow is exercised
        d["images"][0]["faces"].append(dict(id="img00_1", x=40, y=10, w=10, h=10, score=0.8, sug=[]))
        d["labels"][0]["nf"] = 2
        (pkg / "data.json").write_text(json.dumps(d))
        (pkg / "crops" / "img00_1.jpg").write_bytes((pkg / "crops" / "img00_0.jpg").read_bytes())
        pkg2 = t / "pkg2"
        make_package(pkg2, package_id="zzz999zzz999", n=12)
        cls.zip = t / "pkg2.zip"
        zip_dir(pkg2, cls.zip)
        cls.env = dict(os.environ, REVIEW_INSECURE_COOKIES="1", REVIEW_SECRET_KEY="k" * 40, REVIEW_DATA_DIR=str(cls.data), REVIEW_ENV="dev")
        cls.pw = dict(admin="Violet-tractor-lantern-9", r1="Initial-pass-1234", r2="Second-initial-1234")

        def cli(*args, **env):
            r = subprocess.run([sys.executable, "-m", "review_server", "--data-dir", str(cls.data)] + list(args), cwd=ROOT,
                               env=dict(cls.env, **env), capture_output=True, text=True)
            assert r.returncode == 0, r.stdout + r.stderr
        cli("create-admin", "boss", "--display-name", "The Boss", REVIEW_ADMIN_PASSWORD=cls.pw["admin"])
        cli("create-user", "review1", "--display-name", "Reviewer One", REVIEW_USER_PASSWORD=cls.pw["r1"])
        cli("create-user", "review2", "--display-name", W.HOSTILE, REVIEW_USER_PASSWORD=cls.pw["r2"])
        cli("import-package", str(pkg))
        port = free_port()
        cls.base = "http://127.0.0.1:%d" % port
        cls.srv = subprocess.Popen([sys.executable, "-m", "review_server", "--data-dir", str(cls.data), "serve", "--port", str(port)],
                                   cwd=ROOT, env=cls.env, stdout=subprocess.DEVNULL, stderr=open(t / 'server.log', 'wb'))
        cls.log = t / 'server.log'
        for _ in range(100):
            try:
                urllib.request.urlopen(cls.base + "/healthz", timeout=1)
                break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("server did not start")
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
        cfg = dict(admin=("boss", self.pw["admin"]), r1=("review1", self.pw["r1"]), r2=("review2", self.pw["r2"]),
                   newpw="Brand-new-passphrase-77", hostile_display=True, expect_multi=True, search="img", zip=str(self.zip))
        summary = None
        try:
            W.csp_canary(self.chrome, self.base, check)
            summary = W.run_scenario(self.chrome, self.base, cfg, check)
        except Exception as e:
            check("scenario aborted: %r" % (e,), False)
        bad = [r for r in results if not r[1]]
        if bad:
            print("last passing checks:", [r[0] for r in results[-6:]])
        print("\nreal-server Chrome scenario: %d checks, %d failed; %s" % (len(results), len(bad), summary))
        self.assertEqual(bad, [], "failed checks: %s\nserver log tail: %s" % (bad, self.log.read_text()[-1500:] if bad else ""))
        self.assertEqual(summary["csp_violations"], 0)


if __name__ == "__main__":
    unittest.main()
