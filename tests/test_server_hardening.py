"""Security-review fixes: bounded argon2, atomic lockout accounting, trusted-address lockout bypass, audit throttling,
password policy, retention (purge / delete-user), HEAD, deep JSON, backup/restore staging, deploy file invariants."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from server_helpers import PW, ServerCase, test_settings  # noqa: E402

from review_server import cli, repo, retention, security  # noqa: E402
from review_server.config import ConfigError, Settings  # noqa: E402

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent


class _Proxy:
    """PasswordHasher uses __slots__, so wrap it to intercept verify()."""

    def __init__(self, real, verify):
        self._real, self.verify = real, verify

    def __getattr__(self, name):
        return getattr(self._real, name)


def login(c, u="alice", p=PW):
    return c.post("/api/login", json={"username": u, "password": p})


class TestBoundedHasher(ServerCase):
    def _instrument(self, delay=0.0):
        h = self.app.state.hasher
        state = {"running": 0, "peak": 0, "calls": 0}
        lock = threading.Lock()
        orig = h.ph.verify
        real = h.ph

        def verify(stored, pw):
            with lock:
                state["running"] += 1
                state["calls"] += 1
                state["peak"] = max(state["peak"], state["running"])
            try:
                time.sleep(delay)
                return orig(stored, pw)
            finally:
                with lock:
                    state["running"] -= 1
        h.ph = _Proxy(real, verify)
        return state

    def _burst(self, n, user="alice", ip_of=lambda i: "10.1.%d.1" % i, pw="wrong password here"):
        codes = [None] * n
        heads = [None] * n

        def one(i):
            c = self.new_client(client=(ip_of(i), 1000 + i))
            r = login(c, user, pw)
            codes[i] = r.status_code
            heads[i] = r.headers.get("retry-after")
        ts = [threading.Thread(target=one, args=(i,)) for i in range(n)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        return codes, heads

    def test_slots_bound_real_verify_calls(self):
        self.app.state.hasher._wait = 30
        st = self._instrument(0.03)
        codes, _ = self._burst(12, user="alice")
        self.assertEqual(set(codes), {401})
        self.assertEqual(st["calls"], 12)
        self.assertLessEqual(st["peak"], 2)
        self.assertGreaterEqual(st["peak"], 1)

    def test_503_with_retry_after_instead_of_an_unbounded_queue(self):
        h = self.app.state.hasher
        h._wait = 0.05
        self._instrument(0.4)
        codes, heads = self._burst(8)
        self.assertIn(503, codes)
        self.assertTrue(all(heads[i] for i, c in enumerate(codes) if c == 503))
        self.assertTrue(set(codes) <= {401, 503})
        # a 503 is not an evaluated guess: it is not recorded as a failed attempt
        conn = self.conn()
        n = conn.execute("SELECT COUNT(*) FROM login_attempts").fetchone()[0]
        conn.close()
        self.assertEqual(n, codes.count(401))

    def test_per_ip_concurrency_cap(self):
        self._instrument(0.3)
        self.app.state.hasher._wait = 30
        codes, heads = self._burst(8, ip_of=lambda i: "10.2.0.1")
        self.assertEqual(codes.count(401), 3)  # login_ip_concurrency
        self.assertEqual(codes.count(429), 5)
        self.assertTrue(all(h for h, c in zip(heads, codes) if c == 429))

    def test_only_the_lockout_limit_of_guesses_is_evaluated_under_concurrency(self):
        self.app.state.settings.login_ip_concurrency = 100
        self.app.state.hasher._ip_cap = 100
        self.app.state.hasher._wait = 30
        st = self._instrument(0.01)
        codes, _ = self._burst(40, ip_of=lambda i: "10.3.0.1")
        self.assertEqual(st["calls"], self.settings.lockout_user_ip)  # 5, not 5 + whatever raced past the check
        self.assertEqual(codes.count(401), 5)
        self.assertEqual(codes.count(429), 35)
        # and the right password is refused too while locked
        self.assertEqual(login(self.new_client(client=("10.3.0.1", 1))).status_code, 429)

    def test_hasher_hash_uses_a_slot_and_is_reentrant(self):
        h = self.app.state.hasher
        with h.slot():
            self.assertTrue(h.hash("a long enough password").startswith("$argon2id$"))
            self.assertTrue(h.verify(h.hash("x" * 14), "x" * 14))

    def test_busy_error_is_a_503_json_for_other_routes(self):
        h = self.app.state.hasher
        h._hash_wait = 0.05
        adm = self.client_for("admin1")
        for _ in range(2):
            h._slots.acquire()
        try:
            h._wait = 0.05
            r = adm.post("/api/admin/users", json={"username": "newbie1", "display_name": "N"}, headers=adm.h)
        finally:
            for _ in range(2):
                h._slots.release()
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()["error"]["code"], "unavailable")
        self.assertIn("retry-after", r.headers)


class TestLockoutAccounting(ServerCase):
    def test_failure_is_recorded_before_verification(self):
        seen = {}
        h = self.app.state.hasher
        orig = h.ph.verify

        def spy(stored, pw):
            conn = self.conn()
            seen["rows"] = conn.execute("SELECT ok FROM login_attempts").fetchall()
            conn.close()
            return orig(stored, pw)
        h.ph = _Proxy(h.ph, spy)
        self.assertEqual(login(self.new_client(), "alice", "wrong password here").status_code, 401)
        self.assertEqual([r[0] for r in seen["rows"]], [0])  # pending row already counted as a failure

    def test_success_flips_the_row_and_stores_only_a_hash_of_the_address(self):
        self.assertEqual(login(self.new_client(client=("203.0.113.9", 1))).status_code, 200)
        conn = self.conn()
        rows = conn.execute("SELECT username, ip, ok FROM login_attempts").fetchall()
        conn.close()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["ok"], 1)
        self.assertTrue(rows[0]["ip"].startswith("h:"))
        self.assertNotIn("203.0.113.9", rows[0]["ip"])

    def test_typed_unknown_username_is_never_stored(self):
        typed = "My$ecretPassw0rd-typed-in-the-wrong-box"
        r = login(self.new_client(), typed, "whatever password")
        self.assertEqual(r.status_code, 401)
        conn = self.conn()
        blob = " ".join(str(tuple(x)) for t in ("login_attempts", "audit_log") for x in conn.execute("SELECT * FROM " + t))
        actor = conn.execute("SELECT actor FROM audit_log WHERE action='login_failed'").fetchone()[0]
        conn.close()
        self.assertNotIn(typed.lower(), blob.lower())
        self.assertNotIn("ecretpassw0rd", blob.lower())
        self.assertRegex(actor, r"^unknown:[0-9a-f]{10}:%d$" % len(typed))
        # the stand-in is stable, so throttling by typed name still works
        self.assertEqual(security.unknown_key("k" * 40, "abc"), security.unknown_key("k" * 40, "abc"))
        self.assertNotEqual(security.unknown_key("k" * 40, "abc"), security.unknown_key("k" * 40, "abd"))

    def test_known_user_failures_still_name_the_account(self):
        login(self.new_client(), "alice", "wrong password here")
        conn = self.conn()
        actor = conn.execute("SELECT actor FROM audit_log WHERE action='login_failed'").fetchone()[0]
        conn.close()
        self.assertEqual(actor, "alice")

    def test_password_change_guesses_are_counted_before_verification_too(self):
        a = self.client_for("alice")
        for _ in range(5):
            self.assertEqual(a.post("/api/me/password", json={"old": "nope nope nope nope", "new": "Another long phrase here"}, headers=a.h).status_code, 403)
        r = a.post("/api/me/password", json={"old": PW, "new": "Another long phrase here"}, headers=a.h)
        self.assertEqual(r.status_code, 429)


class TestStrangersCannotLockOutTheRealUser(ServerCase):
    def _distributed_attack(self, n=20):
        for i in range(n):
            self.assertEqual(login(self.new_client(client=("198.51.100.%d" % (i + 1), 1)), "alice", "wrong password %d" % i).status_code, 401)

    def test_known_address_still_logs_in_during_a_distributed_lockout(self):
        home = ("192.0.2.10", 5)
        self.assertEqual(login(self.new_client(client=home)).status_code, 200)
        self.clock.advance(60)
        self._distributed_attack()
        self.assertEqual(login(self.new_client(client=("198.51.100.99", 1))).status_code, 429)  # stranger and correct password: locked
        self.assertEqual(login(self.new_client(client=("203.0.113.77", 1))).status_code, 429)  # an address never seen: locked
        self.assertEqual(login(self.new_client(client=home)).status_code, 200)  # the user's usual address: allowed

    def test_trust_expires(self):
        home = ("192.0.2.10", 5)
        login(self.new_client(client=home))
        self.clock.advance((self.settings.trusted_ip_days + 1) * 86400)
        self._distributed_attack()
        self.assertEqual(login(self.new_client(client=home)).status_code, 429)

    def test_trusted_address_is_still_limited_by_its_own_failures(self):
        home = ("192.0.2.10", 5)
        login(self.new_client(client=home))
        c = self.new_client(client=home)
        for _ in range(5):
            login(c, "alice", "bad password 123")
        self.assertEqual(login(c).status_code, 429)

    def test_trust_is_per_user(self):
        home = ("192.0.2.10", 5)
        login(self.new_client(client=home), "bob")  # bob signs in from here, alice does not
        self.clock.advance(60)
        self._distributed_attack()
        self.assertEqual(login(self.new_client(client=home), "alice").status_code, 429)


class TestAuditThrottling(ServerCase):
    def count(self, action):
        conn = self.conn()
        try:
            return conn.execute("SELECT COUNT(*) FROM audit_log WHERE action=?", (action,)).fetchone()[0]
        finally:
            conn.close()

    def test_one_login_locked_row_per_account_per_window(self):
        c = self.new_client(client=("10.9.9.9", 1))
        for _ in range(5):
            login(c, "alice", "bad password 123")
        for _ in range(30):
            self.assertEqual(login(c).status_code, 429)
        self.assertEqual(self.count("login_locked"), 1)
        self.clock.advance(self.settings.audit_throttle_s + 1)
        self.clock.t += 0  # still locked? the lockout (30 s) has expired by now, so lock again
        for _ in range(5):
            login(c, "alice", "bad password 123")
        login(c)
        self.assertEqual(self.count("login_locked"), 2)

    def test_anonymous_login_failed_rows_are_capped_per_address(self):
        self.settings.lockout_ip = 10 ** 6
        self.settings.lockout_user_ip = 10 ** 6
        self.settings.lockout_user = 10 ** 6
        c = self.new_client(client=("10.8.8.8", 1))
        for i in range(self.settings.audit_fail_per_ip + 15):
            self.assertEqual(login(c, "alice", "bad password 123").status_code, 401)
        self.assertEqual(self.count("login_failed"), self.settings.audit_fail_per_ip)
        other = self.new_client(client=("10.8.8.9", 1))
        login(other, "alice", "bad password 123")
        self.assertEqual(self.count("login_failed"), self.settings.audit_fail_per_ip + 1)


class TestPasswordPolicy(unittest.TestCase):
    def test_the_four_accepted_examples_are_now_rejected(self):
        for pw in ("123456789012", "password1234", "qwertyuiop12", "Museum2026!!"):
            err = security.check_password_policy(pw, "someone")
            self.assertTrue(err, pw)
            self.assertGreater(len(err), 25)

    def test_rules(self):
        bad = {
            "abcdefghijkl": "sequence", "987654321098": "sequence", "zxcvbnmasdfg": "row", "asdfghjkl;'x": "row",
            "abcabcabcabc": "repeat", "aaaaaaaaaabbbbbbbb": "repeat",
            "Summer2026!!!": "year", "2026Tomorrow": "year", "Welcome1234!!": "root",
            "P@ssw0rd!!!!!": "common", "Passw0rd123456": "common", "letmein123456": "common",
            "Museum-Review": "root", "my-review-pass": "root", "BrickStore#2026": "root",
            "iloveyou123456": "common", "monkey1234567": "common",
        }
        for pw in bad:
            self.assertTrue(security.check_password_policy(pw, "zed"), pw)
        self.assertIn("name", security.check_password_policy("xx-jane-xx-9Q!k2", "zed", display_name="Jane Doe"))
        self.assertIn("name", security.check_password_policy("rp9!doeQuartz77", "zed", display_name="Jane Doe"))
        self.assertIn("name", security.check_password_policy("Zed-is-7-here!!", "zed"))
        self.assertIn("at least", security.check_password_policy("short", "zed"))
        self.assertIn("at most", security.check_password_policy("x" * 300, "zed"))

    def test_good_passphrases_pass(self):
        for pw in ("correct horse battery", "brand new passphrase", "Another long phrase here", "purple-otter-lamp-tractor",
                   "T7#vq9Lm!x2Kp", "the museum opens at nine on tuesdays"):
            self.assertIsNone(security.check_password_policy(pw, "zed", display_name="Jane Doe"), pw)

    def test_generated_passwords_always_pass(self):
        for _ in range(500):
            self.assertIsNone(security.check_password_policy(security.generate_password(), "reviewer-x"))

    def test_blocklist_ships_as_data(self):
        words = security.common_passwords()
        self.assertGreaterEqual(len(words), 1000)
        self.assertIn("password", words)
        self.assertTrue((ROOT / "review_server" / "data" / "common_passwords.txt").is_file())

    def test_policy_enforced_on_change_endpoint_with_message(self):
        class T(ServerCase):
            def runTest(self):
                pass
        t = T()
        t.setUp()
        try:
            a = t.client_for("alice")
            r = a.post("/api/me/password", json={"old": PW, "new": "Museum2026!!"}, headers=a.h)
            self.assertEqual(r.status_code, 422)
            self.assertEqual(r.json()["error"]["code"], "weak_password")
            self.assertGreater(len(r.json()["error"]["message"]), 25)
        finally:
            t._tmp.cleanup()


class TestClientErrorsAndHead(ServerCase):
    def test_deeply_nested_json_is_a_422_without_a_traceback(self):
        deep = "[" * 30000 + "]" * 30000
        with self.assertNoLogs("review_server", level="WARNING"):
            r = self.new_client().post("/api/login", content=deep, headers={"content-type": "application/json"})
            self.assertEqual(r.status_code, 422)
            a = self.client_for("alice")
            r2 = a.put("/api/decisions/pair/P001", content=deep, headers=dict(a.h, **{"content-type": "application/json"}))
            self.assertEqual(r2.status_code, 422)
        self.assertNotIn("Traceback", r.text)

    def test_head_works_for_get_routes(self):
        c = self.new_client()
        for path in ("/healthz", "/"):
            r = c.head(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertEqual(r.content, b"")
        self.assertEqual(c.head("/api/me").status_code, 401)  # same auth as GET
        a = self.client_for("alice")
        self.assertEqual(a.head("/api/me").status_code, 200)
        self.assertEqual(a.head("/media/thumb/img01").status_code, 200)
        self.assertEqual(a.get("/media/thumb/img01").status_code, 200)
        self.assertEqual(a.head("/api/logout").status_code, 405)  # POST-only routes do not gain HEAD


class TestRetention(ServerCase):
    def seed(self):
        conn = self.conn()
        now = self.clock()
        old = repo.iso(now - 400 * 86400)
        new = repo.iso(now - 10 * 86400)
        for at, act in ((old, "login"), (old, "login_failed"), (new, "login")):
            conn.execute("INSERT INTO audit_log(at, actor, action, detail_json, ip) VALUES (?,?,?,?,?)", (at, "alice", act, "{}", "1.2.3.4"))
        conn.execute("INSERT INTO login_attempts(username, ip, at, ok) VALUES ('alice','x',?,0)", (now - 3 * 86400,))
        conn.execute("INSERT INTO login_attempts(username, ip, at, ok) VALUES ('alice','x',?,0)", (now - 60,))
        conn.execute("INSERT INTO login_attempts(username, ip, at, ok) VALUES ('alice','h:aa',?,1)", (now - 40 * 86400,))
        conn.execute("INSERT INTO login_attempts(username, ip, at, ok) VALUES ('alice','h:bb',?,1)", (now - 5 * 86400,))
        uid = self.users["alice"]
        conn.execute("INSERT INTO sessions(token_hash,user_id,csrf,created_at,last_seen_at,expires_at) VALUES ('t1',?,?,?,?,?)", (uid, "c", now - 99999, now - 99999, now - 10))
        conn.execute("INSERT INTO sessions(token_hash,user_id,csrf,created_at,last_seen_at,expires_at) VALUES ('t2',?,?,?,?,?)", (uid, "c", now - 20000, now - 20000, now + 5000))
        conn.execute("INSERT INTO sessions(token_hash,user_id,csrf,created_at,last_seen_at,expires_at) VALUES ('t3',?,?,?,?,?)", (uid, "c", now - 50, now - 5, now + 5000))
        conn.close()

    def q(self, sql):
        conn = self.conn()
        try:
            return conn.execute(sql).fetchall()
        finally:
            conn.close()

    def test_purge(self):
        self.seed()
        conn = self.conn()
        out = retention.purge(conn, self.settings, self.clock(), audit_days=365, sessions=True, dry_run=True)
        conn.close()
        self.assertEqual((out["sessions"], out["audit_log"], out["login_attempts"]), (2, 2, 2))
        self.assertEqual(len(self.q("SELECT 1 FROM sessions")), 3)  # dry run deletes nothing
        conn = self.conn()
        retention.purge(conn, self.settings, self.clock(), audit_days=365, sessions=True)
        conn.close()
        self.assertEqual([r[0] for r in self.q("SELECT token_hash FROM sessions")], ["t3"])
        self.assertEqual(len(self.q("SELECT 1 FROM audit_log WHERE action='login_failed'")), 0)
        self.assertEqual(len(self.q("SELECT 1 FROM login_attempts")), 2)
        self.assertEqual(len(self.q("SELECT 1 FROM audit_log WHERE action='purge'")), 1)

    def test_sessions_only_with_the_flag_and_decisions_untouched(self):
        self.seed()
        a = self.client_for("alice")
        self.decide(a, "pair", "P001", "same")
        before = self.q("SELECT COUNT(*) FROM decisions")[0][0]
        conn = self.conn()
        retention.purge(conn, self.settings, self.clock(), audit_days=1)
        conn.close()
        self.assertEqual(len(self.q("SELECT 1 FROM sessions WHERE token_hash IN ('t1','t2')")), 2)
        self.assertEqual(self.q("SELECT COUNT(*) FROM decisions")[0][0], before)
        with self.assertRaises(ValueError):
            retention.purge(self.conn(), self.settings, self.clock(), audit_days=0)

    def test_cli_purge(self):
        self.seed()
        # the CLI uses the wall clock: rewrite the seeded rows relative to it
        conn = self.conn()
        conn.execute("DELETE FROM audit_log")
        conn.execute("INSERT INTO audit_log(at, actor, action, detail_json) VALUES ('2001-01-01T00:00:00.000Z','x','login','{}')")
        conn.execute("INSERT INTO audit_log(at, actor, action, detail_json) VALUES (?, 'x','login','{}')", (repo.iso(time.time()),))
        conn.close()
        env = {"REVIEW_ENV": "dev"}
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            import contextlib
            import io
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                cli.main(["--data-dir", str(self.settings.data_dir), "purge", "--audit-days", "30", "--sessions"])
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
        self.assertIn("deleted:", buf.getvalue())
        self.assertEqual(len(self.q("SELECT 1 FROM audit_log WHERE actor='x'")), 1)
        self.assertEqual(len(self.q("SELECT 1 FROM audit_log WHERE action='purge'")), 1)

    def test_delete_user_keeps_decisions_and_anonymises_exports(self):
        a = self.client_for("alice")
        self.decide(a, "pair", "P001", "same", note="n")
        adm = self.client_for("admin1")
        self.assertIn("alice", adm.get("/api/admin/export.csv").text)
        self.assertEqual(login(self.new_client(), "alice", "wrong password 12").status_code, 401)
        conn = self.conn()
        label = retention.anonymise_user(conn, self.settings, "Alice")
        conn.close()
        uid = self.users["alice"]
        self.assertEqual(label, "deleted-%d" % uid)
        csv_text = adm.get("/api/admin/export.csv").text
        self.assertNotIn("alice", csv_text.lower())
        self.assertIn(label, csv_text)
        self.assertEqual(self.q("SELECT COUNT(*) FROM decisions WHERE user_id=%d" % uid)[0][0], 1)
        self.assertEqual(self.q("SELECT COUNT(*) FROM sessions WHERE user_id=%d" % uid)[0][0], 0)
        self.assertEqual(self.q("SELECT COUNT(*) FROM audit_log WHERE actor='alice'")[0][0], 0)
        self.assertEqual(self.q("SELECT COUNT(*) FROM login_attempts WHERE username='alice'")[0][0], 0)
        blob = " ".join(str(tuple(r)) for r in self.q("SELECT * FROM audit_log"))
        self.assertNotIn("'alice'", blob)
        self.assertIn("user_deleted", blob)
        self.assertEqual(self.q("SELECT display_name, disabled FROM users WHERE id=%d" % uid)[0][:], ("", 1))
        self.assertEqual(login(self.new_client(), "alice").status_code, 401)
        self.assertEqual(login(self.new_client(), label).status_code, 401)  # cannot sign in under the new label either
        self.assertEqual(a.get("/api/me").status_code, 401)

    def test_delete_user_refuses_unknown_and_last_admin(self):
        conn = self.conn()
        with self.assertRaises(ValueError):
            retention.anonymise_user(conn, self.settings, "nobody")
        with self.assertRaises(ValueError):
            retention.anonymise_user(conn, self.settings, "admin1")
        conn.close()

    def test_cli_argon2_bench_prints_timing(self):
        import contextlib
        import io
        buf = io.StringIO()
        old = os.environ.get("REVIEW_ARGON2_MEMORY_KIB")
        os.environ["REVIEW_ARGON2_MEMORY_KIB"] = "1024"
        try:
            with contextlib.redirect_stdout(buf):
                cli.main(["--data-dir", str(self.settings.data_dir), "argon2-bench", "--runs", "2"])
        finally:
            if old is None:
                os.environ.pop("REVIEW_ARGON2_MEMORY_KIB")
            else:
                os.environ["REVIEW_ARGON2_MEMORY_KIB"] = old
        self.assertRegex(buf.getvalue(), r"argon2id t=3 m=1024 KiB p=1: median \d+ ms")

    def test_cli_delete_user_requires_yes_or_a_terminal(self):
        with self.assertRaises(SystemExit):
            cli.main(["--data-dir", str(self.settings.data_dir), "delete-user", "bob"])
        cli.main(["--data-dir", str(self.settings.data_dir), "delete-user", "bob", "--yes"])
        self.assertEqual(self.q("SELECT username FROM users WHERE id=%d" % self.users["bob"])[0][0], "deleted-%d" % self.users["bob"])


class TestConfig(unittest.TestCase):
    def test_argon2_env_and_defaults(self):
        s = Settings.from_env({"REVIEW_ARGON2_MEMORY_KIB": "20000", "REVIEW_ARGON2_TIME_COST": "2", "REVIEW_ARGON2_CONCURRENCY": "1",
                               "REVIEW_TRUSTED_IP_DAYS": "7", "REVIEW_AUDIT_RETENTION_DAYS": "90"})
        self.assertEqual((s.argon2_memory_kib, s.argon2_time_cost, s.argon2_concurrency, s.trusted_ip_days, s.audit_retention_days), (20000, 2, 1, 7, 90))
        d = Settings()
        self.assertEqual((d.argon2_time_cost, d.argon2_memory_kib, d.argon2_parallelism, d.argon2_concurrency), (3, 47104, 1, 2))

    def test_prod_refuses_weak_argon2(self):
        with self.assertRaises(ConfigError):
            Settings.from_env({"REVIEW_ENV": "prod", "REVIEW_SECRET_KEY": "k" * 40, "REVIEW_ARGON2_MEMORY_KIB": "1024"})
        Settings.from_env({"REVIEW_ENV": "prod", "REVIEW_SECRET_KEY": "k" * 40})


@unittest.skipUnless(shutil.which("bash") and shutil.which("tar"), "bash/tar required")
class TestBackupScriptsDoNotUseTmp(unittest.TestCase):
    """compose mounts /tmp as a 64 MB tmpfs: both scripts must stage on the backup / data volume instead."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.t = Path(self._tmp.name)

    def run_script(self, args, **kw):
        env = dict(os.environ, TMPDIR=str(self.t / "no-such-tmpfs"), PYTHON=sys.executable)  # any mktemp under TMPDIR fails
        return subprocess.run(["bash"] + args, capture_output=True, text=True, env=env, timeout=300, **kw)

    def test_large_media_roundtrip_with_unusable_tmpdir(self):
        data, out = self.t / "data", self.t / "backups"
        (data / "media" / "thumb").mkdir(parents=True)
        db = sqlite3.connect(str(data / "review.sqlite3"))
        db.execute("CREATE TABLE t(x)")
        db.execute("INSERT INTO t VALUES (42)")
        db.commit()
        db.close()
        chunk = os.urandom(1024 * 1024)
        for i in range(105):  # > 100 MB, incompressible enough that the archive is large too
            (data / "media" / "thumb" / ("f%03d.bin" % i)).write_bytes(chunk[:1024 * 1024 - i] + bytes([i]) * i)
        r = self.run_script([str(script_path("backup_server.sh")), "--data-dir", str(data), "--out-dir", str(out)])
        self.assertEqual(r.returncode, 0, r.stderr)
        archives = sorted(out.glob("review-backup-*.tar.gz"))
        self.assertEqual(len(archives), 1)
        self.assertEqual([p.name for p in out.iterdir() if p.name.startswith(".")], [], "staging directory left behind")
        # restore into a fresh data dir that already holds other files
        data2 = self.t / "data2"
        data2.mkdir()
        (data2 / "old.txt").write_text("keep me aside")
        r = self.run_script([str(script_path("restore_server.sh")), "--data-dir", str(data2), "--yes", str(archives[0])])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual([p.name for p in data2.iterdir() if p.name.startswith(".")], [], "restore staging left behind")
        got = sqlite3.connect(str(data2 / "review.sqlite3")).execute("SELECT x FROM t").fetchone()[0]
        self.assertEqual(got, 42)
        a = sorted((data / "media" / "thumb").iterdir())
        b = sorted((data2 / "media" / "thumb").iterdir())
        self.assertEqual([p.name for p in a], [p.name for p in b])
        self.assertEqual(a[7].read_bytes(), b[7].read_bytes())
        self.assertEqual(a[104].read_bytes(), b[104].read_bytes())
        aside = [p for p in data2.iterdir() if p.name.startswith("pre-restore-")]
        self.assertEqual(len(aside), 1)
        self.assertTrue((aside[0] / "old.txt").is_file())

    def test_scripts_never_reference_tmp(self):
        for name in ("backup_server.sh", "restore_server.sh"):
            text = (script_path(name)).read_text()
            self.assertNotRegex("\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#")), r"mktemp[^\n]*(TMPDIR|/tmp)", name)


class TestDeployFiles(unittest.TestCase):
    def test_caddy_does_not_trust_client_forwarded_headers_and_hides_server_header(self):
        text = (ROOT / "deploy" / "Caddyfile").read_text()
        live = "\n".join(l for l in text.splitlines() if not l.strip().startswith("#"))
        self.assertNotIn("trusted_proxies", live)
        self.assertEqual(live.count("header_down -Server"), 2)  # default route and the upload route

    def test_app_trusts_exactly_caddys_fixed_address(self):
        text = (ROOT / "deploy" / "docker-compose.yml").read_text()
        m = re.search(r'REVIEW_FORWARDED_ALLOW_IPS:\s*"([^"]+)"', text)
        self.assertIsNotNone(m)
        self.assertNotIn("*", m.group(1))
        self.assertIn("ipv4_address: %s" % m.group(1), text)
        subnet = re.search(r"subnet:\s*(\d+\.\d+\.\d+)\.0/24", text).group(1)
        self.assertTrue(m.group(1).startswith(subnet + "."))


if __name__ == "__main__":
    unittest.main()
