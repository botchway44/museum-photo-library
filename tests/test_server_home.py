"""Home page and team page data (GET /api/overview, PUT /api/me/prefs, GET /api/admin/team): authentication and roles, a reviewer sees only
their own progress, admins see the team, the next-item choice follows the person's own queue, nothing from the blind rule leaks
(counts and ids only), no private text (notes, names, boxes) in the team summary. Synthetic data only."""
import json
import sqlite3

from annotate_helpers import AnnotateCase
from review_server import db, tasks
from test_server_suggest import SuggestCase
from server_helpers import ServerCase


class TestOverview(ServerCase):
    def setUp(self):
        super().setUp()
        self.alice = self.client_for("alice")
        self.bob = self.client_for("bob")

    def queue(self, client, task):
        return client.get("/api/tasks/%s/queue" % task).json()["item_ids"]

    def test_requires_login(self):
        self.assertEqual(self.new_client().get("/api/overview").status_code, 401)
        self.assertEqual(self.new_client().put("/api/me/prefs", json={"intro_done": True}).status_code, 401)
        self.assertEqual(self.new_client().get("/api/admin/team").status_code, 401)

    def test_password_change_pending_is_refused(self):
        self.add_user("carol", must_change=True)
        c = self.client_for("carol")
        self.assertEqual(c.get("/api/overview").status_code, 403)
        self.assertEqual(c.put("/api/me/prefs", json={"intro_done": True}, headers=c.h).status_code, 403)

    def test_fresh_reviewer_has_nothing_answered_and_a_next_item_per_task(self):
        j = self.alice.get("/api/overview").json()
        self.assertEqual(j["package_id"], self.data["package_id"])
        self.assertIsNone(j["last_task"])
        self.assertIsNone(j["annotate"])
        self.assertEqual(j["prefs"], {"intro_done": False, "why_hidden": []})
        self.assertEqual(j["pace"]["default_sec"], 25)
        self.assertIsNone(j["pace"]["all"]["median_sec"])
        for t in tasks.TASKS:
            p = j["tasks"][t]
            self.assertEqual((p["done"], p["skipped"], p["answered"]), (0, 0, 0))
            self.assertEqual(p["remaining"], p["total"])
            self.assertEqual(p["next_item_id"], self.queue(self.alice, t)[0])  # the person's own order, not package order

    def test_next_item_skips_answered_items_in_own_queue_order(self):
        q = self.queue(self.alice, "pair")
        # answer the 1st and 3rd of alice's queue: next is the 2nd
        self.assertEqual(self.decide(self.alice, "pair", q[0], "same").status_code, 200)
        self.assertEqual(self.decide(self.alice, "pair", q[2], "skip").status_code, 200)
        p = self.alice.get("/api/overview").json()["tasks"]["pair"]
        self.assertEqual((p["done"], p["skipped"], p["answered"], p["remaining"]), (1, 1, 2, p["total"] - 2))
        self.assertEqual(p["next_item_id"], q[1])
        self.assertEqual(self.decide(self.alice, "pair", q[1], "different").status_code, 200)
        self.assertEqual(self.alice.get("/api/overview").json()["tasks"]["pair"]["next_item_id"], q[3])

    def test_everything_answered_gives_no_next_item(self):
        for i in self.queue(self.alice, "alias"):
            self.decide(self.alice, "alias", i, "unsure")
        p = self.alice.get("/api/overview").json()["tasks"]["alias"]
        self.assertEqual((p["remaining"], p["next_item_id"], p["answered"]), (0, None, p["total"]))

    def test_reviewer_sees_only_own_progress(self):
        q = self.queue(self.alice, "pair")
        self.decide(self.alice, "pair", q[0], "same", note="alice private note")
        self.decide(self.alice, "dup", self.queue(self.alice, "dup")[0], "different")
        b = self.bob.get("/api/overview")
        self.assertEqual(b.json()["tasks"]["pair"]["answered"], 0)
        self.assertEqual(b.json()["tasks"]["dup"]["answered"], 0)
        self.assertIsNone(b.json()["last_task"])
        a = self.alice.get("/api/overview")
        self.assertEqual(a.json()["tasks"]["pair"]["answered"], 1)
        for secret in ("bob", "admin1", "private note"):
            self.assertNotIn(secret, a.text)
        # there is no way to ask for someone else's overview
        self.assertEqual(self.alice.get("/api/overview?user=bob").json()["tasks"]["pair"]["answered"], 1)

    def test_last_task_is_the_most_recent_answer(self):
        self.decide(self.alice, "pair", self.queue(self.alice, "pair")[0], "same")
        self.clock.advance(60)
        self.decide(self.alice, "alias", self.queue(self.alice, "alias")[0], "same")
        j = self.alice.get("/api/overview").json()
        self.assertEqual(j["last_task"], "alias")
        self.assertTrue(j["last_active_at"])

    def test_comments_and_flags_counted(self):
        r = self.alice.put("/api/comments/img00", json={"comment": "hello", "flag": True, "flag_note": "n", "flag_extra": "other"}, headers=self.alice.h)
        self.assertEqual(r.status_code, 200)
        j = self.alice.get("/api/overview").json()
        self.assertEqual((j["comments"], j["flags"]), (1, 1))
        self.assertEqual(self.bob.get("/api/overview").json()["comments"], 0)

    def test_prefs_roundtrip_and_isolation(self):
        self.assertEqual(self.alice.put("/api/me/prefs", json={"intro_done": True}).status_code, 403)  # CSRF
        r = self.alice.put("/api/me/prefs", json={"intro_done": True}, headers=self.alice.h)
        self.assertEqual(r.json(), {"prefs": {"intro_done": True, "why_hidden": []}})
        self.assertTrue(self.alice.get("/api/overview").json()["prefs"]["intro_done"])
        self.assertFalse(self.bob.get("/api/overview").json()["prefs"]["intro_done"])
        self.assertFalse(self.alice.put("/api/me/prefs", json={"intro_done": False}, headers=self.alice.h).json()["prefs"]["intro_done"])
        for bad in ({}, {"intro_done": "yes"}, {"intro_done": True, "role": "admin"}, {"other": 1}, {"intro_done": 1}):
            self.assertEqual(self.alice.put("/api/me/prefs", json=bad, headers=self.alice.h).status_code, 422, bad)

    def test_help_contact_comes_from_the_settings(self):
        self.assertEqual(self.alice.get("/api/overview").json()["contact"], "")
        self.settings.help_contact = "Pat Example, pat@example.org"
        self.assertEqual(self.alice.get("/api/overview").json()["contact"], "Pat Example, pat@example.org")

    def test_no_package(self):
        self.tearDown_package()
        j = self.alice.get("/api/overview").json()
        self.assertIsNone(j["package_id"])
        self.assertTrue(all(j["tasks"][t]["total"] == 0 and j["tasks"][t]["next_item_id"] is None for t in tasks.TASKS))
        t = self.client_for("admin1").get("/api/admin/team").json()
        self.assertEqual((t["package_id"], t["users"]), (None, []))

    def tearDown_package(self):
        c = self.conn()
        try:
            c.execute("UPDATE packages SET active=0")
        finally:
            c.close()


