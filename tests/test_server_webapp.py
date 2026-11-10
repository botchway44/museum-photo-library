"""The built React front end is served at /app/ (webapp/dist) next to the classic pages, with a single-page-app fallback.
Synthetic dist folder only; no node needed."""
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
        sd = self.tmp / "static"
        sd.mkdir(exist_ok=True)
        (sd / "index.html").write_text("<html>classic login</html>")
        (sd / "home.html").write_text("<html>classic home</html>")
        s = test_settings(self.tmp / "d-webapp")
        s.static_dir, s.webapp_dir = sd, dist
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

    def test_classic_pages_and_api_keep_working(self):
        c = self.app_client()
        self.assertIn("classic login", c.get("/").text)
        self.assertIn("classic home", c.get("/home.html").text)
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
        self.assertIn("classic login", c.get("/").text)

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
