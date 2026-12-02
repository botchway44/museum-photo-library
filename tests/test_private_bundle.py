"""Private bundle export / import (cv_experiments/private_bundle.py, scripts/export_private_bundle.py, scripts/import_private_bundle.py).
Synthetic files in temp folders only; nothing under the real data/private/ is read or written."""
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cv_experiments import private_bundle as B  # noqa: E402


def make_root(base: Path) -> Path:
    nc = base / "data" / "private" / "name_cleanup"
    (nc / "batches").mkdir(parents=True)
    (nc / "__pycache__").mkdir()
    (nc / "mapping.json").write_text('{"Ann Example": "Ann Example"}')
    (nc / "decisions.csv").write_text("raw,decision,note\nx,keep,\n")
    (nc / "batches" / "out_00.json").write_text("[]")
    (nc / "build_package.log").write_text("log with local paths")
    (nc / "validate_names.html").write_text("<html></html>")
    (nc / "__pycache__" / "x.pyc").write_bytes(b"\0")
    (nc / "photo.jpg").write_bytes(b"\xff\xd8not text")
    (base / "data" / "private" / "pilot_v1_frozen.csv").write_text("image_id\nabc\n")
    (base / "data" / "private" / "manifest.csv").write_text("image_id,path\nabc,secret/path.jpg\n")  # NOT part of a bundle
    (base / "var" / "outputs").mkdir(parents=True)
    return base


class BundleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = make_root(Path(self.tmp.name) / "src")
        self.out = Path(self.tmp.name) / "b.zip"

    def test_selection_is_text_only_and_skips_manifest_logs_images(self):
        got = B.collect_decision_files(self.src)
        self.assertIn("data/private/name_cleanup/mapping.json", got)
        self.assertIn("data/private/name_cleanup/batches/out_00.json", got)
        self.assertIn("data/private/pilot_v1_frozen.csv", got)
        for bad in ("manifest.csv", ".log", ".jpg", ".pyc", "validate_names.html"):
            self.assertFalse([g for g in got if g.endswith(bad)], bad)

    def test_export_manifest_label_and_hashes(self):
        m = B.build_bundle(self.out, root=self.src, now=0)
        self.assertEqual(m["label"], B.LABEL)
        self.assertIn("never GitHub", m["label"])
        self.assertFalse(m["contains_photo_thumbnails"])
        with zipfile.ZipFile(self.out) as z:
            self.assertEqual(json.loads(z.read("MANIFEST.json"))["format"], B.FORMAT)
            self.assertIn("PRIVATE", z.read(B.README_NAME).decode())
            for e in m["files"]:
                self.assertEqual(B.sha256_bytes(z.read("files/" + e["path"])), e["sha256"])
        self.assertEqual(B.verify_bundle(self.out)["format"], B.FORMAT)

    def test_export_refuses_to_overwrite_and_empty(self):
        B.build_bundle(self.out, root=self.src)
        with self.assertRaises(B.BundleError):
            B.build_bundle(self.out, root=self.src)
        with self.assertRaises(B.BundleError):
            B.build_bundle(Path(self.tmp.name) / "e.zip", root=Path(self.tmp.name) / "nothing_here")

    def test_roundtrip_and_no_overwrite_without_force(self):
        B.build_bundle(self.out, root=self.src)
        dst = Path(self.tmp.name) / "dst"
        r = B.import_bundle(self.out, root=dst)
        self.assertIn("data/private/name_cleanup/mapping.json", r["written"])
        self.assertEqual((dst / "data/private/name_cleanup/mapping.json").read_text(), '{"Ann Example": "Ann Example"}')
        self.assertFalse((dst / "data/private/manifest.csv").exists())
        (dst / "data/private/name_cleanup/mapping.json").write_text("changed locally")
        with self.assertRaises(B.BundleError) as cm:
            B.import_bundle(self.out, root=dst)
        self.assertIn("--force", str(cm.exception))
        self.assertEqual((dst / "data/private/name_cleanup/mapping.json").read_text(), "changed locally")  # untouched
        r = B.import_bundle(self.out, root=dst, force=True, now=5)
        self.assertIn("data/private/name_cleanup/mapping.json", r["moved"])
        self.assertEqual((dst / "data/private/name_cleanup/mapping.json").read_text(), '{"Ann Example": "Ann Example"}')
        old = list((dst / "data/private").glob("_replaced_by_import_*/data/private/name_cleanup/mapping.json"))
        self.assertEqual(old[0].read_text(), "changed locally")  # moved aside, not deleted

    def test_tampered_bundle_is_refused_and_writes_nothing(self):
        B.build_bundle(self.out, root=self.src)
        bad = Path(self.tmp.name) / "bad.zip"
        with zipfile.ZipFile(self.out) as zi, zipfile.ZipFile(bad, "w") as zo:
            for n in zi.namelist():
                data = zi.read(n)
                if n.endswith("mapping.json"):
                    data = b'{"Ann Example": "Someone Else"}'
                zo.writestr(n, data)
        dst = Path(self.tmp.name) / "dst2"
        with self.assertRaises(B.BundleError) as cm:
            B.import_bundle(bad, root=dst)
        self.assertIn("hash mismatch", str(cm.exception))
        self.assertFalse(dst.exists())

    def test_unsafe_and_outside_paths_are_refused(self):
        for rel in ("../evil.csv", "/abs.csv", "data/private/../../evil.csv", "webapp/src/x.csv", "var/outputs/a.jpg"):
            z = Path(self.tmp.name) / "u.zip"
            if z.exists():
                z.unlink()
            body = b"x"
            m = dict(format=B.FORMAT, label=B.LABEL, files=[dict(path=rel, sha256=B.sha256_bytes(body), bytes=1, kind="decisions")])
            with zipfile.ZipFile(z, "w") as zo:
                zo.writestr("MANIFEST.json", json.dumps(m))
                zo.writestr("files/" + rel, body)
            with self.assertRaises(B.BundleError, msg=rel):
                B.verify_bundle(z)

    def test_unlisted_extra_file_is_refused(self):
        B.build_bundle(self.out, root=self.src)
        with zipfile.ZipFile(self.out, "a") as z:
            z.writestr("files/data/private/extra.csv", "x")
        with self.assertRaises(B.BundleError):
            B.verify_bundle(self.out)

    def test_package_is_opt_in_and_flagged(self):
        pkg = Path(self.tmp.name) / "museum-review-test.zip"
        with zipfile.ZipFile(pkg, "w") as z:
            z.writestr("data.json", "{}")
        m = B.build_bundle(self.out, root=self.src, package=pkg)
        self.assertTrue(m["contains_photo_thumbnails"])
        dst = Path(self.tmp.name) / "dst3"
        r = B.import_bundle(self.out, root=dst, with_package=False)
        self.assertFalse((dst / "var/outputs/museum-review-test.zip").exists())
        self.assertEqual(r["skipped"], ["var/outputs/museum-review-test.zip"])
        B.import_bundle(self.out, root=dst, force=True)
        self.assertTrue((dst / "var/outputs/museum-review-test.zip").exists())

    def test_scripts_end_to_end(self):
        run = lambda *a: subprocess.run([sys.executable, *a], capture_output=True, text=True, cwd=ROOT)
        r = run("scripts/export_private_bundle.py", "--root", str(self.src), "--out", str(self.out))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("never GitHub", r.stdout)
        dst = Path(self.tmp.name) / "dst4"
        self.assertEqual(run("scripts/import_private_bundle.py", str(self.out), "--root", str(dst), "--verify-only").returncode, 0)
        self.assertFalse(dst.exists())
        self.assertEqual(run("scripts/import_private_bundle.py", str(self.out), "--root", str(dst)).returncode, 0)
        r = run("scripts/import_private_bundle.py", str(self.out), "--root", str(dst))
        self.assertEqual(r.returncode, 2)
        self.assertIn("refusing to overwrite", r.stderr)


if __name__ == "__main__":
    unittest.main()
