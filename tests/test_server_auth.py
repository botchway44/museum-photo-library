"""Auth, sessions, CSRF, cookies, lockout, password policy, headers, errors, size limits."""
import unittest

from server_helpers import PW, ServerCase, test_settings


class TestAuth(ServerCase):
    def login(self, c, u="alice", p=PW):
        return c.post("/api/login", json={"username": u, "password": p})

    def test_login_ok_and_cookie_flags(self):
        c = self.new_client()
        r = self.login(c)
        self.assertEqual(r.status_code, 200)
        j = r.json()
        self.assertEqual(j["user"]["username"], "alice")
        self.assertFalse(j["must_change"])
        sc = r.headers["set-cookie"].lower()
        for flag in ("httponly", "secure", "samesite=strict", "path=/"):
            self.assertIn(flag, sc)
        self.assertTrue(sc.startswith("__host-session="))
        self.assertNotIn("domain=", sc)
        self.assertNotIn("password_hash", r.text)

    def test_insecure_cookie_flag_dev_only(self):
        s = test_settings(self.tmp / "d2", insecure_cookies=True)
        from review_server.app import create_app
        from starlette.testclient import TestClient
        c = TestClient(create_app(s), base_url="http://testserver")
        # user must exist in that DB
        from review_server import repo, db
        conn = db.connect(s.data_dir / "review.sqlite3")
        repo.create_user(conn, s.clock, "carol", "Carol", "reviewer", self.hasher.hash(PW), False)
        conn.close()
        r = c.post("/api/login", json={"username": "carol", "password": PW})
        self.assertEqual(r.status_code, 200)
        sc = r.headers["set-cookie"].lower()
        self.assertNotIn("secure", sc)
        self.assertIn("httponly", sc)
        self.assertTrue(sc.startswith("session="))
        from review_server.config import ConfigError, Settings
        with self.assertRaises(ConfigError):
            Settings(env="prod", secret_key="y" * 40, insecure_cookies=True).validate()
        with self.assertRaises(ConfigError):
            Settings(env="prod", secret_key="short").validate()

    def test_bad_credentials_uniform(self):
        c = self.new_client()
        r1 = self.login(c, "alice", "wrong password here")
        r2 = self.login(c, "nobody", "wrong password here")
        self.assertEqual(r1.status_code, 401)
        self.assertEqual(r1.json(), r2.json())
        self.assertNotIn("set-cookie", r1.headers)
        self.assertEqual(self.login(c, "ALICE ", PW).status_code, 200)  # username normalised

    def test_disabled_user_cannot_login_and_is_revoked(self):
        a = self.client_for("alice")
        adm = self.client_for("admin1")
        self.assertEqual(a.get("/api/me").status_code, 200)
        r = adm.post("/api/admin/users/%d/disable" % self.users["alice"], json={}, headers=adm.h)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(a.get("/api/me").status_code, 401)
        self.assertEqual(self.login(self.new_client()).status_code, 401)
        adm.post("/api/admin/users/%d/disable" % self.users["alice"], json={"disabled": False}, headers=adm.h)
        self.assertEqual(self.login(self.new_client()).status_code, 200)

    def test_cannot_disable_self_or_last_admin(self):
        adm = self.client_for("admin1")
        r = adm.post("/api/admin/users/%d/disable" % self.users["admin1"], json={}, headers=adm.h)
        self.assertEqual(r.status_code, 409)

    def test_logout_revokes(self):
        a = self.client_for("alice")
        token = a.cookies.get("__Host-session")
        out = a.post("/api/logout", headers=a.h)
        self.assertEqual(out.status_code, 200)
        self.assertEqual(out.headers["clear-site-data"], '"cache"')  # browser drops cached photos on sign-out
        b = self.new_client()
        b.cookies.set("__Host-session", token)
        self.assertEqual(b.get("/api/me").status_code, 401)

    def test_logout_requires_csrf(self):
        a = self.client_for("alice")
        self.assertEqual(a.post("/api/logout").status_code, 403)
        self.assertEqual(a.get("/api/me").status_code, 200)

    def test_session_idle_and_absolute_expiry(self):
        a = self.client_for("alice")
        self.clock.advance(2 * 3600 - 10)
        self.assertEqual(a.get("/api/me").status_code, 200)  # refreshes last_seen
        self.clock.advance(2 * 3600 - 10)
        self.assertEqual(a.get("/api/me").status_code, 200)
        self.clock.advance(2 * 3600 + 5)  # idle > 2h
        self.assertEqual(a.get("/api/me").status_code, 401)
        t0 = self.clock.t
        b = self.client_for("alice")
        for _ in range(14):  # active every hour; absolute limit 12 h
            self.clock.advance(3600)
            if b.get("/api/me").status_code != 200:
                break
        else:
            self.fail("absolute expiry not enforced")
        self.assertGreaterEqual(self.clock.t - t0, 12 * 3600)

    def test_token_rotated_on_login_and_stored_hashed(self):
        c = self.new_client()
        self.login(c)
        t1 = c.cookies.get("__Host-session")
        self.login(c)
        t2 = c.cookies.get("__Host-session")
        self.assertNotEqual(t1, t2)
        d = self.new_client()
        d.cookies.set("__Host-session", t1)
        self.assertEqual(d.get("/api/me").status_code, 401)  # old token replaced
        conn = self.conn()
        hashes = [r[0] for r in conn.execute("SELECT token_hash FROM sessions")]
        conn.close()
        self.assertNotIn(t2, hashes)
        self.assertTrue(all(len(h) == 64 for h in hashes))

    def test_csrf_required_on_state_changes(self):
        a = self.client_for("alice")
        url = "/api/decisions/pair/P001"
        self.assertEqual(a.put(url, json={"decision": "same"}).status_code, 403)
        self.assertEqual(a.put(url, json={"decision": "same"}, headers={"X-CSRF-Token": "nope"}).status_code, 403)
        self.assertEqual(a.put(url, json={"decision": "same"}, headers=a.h).status_code, 200)
        self.assertEqual(a.delete(url).status_code, 403)
        self.assertEqual(a.delete(url, headers=a.h).status_code, 200)
        # csrf of another session does not work
        b = self.client_for("bob")
        self.assertEqual(a.put(url, json={"decision": "same"}, headers=b.h).status_code, 403)
        # GET needs no csrf
        self.assertEqual(a.get("/api/progress").status_code, 200)

    def test_cross_origin_rejected(self):
        a = self.client_for("alice")
        h = dict(a.h, Origin="https://evil.example")
        self.assertEqual(a.put("/api/decisions/pair/P001", json={"decision": "same"}, headers=h).status_code, 403)
        h = dict(a.h, Origin="null")
        self.assertEqual(a.put("/api/decisions/pair/P001", json={"decision": "same"}, headers=h).status_code, 403)
        h = dict(a.h, **{"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(a.put("/api/decisions/pair/P001", json={"decision": "same"}, headers=h).status_code, 403)
        h = dict(a.h, Origin="https://testserver")
        self.assertEqual(a.put("/api/decisions/pair/P001", json={"decision": "same"}, headers=h).status_code, 200)
        c = self.new_client()
        r = c.post("/api/login", json={"username": "alice", "password": PW}, headers={"Origin": "https://evil.example"})
        self.assertEqual(r.status_code, 403)

    def test_lockout_429_and_backoff(self):
        c = self.new_client()
        for _ in range(5):
            self.assertEqual(self.login(c, "alice", "bad password 123").status_code, 401)
        r = self.login(c, "alice", PW)  # right password, but locked
        self.assertEqual(r.status_code, 429)
        self.assertIn("retry-after", r.headers)
        self.assertEqual(r.json()["error"]["code"], "too_many_requests")
        self.clock.advance(int(r.headers["retry-after"]) + 1)
        self.assertEqual(self.login(c, "alice", PW).status_code, 200)
        # repeated failure after the first lockout backs off longer
        for _ in range(6):
            self.login(c, "bob", "bad password 123")
        w1 = int(self.login(c, "bob", PW).headers["retry-after"])
        self.assertGreater(w1, 0)

    def test_lockout_is_per_ip_for_a_user(self):
        c1 = self.new_client(client=("10.0.0.1", 1))
        for _ in range(5):
            self.login(c1, "alice", "bad password 123")
        self.assertEqual(self.login(c1, "alice", PW).status_code, 429)
        c2 = self.new_client(client=("10.0.0.2", 1))
        self.assertEqual(self.login(c2, "alice", PW).status_code, 200)

    def test_lockout_applies_to_unknown_users_and_ip_spraying(self):
        c = self.new_client(client=("10.0.0.9", 1))
        for i in range(20):
            self.assertEqual(self.login(c, "ghost%d" % i, "bad password 123").status_code, 401)
        self.assertEqual(self.login(c, "alice", PW).status_code, 429)

    def test_unknown_user_does_dummy_verify(self):
        calls = []
        orig = self.app.state.hasher.verify_dummy
        self.app.state.hasher.verify_dummy = lambda p: (calls.append(1), orig(p))
        self.login(self.new_client(), "ghost", "whatever password")
        self.assertEqual(calls, [1])

    def test_password_policy_and_change(self):
        self.add_user("dave", "reviewer", must_change=True)
        c = self.client_for("dave")
        self.assertTrue(c.get("/api/me").json()["must_change"])
        # blocked until changed
        self.assertEqual(c.get("/api/progress").status_code, 403)
        self.assertEqual(c.get("/api/progress").json()["error"]["code"], "password_change_required")
        self.assertEqual(c.get("/media/thumb/img01").status_code, 403)
        url = "/api/me/password"
        for bad in ("short", "aaaaaaaaaaaaaaaa", "dave-dave-dave-1", PW):
            r = c.post(url, json={"old": PW, "new": bad}, headers=c.h)
            self.assertEqual(r.status_code, 422, bad)
        self.assertEqual(c.post(url, json={"old": "wrong wrong wrong", "new": "brand new passphrase"}, headers=c.h).status_code, 403)
        r = c.post(url, json={"old": PW, "new": "brand new passphrase"}, headers=c.h)
        self.assertEqual(r.status_code, 200)
        c.csrf = r.json()["csrf"]
        c.h = {"X-CSRF-Token": c.csrf}
        self.assertEqual(c.get("/api/progress").status_code, 200)
        self.assertFalse(c.get("/api/me").json()["must_change"])
        self.assertEqual(self.login(self.new_client(), "dave", PW).status_code, 401)
        self.assertEqual(self.login(self.new_client(), "dave", "brand new passphrase").status_code, 200)

    def test_password_change_revokes_other_sessions(self):
        a1 = self.client_for("alice")
        a2 = self.client_for("alice")
        r = a1.post("/api/me/password", json={"old": PW, "new": "another long passphrase"}, headers=a1.h)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(a2.get("/api/me").status_code, 401)
        self.assertEqual(a1.get("/api/me").status_code, 200)

    def test_admin_reset_revokes_and_forces_change(self):
        a = self.client_for("alice")
        adm = self.client_for("admin1")
        r = adm.post("/api/admin/users/%d/reset-password" % self.users["alice"], json={}, headers=adm.h)
        self.assertEqual(r.status_code, 200)
        pw = r.json()["initial_password"]
        self.assertGreaterEqual(len(pw), 12)
        self.assertEqual(a.get("/api/me").status_code, 401)
        self.assertEqual(self.login(self.new_client(), "alice", PW).status_code, 401)
        c = self.new_client()
        j = self.login(c, "alice", pw).json()
        self.assertTrue(j["must_change"])

    def test_create_user_via_api(self):
        adm = self.client_for("admin1")
        r = adm.post("/api/admin/users", json={"username": "Erin", "display_name": "Erin E"}, headers=adm.h)
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json()
        self.assertEqual(j["username"], "erin")
        self.assertTrue(j["must_change"])
        self.assertNotIn("password_hash", r.text)
        r = self.login(self.new_client(), "erin", j["initial_password"])
        self.assertTrue(r.json()["must_change"])
        self.assertEqual(adm.post("/api/admin/users", json={"username": "erin"}, headers=adm.h).status_code, 409)
        self.assertEqual(adm.post("/api/admin/users", json={"username": "x"}, headers=adm.h).status_code, 422)
        self.assertEqual(adm.post("/api/admin/users", json={"username": "frank", "password": "short"}, headers=adm.h).status_code, 422)
        self.assertEqual(adm.post("/api/admin/users", json={"username": "frank", "role": "root"}, headers=adm.h).status_code, 422)

    def test_security_headers_everywhere(self):
        c = self.client_for("alice")
        for url in ("/healthz", "/", "/api/me", "/api/nope", "/media/thumb/img01"):
            r = c.get(url)
            h = r.headers
            self.assertIn("default-src", h["content-security-policy"], url)
            self.assertIn("script-src 'self'", h["content-security-policy"])
            self.assertNotIn("unsafe-inline", h["content-security-policy"])
            self.assertEqual(h["x-content-type-options"], "nosniff")
            self.assertEqual(h["referrer-policy"], "no-referrer")
            self.assertEqual(h["x-frame-options"], "DENY")
            self.assertNotIn("strict-transport-security", h)  # dev
        self.assertIn("no-store", c.get("/api/me").headers["cache-control"])
        mh = c.get("/media/thumb/img01").headers
        self.assertIn("private", mh["cache-control"])
        self.assertIn("max-age=3600", mh["cache-control"])
        self.assertNotIn("public", mh["cache-control"])
        self.assertEqual(mh["vary"], "Cookie")

    def test_hsts_in_prod(self):
        from review_server.app import create_app
        from review_server.config import Settings
        from starlette.testclient import TestClient
        s = Settings(data_dir=self.tmp / "p", env="prod", secret_key="z" * 40, webapp_dir=self.tmp / "nowebapp").validate()
        c = TestClient(create_app(s), base_url="https://testserver")
        self.assertIn("max-age", c.get("/healthz").headers["strict-transport-security"])

    def test_root_fallback_without_the_front_end_and_redirect_with_it(self):
        r = self.new_client().get("/")
        self.assertEqual(r.status_code, 200)               # no built front end: a plain notice, the server still runs
        self.assertIn("Private museum collection", r.text)
        wd = self.tmp / "webapp"
        wd.mkdir()
        (wd / "index.html").write_text("<html>app shell</html>")
        (wd / "secret.txt").write_text("x")
        from review_server.app import create_app
        from starlette.testclient import TestClient
        s = test_settings(self.tmp / "d3")
        s.webapp_dir = wd
        c = TestClient(create_app(s), base_url="https://testserver")
        r = c.get("/", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (307, "/app/"))
        self.assertIn("app shell", c.get("/app/").text)
        self.assertEqual(c.get("/..%2f..%2fetc/passwd").status_code, 404)
        self.assertEqual(c.get("/%2e%2e/%2e%2e/etc/passwd").status_code, 404)
        self.assertEqual(c.get("/secret.txt").status_code, 404)    # nothing outside /app/ is served as a file any more

    def test_errors_are_uniform_and_do_not_leak(self):
        a = self.client_for("alice")
        for r in (a.get("/api/nope"), a.get("/api/tasks/pair/items/NOPE"), a.post("/api/me"), a.get("/media/thumb/..%2f..%2fx"),
                  a.put("/api/decisions/pair/P001", json={"decision": 5}, headers=a.h),
                  a.put("/api/decisions/pair/P001", content=b"{bad", headers=dict(a.h, **{"content-type": "application/json"}))):
            j = r.json()
            self.assertEqual(set(j), {"error"}, r.text)
            self.assertIn("code", j["error"])
            self.assertNotIn("Traceback", r.text)
            self.assertNotIn(str(self.tmp), r.text)
            self.assertNotIn(".py", r.text)
        r = a.put("/api/decisions/pair/P001", json={"decision": "SECRETVALUE" * 3}, headers=a.h)
        self.assertNotIn("SECRETVALUE", r.text)

    def test_500_is_generic(self):
        from review_server import routes_data
        a = self.client_for("alice")
        orig = routes_data._package
        routes_data._package = lambda conn: 1 / 0
        import logging
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        try:
            c = self.new_client(raise_server_exceptions=False)
            c.cookies.set("__Host-session", a.cookies.get("__Host-session"))
            r = c.get("/api/tasks/pair/queue")
        finally:
            routes_data._package = orig
        self.assertEqual(r.status_code, 500)
        self.assertEqual(r.json(), {"error": {"code": "server_error", "message": "Internal server error."}})

    def test_large_body_rejected(self):
        a = self.client_for("alice")
        r = a.put("/api/decisions/pair/P001", content=b'{"decision":"same","note":"' + b"x" * 70000 + b'"}',
                  headers=dict(a.h, **{"content-type": "application/json"}))
        self.assertEqual(r.status_code, 413)
        r = a.put("/api/decisions/pair/P001", json={"decision": "same", "note": "x" * 2001}, headers=a.h)
        self.assertEqual(r.status_code, 422)
        # chunked (no content-length) bodies are limited too
        def gen():
            yield b'{"decision":"same","note":"'
            for _ in range(80):
                yield b"x" * 1000
            yield b'"}'
        r = a.put("/api/decisions/pair/P001", content=gen(), headers=dict(a.h, **{"content-type": "application/json"}))
        self.assertEqual(r.status_code, 413)

    def test_non_json_content_type_rejected(self):
        a = self.client_for("alice")
        r = a.put("/api/decisions/pair/P001", content=b'{"decision":"same"}', headers=dict(a.h, **{"content-type": "text/plain"}))
        self.assertEqual(r.status_code, 415)

    def test_audit_log_records_events(self):
        c = self.new_client()
        self.login(c, "alice", "wrong password 12")
        self.login(c)
        adm = self.client_for("admin1")
        adm.get("/api/admin/export.csv")
        conn = self.conn()
        actions = [r[0] for r in conn.execute("SELECT action FROM audit_log")]
        blob = " ".join(str(tuple(r)) for r in conn.execute("SELECT * FROM audit_log"))
        conn.close()
        for a in ("login_failed", "login", "export", "package_import"):
            self.assertIn(a, actions)
        self.assertNotIn(PW, blob)
        self.assertNotIn("wrong password 12", blob)


if __name__ == "__main__":
    unittest.main()
