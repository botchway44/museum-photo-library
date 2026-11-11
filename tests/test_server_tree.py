"""Hierarchy, picture tree ('looks closer to') and family tree (review_server/routes_tree.py): authz, CSRF and write limits, counts at every level,
blind exclusion (canary names and files), reviewer-confirmed relationships only, never inferred from faces. Synthetic data only."""
import json
import sqlite3

from explore_helpers import CANARY_ALBUM, CANARY_FILE, CANARY_LEAD, ExploreCase
from review_server import db
from review_server import routes_tree

READ_ROUTES = ["/api/hierarchy", "/api/hierarchy?level=album&album=Album A", "/api/hierarchy?level=person&album=Album A&person=ada lovelace",
               "/api/hierarchy?level=photo&image=img00", "/api/tree/similar?root=img00", "/api/tree/similar?root=p:ada lovelace",
               "/api/tree/family?root=Ada Lovelace", "/api/relationships/people"]


def rel(c, a, kind, b, note="", stance="agree"):
    return c.post("/api/relationships", json=dict(person_a=a, person_b=b, kind=kind, note=note, stance=stance), headers=c.h)


class TreeCase(ExploreCase):
    def setUp(self):
        super().setUp()
        self.add_user("carol")
        self.add_user("dave")

    def insert_row(self, uid, a, b, kind="parent", stance="agree", note=""):
        """A relationship row written behind the API's back (an old row, or one that names someone who is not available any more)."""
        ck, ca, cb = routes_tree.canonical(kind, a, b)
        c = self.conn()
        try:
            c.execute("INSERT INTO relationships(key_a,key_b,kind,canon,stance,entered_by,source_note,created_at,updated_at) VALUES (?,?,?,?,?,?,?,'t','t')",
                      (a, b, kind, routes_tree.canon_str(ck, ca, cb), stance, uid, note))
        finally:
            c.close()


