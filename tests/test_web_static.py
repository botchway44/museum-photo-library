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
PAGES = ["index.html", "login.html", "password.html", "review.html", "admin.html", "annotate.html", "home.html", "help.html", "team.html", "browse.html", "photo.html", "graph.html", "hierarchy.html", "picturetree.html", "family.html", "photosearch.html"]
SIGNED_IN_PAGES = ["password.html", "review.html", "admin.html", "annotate.html", "home.html", "help.html", "team.html", "browse.html", "photo.html", "graph.html", "hierarchy.html", "picturetree.html", "family.html", "photosearch.html"]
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
                # the SVG namespace name is an identifier, not an address (nothing is fetched from it); every other URL is refused
                self.assertNotRegex(t.replace("http://www.w3.org/2000/svg", ""), r"https?://", p.name)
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
        for f in ("api.js", "savequeue.js", "webcore.js", "common.js", "review.js", "admin.js", "login.js", "password.js", "reviewlogic.js",
                  "applogic.js", "nav.js", "viewer.js", "home.js", "help.js", "team.js", "explore.js", "explorelogic.js", "graphlogic.js", "browse.js", "photo.js", "graph.js",
                  "treelogic.js", "relform.js", "hierarchy.js", "picturetree.js", "family.js", "photosearch.js", "photosearchlogic.js"):
            self.assertTrue((STATIC / "js" / f).is_file(), f)

    def test_photo_search_page_keeps_nothing_in_the_browser(self):
        t = (STATIC / "js" / "photosearch.js").read_text() + (STATIC / "js" / "photosearchlogic.js").read_text()
        for pat in (r"localStorage", r"sessionStorage", r"indexedDB", r"\bcaches\b", r"createObjectURL", r"serviceWorker", r"history\.(push|replace)State", r"location\.(search|hash)"):
            self.assertIsNone(re.search(pat, t), pat)
        self.assertIn("not kept", (STATIC / "js" / "photosearchlogic.js").read_text().lower())
        self.assertIn("museum allows", (STATIC / "js" / "photosearchlogic.js").read_text())
        h = (STATIC / "photosearch.html").read_text()
        self.assertNotIn("<img", h)
        self.assertIn('class="tk"', h)

    def test_every_signed_in_page_has_the_shared_navigation(self):
        for name in SIGNED_IN_PAGES:
            h = (STATIC / name).read_text()
            self.assertIn('<div id="appnav"></div>', h, name)
            self.assertLess(h.index("js/applogic.js"), h.index("js/nav.js"), name + ": applogic.js must load before nav.js")
            self.assertLess(h.index("js/api.js"), h.index("js/nav.js"), name + ": api.js must load before nav.js")
            self.assertLess(h.index("js/common.js"), h.index("js/nav.js"), name)
            self.assertRegex(h, r'<body[^>]*data-page="[a-z]+"', name)
        for name in ("index.html", "login.html"):
            self.assertNotIn("appnav", (STATIC / name).read_text(), name)

    def test_browse_photo_graph_pages_load_their_scripts_in_dependency_order(self):
        need = {"browse.html": ["common", "applogic", "explorelogic", "api", "nav", "explore", "browse"],
                "photo.html": ["common", "applogic", "explorelogic", "api", "nav", "viewer", "explore", "photo"],
                "graph.html": ["common", "applogic", "explorelogic", "graphlogic", "api", "nav", "combobox", "treelogic", "relform", "explore", "graph"],
                "hierarchy.html": ["common", "applogic", "explorelogic", "treelogic", "api", "nav", "nicknames", "namematch", "combobox", "relform", "explore", "hierarchy"],
                "picturetree.html": ["common", "applogic", "explorelogic", "treelogic", "api", "nav", "nicknames", "namematch", "combobox", "relform", "explore", "picturetree"],
                "family.html": ["common", "applogic", "explorelogic", "treelogic", "api", "nav", "nicknames", "namematch", "combobox", "relform", "explore", "family"],
                "photosearch.html": ["common", "applogic", "explorelogic", "photosearchlogic", "api", "nav", "explore", "photosearch"]}
        for name, order in need.items():
            h = (STATIC / name).read_text()
            pos = [h.index("js/%s.js" % m) for m in order]
            self.assertEqual(pos, sorted(pos), name)
            self.assertNotIn("<img", h, name)
            self.assertIn('class="tk"', h, name + ": the one-screen task layout")
        # the graph is drawn with SVG attributes and CSS classes only: no style attribute is ever written
        for f in ("graph.js", "explore.js", "browse.js", "photo.js", "hierarchy.js", "picturetree.js", "family.js", "relform.js", "treelogic.js"):
            self.assertNotRegex((STATIC / "js" / f).read_text(), r"setAttribute\(\s*['\"]style|\.style\.cssText|\.innerHTML", f)

    def test_home_help_team_are_reachable_and_the_login_default_is_home(self):
        from_nav = (STATIC / "js" / "applogic.js").read_text()
        for href in ("home.html", "help.html", "team.html", "admin.html", "annotate.html", "review.html?task=", "browse.html", "graph.html", "hierarchy.html", "picturetree.html", "family.html", "photosearch.html"):
            self.assertIn(href, from_nav)
        self.assertIn("'home.html'", (STATIC / "js" / "common.js").read_text())
        self.assertIn("fallback || 'home.html'", (STATIC / "js" / "api.js").read_text())

    def test_css_has_dark_mode_and_reduced_motion(self):
        css = (STATIC / "css" / "app.css").read_text()
        self.assertIn("prefers-color-scheme:dark", css)
        self.assertIn("prefers-reduced-motion", css)

    def test_reviewer_facing_pages_avoid_jargon(self):
        words = r"(?i)\b(embedding|IoU|cosine|kappa|ArcFace|SCRFD|detector)\b"
        for name in ("home.html", "help.html", "review.html"):
            self.assertNotRegex((STATIC / name).read_text(), words, name)
        for name in ("home.js", "help.js", "applogic.js", "nav.js"):
            self.assertNotRegex((STATIC / "js" / name).read_text(), words, name)
        # "blind" is explained as "first pass without suggestions" and appears in the Help page only inside that explanation
        for m in __import__("re").finditer(r"(?i)\bblind\b", (STATIC / "help.html").read_text()):
            self.assertIn("without suggestions", (STATIC / "help.html").read_text()[max(0, m.start() - 400):m.end() + 100])
        for name in ("home.html", "review.html"):
            self.assertIsNone(__import__("re").search(r"(?i)\bblind\b", (STATIC / name).read_text()), name)
        # the labels the home page builds from data (applogic.js) never use the word either: field names such as `blind:` are data keys only
        labels = __import__("re").findall(r"label: '([^']*)'", (STATIC / "js" / "applogic.js").read_text())
        self.assertTrue(labels)
        self.assertEqual([x for x in labels if "blind" in x.lower()], [])


if __name__ == "__main__":
    unittest.main()