class TestAnnotateOverviewKeepsTheBlindRule(AnnotateCase):
    def setUp(self):
        super().setUp()
        self.alice = self.client_for("alice")
        self.bob = self.client_for("bob")

    def test_counts_and_ids_only_before_unlocking(self):
        r = self.alice.get("/api/overview")
        self.assertEqual(r.status_code, 200)
        a = r.json()["annotate"]
        pilot = a["sets"][0]
        self.assertEqual((pilot["name"], pilot["total"], pilot["complete"], pilot["remaining"]), ("pilot", 6, 0, 6))
        self.assertEqual(pilot["blind"], {"total": 3, "done": 0, "skipped": 0})
        self.assertEqual(pilot["assisted"], {"total": 3, "done": 0, "skipped": 0})  # the 3 blind images are not in the assisted list yet
        self.assertEqual(pilot["next_image_id"], self.blind[0])                     # the blind subset comes first
        for leak in ("faces", "box", "suggest", "model", "score", "41.5", "42.25", "83.0", "203.75"):
            self.assertNotIn(leak, r.text, leak)
        self.assertEqual(set(pilot), {"name", "total", "complete", "remaining", "next_image_id", "blind", "assisted"})

    def test_progress_follows_blind_pass_unlock_and_assisted_pass(self):
        b0 = self.blind[0]
        self.assertEqual(self.put(self.alice, b0, "blind", [self.manual(b0, 1, [41, 42, 80, 80])], "done").status_code, 200)
        p = self.alice.get("/api/overview").json()["annotate"]["sets"][0]
        self.assertEqual((p["complete"], p["blind"]["done"], p["next_image_id"]), (1, 1, self.blind[1]))  # blind done, not unlocked: finished for now
        self.assertEqual(self.alice.post("/api/annotate/images/%s/unlock" % b0, json={}, headers=self.alice.h).status_code, 200)
        p = self.alice.get("/api/overview").json()["annotate"]["sets"][0]
        self.assertEqual((p["complete"], p["assisted"]["total"], p["next_image_id"]), (0, 4, b0))  # unlocking makes its assisted pass pending
        faces = [self.model(b0, j) for j in range(2)]
        self.assertEqual(self.put(self.alice, b0, "assisted", faces, "done").status_code, 200)
        p = self.alice.get("/api/overview").json()["annotate"]["sets"][0]
        self.assertEqual((p["complete"], p["assisted"]["done"], p["next_image_id"]), (1, 1, self.blind[1]))
        self.assertEqual(self.alice.get("/api/overview").json()["last_task"], "annotate")

    def test_other_reviewers_work_is_not_counted(self):
        b0 = self.blind[0]
        self.put(self.bob, b0, "blind", [self.manual(b0, 1, [41, 42, 80, 80])], "done")
        p = self.alice.get("/api/overview").json()["annotate"]["sets"][0]
        self.assertEqual((p["complete"], p["blind"]["done"], p["next_image_id"]), (0, 0, b0))

    def test_skipped_image_counts_as_finished(self):
        b0 = self.blind[0]
        self.assertEqual(self.put(self.alice, b0, "blind", [], "skip", reason="hard").status_code, 200)
        p = self.alice.get("/api/overview").json()["annotate"]["sets"][0]
        self.assertEqual((p["complete"], p["blind"]["skipped"]), (1, 1))


