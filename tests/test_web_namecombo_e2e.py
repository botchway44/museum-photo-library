"""End-to-end: the name combobox in headless Chrome (CDP, real key and mouse events) against the REAL review_server with a synthetic package: 'Is the name
right?' and Face labelling (blind pass, assisted pass, 'Someone else') at 1366x768 and 1024x768. Opens by typing and by arrow key, chooses by Enter and by mouse,
Esc closes, free text kept, 'New name' tag and 'Did you mean' hint, list inside the viewport, no page scroll, shortcuts off while typing, 0 CSP violations.
Set NC_SHOTS=<folder> to also write screenshots. Synthetic data only."""
import json
import os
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
    from explore_helpers import decorate
    from test_web_layout_e2e import free_port
    import web_cdp_namecombo as WN

# twelve plain photographs get these file-name leads (known names); the blind photographs get a canary name (decorate)
LEADS = ["Ada Lovelace", "Ada Lovelace", "Ada Byron", "Adam Smith", "Adele Goldberg", "Agnes Varda", "Alan Turing", "Albert Stone", "Alice Walker", "Amy Johnson", "Grace Hopper", "Anna Maryland"]
LABEL_NAME = "Agnes Varda"      # the file name of the label item: it must not be offered first or pre-selected


@unittest.skipUnless(HAVE and Path(W.CHROME).exists(), "needs the server dependencies (fastapi, uvicorn, argon2), Chrome and websocket-client")
class TestNameComboEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        cls.data_dir, cls.pkg = t / "data", t / "pkg"
        imgs = annotate_images(3, 3, None, 2)
        data, _ = make_annotate_package(cls.pkg, imgs, suggest={})
        blind = {i["id"] for i in imgs if i["blind"]}
        decorate(cls.pkg, blind)
        data = json.loads((cls.pkg / "data.json").read_text())
        for im, lead in zip([i for i in data["images"] if i["id"].startswith("img")], LEADS):
            im["lead"] = lead
        data["labels"][0]["name"] = LABEL_NAME
        cls.label_item = data["labels"][0]["id"]
        (cls.pkg / "data.json").write_text(json.dumps(data))
        cls.env = dict(os.environ, REVIEW_INSECURE_COOKIES="1", REVIEW_SECRET_KEY="k" * 40, REVIEW_DATA_DIR=str(cls.data_dir), REVIEW_ENV="dev")
        cls.pw = "Initial-pass-1234"

        def cli(*args, **env):
            r = subprocess.run([sys.executable, "-m", "review_server", "--data-dir", str(cls.data_dir)] + list(args), cwd=ROOT, env=dict(cls.env, **env), capture_output=True, text=True)
            assert r.returncode == 0, r.stdout + r.stderr
        cli("create-admin", "boss", "--display-name", "The Boss", REVIEW_ADMIN_PASSWORD="Violet-tractor-lantern-9")
        cli("create-user", "review1", "--display-name", "Reviewer One", REVIEW_USER_PASSWORD=cls.pw)
        cli("import-package", str(cls.pkg))
        port = free_port()
        cls.base = "http://127.0.0.1:%d" % port
        cls.log = t / "server.log"
        cls.srv = subprocess.Popen([sys.executable, "-m", "review_server", "--data-dir", str(cls.data_dir), "serve", "--port", str(port)], cwd=ROOT, env=cls.env,
                                   stdout=subprocess.DEVNULL, stderr=open(cls.log, "wb"))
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
    def tearDownClass(cls):
        cls.chrome.close()
        cls.srv.terminate()
        cls.srv.wait(10)
        cls.tmp.cleanup()

    def test_name_combobox_in_the_browser(self):
        results = []

        def check(name, ok, detail=""):
            results.append((name, bool(ok), detail))
        shots = os.environ.get("NC_SHOTS")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        cfg = dict(user="review1", pw=self.pw, newpw="Brand-new-passphrase-77", label_item=self.label_item, label_file_name=LABEL_NAME, shots=shots, names_for_dialog=[{"name": n, "count": 1} for n in LEADS[2:6]])
        summary = None
        try:
            W.csp_canary(self.chrome, self.base, check)
            summary = WN.run(self.chrome, self.base, cfg, check)
        except Exception as e:
            import traceback
            check("scenario aborted after %r: %r" % (results[-1][0] if results else None, e), False, traceback.format_exc()[-1500:])
        bad = [r for r in results if not r[1]]
        for r in bad:
            print("FAILED:", r[0], "|", r[2][:300])
        print("\nname combobox Chrome scenario: %d checks, %d failed; %s" % (len(results), len(bad), summary))
        self.assertEqual(bad, [], "failed checks: %s\nserver log tail: %s" % (bad[:5], self.log.read_text()[-800:] if bad else ""))
        self.assertEqual(summary["csp_violations"], 0)
        self.assertEqual(summary["page_errors"], 0)


if __name__ == "__main__":
    unittest.main()
