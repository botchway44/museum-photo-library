"""Shared fixtures for tests/test_server_*.py: tiny package, settings with cheap argon2, users, logged-in clients."""
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from starlette.testclient import TestClient

from review_server import db, packages, repo
from review_server.app import create_app
from review_server.config import Settings
from review_server.security import Hasher

PW = "correct horse battery"
BASE = "https://testserver"


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


def jpeg_bytes(seed=0):
    im = Image.new("RGB", (8, 8), (seed * 7 % 255, 90, 120))
    b = io.BytesIO()
    im.save(b, "JPEG")
    return b.getvalue()


def make_package(folder, package_id="abc123def456", n=12):
    """Writes a miniature package in the layout of scripts/pipeline/build_review_package.py. Returns the data dict."""
    folder = Path(folder)
    (folder / "thumbs").mkdir(parents=True)
    (folder / "crops").mkdir()
    ids = ["img%02d" % i for i in range(n)]
    images = [dict(id=i, file="%s Name Surname%d.jpg" % (i, k), cat="identified" if k % 3 else "unidentified", lead="Name Surname%d" % k,
                   w=100, h=80, search=("%s name surname%d.jpg" % (i, k)).lower(), chain=[],
                   faces=[dict(id=i + "_0", x=1, y=1, w=5, h=5, score=0.9, sug=[])]) for k, i in enumerate(ids)]
    pairs = [dict(id="P%03d" % k, fa=ids[k] + "_0", fb=ids[(k + 1) % n] + "_0", ia=ids[k], ib=ids[(k + 1) % n], prov="sug_unid", rank=1,
                  score=0.3 + k / 100, bin="0.30-0.40", sn=0, dbl=int(k % 4 == 0)) for k in range(n)]
    labels = [dict(id=ids[k], name="Name Surname%d" % k, key="name surname%d" % k, kind="single", unc=0, nf=1, source="caption", dbl=int(k % 4 == 1)) for k in range(n // 2)]   # live items of "Is the name right?" are names READ OFF the picture (source caption)
    dups = [dict(id="D%03d" % k, a=ids[k], b=ids[k + 1], src="dup_candidate:hash", score=0.9, dbl=int(k % 4 == 2)) for k in range(n // 2)]
    aliases = [dict(id="A%03d" % k, a="alias a%d" % k, b="alias b%d" % k, na="Alias A", nb="Alias B", ia=[ids[k]], ib=[ids[k + 1]], dbl=int(k == 0)) for k in range(3)]
    data = dict(format="museum-review-data-v1", package_id=package_id, built="20260101", seed=0, images=images, pairs=pairs, labels=labels,
                dups=dups, aliases=aliases, params=dict(dbl_frac=0.25))
    (folder / "data.json").write_text(json.dumps(data))
    for k, i in enumerate(ids):
        (folder / "thumbs" / (i + ".jpg")).write_bytes(jpeg_bytes(k))
        (folder / "crops" / (i + "_0.jpg")).write_bytes(jpeg_bytes(k + 50))
    (folder / "index.html").write_text("<html>ignored</html>")
    return data


def make_big_package(folder, total_mb=100, n=16, package_id="abc123def456"):
    """Real-size package: every thumbnail is padded with random bytes after the JPEG end marker (still starts with FFD8FF, does not
    compress), so the zip is about total_mb. Each padded file must stay under packages.MAX_MEDIA_FILE (8 MiB)."""
    data = make_package(folder, n=n, package_id=package_id)
    pad = int(total_mb * 1024 * 1024 / n) - 1000
    for p in sorted((Path(folder) / "thumbs").glob("*.jpg")):
        p.write_bytes(p.read_bytes() + os.urandom(pad))
    return data


def test_settings(data_dir, clock=None, **kw):
    kw.setdefault("argon2_time_cost", 1)
    kw.setdefault("argon2_memory_kib", 1024)
    kw.setdefault("argon2_parallelism", 1)
    s = Settings(data_dir=Path(data_dir), env="dev", secret_key="x" * 40, webapp_dir=Path(data_dir) / "no-webapp", **kw)
    if clock is not None:
        s.clock = clock
    return s.validate()


class ServerCase(unittest.TestCase):
    """Fresh data dir, app and package per test. Use self.client_for(username) for logged-in clients."""
    with_package = True

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.clock = Clock()
        self.settings = test_settings(self.tmp / "data", self.clock)
        self.app = create_app(self.settings)
        self.hasher = Hasher(self.settings)
        self.pkg_dir = self.tmp / "pkg"
        self.data = make_package(self.pkg_dir)
        if self.with_package:
            packages.import_package(self.settings, self.pkg_dir, "test")
        self.users = {}
        self.add_user("admin1", "admin")
        self.add_user("alice", "reviewer")
        self.add_user("bob", "reviewer")

    def conn(self):
        return db.connect(self.app.state.db_path)

    def add_user(self, username, role="reviewer", password=PW, must_change=False):
        c = self.conn()
        try:
            uid = repo.create_user(c, self.clock, username, username.title(), role, self.hasher.hash(password), must_change)
        finally:
            c.close()
        self.users[username] = uid
        return uid

    def new_client(self, **kw):
        return TestClient(self.app, base_url=BASE, **kw)

    def client_for(self, username, password=PW, **kw):
        c = self.new_client(**kw)
        r = c.post("/api/login", json={"username": username, "password": password})
        assert r.status_code == 200, r.text
        c.csrf = r.json()["csrf"]
        c.h = {"X-CSRF-Token": c.csrf}
        return c

    def decide(self, client, task, item, decision, **kw):
        body = dict(decision=decision, **kw)
        return client.put("/api/decisions/%s/%s" % (task, item), json=body, headers=client.h)
