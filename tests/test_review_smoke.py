"""Headless Chrome smoke run of the built review page from file:// (skipped when Chrome is missing).
Builds a synthetic package, injects tests/browser/smoke_harness.js into a COPY of index.html, makes decisions in
every task through the real UI, exports, clears and re-imports, then feeds the exported CSV/JSON to merge_reviews."""
import contextlib
import html
import importlib.util
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import review_synth as S

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent
CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, script_path(name))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def run_chrome(pkg_dir, harness, profile, size="1200,900"):
    page = Path(pkg_dir) / "index.html"
    copy = Path(pkg_dir) / "index_smoke.html"
    copy.write_text(page.read_text().replace("</body>", "<script>" + Path(harness).read_text() + "</script>\n</body>"))
    r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars", "--user-data-dir=" + str(profile),
                        "--window-size=" + size, "--virtual-time-budget=8000", "--dump-dom", "file://" + str(copy)],
                       capture_output=True, text=True, timeout=180)
    m = re.search(r'<pre id="RESULT">(.*?)</pre>', r.stdout, re.S)
    if not m:
        raise AssertionError("no RESULT; stderr tail: " + r.stderr[-800:])
    return json.loads(html.unescape(m.group(1)))


@unittest.skipUnless(Path(CHROME).exists(), "Chrome not installed")
class TestSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        cls.world = S.make_world(t / "w")
        build = load_script("build_review_package")
        with contextlib.redirect_stdout(io.StringIO()):
            build.main(cls.world["args"] + ["--out", str(t / "pkg"), "--zip-dir", str(t / "z")])
        cls.pkg = t / "pkg"
        cls.res = run_chrome(cls.pkg, ROOT / "tests" / "browser" / "smoke_harness.js", t / "profile")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_no_page_errors(self):
        self.assertEqual(self.res["errors"], [])

    def test_banner_tabs_and_blind_default_view(self):
        r = self.res
        self.assertEqual(r["banner"], "Private museum collection - do not share outside the team.")
        self.assertEqual(len(r["tabs"]), 5)
        v = r["steps"]["pair_default_view"]
        self.assertFalse(v["has_score"])
        self.assertFalse(v["has_prov"])
        self.assertFalse(v["has_ctrl_word"])
        self.assertEqual(v["two_crops"], 2)

    def test_pair_task(self):
        s = self.res["steps"]
        self.assertTrue(s["no_name_blocked"])
        self.assertEqual(s["pair_after4"]["decisions"], ["same", "different", "cant_tell", "skip"])
        self.assertIn("4/", s["pair_after4"]["progress"])
        self.assertEqual(s["pair_photos_shown"], 2)
        self.assertTrue(s["details"]["shown"])
        self.assertEqual(s["details"]["used"], 1)
        self.assertEqual(s["note_saved"], "looks like a sibling")
        self.assertTrue(s["undo"]["removed"] and s["undo"]["back_on_item"])
        self.assertTrue(s["ctrl_z"])

    def test_label_task(self):
        s = self.res["steps"]
        self.assertEqual(s["label_single"]["d"], "correct")
        self.assertTrue(s["label_single"]["face"])
        self.assertEqual((s["label_wrong"]["d"], s["label_wrong"]["name"]), ("wrong", "Zed Replacement"))
        self.assertTrue(s["label_multi_blocked"])
        self.assertGreaterEqual(s["label_boxes"], 2)
        self.assertGreaterEqual(s["label_align"]["n"], 2)
        self.assertEqual(s["big_align"]["n"], 1)
        self.assertLess(s["big_align"]["worst_pct"], 0.5)  # large picture (thumbnail wider than the column)
        self.assertLess(s["label_align"]["worst_pct"], 0.5)  # boxes sit exactly on the picture
        self.assertEqual(s["label_click_sel"], s["label_multi"]["faces"][0])
        self.assertEqual(s["label_multi"]["d"], "correct")
        self.assertEqual(s["label_multi"]["face"], s["label_multi"]["faces"][1])  # key '2' after the click moved the selection

    def test_dup_alias_browse(self):
        s = self.res["steps"]
        self.assertLess(s["dup_align"]["worst_pct"], 0.5)
        self.assertEqual(s["dup"], ["same_exposure", "same_sitting", "different", "unsure"])
        self.assertTrue(s["dup_extra"])
        self.assertEqual(s["alias"], ["same", "different"])
        self.assertGreater(s["browse_cards"], 10)
        self.assertGreaterEqual(s["browse_search_cards"], 1)
        self.assertLess(s["browse_search_cards"], s["browse_cards"] + 1)
        self.assertEqual(s["browse_saved"]["flag"], "wrong_box")
        self.assertIn("commas", s["browse_saved"]["comment"])
        self.assertTrue(s["browse_detail"]["has_hops_text"])

    def test_autosave_export_import(self):
        s = self.res["steps"]
        self.assertTrue(s["storage_ok"])
        self.assertEqual(s["stored_n"], self.res["n_before"])
        self.assertTrue(s["cleared"])
        self.assertTrue(s["reimport_csv"]["equal"])
        self.assertEqual(s["reimport_csv"]["res"]["added"], self.res["n_before"])
        self.assertTrue(s["reimport_json"]["equal"])
        self.assertEqual(s["reimport_json"]["reviewer"], "Test Reviewer")

    def test_exported_csv_round_trips_through_merge(self):
        inp = Path(self.tmp.name) / "exports"
        inp.mkdir()
        (inp / "review_test.csv").write_text(self.res["csv"])
        (inp / "review_test.json").write_text(self.res["json"])
        out = Path(self.tmp.name) / "merged"
        merge = load_script("merge_reviews")
        with contextlib.redirect_stdout(io.StringIO()):
            rep = merge.main(["--in-dir", str(inp), "--out-dir", str(out)])
        self.assertEqual(rep["n_raw"], 2 * self.res["n_before"])
        self.assertEqual(rep["n_records"], self.res["n_before"])      # csv + json copies of the same export collapse
        self.assertEqual(rep["reviewers"], ["Test Reviewer"])
        import csv
        with open(out / "review_decisions.csv", newline="") as fh:
            rows = list(csv.DictReader(fh))
        by = {(r["task"], r["item_id"]): r for r in rows}
        self.assertEqual(len(rows), self.res["n_before"])
        wrong = [r for r in rows if r["task"] == "label" and r["decision"] == "wrong"][0]
        self.assertEqual(wrong["corrected_name"], "Zed Replacement")
        cm = [r for r in rows if r["task"] == "comment"][0]
        self.assertEqual(cm["note"], 'second face is hidden, "quoted", with, commas')
        self.assertEqual(sum(1 for r in rows if r["details_used"] == "1"), 1)
        self.assertEqual(rep["details_excluded"], 1)
        data = json.loads((self.pkg / "data.json").read_text())
        self.assertEqual({r["package_id"] for r in rows}, {data["package_id"]})
        self.assertEqual(len(by), len(rows))


if __name__ == "__main__":
    unittest.main()