class TestTeam(SuggestCase):
    def setUp(self):
        super().setUp()
        self.adm = self.client_for("admin1")
        ids = self.alice.get("/api/tasks/pair/queue").json()["item_ids"][:3]  # the same three items for both people
        for u, c in (("alice", self.alice), ("bob", self.bob)):
            self.decide(c, "pair", ids[0], "same", note="NOTE-%s-SECRET" % u)
            self.decide(c, "pair", ids[1], "different" if u == "alice" else "same")
            self.decide(c, "pair", ids[2], "skip")
        self.alice.put("/api/comments/img01", json={"comment": "COMMENT-SECRET", "flag": False, "flag_note": "", "flag_extra": ""}, headers=self.alice.h)
        # control face accepted by alice, ordinary face accepted by bob
        self.put(self.alice, "ann04", "assisted", [dict(self.model("ann04", 0), suggest=dict(action="accepted", accepted_key="wanda weak", accepted_source="looks_like")),
                                                     self.model("ann04", 1)])
        self.put(self.bob, "ann04", "assisted", [dict(self.model("ann04", 0), suggest=dict(action="rejected_all")),
                                                   dict(self.model("ann04", 1), suggest=dict(action="accepted", accepted_key="rosa cand", accepted_source="looks_like"))])

    def team(self):
        r = self.adm.get("/api/admin/team")
        self.assertEqual(r.status_code, 200, r.text)
        return r.json(), r.text

    def test_reviewers_are_refused(self):
        self.assertEqual(self.alice.get("/api/admin/team").status_code, 403)
        self.assertEqual(self.bob.get("/api/admin/team").status_code, 403)

    def test_admin_sees_every_reviewer(self):
        j, _ = self.team()
        by = {u["username"]: u for u in j["users"]}
        self.assertEqual(sorted(by), ["admin1", "alice", "bob"])
        self.assertEqual((by["alice"]["tasks"]["pair"]["done"], by["alice"]["tasks"]["pair"]["skipped"], by["alice"]["tasks"]["pair"]["answered"]), (2, 1, 3))
        self.assertEqual(by["admin1"]["tasks"]["pair"]["answered"], 0)
        self.assertIsNotNone(by["alice"]["last_active_at"])
        self.assertIsNone(by["admin1"]["last_active_at"])
        self.assertEqual(j["tasks"]["pair"]["answers"], 6)
        self.assertEqual(j["tasks"]["pair"]["reviewers"], 2)
        self.assertEqual(j["tasks"]["pair"]["shared_items"], 2)  # two items answered for real by both; the third was skipped
        self.assertTrue(j["annotate"])
        self.assertEqual(by["alice"]["annotate"][0]["name"], "pilot")

    def test_agreement_rows_for_shared_items(self):
        j, _ = self.team()
        rows = [r for r in j["agreement"] if r["task"] == "pair"]
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual({r["reviewer_a"], r["reviewer_b"]}, {"alice", "bob"})
        self.assertEqual((r["n_overlap"], r["n_agree"]), (2, 1))

    def test_control_results_per_reviewer(self):
        j, _ = self.team()
        a = j["controls"]["per_reviewer"]["alice"]
        b = j["controls"]["per_reviewer"]["bob"]
        self.assertEqual((a["control_n"], a["control_accepted"], a["control_rate"]), (1, 1, 100.0))
        self.assertEqual((b["control_n"], b["control_accepted"], b["control_rate"]), (1, 0, 0.0))
        self.assertEqual((b["regular_n"], b["regular_accepted"], b["regular_rate"]), (1, 1, 100.0))
        o = j["controls"]["overall"]
        self.assertEqual((o["control_n"], o["control_accepted"], o["regular_n"]), (2, 1, 1))
        by = {u["username"]: u for u in j["users"]}
        self.assertEqual(by["alice"]["controls"]["control_accepted"], 1)
        self.assertIsNone(by["admin1"]["controls"]["control_rate"])

    def test_aggregate_only_no_private_text_ids_or_boxes(self):
        _, text = self.team()
        for private in ("NOTE-alice-SECRET", "NOTE-bob-SECRET", "COMMENT-SECRET", "wanda weak", "Wanda", "quentin", "ann04", "img00", "P000", "face_id",
                        "41.5", "203.75", "top_score", "suggested_keys", "password", "csrf"):
            self.assertNotIn(private, text, private)

    def test_hostile_display_name_is_plain_json_data(self):
        c = self.conn()
        try:
            c.execute("UPDATE users SET display_name=? WHERE username='bob'", ('=HYPERLINK("x")<img src=x onerror=1>',))
        finally:
            c.close()
        j, _ = self.team()
        self.assertEqual({u["username"]: u["display_name"] for u in j["users"]}["bob"], '=HYPERLINK("x")<img src=x onerror=1>')

    def test_team_page_is_read_only_and_audit_free(self):
        c = self.conn()
        try:
            before = c.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
        finally:
            c.close()
        self.team()
        self.assertEqual(self.adm.post("/api/admin/team", json={}, headers=self.adm.h).status_code, 405)
        c = self.conn()
        try:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0], before)
        finally:
            c.close()