class TestAuthAndWrites(TreeCase):
    def test_anonymous_gets_401_and_must_change_gets_403(self):
        c = self.new_client()
        for p in READ_ROUTES:
            r = c.get(p)
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (401, "unauthenticated"), p)
        self.assertEqual(c.post("/api/relationships", json={}).status_code, 401)
        self.assertEqual(c.delete("/api/relationships/1").status_code, 401)
        self.add_user("newbie", must_change=True)
        n = self.client_for("newbie")
        for p in READ_ROUTES:
            self.assertEqual(n.get(p).status_code, 403, p)
        self.assertEqual(rel(n, "Ada Lovelace", "parent", "Grace Hopper").status_code, 403)
        self.assertEqual(n.delete("/api/relationships/1", headers=n.h).status_code, 403)

    def test_readers_and_the_methods_that_are_not_allowed(self):
        for u in ("alice", "admin1"):
            c = self.client_for(u)
            for p in READ_ROUTES:
                r = c.get(p)
                self.assertEqual(r.status_code, 200, (u, p, r.text))
                self.assertEqual(r.headers["cache-control"], "no-store", p)
        c = self.client_for("alice")
        for p in ("/api/hierarchy", "/api/tree/similar", "/api/tree/family", "/api/relationships/people"):
            for m in (c.post, c.put) + (() if p == "/api/relationships/people" else (c.delete,)):
                self.assertEqual(m(p, headers=c.h).status_code, 405, p)
        self.assertEqual(c.get("/api/relationships").status_code, 405)

    def test_writes_need_csrf_and_json_and_strict_fields(self):
        c = self.client_for("alice")
        body = dict(person_a="Ada Lovelace", person_b="Grace Hopper", kind="parent")
        r = c.post("/api/relationships", json=body)
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (403, "csrf_failed"))
        self.assertEqual(c.post("/api/relationships", json=body, headers={"X-CSRF-Token": "wrong"}).status_code, 403)
        self.assertEqual(c.delete("/api/relationships/1").status_code, 403)
        self.assertEqual(c.post("/api/relationships", content=json.dumps(body), headers=dict(c.h, **{"Content-Type": "text/plain"})).status_code, 415)
        for bad in (dict(body, kind="cousin"), dict(body, extra=1), dict(body, stance="maybe"), dict(body, note="x" * 301), dict(body, person_a=""), dict(body, person_a=5)):
            self.assertEqual(c.post("/api/relationships", json=bad, headers=c.h).status_code, 422, bad)
        self.assertEqual(c.post("/api/relationships", json=body, headers=c.h).status_code, 200)

    def test_per_user_write_limit_and_cap(self):
        self.settings.write_limit_per_min = 3
        c = self.client_for("alice")      # logging in is not a write
        codes = [rel(c, "Ada Lovelace", "parent", "Grace Hopper").status_code for _ in range(4)]
        self.assertEqual(codes, [200, 200, 200, 429])
        self.assertEqual(rel(self.client_for("bob"), "Ada Lovelace", "parent", "Grace Hopper").status_code, 200, "the limit is per user")
        self.settings.write_limit_per_min = 240
        self.clock.advance(120)
        old = routes_tree.MAX_PER_USER
        routes_tree.MAX_PER_USER = 2
        try:
            self.assertEqual(rel(c, "Ada Lovelace", "spouse", "Alan Turing").status_code, 200)
            r = rel(c, "Ada Lovelace", "sibling", "Mary Seacole")
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (422, "limit_reached"))
            self.assertEqual(rel(c, "Ada Lovelace", "spouse", "Alan Turing", note="again").status_code, 200, "changing an entry is not a new one")
        finally:
            routes_tree.MAX_PER_USER = old

    def test_migration_v7_creates_the_table_on_an_old_database(self):
        p = self.tmp / "v6.sqlite3"
        conn = sqlite3.connect(p, isolation_level=None)
        for v in range(6):
            for stmt in [s for s in db.MIGRATIONS[v].split(";\n") if s.strip()]:
                conn.execute(stmt)
        conn.execute("PRAGMA user_version=6")
        self.assertIsNone(conn.execute("SELECT name FROM sqlite_master WHERE name='relationships'").fetchone())
        db.migrate(conn)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], len(db.MIGRATIONS))
        self.assertGreaterEqual(len(db.MIGRATIONS), 7)
        self.assertIsNotNone(conn.execute("SELECT name FROM sqlite_master WHERE name='relationships'").fetchone())
        conn.close()


