"""Second security review fixes (N1 to N8 and the restore guard). Each test fails without its fix."""
import csv
import io
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from annotate_helpers import AnnotateCase  # noqa: E402
from server_helpers import PW, ServerCase, make_package, test_settings  # noqa: E402

from review_server import annotate_store, cli, db, packages, repo, retention, routes_data, security  # noqa: E402
from review_server.routes_admin import create_user_checked  # noqa: E402
from review_server.errors import ApiError  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SECRET_TEXT = ("Zelda Secretname", "Via Blind", "Only Blind")  # names that only appear in suggestions that point at blind images


class TestN1ChainsAndSuggestionsOfBlindImages(AnnotateCase):
    chains = True

    def test_fixture_really_has_nonempty_chains_that_name_blind_images(self):
        raw = json.loads((self.tmp / "apkg" / "data.json").read_text())
        by = {i["id"]: i for i in raw["images"]}
        self.assertTrue(by["ann00"]["chain"] and by["ann03"]["chain"] and by["img00"]["chain"])
        self.assertIn("ann00", json.dumps(by["ann03"]))
        self.assertIn("ann02", json.dumps(by["img00"]))

    def test_locked_blind_image_returns_no_chain_and_no_suggestion_text(self):
        a = self.client_for("alice")
        r = a.get("/api/browse/images/ann00")
        im = r.json()["image"]
        self.assertEqual((im["faces"], im["chain"], im["blind_locked"]), ([], [], True))
        self.assertNotIn("Zelda", r.text)
        self.assertNotIn("ann03", r.text.replace('"id":"ann00"', ""))  # not even the neighbours it would be linked to

    def test_other_photos_do_not_name_locked_blind_images(self):
        a = self.client_for("alice")
        r = a.get("/api/browse/images/ann03")
        im = r.json()["image"]
        self.assertEqual([h["img"] for h in im["chain"]], ["ann04"])  # hop to ann00 and the hop via ann01 are gone
        self.assertEqual([s["img"] for s in im["faces"][0]["sug"]], ["ann04"])
        for b in self.blind:
            self.assertNotIn('"%s"' % b, json.dumps(im["chain"]) + json.dumps([f["sug"] for f in im["faces"]]), b)
        im = a.get("/api/browse/images/img00").json()["image"]
        self.assertEqual(im["chain"], [{"img": "img01", "hop": 1, "score": "0.81", "via": None, "weak": False}])
        self.assertEqual(im["faces"][0]["sug"], [])

    def test_unlock_restores_it_for_that_user_only(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        iid = "ann00"
        self.assertEqual(self.put(a, iid, "blind", [self.manual(iid, 1, [10, 10, 30, 30])], "done").status_code, 200)
        self.assertEqual(a.post("/api/annotate/images/%s/unlock" % iid, json={}, headers=a.h).status_code, 200)
        mine = a.get("/api/browse/images/ann00").json()["image"]
        self.assertEqual(len(mine["chain"]), 2)
        self.assertEqual(mine["faces"][0]["sug"][0]["name"], "Zelda Secretname")
        self.assertEqual([h["img"] for h in a.get("/api/browse/images/ann03").json()["image"]["chain"]], ["ann00", "ann04"])  # ann01 still locked
        self.assertEqual(b.get("/api/browse/images/ann00").json()["image"]["chain"], [])
        self.assertEqual([h["img"] for h in b.get("/api/browse/images/ann03").json()["image"]["chain"]], ["ann04"])

    def test_admin_account_gets_the_same_filter_no_role_bypass(self):
        adm = self.client_for("admin1")
        self.assertEqual(adm.get("/api/browse/images/ann00").json()["image"]["chain"], [])
        self.assertEqual([h["img"] for h in adm.get("/api/browse/images/ann03").json()["image"]["chain"]], ["ann04"])

    def test_no_route_serves_suggestion_text_that_points_at_locked_blind_images(self):
        """Routes checked: browse list + detail, tasks queue/items, annotate list/detail/policy, comments, progress, package, media,
        admin decision export, admin annotate progress/export (blind), agreement."""
        a = self.client_for("alice")
        adm = self.client_for("admin1")
        paths = ["/api/browse/images?limit=200", "/api/browse/images?q=ann&limit=200", "/api/package", "/api/progress", "/api/comments",
                 "/api/annotate/images", "/api/annotate/policy.json", "/api/tasks/pair/queue", "/api/tasks/pair/items/P001?details=1",
                 "/api/tasks/label/items/img00", "/api/tasks/alias/items/A000", "/api/tasks/dup/items/D000"]
        paths += ["/api/browse/images/" + i for i in self.blind + self.plain + ["img00", "img01"]]
        paths += ["/api/annotate/images/%s?mode=blind" % i for i in self.blind]
        for p in paths:
            r = a.get(p)
            for t in SECRET_TEXT:
                self.assertNotIn(t, r.text, (p, t))
        for p in ("/api/admin/export.csv", "/api/admin/agreement", "/api/admin/annotate/progress", "/api/admin/users",
                  "/api/admin/annotate/export.csv?user=alice&mode=blind", "/api/browse/images/ann03", "/api/browse/images/ann00"):
            r = adm.get(p)
            for t in SECRET_TEXT:
                self.assertNotIn(t, r.text, (p, t))

    def test_shared_filter_unit(self):
        img = {"id": "x", "chain": [{"img": "b", "via": None}, {"img": "p", "via": "b"}, {"img": "p", "via": "q"}],
               "faces": [{"id": "x_0", "sug": [{"img": "b"}, {"img": "p"}]}]}
        out = annotate_store.redact_browse_image(img, {"b"})
        self.assertEqual([h["img"] for h in out["chain"]], ["p"])
        self.assertEqual(out["faces"][0]["sug"], [{"img": "p"}])
        self.assertEqual(len(img["chain"]), 3)  # input untouched
        self.assertEqual(annotate_store.redact_browse_image(img, set()), img)
        self.assertEqual(annotate_store.redact_browse_image(img, {"x"}), dict(img, faces=[], chain=[], blind_locked=True))


class TestN2Logout(ServerCase):
    def assert_logged_out(self, r):
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.headers["clear-site-data"], '"cache"')
        self.assertIn("__host-session=", r.headers["set-cookie"].lower())
        self.assertRegex(r.headers["set-cookie"].lower(), r"max-age=0|expires=")

    def test_no_cookie(self):
        self.assert_logged_out(self.new_client().post("/api/logout"))

    def test_garbage_cookie(self):
        c = self.new_client()
        c.cookies.set("__Host-session", "garbage")
        self.assert_logged_out(c.post("/api/logout"))

    def test_expired_idle_session_still_signs_out_and_is_deleted(self):
        a = self.client_for("alice")
        self.clock.advance(self.settings.session_idle_s + 60)
        self.assertEqual(a.get("/api/me").status_code, 401)
        a2 = self.client_for("alice")
        self.clock.advance(self.settings.session_idle_s + 60)
        self.assert_logged_out(a2.post("/api/logout"))  # no CSRF header either: the session is dead anyway
        c = self.conn()
        self.assertEqual(c.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)
        c.close()

    def test_rate_limited_account_can_still_log_out(self):
        a = self.client_for("alice")
        lim = security.write_limiter(self.app.state)
        for _ in range(self.settings.write_limit_per_min + 5):
            lim.hit(self.users["alice"], self.clock(), 0)
        self.assertEqual(self.decide(a, "pair", "P001", "same").status_code, 429)
        self.assert_logged_out(a.post("/api/logout", headers=a.h))
        self.assertEqual(a.get("/api/me").status_code, 401)

    def test_live_session_is_revoked_and_audited(self):
        a = self.client_for("alice")
        token = a.cookies.get("__Host-session")
        self.assert_logged_out(a.post("/api/logout", headers=a.h))
        b = self.new_client()
        b.cookies.set("__Host-session", token)
        self.assertEqual(b.get("/api/me").status_code, 401)
        c = self.conn()
        self.assertEqual(c.execute("SELECT COUNT(*) FROM audit_log WHERE action='logout' AND actor='alice'").fetchone()[0], 1)
        c.close()

    def test_still_post_only_same_origin_and_csrf_for_a_live_session(self):
        a = self.client_for("alice")
        self.assertEqual(a.get("/api/logout").status_code, 405)
        r = a.post("/api/logout", headers={"Origin": "https://evil.example"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(a.post("/api/logout").status_code, 403)  # live session, no CSRF token: refused, nothing revoked
        self.assertEqual(a.get("/api/me").status_code, 200)

    def test_disabled_users_session_logs_out_with_200(self):
        a = self.client_for("alice")
        c = self.conn()
        c.execute("UPDATE users SET disabled=1 WHERE username='alice'")
        c.close()
        self.assert_logged_out(a.post("/api/logout", headers=a.h))


class TestN5TrailingNewlineIds(AnnotateCase):
    def test_every_id_pattern_rejects_a_trailing_newline(self):
        for rx, good in ((annotate_store.ID_RE, "ann03_m1"), (packages.ID_RE, "ann03"), (packages.PKG_RE, "abc123def456"),
                         (routes_data.KEY_RE, "img01_0"), (routes_data.CLIENT_TS_RE, "2026-01-01T00:00:00Z"), (security.USERNAME_RE, "alice"),
                         (packages.MEDIA_RE, "thumbs/img01.jpg"), (packages.ANNOTATE_FILE_RE, "annotate/images/ann00.jpg")):
            self.assertTrue(rx.match(good), good)
            self.assertIsNone(rx.match(good + "\n"), (rx.pattern, good))
        self.assertIsNone(annotate_store.image_row(self.conn(), "abc123def456", "ann03\n"))

    def test_manual_face_id_with_newline_is_rejected_and_no_cell_has_a_newline(self):
        a = self.client_for("alice")
        iid = self.blind[0]
        bad = self.manual(iid, 1, [10, 10, 30, 30])
        bad["face_id"] += "\n"
        self.assertEqual(self.put(a, iid, "blind", [bad], "done").status_code, 422)
        bad2 = self.manual(iid, 1, [10, 10, 30, 30])
        bad2["face_id"] = "evil\n,x"
        self.assertEqual(self.put(a, iid, "blind", [bad2]).status_code, 422)
        self.assertEqual(self.put(a, iid, "blind", [self.manual(iid, 2, [10, 10, 30, 30], person_name="Pat")], "done").status_code, 200)
        adm = self.client_for("admin1")
        for url in ("/api/admin/annotate/export.csv?user=alice&mode=blind", "/api/admin/annotate/export-combined.csv"):
            text = adm.get(url).text
            rows = [r for r in csv.reader(io.StringIO(text, newline="")) if r and not r[0].startswith("#")]
            self.assertGreaterEqual(len(rows), 2)
            for row in rows:
                for cell in row:
                    self.assertNotIn("\n", cell)
                    self.assertNotIn("\r", cell)

    def test_url_ids_with_newline_are_not_found(self):
        a = self.client_for("alice")
        self.assertEqual(a.get("/api/annotate/images/ann00%0A").status_code, 404)
        self.assertEqual(a.get("/media/thumb/img01%0A").status_code, 404)
        self.assertEqual(self.client_for("admin1").get("/api/admin/export.csv?package_id=abc123def456%0A").status_code, 422)

    def test_package_with_newline_in_an_item_id_is_refused(self):
        src = self.tmp / "nl"
        data = make_package(src, package_id="zzz123def456")
        data["images"][0]["id"] = "img99\n"
        (src / "data.json").write_text(json.dumps(data))
        with self.assertRaises(packages.PackageError) as cm:
            packages.import_package(self.settings, src, "t", force=True)
        self.assertIn("invalid item id", cm.exception.message)
        data["images"][0]["id"] = "img00"
        data["package_id"] = "zzz123def456\n"
        (src / "data.json").write_text(json.dumps(data))
        with self.assertRaises(packages.PackageError) as cm:
            packages.import_package(self.settings, src, "t", force=True)
        self.assertIn("package_id", cm.exception.message)


class TestN6ReservedDeletedPrefix(ServerCase):
    def test_api_and_cli_refuse_the_prefix(self):
        adm = self.client_for("admin1")
        r = adm.post("/api/admin/users", json={"username": "deleted-77", "display_name": "x", "role": "reviewer"}, headers=adm.h)
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (422, "invalid_username"))
        self.assertEqual(adm.post("/api/admin/users", json={"username": "Deleted-x1"}, headers=adm.h).status_code, 422)
        self.assertEqual(adm.post("/api/admin/users", json={"username": "undeleted-ok"}, headers=adm.h).status_code, 200)
        with self.assertRaises(SystemExit) as cm:
            cli._make_user(self.settings, SimpleNamespace(username="deleted-5", display_name=""), "reviewer", "REVIEW_USER_PASSWORD", generate=True)
        self.assertIn("reserved", str(cm.exception))

    def test_delete_user_picks_an_alternate_name_when_the_label_is_taken(self):
        uid = self.users["alice"]
        self.add_user("zzz-placeholder")  # normal user; then plant colliding legacy names directly
        c = self.conn()
        c.execute("UPDATE users SET username=? WHERE username='zzz-placeholder'", ("deleted-%d" % uid,))
        repo.create_user(c, self.clock, "deleted-%d-2" % uid, "", "reviewer", "!x", True)
        label = retention.anonymise_user(c, self.settings, "alice")
        names = [r[0] for r in c.execute("SELECT username FROM users")]
        c.close()
        self.assertEqual(label, "deleted-%d-3" % uid)
        self.assertEqual(len(names), len(set(names)))
        self.assertNotIn("alice", names)


class TestN7PasswordPolicy(unittest.TestCase):
    WEAK = ("qazwsxedcrfv", "wsxedcrfvtgb", "abc123abc123x", "kennebunkport", "Kennebunk123", "Ilovemydog12", "Spring2026Summer",
            "Jordan23jordan", "admin1admin1x", "zaq12wsxcde3x", "Titcomb-1900x", "Warren_Museum_9", "Hackett.Dudley.1")
    STRONG = ("correct horse battery", "brand new passphrase", "Another long phrase here", "purple-otter-lamp-tractor", "T7#vq9Lm!x2Kp",
              "the museum opens at nine on tuesdays", "orange giraffe window 42", "Quiet harbor lantern seven", "blue-kayak-river-mango-9",
              "tractor ladder pebble sunrise", "My cat eats tuna at 6pm daily", "violet engine ocean ladder", "RiverStone!Oak#Plum88",
              "seven green bottles hanging", "frozen waffle parade quartz", "Zebra-crossing-at-noon-17", "walnut bridge copper fog",
              "moonlit paddle sketch tundra", "Saffron_dune_harp_41_vase", "lighthouse pencil marmalade dawn")

    def test_weak_ones_found_by_the_reviewer_are_rejected(self):
        for pw in self.WEAK:
            self.assertTrue(security.check_password_policy(pw, "zed", display_name="Jane Doe"), pw)

    def test_twenty_strong_passphrases_stay_accepted(self):
        self.assertEqual(len(self.STRONG), 20)
        for pw in self.STRONG:
            self.assertIsNone(security.check_password_policy(pw, "zed", display_name="Jane Doe"), pw)

    def test_generated_passwords_still_pass(self):
        for _ in range(1000):
            self.assertIsNone(security.check_password_policy(security.generate_password(), "reviewer-x"))


class TestN8FirstAdminMustChange(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.s = test_settings(Path(self._tmp.name) / "d")

    def make(self, name, role, typed=None, env_pw=None):
        args = SimpleNamespace(username=name, display_name="")
        ret = (env_pw, True) if env_pw else (typed, False)
        with mock.patch.object(cli, "_password", return_value=ret):
            cli._make_user(self.s, args, role, "REVIEW_ADMIN_PASSWORD")
        c = db.connect(Path(self.s.data_dir) / "review.sqlite3")
        try:
            return c.execute("SELECT must_change FROM users WHERE username=?", (name,)).fetchone()[0]
        finally:
            c.close()

    def test_first_admin_must_change_whether_typed_or_from_env(self):
        self.assertEqual(self.make("boss", "admin", typed="typed at the prompt 77"), 1)

    def test_first_admin_from_env_must_change(self):
        self.assertEqual(self.make("boss2", "admin", env_pw="from the environment 77"), 1)

    def test_later_users_typed_password_is_final_but_env_is_not(self):
        self.make("boss", "admin", typed="typed at the prompt 77")
        self.assertEqual(self.make("second", "admin", typed="another typed phrase 88"), 0)
        self.assertEqual(self.make("third", "admin", env_pw="from the environment 99"), 1)
        self.assertEqual(self.make("rev1", "reviewer", typed="reviewer typed phrase 11"), 0)


@unittest.skipUnless(subprocess.run(["bash", "-c", "command -v tar"], capture_output=True).returncode == 0, "bash/tar required")
class TestRestoreRefusesRunningApp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.t = Path(self._tmp.name)
        src, out = self.t / "src", self.t / "backups"
        (src / "media").mkdir(parents=True)
        db_ = sqlite3.connect(str(src / "review.sqlite3"))
        db_.execute("CREATE TABLE t(x)")
        db_.execute("INSERT INTO t VALUES (7)")
        db_.commit()
        db_.close()
        r = self.run_sh(["scripts/owner/backup_server.sh", "--data-dir", str(src), "--out-dir", str(out)])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.archive = next(out.glob("review-backup-*.tar.gz"))
        self.data = self.t / "live"
        self.data.mkdir()
        d = sqlite3.connect(str(self.data / "review.sqlite3"))
        d.execute("CREATE TABLE t(x)")
        d.execute("INSERT INTO t VALUES (1)")
        d.commit()
        d.close()

    def run_sh(self, args, env=None, **kw):
        e = dict(os.environ, PYTHON=sys.executable)
        e.update(env or {})
        return subprocess.run(["bash", str(ROOT / args[0])] + args[1:], capture_output=True, text=True, env=e, timeout=120, cwd=ROOT, input="", **kw)

    def restore(self, *extra, env=None):
        return self.run_sh(["scripts/owner/restore_server.sh", "--data-dir", str(self.data), "--yes", *extra, str(self.archive)], env=env)

    def value(self):
        c = sqlite3.connect(str(self.data / "review.sqlite3"))
        try:
            return c.execute("SELECT x FROM t").fetchone()[0]
        finally:
            c.close()

    def test_refuses_when_compose_app_is_running_and_force_overrides(self):
        bindir, comp = self.t / "bin", self.t / "deploy"
        bindir.mkdir()
        comp.mkdir()
        (comp / "docker-compose.yml").write_text("services: {}\n")
        fake = bindir / "docker"
        fake.write_text('#!/bin/sh\n[ "$1" = compose ] && [ "$2" = ps ] && { echo caddy; echo app; exit 0; }\nexit 1\n')
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        env = {"PATH": "%s:%s" % (bindir, os.environ["PATH"]), "REVIEW_COMPOSE_DIR": str(comp)}
        r = self.restore(env=env)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("docker compose stop app", r.stderr)
        self.assertIn("--force-offline", r.stderr)
        self.assertEqual(self.value(), 1)  # nothing touched
        self.assertEqual([p.name for p in self.data.iterdir()], ["review.sqlite3"])
        r = self.restore("--force-offline", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.value(), 7)

    def test_stopped_compose_app_is_fine(self):
        bindir, comp = self.t / "bin", self.t / "deploy"
        bindir.mkdir()
        comp.mkdir()
        (comp / "docker-compose.yml").write_text("services: {}\n")
        fake = bindir / "docker"
        fake.write_text("#!/bin/sh\nexit 0\n")  # no running services listed
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        r = self.restore(env={"PATH": "%s:%s" % (bindir, os.environ["PATH"]), "REVIEW_COMPOSE_DIR": str(comp)})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.value(), 7)

    def test_refuses_when_wal_files_show_an_open_database(self):
        (self.data / "review.sqlite3-wal").write_bytes(b"")
        r = self.restore()
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("still has", r.stderr)
        self.assertEqual(self.value(), 1)
        (self.data / "review.sqlite3-wal").unlink()

    def test_refuses_when_the_database_is_write_locked(self):
        holder = sqlite3.connect(str(self.data / "review.sqlite3"), isolation_level=None)
        holder.execute("BEGIN EXCLUSIVE")
        try:
            r = self.restore()
            self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
            self.assertIn("locked", r.stderr)
        finally:
            holder.execute("ROLLBACK")
            holder.close()
        self.assertEqual(self.value(), 1)
        self.assertEqual(self.restore().returncode, 0)  # lock released: restore proceeds
        self.assertEqual(self.value(), 7)


if __name__ == "__main__":
    unittest.main()
