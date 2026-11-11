"""The built React front end is served at /app/ (webapp/dist) with a single-page-app fallback; '/' and every old page address redirect to it. Synthetic dist folder only; no node needed."""
import unittest
from pathlib import Path

from server_helpers import ServerCase, test_settings
from review_server import middleware
from review_server.app import create_app
from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent


class TestWebapp(ServerCase):
    def app_client(self, with_dist=True):
        dist = self.tmp / "dist"
        if with_dist:
            (dist / "assets").mkdir(parents=True, exist_ok=True)
            (dist / "index.html").write_text('<!doctype html><title>app shell</title><div id="root"></div>')
            (dist / "assets" / "index-abc123.js").write_text("console.log(1)")
            (dist / "favicon.svg").write_text("<svg/>")
        s = test_settings(self.tmp / "d-webapp")
        s.webapp_dir = dist
        return TestClient(create_app(s), base_url="http://testserver")

    def test_shell_and_spa_fallback(self):
        c = self.app_client()
        for path in ("/app/", "/app/login", "/app/password", "/app/help", "/app/some/deep/route"):
            r = c.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertIn("app shell", r.text, path)
            self.assertEqual(r.headers["cache-control"], "no-cache", path)
        r = c.get("/app", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (307, "/app/"))   # a reload on the bare address must not 404

    def test_assets_are_cached_and_a_missing_file_is_a_404_not_the_shell(self):
        c = self.app_client()
        r = c.get("/app/assets/index-abc123.js")
        self.assertEqual(r.status_code, 200)
        self.assertIn("immutable", r.headers["cache-control"])
        for path in ("/app/assets/missing.js", "/app/assets/", "/app/nothing.css", "/app/x.map"):
            self.assertEqual(c.get(path).status_code, 404, path)
            self.assertNotIn("app shell", c.get(path).text)

    def test_path_traversal_is_refused(self):
        c = self.app_client()
        for p in ("/app/..%2f..%2fetc/passwd", "/app/%2e%2e/%2e%2e/etc/passwd", "/app/assets/..%2f..%2findex.html"):
            r = c.get(p)
            self.assertNotIn("root:", r.text)
            self.assertIn(r.status_code, (200, 404))
            if r.status_code == 200:
                self.assertIn("app shell", r.text)   # the shell, never a file outside dist

    def test_api_media_and_health_are_not_shadowed(self):
        c = self.app_client()
        self.assertEqual(c.get("/healthz").json(), {"ok": True})
        self.assertEqual(c.get("/api/me").status_code, 401)           # the API is not shadowed by the SPA fallback
        self.assertEqual(c.get("/api/nope").json()["error"]["code"], "not_found")     # the API's own JSON error, not the app shell
        self.assertEqual(c.get("/media/thumb/x").status_code, 401)

    def test_same_strict_csp_and_security_headers_on_the_app(self):
        c = self.app_client()
        r = c.get("/app/")
        self.assertEqual(r.headers["content-security-policy"], middleware.CSP)
        self.assertNotIn("unsafe-inline", r.headers["content-security-policy"])
        self.assertNotIn("unsafe-eval", r.headers["content-security-policy"])
        self.assertEqual(r.headers["x-frame-options"], "DENY")
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")

    def test_no_dist_means_no_app_route_and_the_server_still_starts(self):
        c = self.app_client(with_dist=False)
        self.assertEqual(c.get("/app/").status_code, 404)
        self.assertEqual(c.get("/home.html").status_code, 404)        # without the front end the old addresses do not redirect into a 404
        self.assertIn("Private museum collection", c.get("/").text)

    def test_index_html_has_no_inline_script_or_external_resource(self):
        built = ROOT / "webapp" / "dist" / "index.html"
        if not built.is_file():
            self.skipTest("webapp/dist not built")
        import re
        html = built.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"<script(?![^>]*\ssrc=)[^>]*>", html), "inline script")
        self.assertIsNone(re.search(r"\son[a-z]+=", html), "inline handler")
        self.assertIsNone(re.search(r"<style", html), "inline style element")
        self.assertIsNone(re.search(r"(src|href)=[\"']https?://", html), "external resource")


if __name__ == "__main__":
    unittest.main()


