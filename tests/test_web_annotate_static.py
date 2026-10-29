"""Static checks of the face-labelling page: strict CSP (no inline code/style/handlers, no external resources), privacy banner,
policy link, no HTML-injection sinks, the copied annmath.js has not drifted, navigation links."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "review_server" / "static"
ORIGINAL = ROOT / "cv_experiments" / "js" / "annmath.js"
BANNER = "Private museum collection - do not share outside the team."


class TestAnnotateStatic(unittest.TestCase):
    def test_page_is_csp_clean(self):
        h = (STATIC / "annotate.html").read_text()
        self.assertIn(BANNER, h)
        self.assertRegex(h, r"<title>[^<]+</title>")
        self.assertNotRegex(h, r"(?i)\son[a-z]+\s*=")
        self.assertNotRegex(h, r"(?i)\sstyle\s*=")
        self.assertNotRegex(h, r"(?i)<style")
        self.assertNotRegex(h, r"(?i)javascript:")
        self.assertNotRegex(h, r"(?i)https?://")
        for m in re.finditer(r"(?is)<script\b([^>]*)>(.*?)</script>", h):
            self.assertIn("src=", m.group(1))
            self.assertEqual(m.group(2).strip(), "")
        for src in re.findall(r'(?:src|href)="([^"#]+)"', h):
            if src.endswith((".js", ".css")):
                self.assertTrue((STATIC / src).is_file(), src)
                self.assertFalse(src.startswith(("/", "http")), src)
        # scripts load in dependency order
        order = re.findall(r'<script src="js/([a-z]+\.js)"', h)
        self.assertEqual(order, ["common.js", "annmath.js", "applogic.js", "api.js", "nav.js", "why.js", "savequeue.js", "webcore.js", "annotatecore.js", "nicknames.js", "namematch.js", "combobox.js", "annotate.js"])

    def test_policy_link_blind_banner_and_unlock_flow_elements(self):
        h = (STATIC / "annotate.html").read_text()
        self.assertIn('href="/api/annotate/policy"', h)
        self.assertRegex(h, r'<a id="policy-link"[^>]*rel="noopener"')
        for el_id in ("modebar", "policy-text", "savebox", "conflict", "conflict-theirs-btn", "conflict-mine-btn", "b-unlock", "b-unlock-yes", "b-pass", "skip-reason", "f-name", "f-cert", "f-evid"):
            self.assertIn('id="%s"' % el_id, h, el_id)
        js = (STATIC / "js" / "annotate.js").read_text()
        self.assertIn("Blind: no model boxes", js)
        self.assertIn("Assisted: model boxes shown", js)

    def test_css_has_no_external_resources(self):
        css = (STATIC / "css" / "annotate.css").read_text()
        self.assertNotRegex(css, r"(?i)url\(|@import|https?://")

    def test_scripts_have_no_injection_sinks(self):
        sinks = [r"\.innerHTML", r"\.outerHTML", r"insertAdjacentHTML", r"document\.write", r"\beval\s*\(", r"new\s+Function", r"setAttribute\(\s*['\"]style",
                 r"setTimeout\(\s*['\"]", r"localStorage\s*[.\[]", r"createContextualFragment", r"\.srcdoc", r"https?://"]
        for name in ("annotate.js", "annotatecore.js", "annmath.js", "combobox.js", "namematch.js"):
            t = (STATIC / "js" / name).read_text()
            for pat in sinks:
                self.assertIsNone(re.search(pat, t), "%s uses %s" % (name, pat))

    def test_annmath_copy_matches_original(self):
        copy = (STATIC / "js" / "annmath.js").read_text()
        m = re.match(r"/\* PROVENANCE:.*?\*/\n", copy, re.S)
        self.assertIsNotNone(m, "provenance comment missing")
        self.assertIn("cv_experiments/js/annmath.js", m.group(0))
        self.assertEqual(copy[m.end():], ORIGINAL.read_text(),
                         "static/js/annmath.js drifted from cv_experiments/js/annmath.js: re-copy it (only the provenance comment may differ)")

    def test_text_of_names_is_never_html(self):
        js = (STATIC / "js" / "annotate.js").read_text()
        # every place a person name / evidence reaches the DOM goes through textContent or .value
        self.assertIn("li.textContent = (i + 1) + '. ' + f.source", js)
        self.assertIn("$('#f-name').value = f.person_name", js)
        self.assertIn("$('#f-evid').value = f.evidence", js)
        self.assertNotRegex(js, r"\bel\([^)]*person_name")

    def test_navigation_links(self):
        # Face labelling is reached from the shared navigation (built by nav.js from applogic.navItems), no longer from a button in review.html
        self.assertIn('id="appnav"', (STATIC / "review.html").read_text())
        self.assertIn("key: 'annotate', label: 'Face labelling', href: 'annotate.html'", (STATIC / "js" / "applogic.js").read_text())
        self.assertIn("counts.annotate", (STATIC / "js" / "nav.js").read_text())
        admin = (STATIC / "admin.html").read_text()
        self.assertIn('id="ann-progress"', admin)
        self.assertIn('id="btn-ann-combined"', admin)
        self.assertIn('id="link-admin"', (STATIC / "annotate.html").read_text())


if __name__ == "__main__":
    unittest.main()
