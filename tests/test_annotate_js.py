"""Runs the node unit tests for the annotation page's JS module; skipped when node is missing."""
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


@unittest.skipIf(NODE is None, "node not installed")
class TestAnnotateJs(unittest.TestCase):
    def test_node_suite(self):
        r = subprocess.run([NODE, "--test", str(ROOT / "tests" / "js")], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_scripts_parse(self):
        for f in ("annmath.js", "annotate_app.js"):
            r = subprocess.run([NODE, "--check", str(ROOT / "cv_experiments" / "js" / f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