class TestLegacyAddresses(ServerCase):
    """Every address of the retired plain-HTML pages lands on the matching /app screen, keeping the query parameters that still mean something."""

    app_client = TestWebapp.app_client

    CASES = [
        ("/", "/app/"), ("/index.html", "/app/"), ("/home.html", "/app/"), ("/login.html", "/app/login"), ("/password.html", "/app/password"), ("/help.html", "/app/help"),
        ("/review.html", "/app/review/pair"), ("/review.html?task=label", "/app/review/label"), ("/review.html?task=dup&item=D%201", "/app/review/dup?item=D+1"),
        ("/review.html?task=bogus", "/app/review/pair"), ("/review.html?task=../../x", "/app/review/pair"),
        ("/browse.html", "/app/browse"), ("/browse.html?q=ada&album=A+B", "/app/browse?q=ada&album=A+B"),
        ("/photo.html?id=img00", "/app/photo/img00"), ("/photo.html?id=a%2Fb&back=%2Fbrowse", "/app/photo/a%2Fb?back=%2Fbrowse"), ("/photo.html", "/app/photo/"),
        ("/graph.html", "/app/graph"), ("/graph.html?center=img00&depth=2", "/app/graph?center=img00&depth=2"),
        ("/hierarchy.html", "/app/family/hierarchy"), ("/picturetree.html?root=img00", "/app/family/picture?root=img00"), ("/family.html?root=Ada", "/app/family/tree?root=Ada"),
        ("/team.html", "/app/team"), ("/admin.html", "/app/admin"), ("/annotate.html", "/app/annotate"), ("/annotate.html?set=groups&img=grp00", "/app/annotate?set=groups&img=grp00"),
        ("/annotate.html?evil=1", "/app/annotate"), ("/photosearch.html", "/app/findfaces"),
        ("/login.html?next=%2Freview.html%3Ftask%3Dlabel", "/app/login?next=%2Freview%2Flabel"), ("/login.html?next=%2Fannotate.html", "/app/login?next=%2Fannotate"),
        ("/login.html?next=//evil.example", "/app/login"), ("/login.html?next=https://evil.example", "/app/login"), ("/password.html?next=%2Fteam.html", "/app/password?next=%2Fteam"),
    ]

    def test_every_old_address_redirects_to_its_screen(self):
        c = self.app_client()
        for old, new in self.CASES:
            r = c.get(old, follow_redirects=False)
            self.assertEqual((r.status_code, r.headers.get("location")), (307, new), old)

    def test_head_works_and_the_old_assets_are_gone(self):
        c = self.app_client()
        self.assertEqual(c.head("/home.html", follow_redirects=False).status_code, 307)
        for gone in ("/css/app.css", "/js/api.js", "/js/annotate.js", "/annotate.js", "/team.js", "/login.js", "/static/index.html"):
            self.assertEqual(c.get(gone, follow_redirects=False).status_code, 404, gone)

    def test_redirects_need_no_sign_in_and_follow_through_to_the_app_shell(self):
        c = self.app_client()
        r = c.get("/team.html")                       # follows the redirect: the shell (the React guard then asks for the sign-in)
        self.assertEqual(r.status_code, 200)
        self.assertIn("app shell", r.text)
        self.assertEqual(r.url.path, "/app/team")

    def test_a_redirect_sets_no_cookie_and_keeps_the_strict_headers(self):
        c = self.app_client()
        r = c.get("/review.html?task=label&item=X", follow_redirects=False)
        self.assertNotIn("set-cookie", r.headers)
        self.assertEqual(r.headers["content-security-policy"], middleware.CSP)

    def test_the_python_and_typescript_maps_agree(self):
        """webapp/src/logic/nav.ts `appHref` is the front end's twin of review_server/legacy.py: the same table of addresses (test in nav.test.ts)."""
        from review_server import legacy
        self.assertEqual(legacy.target("annotate", "set=pilot&img=x"), "/app/annotate?set=pilot&img=x")
        self.assertEqual(legacy.PAGES, tuple(sorted(legacy.PAGES)))
        for name in ("home", "index", "login", "password", "help", "review", "browse", "photo", "graph", "hierarchy", "picturetree", "family", "team", "admin", "annotate", "photosearch"):
            self.assertIn(name, legacy.PAGES)
