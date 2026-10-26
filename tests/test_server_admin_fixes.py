"""Admin account routes: the name-aware password policy, and hashing BEFORE the SQLite write transaction (a slow argon2 slot wait
must not hold the write lock)."""
import sqlite3
import time
import unittest
from unittest import mock

from review_server import db, security
from review_server.routes_admin import create_user_checked
from server_helpers import PW, ServerCase


class SlowProbeHasher:
    """Wraps the real hasher; while 'hashing' it tries to take the SQLite write lock from another connection. That works only if
    nobody holds a write transaction at that moment."""

    def __init__(self, real, db_path):
        self.real, self.db_path, self.probes = real, db_path, []

    def __getattr__(self, name):  # login uses slot()/ip_slot()/verify() of the real hasher
        return getattr(self.real, name)

    def hash(self, pw):
        other = sqlite3.connect(str(self.db_path), timeout=0.2, isolation_level=None)
        try:
            other.execute("BEGIN IMMEDIATE")
            other.execute("COMMIT")
            self.probes.append("write lock was free")
        except sqlite3.OperationalError as e:
            self.probes.append("LOCKED: %s" % e)
        finally:
            other.close()
        return self.real.hash(pw)


class TestHashBeforeTransaction(ServerCase):
    def setUp(self):
        super().setUp()
        self.probe = SlowProbeHasher(self.app.state.hasher, self.app.state.db_path)
        self.app.state.hasher = self.probe
        self.adm = self.client_for("admin1")

    def test_create_user_via_api(self):
        r = self.adm.post("/api/admin/users", json={"username": "newbie", "display_name": "New Bie"}, headers=self.adm.h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("initial_password", r.json())
        self.assertEqual(self.probe.probes, ["write lock was free"])

    def test_reset_password_via_api(self):
        r = self.adm.post("/api/admin/users/%d/reset-password" % self.users["alice"], json={}, headers=self.adm.h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.probe.probes, ["write lock was free"])
        self.assertEqual(self.new_client().post("/api/login", json={"username": "alice", "password": PW}).status_code, 401)  # the old password is gone

    def test_create_user_checked_called_directly_as_the_cli_does(self):
        conn = db.connect(self.app.state.db_path)
        try:
            self.assertFalse(conn.in_transaction)
            uid, pw, generated = create_user_checked(conn, self.settings, self.probe, "cliuser", "Cli User", "reviewer", None, "cli", None)
            self.assertTrue(generated)
            self.assertFalse(conn.in_transaction)  # it opened and closed its own transaction
            self.assertEqual(conn.execute("SELECT username FROM users WHERE id=?", (uid,)).fetchone()[0], "cliuser")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='user_create'").fetchone()[0], 1)
        finally:
            conn.close()
        self.assertEqual(self.probe.probes, ["write lock was free"])

    def test_duplicate_username_is_a_409_without_hashing(self):
        r = self.adm.post("/api/admin/users", json={"username": "alice"}, headers=self.adm.h)
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "username_taken"))
        self.assertEqual(self.probe.probes, [])  # refused before the expensive hash

    def test_a_slow_hash_does_not_block_other_writers(self):
        done = {}

        class Slow:
            def __getattr__(s, name):
                return getattr(self.probe.real, name)

            def hash(s, pw):
                time.sleep(0.6)
                return self.probe.real.hash(pw)
        self.app.state.hasher = Slow()
        import threading
        t = threading.Thread(target=lambda: done.update(r=self.adm.post("/api/admin/users", json={"username": "slowone"}, headers=self.adm.h)))
        t.start()
        time.sleep(0.2)
        alice = self.client_for("alice")
        t0 = time.time()
        self.assertEqual(self.decide(alice, "pair", "P001", "same").status_code, 200)  # a write while the admin request is still hashing
        self.assertLess(time.time() - t0, 0.5)
        t.join(10)
        self.assertEqual(done["r"].status_code, 200)


class TestPolicyKnowsTheDisplayName(ServerCase):
    def setUp(self):
        super().setUp()
        self.adm = self.client_for("admin1")

    def test_create_user_rejects_a_password_built_from_the_display_name(self):
        for pw in ("zebulon-quux-2027!", "ZebulonQuux#9876543", "my quux password 8472"):
            r = self.adm.post("/api/admin/users", json={"username": "newperson", "display_name": "Zebulon Quux", "password": pw}, headers=self.adm.h)
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (422, "weak_password"), pw)
            self.assertIn("name", r.json()["error"]["message"])
        r = self.adm.post("/api/admin/users", json={"username": "newperson", "display_name": "Zebulon Quux", "password": "violet-tractor-lantern-9"}, headers=self.adm.h)
        self.assertEqual(r.status_code, 200, r.text)

    def test_reset_password_rejects_the_stored_display_name_too(self):
        c = self.conn()
        c.execute("UPDATE users SET display_name='Marigold Fenwick' WHERE username='bob'")
        c.close()
        uid = self.users["bob"]
        for pw in ("marigold-fenwick-99!", "Fenwick-correct-horse-1"):
            r = self.adm.post("/api/admin/users/%d/reset-password" % uid, json={"password": pw}, headers=self.adm.h)
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (422, "weak_password"), pw)
        r = self.adm.post("/api/admin/users/%d/reset-password" % uid, json={"password": "violet-tractor-lantern-9"}, headers=self.adm.h)
        self.assertEqual(r.status_code, 200, r.text)

    def test_a_generated_password_that_collides_with_the_name_is_redrawn(self):
        seq = iter(["xxxxzebulonxxxxxxxxx", "violet-tractor-lantern-9"])
        with mock.patch.object(security, "generate_password", lambda: next(seq)):
            r = self.adm.post("/api/admin/users", json={"username": "gen1", "display_name": "Zebulon Quux"}, headers=self.adm.h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["initial_password"], "violet-tractor-lantern-9")


if __name__ == "__main__":
    unittest.main()
