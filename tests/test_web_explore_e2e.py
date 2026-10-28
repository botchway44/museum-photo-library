"""End-to-end: headless Chrome (CDP) against the REAL review_server with a synthetic package that has names, album folders, face boxes, suggestions
and 'looks like' neighbours (about 270 photographs). Browse, the Photo page, the preview / more-like-this / flag popups and the Graph must fit
1366x768 and 1024x768 in the light and the dark scheme without page scrolling, popups must trap focus, close with Esc and give focus back, the graph
must draw dashed / solid / dotted lines from the reviewers' answers, say when it is truncated, and no page may cause a CSP violation.
Set EXPLORE_SHOTS=<folder> to also write screenshots at 1366x768 (synthetic data only); EXPLORE_QUICK=1 runs one size, light only."""
import json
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
    from explore_helpers import CANARY_LEAD, make_visual_package
    import web_cdp_explore as WE


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@unittest.skipUnless(HAVE and Path(W.CHROME).exists(), "needs the server dependencies (fastapi, uvicorn, argon2), Chrome, Pillow and websocket-client")
class TestExploreEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        cls.data_dir = t / "data"
        cls.pkg = t / "pkg"
        cls.data, cls.blind = make_visual_package(cls.pkg, n_extra=200)
        cls.env = dict(os.environ, REVIEW_INSECURE_COOKIES="1", REVIEW_SECRET_KEY="k" * 40, REVIEW_DATA_DIR=str(cls.data_dir), REVIEW_ENV="dev")
        cls.pw = dict(r1="Initial-pass-1234", admin="Violet-tractor-lantern-9")

        def cli(*args, **env):
            r = subprocess.run([sys.executable, "-m", "review_server", "--data-dir", str(cls.data_dir)] + list(args), cwd=ROOT, env=dict(cls.env, **env), capture_output=True, text=True)
            assert r.returncode == 0, r.stdout + r.stderr
        cli("create-admin", "boss", "--display-name", "The Boss", REVIEW_ADMIN_PASSWORD=cls.pw["admin"])
        cli("create-user", "review1", "--display-name", "Reviewer One", REVIEW_USER_PASSWORD=cls.pw["r1"])
        cli("create-user", "review2", "--display-name", "Reviewer Two", REVIEW_USER_PASSWORD="Other-pass-123456")
        cli("create-user", "review3", "--display-name", "Reviewer Three", REVIEW_USER_PASSWORD="Third-pass-1234567")
        cli("import-package", str(cls.pkg))
        cls.seed_answers()
        port = free_port()
        cls.base = "http://127.0.0.1:%d" % port
        cls.log = t / "server.log"
        cls.srv = subprocess.Popen([sys.executable, "-m", "review_server", "--data-dir", str(cls.data_dir), "serve", "--port", str(port)],
                                   cwd=ROOT, env=cls.env, stdout=subprocess.DEVNULL, stderr=open(cls.log, "wb"))
        for _ in range(100):
            try:
                urllib.request.urlopen(cls.base + "/healthz", timeout=1)
                break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("server did not start")
        cls.chrome = W.Chrome(size=(1366, 768))

    @classmethod
    def seed_answers(cls):
        """Two reviewers say 'same' to the pair img01-img02 and two say 'different' to img02-img03: one confirmed and one rejected line."""
        from review_server import db
        conn = db.connect(cls.data_dir / "review.sqlite3")
        try:
            pid = conn.execute("SELECT package_id FROM packages WHERE active=1").fetchone()["package_id"]
            uid = {r["username"]: r["id"] for r in conn.execute("SELECT id, username FROM users")}
            pairs = {(p["fa"], p["fb"]): p["id"] for p in cls.data["pairs"]}
            same, diff = pairs[("img01_0", "img02_0")], pairs[("img02_0", "img03_0")]
            for u, item, dec in (("review2", same, "same"), ("review3", same, "same"), ("review2", diff, "different"), ("review3", diff, "different")):
                conn.execute("INSERT INTO decisions(user_id, package_id, task, item_id, decision, note, details_used, face_id, corrected_name, client_ts, updated_at) "
                             "VALUES (?,?,?,?,?,'',0,'','','','2026-10-28T10:00:00.000Z')", (uid[u], pid, "pair", item, dec))
        finally:
            conn.close()

    @classmethod
    def tearDownClass(cls):
        cls.chrome.close()
        cls.srv.terminate()
        cls.srv.wait(10)
        cls.tmp.cleanup()

    def test_browse_photo_popups_and_graph(self):
        results = []

        def check(name, ok, detail=""):
            results.append((name, bool(ok), detail))
        shots = os.environ.get("EXPLORE_SHOTS")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        images = {i["id"]: i for i in self.data["images"]}
        photo = [i for i in self.data["images"] if i["id"] == "img01"][0]
        cfg = dict(r1=("review1", self.pw["r1"]), newpw="Brand-new-passphrase-77", shots=shots, photo_id=photo["id"], canary=CANARY_LEAD, blind_id=sorted(self.blind)[0],
                   confirm_center="img02", n_plain=len([i for i in self.data["images"] if i["id"] not in self.blind]) - 1, plain_ids=[i for i in images if i not in self.blind])
        if os.environ.get("EXPLORE_QUICK"):
            cfg.update(sizes=[(1366, 768)], schemes=("light",))
        summary = None
        try:
            W.csp_canary(self.chrome, self.base, check)
            summary = WE.run(self.chrome, self.base, cfg, check)
        except Exception as e:
            import traceback
            check("scenario aborted: %r" % (e,), False, traceback.format_exc()[-1800:])
        bad = [r for r in results if not r[1]]
        for r in bad:
            print("FAILED:", r[0], "|", r[2][:400])
        print("\nreal-server Chrome Browse/Photo/Graph scenario: %d checks, %d failed; %s" % (len(results), len(bad), summary))
        self.assertEqual(bad, [], "failed checks: %s\nserver log tail: %s" % (bad[:5], self.log.read_text()[-800:] if bad else ""))
        self.assertEqual(summary["csp_violations"], 0)
        self.assertEqual(summary["page_errors"], 0)


if __name__ == "__main__":
    unittest.main()
