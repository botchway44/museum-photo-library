"""Authorization matrix, tasks, queues, decisions, comments, browse, media, progress, admin views."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from fastapi.routing import APIRoute

from cv_experiments import review_build as RB
from server_helpers import PW, ServerCase

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

# (method, path, json body or None, admin only)
MATRIX = [
    ("POST", "/api/logout", None, False),
    ("GET", "/api/me", None, False),
    ("POST", "/api/me/password", {"old": PW, "new": "zzz brand new passphrase"}, False),
    ("GET", "/api/package", None, False),
    ("GET", "/api/tasks/{task}/queue", None, False),
    ("GET", "/api/tasks/{task}/items/{item_id}", None, False),
    ("PUT", "/api/decisions/{task}/{item_id}", {"decision": "same"}, False),
    ("DELETE", "/api/decisions/{task}/{item_id}", None, False),
    ("GET", "/api/progress", None, False),
    ("GET", "/api/overview", None, False),
    ("GET", "/api/me/prefs", None, False),
    ("PUT", "/api/me/prefs", {"intro_done": True}, False),
    ("GET", "/api/admin/team", None, True),
    ("GET", "/api/comments", None, False),
    ("PUT", "/api/comments/{image_id}", {"comment": "hi"}, False),
    ("GET", "/api/browse/images", None, False),
    ("GET", "/api/browse/images/{image_id}", None, False),
    ("GET", "/api/browse", None, False),
    ("GET", "/api/browse/people", None, False),
    ("GET", "/api/names", None, False),
    ("GET", "/api/browse/albums", None, False),
    ("GET", "/api/photo/{image_id}", None, False),
    ("GET", "/api/photo/{image_id}/similar", None, False),
    ("GET", "/api/graph", None, False),
    ("GET", "/api/hierarchy", None, False),
    ("GET", "/api/tree/similar", None, False),
    ("GET", "/api/tree/family", None, False),
    ("GET", "/api/relationships/people", None, False),
    ("POST", "/api/relationships", {"person_a": "Name Surname1", "person_b": "Name Surname2", "kind": "parent"}, False),
    ("DELETE", "/api/relationships/{rel_id}", None, False),
    ("GET", "/api/photo-search", None, False),
    ("POST", "/api/photo-search", None, False),
    ("GET", "/api/admin/photo-search", None, True),
    ("PUT", "/api/admin/photo-search", {"enabled": False}, True),
    ("GET", "/api/admin/relationships.csv", None, True),
    ("GET", "/media/{kind}/{key}", None, False),
    ("GET", "/api/annotate/images", None, False),
    ("GET", "/api/annotate/images/{image_id}", None, False),
    ("PUT", "/api/annotate/images/{image_id}", {"mode": "assisted", "faces": []}, False),
    ("POST", "/api/annotate/images/{image_id}/unlock", {}, False),
    ("GET", "/api/annotate/policy", None, False),
    ("GET", "/api/annotate/policy.json", None, False),
    ("GET", "/api/admin/annotate/progress", None, True),
    ("GET", "/api/admin/annotate/export.csv", None, True),
    ("GET", "/api/admin/annotate/export-combined.csv", None, True),
    ("GET", "/api/admin/annotate/suggestions.csv", None, True),
    ("GET", "/api/admin/users", None, True),
    ("POST", "/api/admin/users", {"username": "newperson"}, True),
    ("POST", "/api/admin/users/{user_id}/reset-password", {}, True),
    ("POST", "/api/admin/users/{user_id}/disable", {}, True),
    ("GET", "/api/admin/progress", None, True),
    ("GET", "/api/admin/agreement", None, True),
    ("GET", "/api/admin/export.csv", None, True),
    ("POST", "/api/admin/package", None, True),
]
PUBLIC = {("GET", "/healthz"), ("POST", "/api/login")}
STATIC_FALLBACK = {("GET", "/"), ("GET", "/app")}  # public login/fallback page and the /app -> /app/ redirect (only exists when webapp/dist is built); no data


class TestAuthzMatrix(ServerCase):
    def fill(self, path):
        return path.format(task="pair", item_id="P001", image_id="img01", kind="thumb", key="img01", user_id=self.users["bob"], rel_id=1)

    def test_matrix_covers_every_route(self):
        flat = []
        for r in self.app.routes:  # included routers are wrapped in newer FastAPI versions
            flat.extend(r.original_router.routes if hasattr(r, "original_router") else [r])
        routes = {(m, r.path) for r in flat if isinstance(r, APIRoute) for m in r.methods if m not in ("HEAD", "OPTIONS")} - STATIC_FALLBACK
        covered = {(m, p) for m, p, _, _ in MATRIX} | PUBLIC
        self.assertEqual(routes - covered, set(), "routes missing from the authz matrix")
        self.assertEqual(covered - routes, set())

    def req(self, client, m, path, body, headers=None):
        kw = {"headers": headers or {}}
        if body is not None:
            kw["json"] = body
        return client.request(m, self.fill(path), **kw)

    def test_anonymous_gets_401_everywhere(self):
        c = self.new_client()
        for m, p, body, _ in MATRIX:
            if p == "/api/logout":
                continue  # logout never answers 401 (tests/test_server_review2.py)
            r = self.req(c, m, p, body)
            self.assertEqual(r.status_code, 401, (m, p, r.text))
            self.assertEqual(r.json()["error"]["code"], "unauthenticated")
        # also with a garbage cookie, and with a CSRF header but no cookie
        c.cookies.set("__Host-session", "garbage")
        for m, p, body, _ in MATRIX:
            if p != "/api/logout":
                self.assertEqual(self.req(c, m, p, body, {"X-CSRF-Token": "x"}).status_code, 401, (m, p))

    def test_reviewer_on_admin_routes_gets_403(self):
        a = self.client_for("alice")
        for m, p, body, admin in MATRIX:
            if admin:
                r = self.req(a, m, p, body, a.h)
                self.assertEqual(r.status_code, 403, (m, p, r.text))

    def test_admin_routes_work_for_admin(self):
        adm = self.client_for("admin1")
        for m, p, body, admin in MATRIX:
            # (the annotate exports need a package with an annotate section and query parameters: covered in test_server_annotate.py)
            if admin and p != "/api/admin/package" and "disable" not in p and "reset" not in p and p != "/api/admin/users" and "annotate/export" not in p and "annotate/suggestions" not in p:
                self.assertEqual(self.req(adm, m, p, body, adm.h).status_code, 200, (m, p))

    def test_state_changing_routes_need_csrf(self):
        a = self.client_for("alice")
        adm = self.client_for("admin1")
        for m, p, body, admin in MATRIX:
            if m in ("POST", "PUT", "DELETE"):
                c = adm if admin else a
                r = self.req(c, m, p, body)
                self.assertEqual(r.status_code, 403, (m, p))
                self.assertEqual(r.json()["error"]["code"], "csrf_failed", (m, p))

    def test_name_task_authz(self):
        """'Is the name right?' (names read off the picture): sign-in needed everywhere, a retired file-name item answers 404 to everyone (reviewer and
        admin), a live item is private to the person who answered it."""
        import json
        anon = self.new_client()
        for m, p, body in (("GET", "/api/tasks/label/queue", None), ("GET", "/api/tasks/label/items/img00", None),
                           ("PUT", "/api/decisions/label/img00", {"decision": "correct"}), ("DELETE", "/api/decisions/label/img00", None)):
            self.assertEqual(self.req(anon, m, p, body).status_code, 401, (m, p))
        c = self.conn()
        try:
            pid = c.execute("SELECT package_id FROM packages WHERE active=1").fetchone()[0]
            c.execute("INSERT INTO items(package_id, task, item_id, payload_json, dbl, search) VALUES (?,?,?,?,0,NULL)",
                      (pid, "label", "old_filename_item", json.dumps(dict(id="img00", name="Old Name", key="old name", kind="single", unc=0, nf=1))))
            c.commit()
        finally:
            c.close()
        a, adm = self.client_for("alice"), self.client_for("admin1")
        for cl in (a, adm):
            self.assertEqual(cl.get("/api/tasks/label/items/old_filename_item").status_code, 404)
            self.assertEqual(self.decide(cl, "label", "old_filename_item", "correct").status_code, 404)
            self.assertNotIn("old_filename_item", cl.get("/api/tasks/label/queue").json()["item_ids"])
        self.assertEqual(self.decide(a, "label", "img00", "correct").status_code, 200)           # a live (caption-read) item
        self.assertNotIn("img00", self.client_for("bob").get("/api/tasks/label/queue").json()["decisions"])

    def test_cross_user_isolation(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        self.assertEqual(self.decide(a, "pair", "P001", "same", note="alice-private-note").status_code, 200)
        q = b.get("/api/tasks/pair/queue").json()
        self.assertEqual(q["decisions"], {})
        self.assertNotIn("alice-private-note", json.dumps(q))
        self.assertEqual(b.get("/api/progress").json()["tasks"]["pair"]["done"], 0)
        self.assertEqual(b.delete("/api/decisions/pair/P001", headers=b.h).json()["removed"], False)
        self.assertEqual(a.get("/api/tasks/pair/queue").json()["decisions"]["P001"]["note"], "alice-private-note")
        a.put("/api/comments/img01", json={"comment": "alice comment"}, headers=a.h)
        self.assertEqual(b.get("/api/comments").json()["comments"], {})


class TestTasks(ServerCase):
    def test_queue_is_the_reviewer_share_order_and_deterministic(self):
        # reviewer shares (docs/reference/REVIEW_WORKFLOW.md): shared core first, then this reviewer's own hash order. The offline page keeps the old
        # order (cv_experiments/review_build.queue_order, parity in tests/test_review_js.py); the hosted app uses tasks.reviewer_order.
        from review_server import tasks
        a = self.client_for("alice")
        ids = a.get("/api/tasks/pair/queue").json()["item_ids"]
        self.assertEqual(sorted(ids), sorted(p["id"] for p in self.data["pairs"]))
        self.assertEqual(ids, tasks.reviewer_order([(p["id"], None) for p in self.data["pairs"]], "alice"))
        self.assertEqual(a.get("/api/tasks/pair/queue").json()["item_ids"], ids)
        b = self.client_for("bob")
        bids = b.get("/api/tasks/pair/queue").json()["item_ids"]
        self.assertNotEqual(ids, bids)
        n_core = tasks.core_size(len(ids))
        self.assertEqual(ids[:n_core], bids[:n_core])                     # the shared core is the same for everybody, in the same order
        self.assertNotEqual(set(ids[n_core:n_core + 3]) | set(bids[n_core:n_core + 3]), set(ids[n_core:n_core + 3]))  # then they part
        # plan names accepted as aliases
        self.assertEqual(a.get("/api/tasks/same_person/queue").json()["item_ids"], ids)
        self.assertEqual(a.get("/api/tasks/bogus/queue").status_code, 404)

    @unittest.skipIf(NODE is None, "node not installed")
    def test_decision_sets_match_reviewlogic_js(self):
        from review_server import tasks
        r = subprocess.run([NODE, "-e", "console.log(JSON.stringify(require(%s).DECISIONS))" % json.dumps(str(ROOT / "cv_experiments/js/reviewlogic.js"))],
                           capture_output=True, text=True)
        js = json.loads(r.stdout)
        for t in tasks.TASKS:
            self.assertEqual(set(js[t]), set(tasks.DECISIONS[t]), t)

    def test_item_details_hidden_until_requested_and_logged(self):
        a = self.client_for("alice")
        it = a.get("/api/tasks/pair/items/P001").json()["item"]
        for k in ("score", "prov", "rank", "bin", "sn", "dbl"):
            self.assertNotIn(k, it)
        self.assertEqual(a.get("/api/tasks/dup/items/D001").json()["item"].get("src"), None)
        self.assertEqual(self.decide(a, "pair", "P001", "same").json()["details_used"], 0)
        full = a.get("/api/tasks/pair/items/P001?details=1").json()["item"]
        self.assertIn("score", full)
        self.assertNotIn("dbl", full)
        # an existing answer is flagged too, and so is a later one; another reviewer is unaffected
        self.assertEqual(a.get("/api/tasks/pair/queue").json()["decisions"]["P001"]["details_used"], 1)
        self.assertEqual(self.decide(a, "pair", "P001", "different").json()["details_used"], 1)
        b = self.client_for("bob")
        self.assertEqual(self.decide(b, "pair", "P001", "same").json()["details_used"], 0)
        # a client claiming details_used is honoured; label tasks have no details so nothing is marked
        self.assertEqual(self.decide(b, "pair", "P002", "same", details_used=True).json()["details_used"], 1)
        b.get("/api/tasks/label/items/img01?details=1")
        self.assertEqual(self.decide(b, "label", "img01", "correct", face_id="img01_0").json()["details_used"], 0)
        self.assertEqual(a.get("/api/tasks/pair/items/NOPE").status_code, 404)

    def test_decision_validation_per_task(self):
        a = self.client_for("alice")
        ok = {"pair": "same", "label": "correct", "dup": "same_sitting", "alias": "unsure"}
        items = {"pair": "P001", "label": "img01", "dup": "D001", "alias": "A001"}
        sets = {"pair": ["same", "different", "cant_tell", "skip"], "label": ["correct", "wrong", "unsure", "skip"],
                "dup": ["same_exposure", "same_sitting", "different", "unsure", "skip"], "alias": ["same", "different", "unsure", "skip"]}
        for t, item in items.items():
            for d in sets[t]:
                self.assertEqual(self.decide(a, t, item, d).status_code, 200, (t, d))
            for d in ("", "SAME", "comment", "flag", "different_photo", "xx", "same ", "correct" if t == "pair" else "cant_tell" if t == "label" else "wrong"):
                if d in sets[t]:
                    continue
                r = self.decide(a, t, item, d)
                self.assertEqual(r.status_code, 422, (t, d))
        self.assertEqual(self.decide(a, "pair", "NOPE", "same").status_code, 404)
        self.assertEqual(self.decide(a, "comment", "img01", "comment").status_code, 404)
        # bad shapes
        for body in ({}, {"decision": None}, {"decision": ["same"]}, {"decision": "same", "extra": 1}, {"decision": "same", "details_used": "yes"},
                     {"decision": "same", "note": 5}, {"decision": "same", "note": "a\x00b"}, {"decision": "same", "client_ts": "<script>"}):
            self.assertEqual(a.put("/api/decisions/pair/P001", json=body, headers=a.h).status_code, 422, body)
        # face / corrected_name rules
        self.assertEqual(self.decide(a, "label", "img01", "wrong", face_id="img01_0", corrected_name="Someone Else").status_code, 200)
        self.assertEqual(self.decide(a, "label", "img01", "wrong", face_id="other_9").status_code, 422)
        self.assertEqual(self.decide(a, "label", "img01", "unsure", face_id="img01_0").status_code, 422)
        self.assertEqual(self.decide(a, "label", "img01", "correct", corrected_name="x").status_code, 422)
        self.assertEqual(self.decide(a, "pair", "P001", "same", face_id="img01_0").status_code, 422)
        self.assertEqual(self.decide(a, "label", "img01", "wrong", corrected_name="x" * 201).status_code, 422)
        self.assertEqual(self.decide(a, "pair", "P001", "same", note="x" * 2001).status_code, 422)

    def test_upsert_log_append_and_undo(self):
        a = self.client_for("alice")
        r1 = self.decide(a, "pair", "P003", "same", note="n1", client_ts="2026-01-01T00:00:00.000Z").json()
        self.clock.advance(5)
        r2 = self.decide(a, "pair", "P003", "different", note="n2").json()
        self.assertEqual(r2["decision"], "different")
        self.assertGreater(r2["updated_at"], r1["updated_at"])
        conn = self.conn()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0], 1)
        log = [tuple(r) for r in conn.execute("SELECT decision, action FROM decision_log ORDER BY id")]
        self.assertEqual(log, [("same", "set"), ("different", "set")])
        d = a.delete("/api/decisions/pair/P003", headers=a.h)
        self.assertEqual(d.json(), {"ok": True, "removed": True})
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0], 0)
        log = [tuple(r) for r in conn.execute("SELECT decision, action FROM decision_log ORDER BY id")]
        self.assertEqual(log[-1], ("different", "undo"))
        self.assertEqual(len(log), 3)
        conn.close()
        self.assertEqual(a.delete("/api/decisions/pair/P003", headers=a.h).json()["removed"], False)
        self.assertEqual(a.get("/api/tasks/pair/queue").json()["decisions"], {})

    def test_progress(self):
        a = self.client_for("alice")
        self.decide(a, "pair", "P001", "same")
        self.decide(a, "pair", "P002", "skip")
        self.decide(a, "dup", "D001", "unsure")
        a.put("/api/comments/img01", json={"comment": "c", "flag": True}, headers=a.h)
        p = a.get("/api/progress").json()
        self.assertEqual(p["tasks"]["pair"], {"total": 12, "done": 1, "skipped": 1})
        self.assertEqual(p["tasks"]["dup"]["done"], 1)
        self.assertEqual((p["comments"], p["flags"]), (1, 1))
        adm = self.client_for("admin1")
        ap = adm.get("/api/admin/progress").json()
        row = next(u for u in ap["users"] if u["username"] == "alice")
        self.assertEqual(row["tasks"]["pair"]["done"], 1)
        self.assertEqual(ap["totals"]["pair"], 12)

    def test_comments_and_flags(self):
        a = self.client_for("alice")
        r = a.put("/api/comments/img02", json={"comment": "nice", "flag": True, "flag_note": "wrong box", "flag_extra": "bad_box"}, headers=a.h)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(a.get("/api/comments").json()["comments"]["img02"]["flag_extra"], "bad_box")
        self.assertEqual(a.put("/api/comments/nope", json={"comment": "x"}, headers=a.h).status_code, 404)
        self.assertEqual(a.put("/api/comments/img02", json={"comment": "x" * 2001}, headers=a.h).status_code, 422)
        a.put("/api/comments/img02", json={}, headers=a.h)
        self.assertEqual(a.get("/api/comments").json()["comments"], {})

    def test_browse(self):
        a = self.client_for("alice")
        j = a.get("/api/browse/images").json()
        self.assertEqual(j["total"], 12)
        self.assertEqual(a.get("/api/browse/images?q=surname3").json()["total"], 1)
        self.assertEqual(a.get("/api/browse/images?q=%25").json()["total"], 0)  # LIKE wildcards are escaped
        self.assertEqual(a.get("/api/browse/images?q='%20OR%201=1--").json()["total"], 0)
        self.assertEqual(len(a.get("/api/browse/images?limit=5&offset=10").json()["items"]), 2)
        self.assertEqual(a.get("/api/browse/images?limit=1000").status_code, 422)
        self.assertEqual(a.get("/api/browse/images/img03").json()["image"]["id"], "img03")
        self.assertEqual(a.get("/api/browse/images/zzz").status_code, 404)

    def test_connection_can_move_between_threads(self):
        # Regression: under uvicorn the dependency (open/close) and the route run in different threadpool threads.
        import threading
        conn = self.conn()
        errors = []

        def use():
            try:
                conn.execute("SELECT 1").fetchone()
                conn.close()
            except Exception as e:  # sqlite3.ProgrammingError before the fix
                errors.append(e)
        t = threading.Thread(target=use)
        t.start()
        t.join()
        self.assertEqual(errors, [])

    def test_media_cache_setting_and_anonymous(self):
        a = self.client_for("alice")
        self.assertEqual(a.get("/media/thumb/img01").headers["cache-control"], "private, max-age=3600")
        # validators let the browser revalidate cheaply once max-age passes
        etag = a.get("/media/thumb/img01").headers["etag"]
        self.assertEqual(a.get("/media/thumb/img01", headers={"If-None-Match": etag}).status_code, 304)
        self.app.state.settings.media_max_age_s = 0  # REVIEW_MEDIA_MAX_AGE_S=0 turns caching off
        self.assertEqual(a.get("/media/thumb/img01").headers["cache-control"], "private, no-store")
        self.app.state.settings.media_max_age_s = 3600
        # an anonymous request is refused and the refusal itself is never cached
        r = self.new_client().get("/media/thumb/img01")
        self.assertEqual(r.status_code, 401)
        self.assertIn("no-store", r.headers["cache-control"])

    def test_media_max_age_from_env(self):
        from review_server.config import Settings
        s = Settings.from_env({"REVIEW_MEDIA_MAX_AGE_S": "60", "REVIEW_DATA_DIR": str(self.tmp / "e")})
        self.assertEqual(s.media_max_age_s, 60)
        self.assertEqual(Settings.from_env({"REVIEW_MEDIA_MAX_AGE_S": "-5"}).media_max_age_s, 0)
        self.assertEqual(Settings.from_env({}).media_max_age_s, 3600)

    def test_media(self):
        a = self.client_for("alice")
        r = a.get("/media/thumb/img01")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["content-type"], "image/jpeg")
        self.assertEqual(r.content[:3], b"\xff\xd8\xff")
        self.assertEqual(r.headers["cache-control"], "private, max-age=3600")
        self.assertIn("etag", r.headers)
        self.assertEqual(a.get("/media/crop/img01_0").status_code, 200)
        self.assertEqual(a.get("/media/crop/img01").status_code, 404)  # a crop key is not a thumb key
        for url in ("/media/thumb/nope", "/media/other/img01", "/media/thumb/..%2f..%2freview.sqlite3", "/media/thumb/%2e%2e",
                    "/media/thumb/img01.jpg", "/media/thumb/img01%00", "/media/thumb/../../review.sqlite3", "/media/..%2fthumb/img01",
                    "/media/thumb/" + "a" * 200, "/media/thumb/%2Fetc%2Fpasswd"):
            self.assertIn(a.get(url).status_code, (404, 405), url)

    def test_no_package(self):
        class NoPkg(ServerCase):
            with_package = False
        t = NoPkg("setUp")
        t.setUp()
        self.addCleanup(t._tmp.cleanup)
        a = t.client_for("alice")
        self.assertEqual(a.get("/api/package").json()["package_id"], None)
        self.assertEqual(a.get("/api/tasks/pair/queue").status_code, 404)
        self.assertEqual(a.get("/api/me").json()["package_id"], None)
        self.assertEqual(a.get("/api/progress").status_code, 200)


if __name__ == "__main__":
    unittest.main()
