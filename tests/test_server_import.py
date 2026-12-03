"""Package import (folder/zip/API/CLI): zip-slip, filename validation, transactions, replacement rules."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path

from review_server import packages
from server_helpers import ServerCase, jpeg_bytes, make_package

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent


def zip_dir(folder, out, prefix="museum-review", extra=()):
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(Path(folder).rglob("*")):
            if p.is_file():
                z.write(p, (prefix + "/" if prefix else "") + p.relative_to(folder).as_posix())
        for name, data in extra:
            z.writestr(name, data)
    return out


class TestImport(ServerCase):
    with_package = False

    def media_files(self):
        root = self.settings.data_dir / "media"
        return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()) if root.exists() else []

    def counts(self):
        c = self.conn()
        try:
            return {t: c.execute("SELECT COUNT(*) FROM " + t).fetchone()[0] for t in ("packages", "items", "media")}
        finally:
            c.close()

    def test_folder_and_zip_with_prefix_and_without(self):
        r = packages.import_package(self.settings, self.pkg_dir, "t")
        self.assertEqual(r["counts"], {"pair": 12, "label": 6, "dup": 6, "alias": 3, "image": 12})
        self.assertEqual(r["thumbs"], 12)
        # only thumbs/ and crops/ were copied
        self.assertTrue(all(f.split("/")[1] in ("thumbs", "crops") for f in self.media_files()))
        self.assertEqual(len(self.media_files()), 24)
        for prefix in ("museum-review", ""):
            z = zip_dir(self.pkg_dir, self.tmp / ("p%s.zip" % bool(prefix)), prefix)
            self.assertEqual(packages.import_package(self.settings, z, "t", force=True)["package_id"], "abc123def456")

    def test_zip_slip_and_unsafe_names_rejected(self):
        before = self.counts()
        for bad in ("../evil.jpg", "museum-review/../../evil.jpg", "/abs/evil.jpg", "museum-review/thumbs/..\\..\\evil.jpg",
                    "C:/evil.jpg", "museum-review/thumbs/../../../evil.jpg"):
            z = zip_dir(self.pkg_dir, self.tmp / "slip.zip", extra=[(bad, b"x")])
            with self.assertRaises(packages.PackageError, msg=bad) as cm:
                packages.import_package(self.settings, z, "t")
            self.assertEqual(cm.exception.code, "unsafe_archive", bad)
            os.remove(z)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.media_files(), [])
        self.assertFalse((self.tmp / "evil.jpg").exists() or (self.settings.data_dir / "evil.jpg").exists())

    def test_odd_names_are_ignored_not_copied(self):
        z = zip_dir(self.pkg_dir, self.tmp / "o.zip", extra=[
            ("museum-review/thumbs/.hidden.jpg", jpeg_bytes()), ("museum-review/thumbs/a b.jpg", jpeg_bytes()),
            ("museum-review/thumbs/x.png", jpeg_bytes()), ("museum-review/thumbs/sub/y.jpg", jpeg_bytes()),
            ("museum-review/other/z.jpg", jpeg_bytes()), ("museum-review/data.js", b"window.X=1")])
        packages.import_package(self.settings, z, "t")
        self.assertEqual(len(self.media_files()), 24)

    def test_rejects_bad_content(self):
        d = json.loads((self.pkg_dir / "data.json").read_text())
        cases = {}
        cases["format"] = dict(d, format="other")
        cases["pkgid"] = dict(d, package_id="../x")
        cases["itemid"] = dict(d, pairs=[dict(d["pairs"][0], id="../x")] + d["pairs"][1:])
        cases["dupid"] = dict(d, pairs=[d["pairs"][0]] + d["pairs"])
        cases["missing_thumb"] = dict(d, pairs=[dict(d["pairs"][0], ia="img99")] + d["pairs"][1:])
        cases["missing_field"] = dict(d, dups=[{"id": "D9", "a": "img01"}])
        for name, data in cases.items():
            p = self.tmp / ("case_" + name)
            shutil.copytree(self.pkg_dir, p)
            (p / "data.json").write_text(json.dumps(data))
            with self.assertRaises(packages.PackageError, msg=name):
                packages.import_package(self.settings, p, "t")
        p = self.tmp / "case_notjpeg"
        shutil.copytree(self.pkg_dir, p)
        (p / "thumbs" / "img01.jpg").write_bytes(b"<html>not a jpeg")
        with self.assertRaises(packages.PackageError):
            packages.import_package(self.settings, p, "t")
        with self.assertRaises(packages.PackageError):
            packages.import_package(self.settings, self.tmp / "nonexistent", "t")
        self.assertEqual(self.counts(), {"packages": 0, "items": 0, "media": 0})

    def test_symlinks_in_folder_ignored(self):
        p = self.tmp / "sym"
        shutil.copytree(self.pkg_dir, p)
        secret = self.tmp / "secret.jpg"
        secret.write_bytes(jpeg_bytes(9))
        (p / "thumbs" / "linked.jpg").symlink_to(secret)
        packages.import_package(self.settings, p, "t")
        self.assertFalse(any("linked" in f for f in self.media_files()))

    def test_replacement_rules(self):
        packages.import_package(self.settings, self.pkg_dir, "t")
        with self.assertRaises(packages.PackageError) as cm:
            packages.import_package(self.settings, self.pkg_dir, "t")
        self.assertEqual(cm.exception.code, "already_imported")
        # a different package replaces an active one that has no decisions, and the old one is dropped
        p2 = self.tmp / "pkg2"
        make_package(p2, "fff111eee222")
        packages.import_package(self.settings, p2, "t")
        self.assertEqual(self.counts()["packages"], 1)
        self.assertEqual(sorted({f.split("/")[0] for f in self.media_files()}), ["fff111eee222"])
        # with decisions: refused unless force; decisions survive a forced replacement as history
        a = self.client_for("alice")
        self.assertEqual(self.decide(a, "pair", "P001", "same").status_code, 200)
        with self.assertRaises(packages.PackageError) as cm:
            packages.import_package(self.settings, self.pkg_dir, "t")
        self.assertEqual(cm.exception.code, "has_decisions")
        self.assertEqual(cm.exception.status, 409)
        self.assertEqual(a.get("/api/me").json()["package_id"], "fff111eee222")
        packages.import_package(self.settings, self.pkg_dir, "t", force=True)
        self.assertEqual(a.get("/api/me").json()["package_id"], "abc123def456")
        c = self.conn()
        self.assertEqual(c.execute("SELECT COUNT(*) FROM decisions").fetchone()[0], 1)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM packages WHERE active=1").fetchone()[0], 1)
        c.close()
        self.assertEqual(a.get("/api/tasks/pair/queue").json()["decisions"], {})  # new package, nothing decided there yet
        # forced re-import of the same id keeps the decisions
        packages.import_package(self.settings, p2, "t", force=True)
        self.assertEqual(a.get("/api/tasks/pair/queue").json()["decisions"]["P001"]["decision"], "same")

    def test_failure_is_transactional(self):
        packages.import_package(self.settings, self.pkg_dir, "t")
        p2 = self.tmp / "pkg2"
        make_package(p2, "fff111eee222")
        before, files = self.counts(), self.media_files()
        real = os.replace
        calls = []

        def boom(src, dst, *a, **k):
            calls.append(dst)
            if "fff111eee222" in str(dst):
                raise OSError("disk full")
            return real(src, dst, *a, **k)
        packages.os.replace = boom
        try:
            with self.assertRaises(OSError):
                packages.import_package(self.settings, p2, "t")
        finally:
            packages.os.replace = real
        self.assertTrue(calls)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.media_files(), files)
        c = self.conn()
        self.assertEqual(c.execute("SELECT package_id FROM packages WHERE active=1").fetchone()[0], "abc123def456")
        c.close()

    def test_api_upload_raw_and_multipart(self):
        z = zip_dir(self.pkg_dir, self.tmp / "up.zip")
        data = z.read_bytes()
        a = self.client_for("alice")
        self.assertEqual(a.post("/api/admin/package", content=data, headers=dict(a.h, **{"content-type": "application/zip"})).status_code, 403)
        adm = self.client_for("admin1")
        r = adm.post("/api/admin/package", content=data, headers=dict(adm.h, **{"content-type": "application/zip"}))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["package_id"], "abc123def456")
        r = adm.post("/api/admin/package", content=data, headers=dict(adm.h, **{"content-type": "application/zip"}))
        self.assertEqual(r.status_code, 409)
        self.assertNotIn(str(self.tmp), r.text)
        r = adm.post("/api/admin/package?force=1", files={"file": ("p.zip", data, "application/zip")}, headers=adm.h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(adm.post("/api/admin/package?force=1", content=b"not a zip", headers=dict(adm.h, **{"content-type": "application/zip"})).status_code, 422)
        self.assertEqual(adm.post("/api/admin/package?force=1", json={}, headers=adm.h).status_code, 415)
        # nothing left in the data dir root besides the db and media
        leftovers = [p.name for p in self.settings.data_dir.iterdir() if p.name.startswith("pkg-")]
        self.assertEqual(leftovers, [])
        self.assertEqual(adm.get("/api/package").json()["counts"]["pair"], 12)

    def test_api_upload_size_limit(self):
        self.app.state.settings.max_package_bytes = 5000
        adm = self.client_for("admin1")
        r = adm.post("/api/admin/package", content=b"x" * 6000, headers=dict(adm.h, **{"content-type": "application/zip"}))
        self.assertEqual(r.status_code, 413)

    def test_zip_slip_via_api(self):
        z = zip_dir(self.pkg_dir, self.tmp / "slip.zip", extra=[("../../evil.jpg", b"x")])
        adm = self.client_for("admin1")
        r = adm.post("/api/admin/package", content=z.read_bytes(), headers=dict(adm.h, **{"content-type": "application/zip"}))
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["error"]["code"], "unsafe_archive")

    def test_zip_bomb_limits(self):
        s = self.settings
        old = packages.MAX_MEDIA_FILE
        packages.MAX_MEDIA_FILE = 100
        try:
            z = zip_dir(self.pkg_dir, self.tmp / "big.zip")
            with self.assertRaises(packages.PackageError) as cm:
                packages.import_package(s, z, "t")
            self.assertEqual(cm.exception.code, "too_large")
        finally:
            packages.MAX_MEDIA_FILE = old


class TestCli(ServerCase):
    with_package = False

    def cli(self, *args, env=None, stdin=None):
        e = dict(os.environ, REVIEW_DATA_DIR=str(self.settings.data_dir), PYTHONPATH=str(ROOT))
        for k in ("REVIEW_ADMIN_PASSWORD", "REVIEW_USER_PASSWORD"):
            e.pop(k, None)
        e.update(env or {})
        return subprocess.run([sys.executable, "-m", "review_server", *args], env=e, capture_output=True, text=True, cwd=ROOT, input=stdin or "")

    def test_create_admin_import_and_login(self):
        r = self.cli("create-admin", "Boss", env={"REVIEW_ADMIN_PASSWORD": "bootstrap secret 123"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("bootstrap secret", r.stdout + r.stderr)
        r = self.cli("create-admin", "Boss", env={"REVIEW_ADMIN_PASSWORD": "bootstrap secret 123"})
        self.assertNotEqual(r.returncode, 0)
        r = self.cli("create-admin", "weak", env={"REVIEW_ADMIN_PASSWORD": "short"})
        self.assertNotEqual(r.returncode, 0)
        r = self.cli("create-admin", "nopass")  # no env, no tty: must not hang or echo
        self.assertNotEqual(r.returncode, 0)
        r = self.cli("create-user", "newbie", "--display-name", "New Bie")
        self.assertEqual(r.returncode, 0, r.stderr)
        pw = r.stdout.strip().rsplit(": ", 1)[1]
        r = self.cli("import-package", str(self.pkg_dir))
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.cli("import-package", str(self.pkg_dir))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("already", r.stderr)
        c = self.new_client()
        j = c.post("/api/login", json={"username": "boss", "password": "bootstrap secret 123"}).json()
        self.assertTrue(j["must_change"])  # env-supplied bootstrap password must be changed
        self.assertEqual(j["user"]["role"], "admin")
        j = c.post("/api/login", json={"username": "newbie", "password": pw}).json()
        self.assertTrue(j["must_change"])
        # reset-password revokes sessions and prints a new password once
        r = self.cli("reset-password", "newbie")
        self.assertEqual(r.returncode, 0, r.stderr)
        new = r.stdout.strip().rsplit(": ", 1)[1]
        self.assertEqual(c.get("/api/me").status_code, 401)
        self.assertEqual(self.new_client().post("/api/login", json={"username": "newbie", "password": pw}).status_code, 401)
        self.assertEqual(self.new_client().post("/api/login", json={"username": "newbie", "password": new}).status_code, 200)
        self.assertNotEqual(self.cli("reset-password", "ghost").returncode, 0)

    def test_prod_requires_secret_key(self):
        r = self.cli("create-user", "x1", env={"REVIEW_ENV": "prod", "REVIEW_SECRET_KEY": ""})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("REVIEW_SECRET_KEY", r.stderr)

    def test_serve_boots(self):
        import socket
        import time
        import urllib.request
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        e = dict(os.environ, REVIEW_DATA_DIR=str(self.settings.data_dir), PYTHONPATH=str(ROOT))
        p = subprocess.Popen([sys.executable, "-m", "review_server", "serve", "--port", str(port)], env=e, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=ROOT)
        try:
            for _ in range(60):
                try:
                    with urllib.request.urlopen("http://127.0.0.1:%d/healthz" % port, timeout=1) as r:
                        self.assertEqual(json.loads(r.read()), {"ok": True})
                        self.assertNotIn("uvicorn", (r.headers.get("server") or "").lower())
                        break
                except OSError:
                    time.sleep(0.25)
            else:
                self.fail("server did not start")
        finally:
            p.terminate()
            p.wait(10)


class TestRealBuilds(unittest.TestCase):
    """Imports packages produced by the real builder (synthetic world) and, if present, the real built package."""

    def test_builder_output_imports_and_serves(self):
        import tempfile
        import review_synth as S
        import importlib.util as iu
        sp = iu.spec_from_file_location("build_review_package", script_path("build_review_package.py"))
        build = iu.module_from_spec(sp)
        sp.loader.exec_module(build)
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            world = S.make_world(t / "w")
            with contextlib.redirect_stdout(io.StringIO()):
                build.main(world["args"] + ["--out", str(t / "pkg"), "--zip-dir", str(t / "z")])
            from server_helpers import test_settings
            from review_server.app import create_app
            from starlette.testclient import TestClient
            s = test_settings(t / "data")
            app = create_app(s)
            r = packages.import_package(s, next((t / "z").glob("museum-review-*.zip")), "t")
            data = json.loads((t / "pkg" / "data.json").read_text())
            self.assertEqual(r["package_id"], data["package_id"])
            self.assertEqual(r["counts"]["pair"], len(data["pairs"]))
            self.assertEqual(r["counts"]["image"], len(data["images"]))

    @unittest.skipUnless((ROOT / "var/outputs/review_package/data.json").exists(), "built package not present")
    def test_real_package_imports(self):
        import tempfile
        from server_helpers import test_settings
        with tempfile.TemporaryDirectory() as t:
            s = test_settings(Path(t) / "data")
            from review_server import db
            db.init_db(s.data_dir)
            r = packages.import_package(s, ROOT / "var/outputs/review_package", "t")
            self.assertEqual(r["counts"]["pair"], 500)


if __name__ == "__main__":
    unittest.main()
