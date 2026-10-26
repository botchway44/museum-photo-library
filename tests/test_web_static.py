"""Static checks of review_server/static: strict-CSP compatibility (no inline script/handler/style, no external resources),
privacy banner on every page, no HTML-injection sinks in the scripts, and no drift of the copied reviewlogic.js."""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "review_server" / "static"
ORIGINAL = ROOT / "cv_experiments" / "js" / "reviewlogic.js"
NODE = shutil.which("node")
BANNER = "Private museum collection - do not share outside the team."
PAGES = ["index.html", "login.html", "password.html", "review.html", "admin.html"]
SINKS = [r"\.innerHTML", r"\.outerHTML", r"insertAdjacentHTML", r"document\.write", r"\beval\s*\(", r"new\s+Function", r"setAttribute\(\s*['\"]style",
         r"setTimeout\(\s*['\"]", r"localStorage\s*[.\[]", r"createContextualFragment", r"\.srcdoc"]


class TestStaticCsp(unittest.TestCase):
    def test_pages_have_banner_title_and_no_inline_code(self):
        for name in PAGES:
            h = (STATIC / name).read_text()
            self.assertIn(BANNER, h, name)
            self.assertRegex(h, r"<title>[^<]+</title>", name)
            self.assertNotRegex(h, r"(?i)\son[a-z]+\s*=", name + ": inline event handler")
            self.assertNotRegex(h, r"(?i)\sstyle\s*=", name + ": inline style attribute")
            self.assertNotRegex(h, r"(?i)<style", name + ": style element")
            self.assertNotRegex(h, r"(?i)javascript:", name)
            self.assertNotRegex(h, r"(?i)https?://", name + ": external reference")
            for m in re.finditer(r"(?is)<script\b([^>]*)>(.*?)</script>", h):
                self.assertIn("src=", m.group(1), name + ": script without src")
                self.assertEqual(m.group(2).strip(), "", name + ": inline script body")
            for src in re.findall(r'(?:src|href)="([^"#]+)"', h):
                if src.endswith((".js", ".css")):
                    self.assertTrue((STATIC / src).is_file(), name + " references missing " + src)
                    self.assertFalse(src.startswith(("/", "http")), src)

    def test_index_is_the_login_page(self):
        self.assertEqual((STATIC / "index.html").read_text(), (STATIC / "login.html").read_text())

    def test_scripts_and_css_have_no_injection_sinks_or_external_urls(self):
        for p in sorted((STATIC / "js").glob("*.js")):
            t = p.read_text()
            for pat in SINKS:
                self.assertIsNone(re.search(pat, t), "%s uses %s" % (p.name, pat))
            if p.name != "reviewlogic.js":
                self.assertNotRegex(t, r"https?://", p.name)
        css = (STATIC / "css" / "app.css").read_text()
        self.assertNotRegex(css, r"(?i)url\(|@import|https?://")

    @unittest.skipIf(NODE is None, "node not installed")
    def test_scripts_parse(self):
        for p in sorted((STATIC / "js").glob("*.js")):
            r = subprocess.run([NODE, "--check", str(p)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, p.name + r.stderr)

    def test_reviewlogic_copy_matches_original(self):
        copy = (STATIC / "js" / "reviewlogic.js").read_text()
        m = re.match(r"/\* PROVENANCE:.*?\*/\n", copy, re.S)
        self.assertIsNotNone(m, "provenance comment missing")
        self.assertIn("cv_experiments/js/reviewlogic.js", m.group(0))
        self.assertEqual(copy[m.end():], ORIGINAL.read_text(),
                         "static/js/reviewlogic.js drifted from cv_experiments/js/reviewlogic.js: re-copy it (only the provenance comment may differ)")

    def test_decision_sets_match_server(self):
        from review_server import tasks
        t = (STATIC / "js" / "reviewlogic.js").read_text()
        for task, vals in tasks.DECISIONS.items():
            m = re.search(r"\b%s: \[([^\]]*)\]" % task, t)
            js = {v.strip().strip("'") for v in m.group(1).split(",")} - {"skip"} if m else set()
            self.assertEqual(js, set(vals) - {"skip"}, task)

    def test_js_modules_present(self):
        for f in ("api.js", "savequeue.js", "webcore.js", "common.js", "review.js", "admin.js", "login.js", "password.js", "reviewlogic.js"):
            self.assertTrue((STATIC / "js" / f).is_file(), f)


if __name__ == "__main__":
    unittest.main()