class TestHierarchy(TreeCase):
    def test_root_counts_and_folders(self):
        a = self.client_for("alice")
        j = a.get("/api/hierarchy").json()
        n = j["node"]
        non_blind = len(self.data["images"]) - len(self.blind)
        faces = sum(len(i["faces"]) for i in self.data["images"] if i["id"] not in self.blind)
        self.assertEqual((n["count_photos"], n["count_faces"]), (non_blind, faces))
        names = [k["label"] for k in j["children"]]
        self.assertNotIn(CANARY_ALBUM, names)
        self.assertEqual(names[:3], ["Album A", "Album B", "Album C"])
        self.assertEqual(names[-1], "(no album folder)", "photographs without a folder come last")
        self.assertEqual(sum(k["count_photos"] for k in j["children"]), non_blind, "every ordinary photograph is under exactly one folder")
        self.assertEqual(sum(k["count_faces"] for k in j["children"]), faces)
        self.assertEqual(n["count_folders"], len([k for k in j["children"] if k["kind"] == "folder"]))
        people = {k.lower() for k in ("Ada Lovelace", "Grace Hopper", "Alan Turing", "Mary Seacole", "Zed Last")}
        self.assertGreaterEqual(n["count_people"], len(people))
        self.assertNotIn("secret canary name", json.dumps(j).lower())
        self.assertEqual(j["children"][0]["query"], {"level": "album", "album": "Album A"})

    def test_folder_person_photo_face_levels(self):
        a = self.client_for("alice")
        f = a.get("/api/hierarchy", params=dict(level="album", album="Album A")).json()
        self.assertEqual(f["node"]["label"], "Album A")
        kids = {k["label"]: k for k in f["children"]}
        self.assertEqual(kids["Ada Lovelace"]["count_photos"], 2, "img00 and img01 (img10 is in no folder)")
        self.assertEqual(f["node"]["count_photos"], sum(k["count_photos"] for k in f["children"]))
        self.assertEqual(f["node"]["count_people"], len([k for k in f["children"] if k["named"]]))
        self.assertEqual(f["children"][-1]["kind"], "unnamed", "photographs without a name come last")
        self.assertEqual(f["children"][-1]["label"], "(no name in the file name)")
        pq = kids["Ada Lovelace"]["query"]
        self.assertEqual(pq, {"level": "person", "album": "Album A", "person": "ada lovelace"})
        p = a.get("/api/hierarchy", params=pq).json()
        self.assertEqual([k["id"] for k in p["children"]], ["img00", "img01"])
        self.assertEqual(p["node"]["count_faces"], sum(k["count_faces"] for k in p["children"]))
        ph = a.get("/api/hierarchy", params=p["children"][0]["query"]).json()
        self.assertEqual(ph["node"]["id"], "img00")
        self.assertEqual(ph["total"], ph["node"]["count_faces"])
        self.assertEqual([k["label"] for k in ph["children"]][:1], ["Face 1"])
        self.assertTrue(all(k["leaf"] and set(k["box"]) == {"x", "y", "w", "h"} for k in ph["children"]))
        self.assertEqual(ph["children"][0]["n_similar"], 4, "img00_0 has four neighbours in other photographs")
        un = a.get("/api/hierarchy", params=f["children"][-1]["query"]).json()
        self.assertTrue(all(not k["name"] for k in un["children"]))
        nf = a.get("/api/hierarchy", params=dict(level="album", nofolder=1)).json()
        self.assertEqual(nf["node"]["kind"], "nofolder")
        self.assertIn("img10", json.dumps(a.get("/api/hierarchy", params=dict(level="person", nofolder=1, person="ada lovelace")).json()))

    def test_unknown_and_blind_are_the_same_404_and_paging(self):
        a = self.client_for("alice")
        bad = [dict(level="album", album=CANARY_ALBUM), dict(level="album", album="nope"), dict(level="album"), dict(level="person", album="Album A", person=CANARY_LEAD),
               dict(level="person", album="Album A", person="zed last"), dict(level="person", album="Album A"), dict(level="photo", image="nope"), dict(level="photo", image="bad id!")]
        bad += [dict(level="photo", image=b) for b in self.blind]
        answers = set()
        for q in bad:
            r = a.get("/api/hierarchy", params=q)
            self.assertEqual(r.status_code, 404, q)
            answers.add(json.dumps(r.json(), sort_keys=True))
        self.assertEqual(len(answers), 1)
        r = a.get("/api/hierarchy", params=dict(level="album", album="Album A", limit=1)).json()
        self.assertEqual((len(r["children"]), r["total"] > 1), (1, True))
        r2 = a.get("/api/hierarchy", params=dict(level="album", album="Album A", limit=1, offset=1)).json()
        self.assertNotEqual(r["children"][0]["key"], r2["children"][0]["key"])
        self.assertEqual(a.get("/api/hierarchy?limit=0").status_code, 422)
        self.assertEqual(a.get("/api/hierarchy?level=zzz").status_code, 422)


