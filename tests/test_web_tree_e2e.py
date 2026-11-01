"""End-to-end: headless Chrome (CDP) against the REAL review_server with a synthetic package (names, album folders, faces, neighbours; about 270 photographs).
Hierarchy, Picture tree and Family tree, the relationship popup form, the Trees menu and the Home entries must fit 1366x768 and 1024x768 in the light and
the dark scheme without page scrolling, popups must trap focus, close with Esc and give focus back, the trees must follow the keyboard pattern, confirmed
and proposed family lines must look different, nothing may name the blind subset, and no page may cause a CSP violation.
Set TREE_SHOTS=<folder> to also write screenshots at 1366x768 (synthetic data only); TREE_QUICK=1 runs one size, light only."""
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
    import web_cdp_tree as WT


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@unittest.skipUnless(HAVE and Path(W.CHROME).exists(), "needs the server dependencies (fastapi, uvicorn, argon2), Chrome, Pillow and websocket-client")
class TestTreesEndToEnd(unittest.TestCase):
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
        leads = []
        for im in cls.data["images"]:
            if im["id"] not in cls.blind and im.get("lead") and im["lead"] not in leads:
                leads.append(im["lead"])
        cls.people = [leads[0], leads[1], leads[2], leads[3], leads[4], leads[-1]]
        cls.seed_relationships()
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
    def seed_relationships(cls):
        """review2 and review3 both say people[0] is a parent of people[1] and the spouse of people[2]: two confirmed lines. review2 alone says
        people[1] is a sibling of people[3] and people[2] a parent of people[4]: two proposed lines (the reviewer under test can agree with one)."""
        from review_server import db, routes_tree as R
        conn = db.connect(cls.data_dir / "review.sqlite3")
        try:
            uid = {r["username"]: r["id"] for r in conn.execute("SELECT id, username FROM users")}
            norm = lambda s: " ".join(s.lower().split())      # noqa: E731
            p = [norm(x) for x in cls.people]

            def add(user, a, kind, b):
                ck, ca, cb = R.canonical(kind, a, b)
                conn.execute("INSERT INTO relationships(key_a,key_b,kind,canon,stance,entered_by,source_note,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                             (a, b, kind, R.canon_str(ck, ca, cb), "agree", uid[user], "", "2026-10-30T10:00:00.000Z", "2026-10-30T10:00:00.000Z"))
            for u in ("review2", "review3"):
                add(u, p[0], "parent", p[1])
                add(u, p[0], "spouse", p[2])
            add("review2", p[1], "sibling", p[3])
            add("review2", p[2], "parent", p[4])
        finally:
            conn.close()

    @classmethod
    def tearDownClass(cls):
        cls.chrome.close()
        cls.srv.terminate()
        cls.srv.wait(10)
        cls.tmp.cleanup()

    def test_hierarchy_picture_tree_family_tree_and_the_relationship_form(self):
        results = []

        def check(name, ok, detail=""):
            results.append((name, bool(ok), detail))
        shots = os.environ.get("TREE_SHOTS")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        first_plain = [i for i in self.data["images"] if i["id"] == "img01"][0]
        cfg = dict(r1=("review1", self.pw["r1"]), newpw="Brand-new-passphrase-77", shots=shots, canary=CANARY_LEAD, blind_id=sorted(self.blind)[0], blind_ids=sorted(self.blind),
                   people=self.people, photo_lead=first_plain["lead"] or self.people[0])
        if os.environ.get("TREE_QUICK"):
            cfg.update(sizes=[(1366, 768)], schemes=("light",))
        summary = None
        try:
            W.csp_canary(self.chrome, self.base, check)
            summary = WT.run(self.chrome, self.base, cfg, check)
        except Exception as e:
            import traceback
            check("scenario aborted: %r" % (e,), False, traceback.format_exc()[-1800:])
        bad = [r for r in results if not r[1]]
        for r in bad:
            print("FAILED:", r[0], "|", r[2][:400])
        print("\nreal-server Chrome tree-pages scenario: %d checks, %d failed; %s" % (len(results), len(bad), summary))
        self.assertEqual(bad, [], "failed checks: %s\nserver log tail: %s" % (bad[:5], self.log.read_text()[-800:] if bad else ""))
        self.assertEqual(summary["csp_violations"], 0)
        self.assertEqual(summary["page_errors"], 0)


if __name__ == "__main__":
    unittest.main()
