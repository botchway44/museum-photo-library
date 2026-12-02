"""scripts/run_pipeline.py: step list, order, dry-run output, skip / redo, prerequisite messages, stop on failure.
Nothing heavy runs: dry runs, and a fake step table in a temp folder."""
import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("run_pipeline", ROOT / "scripts" / "run_pipeline.py")
RP = importlib.util.module_from_spec(spec)
sys.modules["run_pipeline"] = RP
spec.loader.exec_module(RP)

ORDER = ["check", "webapp", "model", "manifest", "duplicates", "detect", "aliases", "leads", "links", "captions", "name_cleanup", "leads_clean",
         "albums", "pilot_pages", "groups_set", "package", "import"]


def run(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = RP.main(list(args))
    return code, buf.getvalue()


class PipelineTest(unittest.TestCase):
    def test_step_order(self):
        self.assertEqual([s.name for s in RP.build_steps("x", "d")], ORDER)

    def test_list(self):
        code, out = run("--list")
        self.assertEqual(code, 0)
        pos = [out.index(" %s " % n) for n in ORDER]
        self.assertEqual(pos, sorted(pos))

    def test_dry_run_redo_prints_exact_package_command(self):
        code, out = run("--dry-run", "--redo", "--only", "manifest", "name_cleanup", "leads_clean", "package", "import")
        self.assertEqual(code, 0)
        self.assertIn("would run: python scripts/build_manifest.py --root 'Brick Store Museum--Experiential Project Fall _26'", out)
        for sub in ("name_cleanup.py extract", "name_cleanup.py stage1", "name_cleanup.py apply", "name_structure.py apply"):
            self.assertIn(sub, out)
        self.assertIn("normalize_leads.py --name-cleanup data/private/name_cleanup/mapping.json --out data/private/name_cleanup/people_leads_clean.csv", out)
        self.assertIn("build_review_package.py --small-first-ask --neighbors --date 20261116d --leads data/private/name_cleanup/people_leads_clean.csv "
                      "--name-cleanup data/private/name_cleanup/mapping.json", out)
        self.assertFalse([l for l in out.splitlines() if "would run" in l and "--force" in l])
        self.assertIn("Dry run finished", out)

    def test_dry_run_runs_nothing_and_creates_nothing(self):
        before = sorted(p.name for p in ROOT.iterdir())
        run("--dry-run", "--redo")
        self.assertEqual(before, sorted(p.name for p in ROOT.iterdir()))

    def test_unknown_step_and_from_to(self):
        self.assertEqual(run("--only", "nope")[0], 2)
        code, out = run("--dry-run", "--redo", "--from", "leads", "--to", "links")
        self.assertEqual(code, 0)
        self.assertIn("leads -> links", out)
        self.assertNotIn("[1/2] detect", out)

    def test_import_never_targets_docker_and_uses_local_dir(self):
        s = {s.name: s for s in RP.build_steps(RP.DEFAULT_PACKAGE_DATE, RP.REVIEW_DATA)}["import"]
        argv = s.cmds[0][0]
        self.assertIn("var/review_data", argv)
        self.assertNotIn("--force", argv)
        self.assertFalse(any("docker" in a for a in argv))

    def test_skip_when_outputs_exist_and_redo(self):
        with tempfile.TemporaryDirectory() as t:
            old = (RP.build_steps, RP.ROOT)
            RP.ROOT = Path(t)
            (Path(t) / "out.txt").write_text("x")
            step = RP.Step("fake", "t", [([sys.executable, "-c", "open('ran.txt','w')"], Path(t))], outputs=["out.txt"])
            RP.build_steps = lambda *a: [step]
            try:
                code, out = run()
                self.assertEqual(code, 0)
                self.assertIn("skip: output already exists", out)
                self.assertFalse((Path(t) / "ran.txt").exists())
                code, out = run("--redo")
                self.assertEqual(code, 0)
                self.assertTrue((Path(t) / "ran.txt").exists())
            finally:
                RP.build_steps, RP.ROOT = old

    def test_missing_private_and_collection_messages(self):
        old_c, old_r = RP.COLLECTION, RP.ROOT
        with tempfile.TemporaryDirectory() as t:
            RP.COLLECTION, RP.ROOT = Path(t) / "nope", Path(t)
            try:
                s = RP.Step("x", "t", [], collection=True, private=["data/private/pilot_v1_frozen.csv"], inputs=["data/private/manifest.csv"])
                msgs = "\n".join(RP.problems_for(s))
            finally:
                RP.COLLECTION, RP.ROOT = old_c, old_r
        self.assertIn("museum photo folder is missing", msgs)
        self.assertIn("docs/SETUP.md", msgs)
        self.assertIn("import_private_bundle.py", msgs)
        self.assertIn("never GitHub", msgs)
        self.assertIn("Missing input data/private/manifest.csv", msgs)

    def test_stops_on_first_failure(self):
        with tempfile.TemporaryDirectory() as t:
            old = (RP.build_steps, RP.ROOT)
            RP.ROOT = Path(t)
            fail = RP.Step("one", "fails", [([sys.executable, "-c", "import sys; sys.exit(3)"], Path(t))], outputs=["a.txt"])
            nxt = RP.Step("two", "must not run", [([sys.executable, "-c", "open('ran.txt','w')"], Path(t))], outputs=["b.txt"])
            RP.build_steps = lambda *a: [fail, nxt]
            try:
                code, out = run()
            finally:
                RP.build_steps, RP.ROOT = old
            self.assertEqual(code, 1)
            self.assertIn("STOPPED: step 'one' failed", out)
            self.assertFalse((Path(t) / "ran.txt").exists())

    def test_never_writes_into_the_photo_folder(self):
        src = (ROOT / "scripts" / "run_pipeline.py").read_text()
        self.assertNotIn("rmtree", src)
        self.assertNotIn("os.remove", src)
        self.assertNotIn("unlink", src)


if __name__ == "__main__":
    unittest.main()