class TestPictureTree(TreeCase):
    def test_photo_root_branches_strongest_first_two_levels_and_each_node_once(self):
        a = self.client_for("alice")
        j = a.get("/api/tree/similar?root=img00&branches=3&sub=2").json()
        self.assertEqual(j["root"]["id"], "img00")
        top = j["root"]["children"]
        self.assertEqual([c["id"] for c in top], ["img01", "img02", "ann03"], "strongest first: 0.8, 0.6, 0.5")
        self.assertEqual([c["link"]["score"] for c in top], [0.8, 0.6, 0.5])
        self.assertTrue(all(c["link"]["status"] == "proposed" and c["depth"] == 1 for c in top))
        ids = []

        def walk(n):
            ids.append(n["id"])
            for c in n["children"]:
                walk(c)
        walk(j["root"])
        self.assertEqual(len(ids), len(set(ids)), "a node appears once in the whole tree")
        self.assertEqual(j["count"], len(ids))
        self.assertTrue(all(len(c["children"]) <= 2 for c in top))
        self.assertTrue(all(g["depth"] == 2 for c in top for g in c["children"]))
        self.assertIn("img03", [g["id"] for c in top for g in c["children"]], "second level: img01 and img02 both look closer to img03")
        one = a.get("/api/tree/similar?root=img00&depth=1").json()
        self.assertTrue(all(c["children"] == [] for c in one["root"]["children"]))
        self.assertEqual(len(a.get("/api/tree/similar?root=img00&branches=1").json()["root"]["children"]), 1)
        self.assertIn("proposal", j["note"].lower())
        self.assertIn("provisional", j["note"].lower())
        c0 = top[0]
        self.assertEqual((c0["label"], c0["named"], c0["name_note"]), ("Ada Lovelace", True, "file name says (provisional)"))
        self.assertTrue(c0["thumb"].startswith("/media/thumb/"))

    def test_person_root_gives_people_not_albums_and_never_the_person(self):
        a = self.client_for("alice")
        j = a.get("/api/tree/similar?root=p:Ada Lovelace&branches=8&depth=1").json()
        self.assertEqual(j["kind"], "person")
        top = j["root"]["children"]
        self.assertTrue(top)
        self.assertTrue(all(c["kind"] == "person" for c in top), "only people (by file-name name), never album groups")
        self.assertNotIn("p:ada lovelace", [c["id"] for c in top])
        self.assertEqual(top[0]["id"], "p:grace hopper")
        self.assertEqual(j["root"]["id"], "p:ada lovelace")
        self.assertIn("count", top[0])

    def test_answers_show_as_status_and_different_is_left_out_unless_asked(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        p1, p2 = [p["id"] for p in self.data["pairs"][:2]]
        self.relink_pair(p1, "img00_0", "img01_0")
        self.relink_pair(p2, "img00_0", "img02_0")
        for c in (a, b):
            self.decide(c, "pair", p1, "same")
            self.decide(c, "pair", p2, "different")
        j = a.get("/api/tree/similar?root=img00&depth=1").json()
        st = {c["id"]: c["link"]["status"] for c in j["root"]["children"]}
        self.assertEqual(st["img01"], "confirmed")
        self.assertNotIn("img02", st, "reviewers said different people")
        k = a.get("/api/tree/similar?root=img00&depth=1&rejected=1").json()
        self.assertEqual({c["id"]: c["link"]["status"] for c in k["root"]["children"]}["img02"], "rejected")

    def test_bad_roots_are_404_and_parameters_are_checked(self):
        a = self.client_for("alice")
        for root in ("", "nope", "p:nobody", "p:" + CANARY_LEAD, "a:Album A", "bad id!") + tuple(self.blind):
            r = a.get("/api/tree/similar", params=dict(root=root))
            self.assertEqual(r.status_code, 404, root)
        for q in ("branches=0", "branches=9", "depth=3", "sub=6", "min_score=2"):
            self.assertEqual(a.get("/api/tree/similar?root=img00&" + q).status_code, 422, q)

    def test_a_neighbour_row_that_points_at_a_blind_photograph_is_never_a_branch(self):
        c = self.conn()
        try:
            pid = c.execute("SELECT package_id FROM packages WHERE active=1").fetchone()["package_id"]
            c.execute("INSERT INTO neighbors(package_id, face_id, rank, nb_face_id, image_id, nb_image_id, cos) VALUES (?,?,?,?,?,?,?)",
                      (pid, "img00_0", 50, self.blind[0] + "_0", "img00", self.blind[0], 0.99))
            c.execute("INSERT INTO neighbors(package_id, face_id, rank, nb_face_id, image_id, nb_image_id, cos) VALUES (?,?,?,?,?,?,?)",
                      (pid, self.blind[0] + "_0", 1, "img02_0", self.blind[0], "img02", 0.98))
        finally:
            c.close()
        a = self.client_for("alice")
        for root in ("img00", "img02", "p:ada lovelace", "p:grace hopper"):
            text = a.get("/api/tree/similar", params=dict(root=root, branches=8, sub=5)).text
            for w in self.leak_words():
                self.assertNotIn(w.lower(), text.lower(), (root, w))


class TestRelationships(TreeCase):
    def test_one_reviewer_proposes_two_confirm_and_the_same_reviewer_twice_does_not(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        r = rel(a, "Ada Lovelace", "parent", "Grace Hopper", note="1931 census")
        self.assertEqual(r.status_code, 200, r.text)
        l = r.json()["link"]
        self.assertEqual((l["status"], l["n_agree"], l["need"], l["mine"], l["kind"], l["a"], l["b"]), ("proposed", 1, 2, "agree", "parent", "ada lovelace", "grace hopper"))
        self.assertEqual(l["my_note"], "1931 census")
        l2 = rel(a, "Ada Lovelace", "parent", "Grace Hopper", note="changed").json()["link"]
        self.assertEqual((l2["status"], l2["n_agree"], l2["my_note"], l2["id"]), ("proposed", 1, "changed", l["id"]), "the same reviewer again is not a second reviewer")
        # bob says it the other way round: 'Grace is the child of Ada' is the same relationship
        l3 = rel(b, "grace hopper", "child", "ADA  Lovelace").json()["link"]
        self.assertEqual((l3["status"], l3["n_agree"], l3["id"], l3["mine"]), ("confirmed", 2, l["id"], "agree"))
        j = a.get("/api/tree/family?root=Ada Lovelace").json()
        self.assertEqual([(x["status"], x["kind"], x["a"], x["b"]) for x in j["links"]], [("confirmed", "parent", "ada lovelace", "grace hopper")])
        self.assertEqual({p["key"]: p["generation"] for p in j["people"]}, {"ada lovelace": 0, "grace hopper": 1})
        up = a.get("/api/tree/family?root=Grace Hopper").json()
        self.assertEqual({p["key"]: p["generation"] for p in up["people"]}, {"grace hopper": 0, "ada lovelace": -1})

    def test_spouse_and_sibling_have_no_direction(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        i1 = rel(a, "Ada Lovelace", "spouse", "Alan Turing").json()["link"]["id"]
        l = rel(b, "Alan Turing", "spouse", "Ada Lovelace").json()["link"]
        self.assertEqual((l["id"], l["status"]), (i1, "confirmed"))
        s1 = rel(a, "Mary Seacole", "sibling", "Zed Last").json()["link"]
        s2 = rel(b, "Zed Last", "sibling", "Mary Seacole").json()["link"]
        self.assertEqual((s1["id"], s2["id"], s2["n_agree"]), (s2["id"], s1["id"], 2))
        j = a.get("/api/tree/family?root=Ada Lovelace").json()
        self.assertEqual({p["key"]: p["generation"] for p in j["people"]}, {"ada lovelace": 0, "alan turing": 0})

    def test_disagreement_follows_the_same_person_rule(self):
        a, b, c, d = (self.client_for(u) for u in ("alice", "bob", "carol", "dave"))
        self.assertEqual(rel(c, "Ada Lovelace", "parent", "Grace Hopper", stance="disagree").json()["error"]["code"], "nothing_to_disagree_with")
        rel(a, "Ada Lovelace", "parent", "Grace Hopper")
        rel(b, "Ada Lovelace", "parent", "Grace Hopper")
        self.assertEqual(rel(c, "Ada Lovelace", "parent", "Grace Hopper", stance="disagree").json()["link"]["status"], "proposed", "a confirmed link needs nobody to disagree")
        l = c.get("/api/tree/family?root=Ada Lovelace&show=proposed").json()["links"][0]
        self.assertEqual((l["n_agree"], l["n_disagree"], l["mine"]), (2, 1, "disagree"))
        self.assertEqual(rel(d, "Ada Lovelace", "parent", "Grace Hopper", stance="disagree").json()["link"]["n_disagree"], 2)
        # both proposers take their entries back: two reviewers say 'no' and nobody says 'yes'
        for u in (a, b):
            my = u.get("/api/tree/family?root=Ada Lovelace&show=proposed").json()["links"][0]["my_id"]
            self.assertEqual(u.delete("/api/relationships/%d" % my, headers=u.h).status_code, 200)
        self.assertEqual(a.get("/api/tree/family?root=Ada Lovelace").json()["links"], [], "rejected links are not drawn by default")
        r = a.get("/api/tree/family?root=Ada Lovelace&show=rejected").json()
        self.assertEqual([x["status"] for x in r["links"]], ["rejected"])

    def test_only_known_people_two_different_people_and_clean_notes(self):
        a = self.client_for("alice")
        for who in (CANARY_LEAD, "Nobody Atall", "", "   "):
            r = rel(a, who, "parent", "Grace Hopper") if who.strip() else a.post("/api/relationships", json=dict(person_a=who or "x", person_b="Grace Hopper", kind="parent"), headers=a.h)
            self.assertEqual(r.status_code, 422, who)
            self.assertNotIn(CANARY_LEAD, r.text, "the error never repeats what was typed")
        self.assertEqual(rel(a, "Grace Hopper", "parent", CANARY_LEAD).json()["error"]["code"], "unknown_person")
        self.assertEqual(rel(a, "Ada Lovelace", "parent", "ada  lovelace").json()["error"]["code"], "same_person")
        self.assertEqual(rel(a, "Ada Lovelace", "parent", "Grace Hopper", note="a\nb").status_code, 422)
        self.assertEqual(rel(a, "Ada Lovelace", "parent", "Grace Hopper", note="a\x07b").status_code, 422)
        self.assertEqual(rel(a, "Ada Lovelace", "parent", "Grace Hopper", note="  two   spaces ").json()["link"]["my_note"], "two spaces")

    def test_delete_only_my_own_entry(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        rel(a, "Ada Lovelace", "parent", "Grace Hopper")
        mine = a.get("/api/tree/family?root=Ada Lovelace").json()["links"][0]["my_id"]
        r = b.delete("/api/relationships/%d" % mine, headers=b.h)
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json(), b.delete("/api/relationships/99999", headers=b.h).json(), "someone else's entry and an unknown one answer the same")
        self.assertEqual(len(a.get("/api/tree/family?root=Ada Lovelace").json()["links"]), 1)
        self.assertEqual(a.delete("/api/relationships/%d" % mine, headers=a.h).status_code, 200)
        self.assertEqual(a.get("/api/tree/family?root=Ada Lovelace").json()["links"], [])
        self.assertEqual(a.delete("/api/relationships/abc", headers=a.h).status_code, 422)
        self.assertEqual(a.delete("/api/relationships/0", headers=a.h).status_code, 404)

    def test_other_reviewers_notes_and_identities_are_never_shown(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        rel(a, "Ada Lovelace", "parent", "Grace Hopper", note="alice private note")
        j = b.get("/api/tree/family?root=Ada Lovelace").json()
        text = json.dumps(j)
        self.assertNotIn("alice", text.lower())
        self.assertNotIn("private note", text)
        self.assertEqual((j["links"][0]["my_note"], j["links"][0]["other_notes"], j["links"][0]["mine"], j["links"][0]["my_id"]), ("", 1, "none", None))
        self.assertIn("private note", json.dumps(a.get("/api/tree/family?root=Ada Lovelace").json()))

    def test_nothing_is_inferred_from_faces_albums_or_names(self):
        a = self.client_for("alice")
        # img00 and img01 look very much alike (0.8), share a name and an album folder: still no relationship
        j = a.get("/api/tree/family?root=Ada Lovelace").json()
        self.assertEqual((j["links"], [p["key"] for p in j["people"]]), ([], ["ada lovelace"]))
        self.assertEqual(a.get("/api/relationships/people").json()["items"], [])
        self.assertIn("never worked out from how faces look", j["note"])
        self.assertNotIn("parent", json.dumps(a.get("/api/tree/similar?root=p:ada lovelace").json()).lower().replace("provisional", ""), "no relationship word in the picture tree")

    def test_depth_generations_conflicts_and_the_show_filter(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        for c in (a, b):
            rel(c, "Ada Lovelace", "parent", "Grace Hopper")
            rel(c, "Grace Hopper", "parent", "Alan Turing")
        rel(a, "Alan Turing", "spouse", "Mary Seacole")           # proposed
        j = a.get("/api/tree/family?root=Ada Lovelace&depth=4").json()
        self.assertEqual({p["key"]: p["generation"] for p in j["people"]}, {"ada lovelace": 0, "grace hopper": 1, "alan turing": 2, "mary seacole": 2})
        self.assertEqual(j["counts"]["by_status"], {"proposed": 1, "confirmed": 2, "rejected": 0})
        self.assertEqual(len(a.get("/api/tree/family?root=Ada Lovelace&depth=1").json()["people"]), 2)
        only = a.get("/api/tree/family?root=Ada Lovelace&depth=4&show=confirmed").json()
        self.assertEqual({p["key"] for p in only["people"]}, {"ada lovelace", "grace hopper", "alan turing"})
        # a contradiction: Alan is also said to be Ada's parent. The cycle terminates and the link is marked as not fitting
        for c in (a, b):
            rel(c, "Alan Turing", "parent", "Ada Lovelace")
        k = a.get("/api/tree/family?root=Ada Lovelace&depth=4").json()
        self.assertEqual(len(k["people"]), 4)
        self.assertTrue([x for x in k["links"] if x["conflict"]], "the contradicting link is flagged")
        self.assertEqual(a.get("/api/tree/family?root=Ada Lovelace&show=zzz").status_code, 422)
        self.assertEqual(a.get("/api/tree/family?root=Nobody").status_code, 404)
        self.assertEqual(a.get("/api/tree/family?root=" + CANARY_LEAD).status_code, 404)
        self.assertEqual(a.get("/api/tree/family").status_code, 404)

    def test_people_list(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        rel(a, "Ada Lovelace", "parent", "Grace Hopper")
        rel(b, "Ada Lovelace", "parent", "Grace Hopper")
        rel(a, "Ada Lovelace", "spouse", "Alan Turing")
        j = a.get("/api/relationships/people").json()
        got = {p["key"]: (p["confirmed"], p["proposed"]) for p in j["items"]}
        self.assertEqual(got, {"ada lovelace": (1, 1), "grace hopper": (1, 0), "alan turing": (0, 1)})
        self.assertTrue(all(p["thumb"].startswith("/media/thumb/") for p in j["items"]))


class TestBlindCanary(TreeCase):
    """The 20 blind images (here: ann00..ann02 with canary names) must not appear in any response of the tree pages, whatever is in the table."""

    def test_rows_that_name_a_blind_only_person_are_never_shown_and_notes_are_redacted(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        canary_key = " ".join(CANARY_LEAD.lower().split())
        for u in ("alice", "bob"):          # two reviewers 'confirmed' a link to a person that only has blind photographs (old row, other blind set)
            self.insert_row(self.users[u], "ada lovelace", canary_key)
        rel(a, "Ada Lovelace", "parent", "Grace Hopper", note="seen on %s and %s" % (CANARY_FILE, self.blind[0]))
        rel(b, "Ada Lovelace", "parent", "Grace Hopper", note="plain")
        paths = ["/api/tree/family?root=Ada Lovelace&depth=4&show=proposed,confirmed,rejected", "/api/relationships/people", "/api/tree/family?root=Grace Hopper&depth=4",
                 "/api/hierarchy", "/api/hierarchy?level=album&album=Album A", "/api/tree/similar?root=img00&branches=8&sub=5", "/api/tree/similar?root=p:ada lovelace&branches=8"]
        for u in (a, b):
            for p in paths:
                r = u.get(p)
                self.assertEqual(r.status_code, 200, p)
                for w in self.leak_words():
                    self.assertNotIn(w.lower(), r.text.lower(), "%s leaks %r" % (p, w))
        mine = a.get(paths[0]).json()["links"][0]
        self.assertEqual(mine["my_note"], routes_tree.HIDDEN_NOTE, "an own note that mentions a blind-only file name is not echoed")
        self.assertEqual(a.get("/api/tree/family?root=" + CANARY_LEAD).status_code, 404)

    def test_every_endpoint_walked_for_every_photograph_never_names_a_blind_one(self):
        a = self.client_for("alice")
        urls = list(READ_ROUTES)
        for iid in [i["id"] for i in self.data["images"]]:
            urls += ["/api/hierarchy?level=photo&image=%s" % iid, "/api/tree/similar?root=%s&branches=8&sub=5&min_score=-1&rejected=1" % iid]
        for lead in ("ada lovelace", "grace hopper", "alan turing", "mary seacole", "zed last"):
            urls += ["/api/tree/similar?root=p:%s&branches=8&sub=5" % lead, "/api/tree/family?root=%s&depth=4" % lead]
        for album in ("Album A", "Album B", "Album C"):
            urls.append("/api/hierarchy?level=album&album=" + album)
        for url in urls:
            r = a.get(url)
            if r.status_code != 200:
                self.assertEqual(r.status_code, 404, url)
                continue
            for w in self.leak_words():
                self.assertNotIn(w.lower(), r.text.lower(), "%s leaks %r" % (url, w))
        for b in self.blind:
            self.assertEqual(a.get("/api/hierarchy?level=photo&image=" + b).status_code, 404)
            self.assertEqual(a.get("/api/tree/similar?root=" + b).status_code, 404)


class TestFocusForPictureTiles(TreeCase):
    """Every node that has a picture carries `focus` (centre of a face, percent) so a tile can crop around a person. It is read from the same non-blind
    Index as the lists: a blind photograph is never listed and never gets one, and nothing but two percentages is added."""

    def walk(self, o, found):
        if isinstance(o, dict):
            if "thumb" in o:
                found.append(o)
            for v in o.values():
                self.walk(v, found)
        elif isinstance(o, list):
            for v in o:
                self.walk(v, found)

    def test_nodes_with_a_thumb_have_a_focus_and_no_blind_id_appears(self):
        a = self.client_for("alice")
        routes = READ_ROUTES + ["/api/graph", "/api/graph?center=img00", "/api/graph?center=p:ada lovelace"]
        text = ""
        for p in routes:
            r = a.get(p)
            self.assertEqual(r.status_code, 200, p)
            text += r.text
            nodes = []
            self.walk(r.json(), nodes)
            for n in nodes:
                self.assertIn("focus", n, "%s %s" % (p, sorted(n)))
                f = n["focus"]
                self.assertTrue(f is None or (set(f) == {"x", "y"} and 0 <= f["x"] <= 100 and 0 <= f["y"] <= 100), (p, f))
        for b in self.blind:
            self.assertNotIn(b, text)
        self.assertNotIn(CANARY_LEAD, text)
        photo = a.get("/api/hierarchy?level=photo&image=img00").json()
        faces = [c for c in photo["children"] if c["kind"] == "face"]
        self.assertTrue(faces and all(f["focus"] is not None for f in faces), "a face leaf is centred on its own box")
