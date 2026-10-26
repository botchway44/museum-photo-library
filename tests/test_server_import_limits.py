"""Package import under hostile or large input: decompression bombs, size limits enforced while streaming, memory and temp-dir
behaviour, unreferenced entries, concurrent imports. All data is synthetic.

Peak memory is measured in a child process (ru_maxrss is a high-water mark, so it cannot be measured inside the test process)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
import zipfile
from pathlib import Path

from review_server import packages
from review_server.app import create_app
from server_helpers import ServerCase, jpeg_bytes, make_big_package, make_package, test_settings
from test_server_import import zip_dir

ROOT = Path(__file__).resolve().parent.parent
TESTS = Path(__file__).resolve().parent
MB = 1024 * 1024

CHILD = r"""
import json, resource, sys, time
sys.path.insert(0, %(tests)r)
from pathlib import Path
from review_server import db, packages
from server_helpers import test_settings
def rss_mb():
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return r / 1048576 if sys.platform == "darwin" else r / 1024
s = test_settings(Path(sys.argv[1]))
db.init_db(s.data_dir)
base = rss_mb()
t0 = time.time()
try:
    out = packages.import_package(s, sys.argv[2], "t")
    res = {"ok": True, "summary": out}
except packages.PackageError as e:
    res = {"ok": False, "code": e.code}
