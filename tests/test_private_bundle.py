"""Private bundle export / import (cv_experiments/private_bundle.py, scripts/owner/export_private_bundle.py, scripts/owner/import_private_bundle.py).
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

    def add_kit_files(self):
        d = self.src / "data" / "private"
        (d / "manifest.config.json").write_text("{}")
        (d / "dup_candidates.csv").write_text("a,b\n1,2\n")
        (d / "groups_set.csv").write_text("image_id\nabc\n")
        o = self.src / "var" / "outputs"
        (o / "embeddings.npy").write_bytes(b"\x93NUMPYfake")
        (o / "embeddings_index.csv").write_text("row,image_id\n0,abc\n")
        (o / "detections").mkdir()
        (o / "detections" / "abc.json").write_text('{"faces": [[1, 2, 3, 4]]}')
        (o / "detections" / "_failures.csv").write_text("image_id\n")
        (o / "detections" / "abc.jpg").write_bytes(b"\xff\xd8")          # must never go in
        (o / "model.onnx").write_bytes(b"onnx")
        (self.src / "var" / "review_data").mkdir()
        (self.src / "var" / "review_data" / "review.sqlite3").write_bytes(b"SQLite")
        (self.src / ".env").write_text("SECRET=1")

    def test_default_bundle_has_no_kit_files(self):
        self.add_kit_files()
        m = B.build_bundle(self.out, root=self.src)
        paths = [e["path"] for e in m["files"]]
        self.assertFalse(m["starter_kit"])
        self.assertFalse([p for p in paths if p.startswith("var/") or p.endswith(("manifest.csv", "dup_candidates.csv"))])
        self.assertEqual({e["kind"] for e in m["files"]}, {"decisions"})

    def test_starter_kit_contents_and_exclusions(self):
        self.add_kit_files()
        m = B.build_bundle(self.out, root=self.src, starter_kit=True)
        paths = [e["path"] for e in m["files"]]
        self.assertTrue(m["starter_kit"] and m["contains_derived_museum_data"])
        self.assertIn("PRIVATE", m["notice"])
        self.assertIn("face boxes", m["notice"])
        for want in ("data/private/manifest.csv", "data/private/dup_candidates.csv", "data/private/groups_set.csv", "var/outputs/embeddings.npy",
                     "var/outputs/embeddings_index.csv", "var/outputs/detections/abc.json", "var/outputs/detections/_failures.csv",
                     "data/private/name_cleanup/mapping.json"):
            self.assertIn(want, paths)
        for bad in (".jpg", ".onnx", ".sqlite3", ".env", ".png", ".pyc", ".log"):
            self.assertFalse([p for p in paths if p.endswith(bad)], bad)
        self.assertFalse([p for p in paths if "review_data" in p])
        self.assertEqual(len(paths), len(set(paths)))
        with zipfile.ZipFile(self.out) as z:
            self.assertIn("derived museum data", z.read(B.README_NAME).decode())
        self.assertEqual(B.verify_bundle(self.out)["format"], B.FORMAT)

    def test_kit_roundtrip_same_safety(self):
        self.add_kit_files()
        B.build_bundle(self.out, root=self.src, starter_kit=True)
        dst = Path(self.tmp.name) / "kdst"
        r = B.import_bundle(self.out, root=dst)
        self.assertEqual((dst / "var/outputs/embeddings.npy").read_bytes(), b"\x93NUMPYfake")
        self.assertTrue((dst / "var/outputs/detections/abc.json").is_file())
        with self.assertRaises(B.BundleError) as cm:
            B.import_bundle(self.out, root=dst)
        self.assertIn("--force", str(cm.exception))
        (dst / "var/outputs/embeddings_index.csv").write_text("changed")
        r = B.import_bundle(self.out, root=dst, force=True, now=7)
        self.assertIn("var/outputs/embeddings_index.csv", r["moved"])
        old = list((dst / "data/private").glob("_replaced_by_import_*/var/outputs/embeddings_index.csv"))
        self.assertEqual(old[0].read_text(), "changed")

    def test_kit_includes_guide_pdf_but_not_screenshots(self):
        self.add_kit_files()
        g = self.src / "data" / "private" / "guide"
        (g / "screens").mkdir(parents=True)
        (g / "GUIDE.pdf").write_bytes(b"%PDF-1.4 fake")
        (g / "screens" / "home.png").write_bytes(b"\x89PNG")
        m = B.build_bundle(self.out, root=self.src, starter_kit=True)
        paths = [e["path"] for e in m["files"]]
        self.assertIn("data/private/guide/GUIDE.pdf", paths)
        self.assertFalse([p for p in paths if "screens" in p or p.endswith(".png")])
        dst = Path(self.tmp.name) / "gdst"
        r = B.import_bundle(self.out, root=dst)
        self.assertEqual((dst / "data/private/guide/GUIDE.pdf").read_bytes(), b"%PDF-1.4 fake")
        self.assertIn("data/private/guide/GUIDE.pdf", r["written"])
        out2 = Path(self.tmp.name) / "g2.zip"
        res = subprocess.run([sys.executable, "scripts/owner/import_private_bundle.py", str(self.out), "--root", str(Path(self.tmp.name) / "gdst2")],
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("picture guide", res.stdout)
        self.assertIn("GUIDE.pdf", res.stdout)
        # a default (non-kit) bundle never carries it
        m2 = B.build_bundle(out2, root=self.src)
        self.assertNotIn("data/private/guide/GUIDE.pdf", [e["path"] for e in m2["files"]])

    def test_kit_tampering_and_bad_paths_refused(self):
        self.add_kit_files()
        B.build_bundle(self.out, root=self.src, starter_kit=True)
        bad = Path(self.tmp.name) / "bad.zip"
        with zipfile.ZipFile(self.out) as zi, zipfile.ZipFile(bad, "w") as zo:
            for n in zi.namelist():
                zo.writestr(n, b"tampered" if n.endswith("embeddings.npy") else zi.read(n))
        with self.assertRaises(B.BundleError):
            B.import_bundle(bad, root=Path(self.tmp.name) / "d")
        for rel, kind in (("var/outputs/other.npy", "kit"), ("var/outputs/detections/x.jpg", "kit"), ("var/outputs/detections/../x.json", "kit"),
                          ("data/private/x.npy", "kit"), ("var/review_data/review.sqlite3", "kit"), ("var/models/m.onnx", "kit")):
            z = Path(self.tmp.name) / "u.zip"
            if z.exists():
                z.unlink()
            m = dict(format=B.FORMAT, label=B.LABEL, files=[dict(path=rel, sha256=B.sha256_bytes(b"x"), bytes=1, kind=kind)])
            with zipfile.ZipFile(z, "w") as zo:
                zo.writestr("MANIFEST.json", json.dumps(m))
                zo.writestr("files/" + rel, b"x")
            with self.assertRaises(B.BundleError, msg=rel):
                B.verify_bundle(z)

    def test_kit_script_prints_private_notice(self):
        self.add_kit_files()
        r = subprocess.run([sys.executable, "scripts/owner/export_private_bundle.py", "--root", str(self.src), "--out", str(self.out), "--starter-kit"],
                           capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("derived museum data", r.stdout)
        self.assertIn("PRIVATE", r.stdout)
        self.assertIn("Northeastern", r.stdout)

    def test_scripts_end_to_end(self):
        run = lambda *a: subprocess.run([sys.executable, *a], capture_output=True, text=True, cwd=ROOT)
        r = run("scripts/owner/export_private_bundle.py", "--root", str(self.src), "--out", str(self.out))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("never GitHub", r.stdout)
        dst = Path(self.tmp.name) / "dst4"
        self.assertEqual(run("scripts/owner/import_private_bundle.py", str(self.out), "--root", str(dst), "--verify-only").returncode, 0)
        self.assertFalse(dst.exists())
        self.assertEqual(run("scripts/owner/import_private_bundle.py", str(self.out), "--root", str(dst)).returncode, 0)
        r = run("scripts/owner/import_private_bundle.py", str(self.out), "--root", str(dst))
        self.assertEqual(r.returncode, 2)
        self.assertIn("refusing to overwrite", r.stderr)


if __name__ == "__main__":
    unittest.main()
