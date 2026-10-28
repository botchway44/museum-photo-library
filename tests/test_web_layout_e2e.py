"""End-to-end: headless Chrome (CDP) against the REAL review_server with a synthetic package that is awkward on purpose (portrait, wide and square photographs,
long names and album folders, several faces, an alias with many photographs). Every reviewer task view must fit its window without page scrolling at
1366x768, 1280x720, 1440x900, 1024x768 and 1024x600, in the light and the dark scheme, with the answer buttons and the progress line inside the window and
zero CSP violations; the same for Browse, the Photo page and the Graph (tests/web_cdp_explore.py goes deeper on those). Synthetic data only. Set LAYOUT_SHOTS=<folder> to also write screenshots at 1366x768."""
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
    from PIL import Image, ImageDraw
    from annotate_helpers import annotate_images, make_annotate_package
    import web_cdp_layout as WL

SHAPES = [(100, 80), (600, 900), (1200, 500), (800, 800), (900, 600)]   # w, h of the synthetic photographs


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def pattern(path, w, h, k):
    """A recognisable synthetic picture of the right shape (a coloured gradient with a frame and a cross), so screenshots are readable."""
    im = Image.new("RGB", (w, h))
    px = im.load()
    for y in range(h):
        for x in range(w):
            px[x, y] = ((x * 255 // max(1, w - 1) + k * 40) % 256, (y * 255 // max(1, h - 1)) % 256, (120 + k * 25) % 256)
    d = ImageDraw.Draw(im)
    d.rectangle([2, 2, w - 3, h - 3], outline=(255, 255, 255), width=3)
    d.line([0, 0, w, h], fill=(255, 255, 255), width=2)
    d.line([0, h, w, 0], fill=(255, 255, 255), width=2)
    im.save(path, "JPEG", quality=80)


def make_awkward_package(pkg):
    """Edit the synthetic package in place: varied photograph shapes, 3 faces on some, long strings, a many-photograph alias."""
    data = json.loads((pkg / "data.json").read_text())
    for k, im in enumerate(data["images"]):
        if not im["id"].startswith("img"):
            continue
        w, h = SHAPES[k % len(SHAPES)]
        im["w"], im["h"] = w, h
        if k % 2 == 0:
            im["faces"] = [dict(id="%s_%d" % (im["id"], j), x=8 + 30 * j, y=15 + 5 * j, w=18, h=24, score=0.9 - j / 10, sug=[]) for j in range(3)]
        scale = 480 / max(w, h)
        pattern(pkg / "thumbs" / (im["id"] + ".jpg"), max(8, int(w * scale)), max(8, int(h * scale)), k)
        for f in im["faces"]:
            pattern(pkg / "crops" / (f["id"] + ".jpg"), 160, 160, k + 3)
    n = len([i for i in data["images"] if i["id"].startswith("img")])
    ids = ["img%02d" % i for i in range(n)]
    for p in data["pairs"]:
        a = [i for i in data["images"] if i["id"] == p["ia"]][0]["faces"][0]["id"]
        b = [i for i in data["images"] if i["id"] == p["ib"]][0]["faces"][0]["id"]
        p["fa"], p["fb"] = a, b
        p["aa"] = "An album folder with a rather long name, 1923-1931 (box 4)"
    data["pairs"][0]["id"] = "P000"
    data["labels"][0]["name"] = "Alexandrina Victoria Montgomery-Fitzwilliam the Third, with a long caption, and others"
    data["labels"][0]["album"] = "Family albums, Brick Store Museum collection, third floor"
    data["aliases"][0].update(ia=ids[0:6], ib=ids[6:7], aa=["Album A"] * 6, ab=["Album B"])
    data["aliases"][1].update(ia=ids[0:12], ib=ids[1:4], na="Gracie Nightingale-Whitcombe", nb="Grace Whitcombe")
    (pkg / "data.json").write_text(json.dumps(data))
    return data


def add_neighbors(pkg, data):
    """'Looks like' neighbours for the new pages: every face of the photographs img00.. is similar to the next faces (blind ann* images are left out)."""
    faces = [f["id"] for im in data["images"] if im["id"].startswith("img") for f in im["faces"]]
    neigh = {}
    for k, f in enumerate(faces):
        picks = [g for g in (faces[(k + j) % len(faces)] for j in (1, 2, 3, 5, 8)) if g.rsplit("_", 1)[0] != f.rsplit("_", 1)[0]]
        neigh[f] = [(g, round(0.6 - 0.05 * i, 4)) for i, g in enumerate(picks)]
    (pkg / "neighbors.json").write_text(json.dumps({"format": "museum-neighbors-v1", "k": 8, "min_face_px": 0, "faces": {f: [list(x) for x in v] for f, v in neigh.items()}}))


@unittest.skipUnless(HAVE and Path(W.CHROME).exists(), "needs the server dependencies (fastapi, uvicorn, argon2), Chrome, Pillow and websocket-client")
class TestLayoutEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        cls.data_dir = t / "data"
        cls.pkg = t / "pkg"
        imgs = annotate_images(3, 3, None, 2)
        cls.package, cls.section = make_annotate_package(cls.pkg, imgs, suggest={"controls": ["ann04_0"]})
        cls.package = make_awkward_package(cls.pkg)
        add_neighbors(cls.pkg, cls.package)
        cls.env = dict(os.environ, REVIEW_INSECURE_COOKIES="1", REVIEW_SECRET_KEY="k" * 40, REVIEW_DATA_DIR=str(cls.data_dir), REVIEW_ENV="dev")
        cls.pw = dict(r1="Initial-pass-1234", admin="Violet-tractor-lantern-9")

        def cli(*args, **env):
            r = subprocess.run([sys.executable, "-m", "review_server", "--data-dir", str(cls.data_dir)] + list(args), cwd=ROOT,
                               env=dict(cls.env, **env), capture_output=True, text=True)
            assert r.returncode == 0, r.stdout + r.stderr
        cli("create-admin", "boss", "--display-name", "The Boss", REVIEW_ADMIN_PASSWORD=cls.pw["admin"])
        cli("create-user", "review1", "--display-name", "Reviewer One", REVIEW_USER_PASSWORD=cls.pw["r1"])
        cli("import-package", str(cls.pkg))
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
    def tearDownClass(cls):
        cls.chrome.close()
        cls.srv.terminate()
        cls.srv.wait(10)
        cls.tmp.cleanup()

    def test_every_task_view_fits_the_window(self):
        results = []

        def check(name, ok, detail=""):
            results.append((name, bool(ok), detail))
        shots = os.environ.get("LAYOUT_SHOTS")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
        d = self.package
        views = [
            ("same person (faces)", "pair", "P000", None),
            ("same person (full photos)", "pair", "P000", "document.getElementById('btn-photos').click()"),
            ("name check", "label", d["labels"][0]["id"], None),
            ("same photograph", "dup", d["dups"][0]["id"], None),
            ("same name (6 photos)", "alias", d["aliases"][0]["id"], None),
            ("same name (12 photos)", "alias", d["aliases"][1]["id"], None),
        ]
        cfg = dict(r1=("review1", self.pw["r1"]), newpw="Brand-new-passphrase-77", views=views, pair_item="P000", shots=shots, photo_id="img00")
        if os.environ.get("LAYOUT_QUICK"):      # while tuning the layout: two sizes, light only
            cfg.update(sizes=[(1366, 768), (1024, 600)], schemes=("light",))
        summary = None
        try:
            W.csp_canary(self.chrome, self.base, check)
            summary = WL.run(self.chrome, self.base, cfg, check)
        except Exception as e:
            import traceback
            check("scenario aborted: %r" % (e,), False, traceback.format_exc()[-1500:])
        bad = [r for r in results if not r[1]]
        for r in bad:
            print("FAILED:", r[0], "|", r[2][:300])
        print("\nreal-server Chrome layout scenario: %d checks, %d failed; %s" % (len(results), len(bad), summary and {k: v for k, v in summary.items() if k != "problems"}))
        self.assertEqual(bad, [], "failed checks: %s\nserver log tail: %s" % (bad[:5], self.log.read_text()[-800:] if bad else ""))
        self.assertEqual(summary["csp_violations"], 0)
        self.assertEqual(summary["page_errors"], 0)


if __name__ == "__main__":
    unittest.main()