print(json.dumps(dict(res, base_mb=base, peak_mb=rss_mb(), seconds=time.time() - t0)))
"""


def make_bomb(path, uncompressed_mb=460):
    """One entry named data.json of zeros, deflate level 9: roughly 1000:1, so about 0.46 MB for 460 MB."""
    chunk = bytes(MB)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        with z.open("data.json", "w", force_zip64=True) as f:
            for _ in range(uncompressed_mb):
                f.write(chunk)
    return Path(path).stat().st_size


def child_import(data_dir, source, tmpdir):
    env = dict(os.environ, PYTHONPATH=str(ROOT), TMPDIR=str(tmpdir))
    r = subprocess.run([sys.executable, "-c", CHILD % {"tests": str(TESTS)}, str(data_dir), str(source)], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


class TestBomb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls._tmp.name)
        cls.bomb = cls.tmp / "bomb.zip"
        cls.bomb_size = make_bomb(cls.bomb)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_sample_is_about_456_kb(self):
        self.assertLess(self.bomb_size, 600 * 1024)
        self.assertGreater(self.bomb_size, 300 * 1024)

    def test_refused_without_unpacking_and_memory_stays_flat(self):
        (self.tmp / "scratch").mkdir(exist_ok=True)
        r = child_import(self.tmp / "d1", self.bomb, self.tmp / "scratch")
        self.assertFalse(r["ok"])
        self.assertEqual(r["code"], "unsafe_archive")
        self.assertLess(r["peak_mb"] - r["base_mb"], 40, r)  # 460 MB would have been unpacked without the ratio check
        self.assertLess(r["seconds"], 5, r)
        self.assertEqual(list((self.tmp / "scratch").iterdir()), [])
        media = self.tmp / "d1" / "media"
        self.assertEqual(list(media.iterdir()) if media.exists() else [], [])
        print("\nbomb %d KB (%d MB unpacked): refused %s in %.2f s, RSS %.0f -> %.0f MB" % (self.bomb_size // 1024, 460, r["code"], r["seconds"], r["base_mb"], r["peak_mb"]))

    def test_total_unpacked_cap_even_when_every_entry_looks_harmless(self):
        d = self.tmp / "many"
        make_package(d)
        z = zip_dir(d, self.tmp / "many.zip")
        s = test_settings(self.tmp / "d2", max_unpacked_bytes=2000)
        from review_server import db
        db.init_db(s.data_dir)
        with self.assertRaises(packages.PackageError) as cm:
            packages.import_package(s, z, "t")
        self.assertEqual(cm.exception.code, "too_large")

    def test_budget_counts_bytes_actually_written_not_declared_sizes(self):
        d = self.tmp / "dirpkg"
        make_package(d)
        s = test_settings(self.tmp / "d3", max_unpacked_bytes=8000)  # data.json (about 6 KB) fits, the photos do not
        from review_server import db
        db.init_db(s.data_dir)
        with self.assertRaises(packages.PackageError) as cm:
            packages.import_package(s, d, "t")
        self.assertEqual(cm.exception.code, "too_large")
        media = s.data_dir / "media"
        self.assertEqual([p.name for p in media.iterdir()], [])  # staging removed, nothing placed


class TestLargePackage(unittest.TestCase):
    def test_hundred_megabyte_package_imports_with_flat_memory_and_untouched_tmp(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            make_big_package(t / "pkg", total_mb=100)
            z = t / "big.zip"
            with zipfile.ZipFile(z, "w", zipfile.ZIP_STORED) as zf:
                for p in sorted((t / "pkg").rglob("*")):
                    if p.is_file():
                        zf.write(p, "museum-review/" + p.relative_to(t / "pkg").as_posix())
            size = z.stat().st_size
            self.assertGreater(size, 95 * MB)
            (t / "scratch").mkdir()
            r = child_import(t / "data", z, t / "scratch")
            self.assertTrue(r["ok"], r)
            self.assertLess(r["peak_mb"] - r["base_mb"], 100, r)
            self.assertLess(r["peak_mb"], 300, r)
            self.assertEqual(list((t / "scratch").iterdir()), [])  # the system temp dir was not used at all
            self.assertEqual(r["summary"]["thumbs"], 16)
            placed = sum(p.stat().st_size for p in (t / "data" / "media").rglob("*.jpg"))
            self.assertGreater(placed, 95 * MB)
            print("\n%.0f MB zip imported in %.2f s: RSS %.0f -> %.0f MB, system tmp entries: 0" % (size / MB, r["seconds"], r["base_mb"], r["peak_mb"]))


class TestApiUpload(ServerCase):
    with_package = False

    def setUp(self):
        super().setUp()
        self.scratch = self.tmp / "scratch"
        self.scratch.mkdir()
        import tempfile as tf
        self._old_tmp = tf.tempdir
        tf.tempdir = str(self.scratch)  # anything that still used the system temp dir would show up here
        self.addCleanup(setattr, tf, "tempdir", self._old_tmp)
        self.adm = self.client_for("admin1")

    def post_raw(self, data, force=0):
        return self.adm.post("/api/admin/package?force=%d" % force, content=data, headers=dict(self.adm.h, **{"content-type": "application/zip"}))

    def leftovers(self):
        return [p.name for p in self.settings.data_dir.iterdir() if p.name.startswith("pkg-")] + [p.name for p in (self.settings.data_dir / "media").glob(".*")]

    def test_bomb_via_raw_and_multipart_is_refused_and_leaves_nothing(self):
        bomb = self.tmp / "bomb.zip"
        make_bomb(bomb, 200)
        data = bomb.read_bytes()
        for r in (self.post_raw(data), self.adm.post("/api/admin/package", files={"file": ("p.zip", data, "application/zip")}, headers=self.adm.h)):
            self.assertEqual(r.status_code, 422, r.text)
            self.assertEqual(r.json()["error"]["code"], "unsafe_archive")
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertIsNone(self.adm.get("/api/package").json()["package_id"])

    def test_multipart_upload_streams_to_the_data_volume_not_tmp(self):
        make_big_package(self.tmp / "big", total_mb=12, n=12)
        z = zip_dir(self.tmp / "big", self.tmp / "big.zip")
        seen = []
        orig = packages.import_package

        def spy(settings, source, by, force=False):
            seen.append(Path(source))
            return orig(settings, source, by, force)
        packages.import_package = spy
        try:
            r = self.adm.post("/api/admin/package", files={"file": ("p.zip", z.read_bytes(), "application/zip")}, data={"note": "x"}, headers=self.adm.h)
        finally:
            packages.import_package = orig
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].parent.parent, self.settings.data_dir)  # data_dir/pkg-xxxx/upload.zip
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(self.leftovers(), [])

    def test_over_limit_is_refused_while_streaming_without_a_content_length(self):
        self.settings.max_package_bytes = 100 * 1024

        def chunks():
            for _ in range(60):
                yield b"x" * 4096  # 240 KB in total, no Content-Length header (chunked)
        t0 = time.time()
        r = self.adm.post("/api/admin/package", content=chunks(), headers=dict(self.adm.h, **{"content-type": "application/zip"}))
        self.assertEqual(r.status_code, 413, r.text)
        self.assertEqual(self.leftovers(), [])
        # the same through multipart (the file part alone is over the limit)
        r = self.adm.post("/api/admin/package", files={"file": ("p.zip", b"x" * (300 * 1024), "application/zip")}, headers=self.adm.h)
        self.assertEqual(r.status_code, 413, r.text)
        self.assertEqual(self.leftovers(), [])
        self.assertLess(time.time() - t0, 10)

    def test_malformed_multipart_is_a_422_and_cleaned_up(self):
        z = zip_dir(self.pkg_dir, self.tmp / "p.zip").read_bytes()
        cases = {
            "two files": {"files": [("file", ("a.zip", z, "application/zip")), ("file", ("b.zip", z, "application/zip"))]},
            "wrong field": {"files": {"upload": ("a.zip", z, "application/zip")}},
            "no file": {"data": {"x": "1"}, "files": {"x": ("", b"", "text/plain")}},
        }
        for name, kw in cases.items():
            r = self.adm.post("/api/admin/package", headers=self.adm.h, **kw)
            self.assertEqual(r.status_code, 422, (name, r.text))
        r = self.adm.post("/api/admin/package", content=b"--zzz\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.zip\"\r\n\r\nPK", headers=dict(self.adm.h, **{"content-type": "multipart/form-data; boundary=zzz"}))
        self.assertEqual(r.status_code, 422)  # truncated body: no closing boundary
        r = self.adm.post("/api/admin/package", content=b"abc", headers=dict(self.adm.h, **{"content-type": "multipart/form-data"}))
        self.assertEqual(r.status_code, 422)  # no boundary
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(self.adm.post("/api/admin/package", content=b"x", headers=dict(self.adm.h, **{"content-type": "text/plain"})).status_code, 415)

    def test_unreferenced_and_oddly_named_entries_are_never_extracted(self):
        z = zip_dir(self.pkg_dir, self.tmp / "x.zip", extra=[("museum-review/thumbs/unused.jpg", jpeg_bytes(1)), ("museum-review/crops/unused_0.jpg", jpeg_bytes(2)),
                                                             ("museum-review/README.txt", b"hello"), ("museum-review/data.js", b"var x=1")])
        r = self.post_raw(z.read_bytes())
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["unreferenced_media_ignored"], 2)
        files = sorted(p.name for p in (self.settings.data_dir / "media").rglob("*.jpg"))
        self.assertNotIn("unused.jpg", files)
        self.assertNotIn("unused_0.jpg", files)
        self.assertEqual(len(files), 24)
        self.assertEqual(self.adm.get("/media/thumb/unused").status_code, 404)

    def test_entry_with_the_same_name_twice_is_refused(self):
        z = self.tmp / "dup.zip"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with zipfile.ZipFile(z, "w") as zf:
                zf.writestr("data.json", "{}")
                zf.writestr("data.json", "{}")
        r = self.post_raw(z.read_bytes())
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (422, "unsafe_archive"))

    def test_second_import_while_one_runs_is_refused(self):
        z = zip_dir(self.pkg_dir, self.tmp / "p.zip").read_bytes()
        self.assertTrue(packages._IMPORT_LOCK.acquire(blocking=False))
        try:
            r = self.post_raw(z)
        finally:
            packages._IMPORT_LOCK.release()
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "import_busy"))
        self.assertEqual(self.post_raw(z).status_code, 200)

    def test_start_up_sweeps_leftovers_of_a_killed_import(self):
        d = self.settings.data_dir
        (d / "pkg-dead1").mkdir()
        (d / "pkg-dead1" / "upload.zip").write_bytes(b"x")
        (d / "media").mkdir(exist_ok=True)
        (d / "media" / ".staging-dead2").mkdir()
        (d / "media" / ".old-dead3").mkdir()
        keep = d / "media" / "abc123def456"
        keep.mkdir()
        create_app(self.settings)
        self.assertEqual(self.leftovers(), [])
        self.assertTrue(keep.exists())


class TestSettings(unittest.TestCase):
    def test_unpacked_limit_defaults_to_one_and_a_half_times_the_upload_limit(self):
        from review_server.config import Settings
        s = Settings.from_env({"REVIEW_MAX_PACKAGE_MB": "100"})
        self.assertEqual(s.unpacked_limit_bytes, 150 * MB)
        s = Settings.from_env({"REVIEW_MAX_PACKAGE_MB": "100", "REVIEW_MAX_UNPACKED_MB": "120"})
        self.assertEqual(s.unpacked_limit_bytes, 120 * MB)
        self.assertEqual(Settings.from_env({}).unpacked_limit_bytes, 900 * MB)


if __name__ == "__main__":
    unittest.main()
