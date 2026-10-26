"""A wheel built from the project carries the run-time data files (web pages, common-password list, annotation schema, JS templates),
and the server works from the unpacked wheel alone. Builds in a temporary copy of the sources so the repository gets no build/ folder."""
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UV = shutil.which("uv")

REQUIRED = ["review_server/data/common_passwords.txt", "review_server/static/index.html", "review_server/static/admin.html",
            "review_server/static/annotate.html", "review_server/static/css/app.css", "review_server/static/js/admin.js",
            "review_server/static/js/annotate.js", "review_server/static/js/annmath.js", "cv_experiments/annotation_schema.json",
            "cv_experiments/js/annmath.js", "cv_experiments/js/review_template.html"]

CHECK = r"""
import sys
sys.path.insert(0, sys.argv[1])
import review_server, cv_experiments
from pathlib import Path
assert str(Path(review_server.__file__).resolve()).startswith(sys.argv[1]), review_server.__file__
from review_server.config import Settings
from review_server import security
from review_server.app import create_app
s = Settings(data_dir=Path(sys.argv[2]), env="dev", secret_key="x" * 40).validate()
assert (s.static_dir / "index.html").is_file(), s.static_dir
assert len(security.common_passwords()) > 500, len(security.common_passwords())
from cv_experiments import annotate
assert annotate.FIELDS and annotate.CSV_VERSION
create_app(s)
print("wheel ok")
"""


@unittest.skipUnless(UV, "uv is not installed")
class TestWheel(unittest.TestCase):
    def test_wheel_contains_data_files_and_runs(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            src = t / "src"
            src.mkdir()
            shutil.copy(ROOT / "pyproject.toml", src)
            for d in ("review_server", "cv_experiments", "museum_backend"):
                shutil.copytree(ROOT / d, src / d, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "node_modules"))
            r = subprocess.run([UV, "build", "--wheel", "--out-dir", str(t / "dist"), str(src)], capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            wheel = next((t / "dist").glob("*.whl"))
            names = set(zipfile.ZipFile(wheel).namelist())
            missing = [n for n in REQUIRED if n not in names]
            self.assertEqual(missing, [], "files missing from the wheel")
            # every static file of the repository is in the wheel
            for p in (ROOT / "review_server" / "static").rglob("*"):
                if p.is_file():
                    self.assertIn("review_server/static/" + p.relative_to(ROOT / "review_server" / "static").as_posix(), names)
            x = t / "unpacked"
            zipfile.ZipFile(wheel).extractall(x)
            r = subprocess.run([sys.executable, "-I", "-c", CHECK, str(x.resolve()), str(t / "data")], capture_output=True, text=True, cwd=t, timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("wheel ok", r.stdout)


if __name__ == "__main__":
    unittest.main()
