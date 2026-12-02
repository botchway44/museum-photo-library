"""Shared set-up for the React front end browser tests: a synthetic, awkward package (varied photograph shapes, long names, several faces,
a many-photograph alias, 'looks like' neighbours) imported into a REAL review_server serving webapp/dist at /app/.
Synthetic data only. Run `python tests/webapp_rig.py` to keep such a server up for manual looks (prints the address and the logins)."""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from annotate_helpers import annotate_images, make_annotate_package  # noqa: E402
from awkward_package import add_cover_photos, add_neighbors, free_port, make_awkward_package  # noqa: E402


class Rig:
    """Start with Rig().start(); .base, .pw, .package (the data.json dict), .log; .stop() when done."""

    env_extra = {}          # extra environment for every command and the server (a subclass can switch a feature on)
    server_script = None    # a launcher script taking the port (default: `python -m review_server serve`)

    def __init__(self, extra=None):
        self.tmp = tempfile.TemporaryDirectory()
        self.extra = extra
        t = Path(self.tmp.name)
        self.data_dir, self.pkg = t / "data", t / "pkg"
        self.pw = dict(r1="Initial-pass-1234", r2="Quartz-meadow-ticket-48", admin="Violet-tractor-lantern-9")
        self.log = t / "server.log"

    def cli(self, *args, **env):
        r = subprocess.run([sys.executable, "-m", "review_server", "--data-dir", str(self.data_dir)] + list(args), cwd=ROOT,
                           env=dict(self.env, **env), capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr

    def add_albums_and_suggestions(self):
        """Album folders for the ordinary photographs and 'looks like' suggestions on their faces (so albums and suggestion tiles have something to show)."""
        import json
        data = json.loads((self.pkg / "data.json").read_text())
        plain = [im for im in data["images"] if im["id"].startswith("img")]
        for k, im in enumerate(plain):
            im["album"] = ["Family albums 1923-1931", "Studio portraits"][k % 2]
            for f in im["faces"]:
                tgt = plain[(k + 3) % len(plain)]
                f["sug"] = [dict(img=tgt["id"], name=tgt.get("lead") or "Name Surname1", score=0.41), dict(img=plain[(k + 5) % len(plain)]["id"], name="", score=0.33)]
        (self.pkg / "data.json").write_text(json.dumps(data))
        self.package = data

    def start(self):
        imgs = annotate_images(3, 3, None, 2)
        _, self.section = make_annotate_package(self.pkg, imgs, suggest={"controls": ["ann04_0"], "file_faces": {"ann05_0": "fiona file"}, "caption": {"ann05_1": "Cora Caption"}, "caption_crops": {"ann03_0": ("linked", "unlabelled"), "ann03_1": ("ambiguous", "unlabelled")}})
        self.package = make_awkward_package(self.pkg)
        add_neighbors(self.pkg, self.package)
        self.add_albums_and_suggestions()
        add_cover_photos(self.pkg, self.package)
        if self.extra:
            self.extra(self)
        self.env = dict(os.environ, REVIEW_INSECURE_COOKIES="1", REVIEW_SECRET_KEY="k" * 40, REVIEW_DATA_DIR=str(self.data_dir), REVIEW_ENV="dev", **self.env_extra)
        self.cli("create-admin", "boss", "--display-name", "The Boss", REVIEW_ADMIN_PASSWORD=self.pw["admin"])
        self.cli("create-user", "review1", "--display-name", "Reviewer One", REVIEW_USER_PASSWORD=self.pw["r1"])
        self.cli("create-user", "review2", "--display-name", "Reviewer Two", REVIEW_USER_PASSWORD=self.pw["r2"])
        self.cli("import-package", str(self.pkg))
        port = free_port()
        self.base = "http://127.0.0.1:%d" % port
        cmd = [sys.executable, str(ROOT / "tests" / self.server_script), str(port)] if self.server_script else [sys.executable, "-m", "review_server", "--data-dir", str(self.data_dir), "serve", "--port", str(port)] + (["--host", os.environ["RIG_HOST"]] if os.environ.get("RIG_HOST") else [])
        self.srv = subprocess.Popen(cmd, cwd=ROOT, env=self.env, stdout=subprocess.DEVNULL, stderr=open(self.log, "wb"))
        for _ in range(100):
            try:
                urllib.request.urlopen(self.base + "/healthz", timeout=1)
                return self
            except Exception:
                time.sleep(0.2)
        raise RuntimeError("server did not start")

    def stop(self):
        self.srv.terminate()
        self.srv.wait(10)
        self.tmp.cleanup()


class PhotoRig(Rig):
    """The same rig with Find faces switched on in the environment (REVIEW_PHOTO_SEARCH=1) and a FAKE face engine with a synthetic gallery (tests/photosearch_server.py)."""
    env_extra = {"REVIEW_PHOTO_SEARCH": "1", "PS_PER_MIN": "6"}
    server_script = "photosearch_server.py"


if __name__ == "__main__":
    r = Rig().start()
    print("up at", r.base + "/app/", "logins: review1 /", r.pw["r1"], " boss /", r.pw["admin"], flush=True)
    try:
        time.sleep(int(sys.argv[1]) if len(sys.argv) > 1 else 3600)
    finally:
        r.stop()