class TestMigration(ServerCase):
    def test_v4_database_gets_the_prefs_table(self):
        p = self.tmp / "v4.sqlite3"
        conn = sqlite3.connect(p, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        for v in range(4):
            for stmt in [s for s in db.MIGRATIONS[v].split(";\n") if s.strip()]:
                conn.execute(stmt)
        conn.execute("PRAGMA user_version=4")
        self.assertIsNone(conn.execute("SELECT name FROM sqlite_master WHERE name='user_prefs'").fetchone())
        db.migrate(conn)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], len(db.MIGRATIONS))
        self.assertIsNotNone(conn.execute("SELECT name FROM sqlite_master WHERE name='user_prefs'").fetchone())
        conn.close()


class TestCovers(AnnotateCase):
    """The Home tile cover pictures: one fixed non-blind photograph per tile, never one a question refers to, never a blind image, no name."""

    def setUp(self):
        super().setUp()
        self.alice = self.client_for("alice")
        self.bob = self.client_for("bob")

    def add_spares(self, n=12):
        """Photographs with a face that no question refers to (so task tiles can have a cover), inserted next to the package's own images."""
        pid = self.data["package_id"]
        c = self.conn()
        try:
            for k in range(n):
                p = dict(id="spare%02d" % k, file="Spare %02d Someone.jpg" % k, cat="identified", lead="Someone Spare", w=400, h=300, search="spare", chain=[],
                         faces=[dict(id="spare%02d_0" % k, x=10, y=20, w=30, h=40, score=0.9, sug=[])])
                c.execute("INSERT INTO items(package_id, task, item_id, payload_json) VALUES (?,?,?,?)", (pid, "image", p["id"], json.dumps(p)))
            c.commit()
        finally:
            c.close()

    def covers(self, client=None):
        return (client or self.alice).get("/api/overview").json()["covers"]

    def test_no_cover_is_a_blind_or_queue_image_and_none_names_anyone(self):
        self.add_spares()
        j = self.alice.get("/api/overview")
        cv = j.json()["covers"]
        self.assertEqual(set(cv), {"pair", "label", "dup", "alias", "annotate", "browse", "graph", "family"})
        ids = [v["id"] for v in cv.values()]
        self.assertEqual(len(ids), len(set(ids)), "a different photograph for every tile")
        from review_server import routes_home
        c = self.conn()
        try:
            from review_server import routes_explore
            idx = routes_explore.Index(c, self.data["package_id"])
            used = routes_home.queue_images(c, self.data["package_id"], idx)
        finally:
            c.close()
        for k, v in cv.items():
            self.assertNotIn(v["id"], self.blind, k)
            self.assertTrue(v["id"].startswith("spare"), k)
            if k in routes_home.COVER_TASKS:
                self.assertNotIn(v["id"], used, k)
            self.assertEqual(set(v), {"id", "thumb", "focus"})
            self.assertEqual(v["thumb"], "/media/thumb/" + v["id"])
        for leak in ("Someone", "Spare 0", ".jpg", "lead", "name"):
            self.assertNotIn(leak, json.dumps(cv), leak)
        for b in self.blind:
            self.assertNotIn(b, j.text.replace('"next_image_id":"%s"' % b, ""), "a blind id appears in /api/overview only as the person's own next image")

    def test_covers_are_stable_and_the_same_for_everyone(self):
        self.add_spares()
        a = self.covers()
        self.assertEqual(a, self.covers())
        self.assertEqual(a, self.covers(self.bob))

    def test_answering_does_not_change_the_covers(self):
        self.add_spares()
        before = self.covers()
        q = self.alice.get("/api/tasks/label/queue").json()["item_ids"]
        self.assertEqual(self.decide(self.alice, "label", q[0], "correct").status_code, 200)
        self.assertEqual(before, self.covers())

    def test_explore_tiles_fall_back_but_task_tiles_have_no_cover_when_nothing_is_unrelated(self):
        cv = self.covers()     # no spare photographs: every photograph with a face is in some question or in face labelling
        for k in ("pair", "label", "dup", "alias", "annotate"):
            self.assertNotIn(k, cv)
        for v in cv.values():
            self.assertNotIn(v["id"], self.blind)
