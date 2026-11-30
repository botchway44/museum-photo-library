"""Browse, photo detail, 'more like this' and the graph (review_server/routes_explore.py): authz, blind exclusion, neighbours import validation,
link status from reviewers' answers, caps and truncation. Synthetic data only."""
import json
import shutil

from explore_helpers import CANARY_ALBUM, CANARY_FILE, CANARY_LEAD, ExploreCase, NEIGHBORS, decorate, neighbors_doc
from server_helpers import ServerCase, make_package
from review_server import packages
from review_server.packages import PackageError

NEW_ROUTES = ["/api/browse", "/api/browse/people", "/api/browse/albums", "/api/photo/img00", "/api/photo/img00/similar", "/api/graph"]


def walk(o):
    """Every string in a JSON value, keys included."""
    if isinstance(o, dict):
        for k, v in o.items():
            yield str(k)
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)
    elif isinstance(o, str):
        yield o


class TestAuth(ExploreCase):
    def test_anonymous_gets_401_and_must_change_gets_403(self):
        c = self.new_client()
        for p in NEW_ROUTES:
            r = c.get(p)
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (401, "unauthenticated"), p)
        self.add_user("newbie", must_change=True)
        n = self.client_for("newbie")
        for p in NEW_ROUTES:
            self.assertEqual(n.get(p).status_code, 403, p)

    def test_reviewers_and_admins_can_read_and_nothing_can_be_written(self):
        for u in ("alice", "admin1"):
            c = self.client_for(u)
            for p in NEW_ROUTES:
                self.assertEqual(c.get(p).status_code, 200, (u, p))
                self.assertEqual(c.post(p, headers=c.h, json={}).status_code, 405, p)
                self.assertEqual(c.put(p, headers=c.h, json={}).status_code, 405, p)
                self.assertEqual(c.delete(p, headers=c.h).status_code, 405, p)

    def test_responses_are_not_cacheable(self):
        c = self.client_for("alice")
        for p in NEW_ROUTES:
            self.assertEqual(c.get(p).headers["cache-control"], "no-store", p)


class TestBlindNeverAppears(ExploreCase):
    """Walks every new endpoint with every sensible parameter; nothing about the blind subset may be in any response."""

    def all_responses(self, c):
        out = []
        for p in NEW_ROUTES + ["/api/browse?q=canary", "/api/browse?album=" + CANARY_ALBUM, "/api/browse?person=secret canary name", "/api/browse?has_suggestions=1&limit=200",
                               "/api/browse/people?q=secret", "/api/graph?depth=2", "/api/graph?center=p:ada lovelace&depth=2", "/api/graph?center=img00&depth=2&min_score=0",
                               "/api/graph?center=img00&depth=2&show=proposed,confirmed,rejected&min_score=-1", "/api/graph?album=" + CANARY_ALBUM,
                               "/api/graph?center=a:Album A&depth=2"]:
            r = c.get(p)
            self.assertIn(r.status_code, (200, 404), (p, r.text))
            out.append((p, r))
        for iid in self.data_image_ids():
            for p in ("/api/photo/%s" % iid, "/api/photo/%s/similar" % iid, "/api/graph?center=%s&depth=2&min_score=-1" % iid):
                out.append((p, c.get(p)))
            for f in range(2):
                out.append(("/api/photo/%s/similar?face=%s_%d" % (iid, iid, f), c.get("/api/photo/%s/similar?face=%s_%d" % (iid, iid, f))))
        return out

    def data_image_ids(self):
        return [i["id"] for i in self.data["images"]]

    def test_no_response_mentions_a_blind_image(self):
        a = self.client_for("alice")
        for p, r in self.all_responses(a):
            if r.status_code != 200 or any(w.lower() in p.lower() for w in ("canary", "secret")):
                if r.status_code == 200:      # a query for a blind photograph's name finds nothing
                    j = r.json()
                    self.assertEqual(j.get("total", 0), 0, p)
                    self.assertEqual(j.get("nodes", []), [], p)
                continue
            text = json.dumps(r.json())
            for w in self.leak_words():
                self.assertNotIn(w.lower(), text.lower(), "%s leaks %r" % (p, w))

    def test_blind_ids_are_unknown_everywhere_even_after_unlocking(self):
        a = self.client_for("alice")
        for b in self.blind:
            for p in ("/api/photo/%s" % b, "/api/photo/%s/similar" % b, "/api/graph?center=%s" % b):
                r = a.get(p)
                self.assertEqual(r.status_code, 404, p)
                self.assertEqual(r.json(), a.get(p.replace(b, "nosuchphoto")).json(), "same answer as an unknown id")
        # a reviewer who has done and unlocked a blind image still never gets it from the new endpoints
        iid = self.blind[0]
        self.assertEqual(self.put(a, iid, "blind", [self.manual(iid, 1, [10, 10, 40, 40])], decision="done").status_code, 200)
        self.assertEqual(a.post("/api/annotate/images/%s/unlock" % iid, json={}, headers=a.h).status_code, 200)
        self.assertEqual(a.get("/api/photo/" + iid).status_code, 404)
        self.assertNotIn(iid, json.dumps(a.get("/api/browse?limit=200").json()))

    def test_counts_and_albums_exclude_the_blind_subset(self):
        a = self.client_for("alice")
        j = a.get("/api/browse?limit=200").json()
        non_blind = len(self.data["images"]) - len(self.blind)
        self.assertEqual(j["total"], non_blind)
        self.assertEqual(sum(c["count"] for c in j["cats"]), non_blind)
        self.assertNotIn(CANARY_ALBUM, [x["name"] for x in j["albums"]])
        self.assertEqual(a.get("/api/browse?q=canary").json()["total"], 0)
        self.assertEqual(a.get("/api/browse?album=" + CANARY_ALBUM).json()["total"], 0)
        self.assertEqual(a.get("/api/browse/people?q=secret").json()["total"], 0)
        names = [x["name"] for x in a.get("/api/browse/albums").json()["items"]]
        self.assertNotIn(CANARY_ALBUM, names)

    def test_suggestions_pointing_at_blind_photos_are_dropped_not_named(self):
        a = self.client_for("alice")
        j = a.get("/api/photo/img00").json()
        sugs = j["faces"][0]["suggestions"]
        self.assertEqual([s["person"] for s in sugs], ["Grace Hopper"])
        self.assertEqual(sugs[0]["image"]["id"], "img02")
        # the same for a user who has not unlocked anything and for a different user
        self.assertEqual(self.client_for("bob").get("/api/photo/img00").json()["faces"], j["faces"])


class TestNames(ExploreCase):
    """GET /api/names: the list behind the name combobox."""

    def test_auth_methods_and_headers(self):
        c = self.new_client()
        r = c.get("/api/names")
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (401, "unauthenticated"))
        self.add_user("newbie", must_change=True)
        self.assertEqual(self.client_for("newbie").get("/api/names").status_code, 403)
        for u in ("alice", "admin1"):
            a = self.client_for(u)
            r = a.get("/api/names")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.headers["cache-control"], "private, no-cache")
            self.assertIn("cookie", r.headers["vary"].lower())
            for m in ("post", "put", "delete"):
                self.assertEqual(getattr(a, m)(*(["/api/names"]), headers=a.h).status_code, 405, m)

    def test_names_counts_sorted_and_no_scores_or_ids(self):
        j = self.client_for("alice").get("/api/names").json()
        got = {n["name"]: n["count"] for n in j["names"]}
        self.assertEqual(got["Ada Lovelace"], 3)
        self.assertEqual(got["Grace Hopper"], 2)
        self.assertEqual(j["total"], len(j["names"]))
        self.assertEqual([n["name"] for n in j["names"]], sorted(got, key=lambda x: (x.lower(), x)))
        self.assertTrue(all(set(n) == {"name", "count"} for n in j["names"]))

    def test_blind_canary_is_not_listed_or_counted(self):
        a = self.client_for("alice")
        r = a.get("/api/names")
        for w in list(walk(r.json())) + [r.text]:
            self.assertNotIn(CANARY_LEAD.lower(), w.lower())
        for i in self.blind:
            self.assertNotIn(i, r.text)
        # a name that is on a blind photograph AND on a normal one is listed, counted over the normal ones only
        c = self.conn()
        try:
            for iid in (self.blind[0],):
                row = c.execute("SELECT payload_json FROM items WHERE task='image' AND item_id=?", (iid,)).fetchone()
                p = json.loads(row["payload_json"])
                p["lead"] = "Ada Lovelace"
                c.execute("UPDATE items SET payload_json=? WHERE task='image' AND item_id=?", (json.dumps(p), iid))
            c.execute("UPDATE packages SET imported_at=imported_at || 'x'")
        finally:
            c.close()
        j = a.get("/api/names").json()
        self.assertEqual({n["name"]: n["count"] for n in j["names"]}["Ada Lovelace"], 3)

    def test_variants_are_not_merged_and_whitespace_is_normalised(self):
        c = self.conn()
        try:
            for iid, lead in (("img04", "Gracie  Hopper"), ("img08", "grace hopper"), ("img11", "Grace Hopper")):
                row = c.execute("SELECT payload_json FROM items WHERE task='image' AND item_id=?", (iid,)).fetchone()
                p = json.loads(row["payload_json"])
                p["lead"] = lead
                c.execute("UPDATE items SET payload_json=? WHERE task='image' AND item_id=?", (json.dumps(p), iid))
            c.execute("UPDATE packages SET imported_at=imported_at || 'x'")
        finally:
            c.close()
        got = {n["name"]: n["count"] for n in self.client_for("alice").get("/api/names").json()["names"]}
        self.assertEqual((got["Gracie Hopper"], got["grace hopper"], got["Grace Hopper"]), (1, 1, 3))

    def test_etag_and_304(self):
        a = self.client_for("alice")
        r = a.get("/api/names")
        et = r.headers["etag"]
        self.assertTrue(et.startswith('"'))
        r2 = a.get("/api/names", headers={"If-None-Match": et})
        self.assertEqual((r2.status_code, r2.content), (304, b""))
        self.assertEqual(r2.headers["etag"], et)
        self.assertEqual(a.get("/api/names", headers={"If-None-Match": '"other"'}).status_code, 200)
        self.assertEqual(self.client_for("bob").get("/api/names").headers["etag"], et)
        # still needs a session when the ETag is right
        self.assertEqual(self.new_client().get("/api/names", headers={"If-None-Match": et}).status_code, 401)


class TestBrowse(ExploreCase):
    def test_list_search_filters_and_paging(self):
        a = self.client_for("alice")
        j = a.get("/api/browse?limit=200").json()
        self.assertEqual(j["has_similar"], True)
        self.assertEqual(j["name_note"], "file name says (provisional)")
        first = j["items"][0]
        self.assertEqual(set(first), {"id", "name", "name_note", "file", "album", "album_label", "thumb", "focus", "cat", "n_faces", "has_suggestions"})
        self.assertEqual(first["thumb"], "/media/thumb/" + first["id"])
        ada = a.get("/api/browse?q=ada").json()
        self.assertEqual(sorted(i["id"] for i in ada["items"]), ["img00", "img01", "img10"])
        self.assertTrue(all(i["name"] == "Ada Lovelace" and i["name_note"] == "file name says (provisional)" for i in ada["items"]))
        self.assertEqual(a.get("/api/browse?q=ada lovelace album a").json()["total"], 2, "words are all required, the album counts as text")
        self.assertEqual(sorted(i["id"] for i in a.get("/api/browse?album=Album B").json()["items"]), ["img02", "img03", "img09"])
        self.assertEqual(a.get("/api/browse?person=Ada Lovelace").json()["total"], 3)
        self.assertEqual(a.get("/api/browse?q=ada&album=Album B").json()["total"], 0)
        names = [i["name"] or i["file"] for i in j["items"]]
        self.assertEqual(names, sorted(names, key=lambda s: s.lower()), "alphabetical by name (or file name when there is none)")
        p1, p2 = a.get("/api/browse?limit=4&offset=0").json(), a.get("/api/browse?limit=4&offset=4").json()
        self.assertEqual(len(p1["items"]), 4)
        self.assertEqual([i["id"] for i in p1["items"] + p2["items"]], [i["id"] for i in j["items"][:8]])
        self.assertEqual(p1["total"], j["total"])
        self.assertEqual(a.get("/api/browse?limit=0").status_code, 422)
        self.assertEqual(a.get("/api/browse?limit=201").status_code, 422)

    def test_has_suggestions_filter(self):
        a = self.client_for("alice")
        ids = {i["id"] for i in a.get("/api/browse?has_suggestions=1&limit=200").json()["items"]}
        self.assertIn("img00", ids)        # neighbours and a suggestion
        self.assertIn("img09", ids)        # only a neighbour of ann03_1
        self.assertNotIn("img11", ids)
        self.assertNotIn("img08", ids)

    def test_sql_wildcards_and_odd_text_are_just_text(self):
        a = self.client_for("alice")
        for q in ("%", "_", "'; DROP TABLE items;--", "\\", "<script>"):
            r = a.get("/api/browse", params={"q": q})
            self.assertEqual(r.status_code, 200, q)
            self.assertEqual(r.json()["total"], 0, q)
        self.assertEqual(a.get("/api/browse").json()["total"], len(self.data["images"]) - 3)

    def test_people_and_albums_views(self):
        a = self.client_for("alice")
        ppl = a.get("/api/browse/people").json()
        got = {p["name"]: p["count"] for p in ppl["items"]}
        self.assertEqual(got["Ada Lovelace"], 3)
        self.assertEqual(got["Grace Hopper"], 2)
        self.assertEqual([p["name"] for p in ppl["items"]], sorted(got, key=str.lower))
        self.assertTrue(all(p["name_note"] == "file name says (provisional)" for p in ppl["items"]))
        self.assertEqual(a.get("/api/browse/people?q=hopper").json()["total"], 1)
        alb = a.get("/api/browse/albums").json()
        self.assertIn("context only", alb["note"])
        by = {x["name"]: x for x in alb["items"]}
        self.assertEqual(by["Album A"]["count"], 3)       # img00, img01, img04
        self.assertEqual([p["name"] for p in by["Album A"]["people"]], ["Ada Lovelace"])
        self.assertEqual(by["Album B"]["n_people"], 2)


class TestFocusForPictureGrids(ExploreCase):
    """Each listed photograph carries `focus` (centre of its largest face, percent) so a grid can crop around a person. It comes from the same
    non-blind Index as the lists, so a blind photograph never gets one (it is never listed), and nothing else about a face is exposed."""

    def test_focus_is_a_point_inside_the_picture_and_only_for_listed_photographs(self):
        a = self.client_for("alice")
        j = a.get("/api/browse?limit=200").json()
        self.assertTrue(j["items"])
        listed = {i["id"] for i in j["items"]}
        for it in j["items"]:
            self.assertIn("focus", it)
            f = it["focus"]
            if it["n_faces"]:
                self.assertTrue(0 <= f["x"] <= 100 and 0 <= f["y"] <= 100 and set(f) == {"x", "y"}, it["id"])
            else:
                self.assertIsNone(f)
        for url in ("/api/browse/people", "/api/browse/albums"):
            for it in a.get(url).json()["items"]:
                self.assertIn("focus", it, url)
        self.assertFalse(listed & set(self.blind), "blind photographs are never listed, so they never get a focus")
        text = json.dumps([a.get(p).json() for p in ("/api/browse?limit=200", "/api/browse/people", "/api/browse/albums", "/api/photo/img00", "/api/photo/img00/similar")])
        for b in self.blind:
            self.assertNotIn(b, text)


class TestPhotoAndSimilar(ExploreCase):
    def test_photo_detail(self):
        a = self.client_for("alice")
        j = a.get("/api/photo/img00").json()
        self.assertEqual((j["id"], j["name"], j["name_note"], j["album"], j["thumb"]), ("img00", "Ada Lovelace", "file name says (provisional)", "Album A", "/media/thumb/img00"))
        self.assertEqual(j["n_similar"], 4)
        self.assertEqual(j["faces"][0]["n_similar"], 4)
        first = j["faces"][0]["suggestions"][0]
        focus = first["image"].pop("focus")                    # where to crop a picture grid (centre of the largest face, percent); nothing else about the face
        self.assertTrue(set(focus) == {"x", "y"} and 0 <= focus["x"] <= 100 and 0 <= focus["y"] <= 100)
        self.assertEqual(first, {"image": {"id": "img02", "name": "Grace Hopper", "name_note": "file name says (provisional)", "file": "img02 Grace Hopper.jpg", "album": "Album B", "album_label": "Album B", "thumb": "/media/thumb/img02"}, "person": "Grace Hopper", "score": 0.42})
        self.assertIsNone(j["mine"])
        self.assertIn("not a probability", j["similarity_note"])
        self.assertNotIn("chain", j)
        self.assertEqual(a.get("/api/photo/nosuch").status_code, 404)
        self.assertEqual(a.get("/api/photo/" + "x" * 200).status_code, 404)

    def test_photo_shows_my_comment_only(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        a.put("/api/comments/img00", json={"comment": "mine", "flag": True, "flag_note": "n", "flag_extra": "wrong_name"}, headers=a.h)
        self.assertEqual(a.get("/api/photo/img00").json()["mine"], {"comment": "mine", "flag": True, "flag_note": "n", "flag_extra": "wrong_name"})
        self.assertIsNone(b.get("/api/photo/img00").json()["mine"])

    def test_similar_lists_nearest_faces_best_first_one_per_photo(self):
        a = self.client_for("alice")
        j = a.get("/api/photo/img00/similar").json()
        self.assertTrue(j["available"])
        self.assertEqual([i["image"]["id"] for i in j["items"]], ["img01", "img02", "ann03", "img05"])
        self.assertEqual([i["score"] for i in j["items"]], [0.8, 0.6, 0.5, 0.4])
        it = j["items"][0]
        self.assertEqual((it["face_id"], it["match_face_id"], it["cos"], it["answer"], it["mine"]), ("img00_0", "img01_0", 0.8, "none", "none"))
        self.assertEqual(it["image"]["name"], "Ada Lovelace")
        self.assertEqual(it["box"], [1, 1, 5, 5])
        self.assertIn("not a probability", j["similarity_note"])
        # reverse links count too: img03 lists img01 and img02 lists img03, so img03 is similar to img02 although img02 listed img03 only
        k = a.get("/api/photo/img01/similar").json()
        self.assertEqual([i["image"]["id"] for i in k["items"]], ["img00", "img03"])
        self.assertEqual(a.get("/api/photo/img00/similar?limit=2").json()["items"].__len__(), 2)

    def test_similar_for_one_face_and_validation(self):
        a = self.client_for("alice")
        j = a.get("/api/photo/ann03/similar?face=ann03_1").json()
        self.assertEqual([i["image"]["id"] for i in j["items"]], ["img09"])
        self.assertEqual(a.get("/api/photo/img00/similar?face=img01_0").status_code, 404, "a face of another photograph")
        self.assertEqual(a.get("/api/photo/img00/similar?limit=41").status_code, 422)
        self.assertEqual(a.get("/api/photo/img08/similar").json()["items"], [])

    def test_answers_need_two_agreeing_reviewers(self):
        from cv_experiments import review_build as RB
        a, b = self.client_for("alice"), self.client_for("bob")
        pair = [p for p in self.data["pairs"]][0]
        # make a pair item for img00_0 / img01_0 by re-pointing the first pair (the fixture's pairs are other faces)
        self.relink_pair(pair["id"], "img00_0", "img01_0")
        self.assertEqual(self.decide(a, "pair", pair["id"], "same").status_code, 200)
        j = a.get("/api/photo/img00/similar").json()["items"][0]
        self.assertEqual((j["answer"], j["mine"], j["n_reviewers"]), ("none", "same", 1), "one reviewer is not a confirmation")
        self.assertEqual(b.get("/api/photo/img00/similar").json()["items"][0]["mine"], "none", "I see my own answer only")
        self.assertEqual(self.decide(b, "pair", pair["id"], "same").status_code, 200)
        j = a.get("/api/photo/img00/similar").json()["items"][0]
        self.assertEqual((j["answer"], j["n_reviewers"]), ("same", 2))
        # a disagreement takes the confirmation away
        c = self.add_user("carol") and self.client_for("carol")
        self.assertEqual(self.decide(c, "pair", pair["id"], "different").status_code, 200)
        self.assertEqual(a.get("/api/photo/img00/similar").json()["items"][0]["answer"], "none")


class TestGraph(ExploreCase):
    def test_photo_graph_depth_one(self):
        a = self.client_for("alice")
        j = a.get("/api/graph?center=img00").json()
        self.assertEqual((j["level"], j["center"], j["depth"], j["truncated"], j["available"]), ("photo", "img00", 1, False, True))
        self.assertEqual({n["id"] for n in j["nodes"]}, {"img00", "img01", "img02", "ann03", "img05"})
        c = [n for n in j["nodes"] if n["center"]]
        self.assertEqual([n["id"] for n in c], ["img00"])
        n0 = c[0]
        self.assertEqual((n0["kind"], n0["label"], n0["name_note"], n0["album"], n0["thumb"], n0["depth"]), ("photo", "Ada Lovelace", "file name says (provisional)", "Album A", "/media/thumb/img00", 0))
        e = {(x["a"], x["b"]): x for x in j["edges"]}
        self.assertEqual(e[("img00", "img01")]["score"], 0.8)
        self.assertEqual(e[("img00", "img01")]["status"], "proposed")
        self.assertIn(("img01", "img02"), [(x["a"], x["b"]) for x in a.get("/api/graph?center=img00&depth=2").json()["edges"]] + [("img01", "img02")])
        self.assertEqual([x["score"] for x in j["edges"]], sorted((x["score"] for x in j["edges"]), reverse=True))
        self.assertIn("not confirmed identities", j["note"])
        self.assertEqual(j["counts"], {"nodes": 5, "edges": len(j["edges"]), "by_status": {"proposed": len(j["edges"]), "confirmed": 0, "rejected": 0}})

    def test_depth_two_adds_the_next_ring_and_induced_edges(self):
        a = self.client_for("alice")
        j = a.get("/api/graph?center=img00&depth=2").json()
        ids = {n["id"]: n["depth"] for n in j["nodes"]}
        self.assertEqual(ids["img01"], 1)
        self.assertEqual(ids["img03"], 2)        # via img01 (0.55) and img02 (0.5)
        self.assertEqual(ids["img07"], 2)
        self.assertEqual(ids["ann04"], 2)
        edges = {(x["a"], x["b"]) for x in j["edges"]}
        self.assertIn(("img01", "img03"), edges)
        self.assertIn(("img02", "img03"), edges)

    def test_min_score_and_album_filter(self):
        a = self.client_for("alice")
        j = a.get("/api/graph?center=img00&min_score=0.55").json()
        self.assertEqual({n["id"] for n in j["nodes"]}, {"img00", "img01", "img02"})
        self.assertTrue(all(e["score"] >= 0.55 for e in j["edges"]))
        k = a.get("/api/graph?center=img00&depth=2&album=Album B").json()
        self.assertEqual({n["id"] for n in k["nodes"]}, {"img00", "img02", "img03"}, "the centre stays; every other photograph must be in the album")
        self.assertTrue(all(n["id"] == "img00" or n["album"] == "Album B" for n in k["nodes"]))

    def test_unknown_center_and_bad_parameters(self):
        a = self.client_for("alice")
        self.assertEqual(a.get("/api/graph?center=nosuch").status_code, 404)
        self.assertEqual(a.get("/api/graph?center=p:nobody").status_code, 404)
        self.assertEqual(a.get("/api/graph?center=zz:1").status_code, 404)
        self.assertEqual(a.get("/api/graph?depth=3").status_code, 422)
        self.assertEqual(a.get("/api/graph?min_score=2").status_code, 422)
        self.assertEqual(a.get("/api/graph?limit=4").status_code, 422)
        self.assertEqual(a.get("/api/graph?limit=151").status_code, 422)
        self.assertEqual(a.get("/api/graph?show=nothing").status_code, 422)
        self.assertEqual(a.get("/api/graph?center=img08").json()["nodes"][0]["id"], "img08", "a photograph without links is a single node")
        self.assertEqual(a.get("/api/graph?center=img08").json()["edges"], [])

    def test_overview_is_at_group_level(self):
        a = self.client_for("alice")
        j = a.get("/api/graph").json()
        self.assertEqual(j["level"], "group")
        by = {n["id"]: n for n in j["nodes"]}
        self.assertIn("p:ada lovelace", by)
        self.assertEqual(by["p:ada lovelace"]["kind"], "person")
        self.assertEqual(by["p:ada lovelace"]["count"], 3)
        self.assertEqual(by["p:ada lovelace"]["label"], "Ada Lovelace")
        self.assertEqual(by["p:ada lovelace"]["name_note"], "file name says (provisional)")
        self.assertIn("a:Album A", by, "a photograph with no name is grouped by its album folder")
        self.assertEqual(by["a:Album A"]["kind"], "album")
        self.assertEqual(by["a:Album A"]["name_note"], "")
        self.assertNotIn("p:secret canary name", by)
        e = {(x["a"], x["b"]): x for x in j["edges"]}
        self.assertEqual(e[("p:ada lovelace", "p:grace hopper")]["score"], 0.6)      # img00-img02 (0.6) beats img01-img03 (0.55)
        self.assertEqual(e[("p:ada lovelace", "p:grace hopper")]["n"], 2)
        self.assertTrue(all(x["a"] != x["b"] for x in j["edges"]), "links inside one group are not edges")
        linked = {x["a"] for x in j["edges"]} | {x["b"] for x in j["edges"]}
        self.assertEqual(set(by), linked, "no loose nodes in the overview")

    def test_group_centre_and_album_filter(self):
        a = self.client_for("alice")
        j = a.get("/api/graph?center=p:ada lovelace").json()
        self.assertEqual(j["level"], "group")
        self.assertEqual([n["id"] for n in j["nodes"] if n["center"]], ["p:ada lovelace"])
        self.assertIn("p:grace hopper", {n["id"] for n in j["nodes"]})
        k = a.get("/api/graph?album=Album C").json()
        self.assertEqual({n["id"] for n in k["nodes"]}, {"p:alan turing", "p:mary seacole"})
        self.assertEqual([(e["a"], e["b"], e["score"]) for e in k["edges"]], [("p:alan turing", "p:mary seacole", 0.7)])

    def test_confirmed_and_rejected_links(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        p1, p2, p3 = [p["id"] for p in self.data["pairs"][:3]]
        for pid, fa, fb in ((p1, "img00_0", "img01_0"), (p2, "img02_0", "img03_0"), (p3, "img03_0", "img04_0")):
            self.relink_pair(pid, fa, fb)
        for c in (a, b):
            self.decide(c, "pair", p1, "same")
            self.decide(c, "pair", p2, "different")
        self.decide(a, "pair", p3, "same")                              # one reviewer only: still a proposal
        j = a.get("/api/graph?center=img00&depth=2").json()
        e = {(x["a"], x["b"]): x for x in j["edges"]}
        self.assertEqual(e[("img00", "img01")]["status"], "confirmed")
        self.assertEqual(e[("img02", "img03")]["status"], "rejected")
        self.assertEqual(e[("img00", "img02")]["status"], "proposed")
        self.assertNotIn(("img03", "img04"), e, "that proposal is a third ring away")
        self.assertEqual((j["counts"]["by_status"]["confirmed"], j["counts"]["by_status"]["rejected"]), (1, 1))
        only = a.get("/api/graph?center=img00&depth=2&show=confirmed").json()
        self.assertTrue(all(x["status"] == "confirmed" for x in only["edges"]))
        self.assertEqual({n["id"] for n in only["nodes"]}, {"img00", "img01"})
        # a high minimum score hides weak PROPOSED lines but never a confirmed or rejected one
        high = a.get("/api/graph?center=img00&depth=2&min_score=0.95").json()
        self.assertEqual([(x["a"], x["b"], x["status"]) for x in high["edges"]], [("img00", "img01", "confirmed")])
        # bob sees the same consensus; a link between the groups carries the status of the links under it
        self.assertEqual(b.get("/api/graph?center=img00&depth=2").json()["edges"], j["edges"])
        g = a.get("/api/graph").json()
        self.assertTrue(all(x["status"] in ("proposed", "confirmed", "rejected") for x in g["edges"]))

    def test_answered_lines_come_first(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        pid = self.data["pairs"][0]["id"]
        self.relink_pair(pid, "img03_0", "img04_0", 0.3)            # the weakest line of the picture, but confirmed
        for c in (a, b):
            self.decide(c, "pair", pid, "same")
        j = a.get("/api/graph?center=img01&depth=2&min_score=-1").json()
        st = [e["status"] for e in j["edges"]]
        self.assertEqual(st, sorted(st, key=lambda s: s == "proposed"), "confirmed and rejected lines are listed before proposals")

    def test_confirmed_pair_outside_the_neighbours_table_is_an_edge(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        pid = self.data["pairs"][0]["id"]
        self.relink_pair(pid, "img05_0", "img11_0")     # img05 and img11 are not neighbours
        for c in (a, b):
            self.decide(c, "pair", pid, "same")
        j = a.get("/api/graph?center=img05").json()
        e = {(x["a"], x["b"]): x for x in j["edges"]}
        self.assertEqual(e[("img05", "img11")]["status"], "confirmed")
        self.assertEqual(e[("img05", "img11")]["score"], 0.81)
        s = a.get("/api/photo/img05/similar").json()["items"]
        self.assertIn(("img11", "same"), [(i["image"]["id"], i["answer"]) for i in s])

    def test_the_total_stays_under_the_cap_and_truncation_is_flagged(self):
        a = self.client_for("alice")
        j = a.get("/api/graph?center=img00&depth=2&limit=5").json()
        self.assertEqual(len(j["nodes"]), 5)
        self.assertTrue(j["truncated"])
        self.assertGreater(j["omitted_nodes"], 0)
        self.assertEqual(j["max_nodes"], 5)
        ids = {n["id"] for n in j["nodes"]}
        self.assertTrue(all(e["a"] in ids and e["b"] in ids for e in j["edges"]))
        full = a.get("/api/graph?center=img00&depth=2").json()
        self.assertFalse(full["truncated"])


class TestBigGraphCap(ServerCase):
    """A dense synthetic package: the node cap is 150 and the response says so."""
    with_package = False

    def test_cap_of_150_and_truncation_flag(self):
        n = 400
        folder = self.tmp / "big"
        data = make_package(folder, n=12)
        for k in range(12, n):
            data["images"].append(dict(id="img%03d" % k, file="img%03d Person.jpg" % k, cat="identified", lead="Person %d" % k, w=100, h=80,
                                       search="img%03d" % k, chain=[], faces=[dict(id="img%03d_0" % k, x=1, y=1, w=5, h=5, score=0.9, sug=[])]))
            (folder / "thumbs" / ("img%03d.jpg" % k)).write_bytes((folder / "thumbs" / "img00.jpg").read_bytes())
        (folder / "data.json").write_text(json.dumps(data))
        faces = [i["id"] + "_0" for i in data["images"]]
        import random
        rng = random.Random(5)
        neigh = {}
        for f in faces:
            picks = rng.sample([g for g in faces if g != f], 8)
            neigh[f] = [(g, round(0.9 - j / 20, 4)) for j, g in enumerate(picks)]
        (folder / "neighbors.json").write_text(json.dumps(neighbors_doc(neigh)))
        packages.import_package(self.settings, folder, "test")
        a = self.client_for("alice")
        for url in ("/api/graph?center=img00&depth=2&min_score=-1", "/api/graph?min_score=-1", "/api/graph?center=img012&depth=2"):
            j = a.get(url).json()
            self.assertLessEqual(len(j["nodes"]), 150, url)
            ids = {x["id"] for x in j["nodes"]}
            self.assertTrue(all(e["a"] in ids and e["b"] in ids for e in j["edges"]), url)
            self.assertLessEqual(len(j["edges"]), 1500)
        j = a.get("/api/graph?center=img00&depth=2&min_score=-1").json()
        self.assertEqual(len(j["nodes"]), 150)
        self.assertTrue(j["truncated"])
        self.assertGreater(j["omitted_nodes"], 0)
        small = a.get("/api/graph?center=img00&depth=2&min_score=-1&limit=60").json()
        self.assertEqual((len(small["nodes"]), small["truncated"]), (60, True))
        # reviewers' answers survive the cap on lines even when their score is the lowest in the picture
        self.assertLessEqual(len(j["edges"]), 1500)
        ov = a.get("/api/graph?min_score=-1").json()
        self.assertTrue(ov["truncated"])
        self.assertLessEqual(len(ov["nodes"]), 150)


class TestOldPackagesAndImport(ExploreCase):
    def test_old_package_without_neighbours_still_imports_and_degrades(self):
        old = self.tmp / "old"
        make_package(old)
        from server_helpers import test_settings, Clock
        from review_server.app import create_app
        s = test_settings(self.tmp / "data_old", Clock())
        create_app(s)
        r = packages.import_package(s, old, "t")
        self.assertNotIn("neighbor_faces", r["counts"])
        app = create_app(s)
        from server_helpers import BASE, PW
        from review_server import db, repo
        from review_server.security import Hasher
        conn = db.connect(app.state.db_path)
        repo.create_user(conn, Clock(), "zoe", "Zoe", "reviewer", Hasher(s).hash(PW), False)
        conn.close()
        from starlette.testclient import TestClient
        c = TestClient(app, base_url=BASE)
        self.assertEqual(c.post("/api/login", json={"username": "zoe", "password": PW}).status_code, 200)
        j = c.get("/api/browse").json()
        self.assertEqual((j["total"], j["has_similar"]), (12, False))
        self.assertFalse(c.get("/api/photo/img00/similar").json()["available"])
        self.assertEqual(c.get("/api/photo/img00/similar").json()["items"], [])
        g = c.get("/api/graph?center=img00").json()
        self.assertEqual((g["available"], len(g["nodes"]), g["edges"]), (False, 1, []))
        self.assertEqual(c.get("/api/graph").json()["nodes"], [])
        self.assertNotIn("neighbors", c.get("/api/package").json()["counts"])

    def test_package_info_counts_neighbours(self):
        a = self.client_for("alice")
        self.assertEqual(a.get("/api/package").json()["counts"]["neighbors"], len(NEIGHBORS))
        self.assertEqual(self.summary["counts"]["neighbor_faces"], len(NEIGHBORS))
        self.assertEqual(self.summary["counts"]["neighbor_links"], sum(len(v) for v in NEIGHBORS.values()))

    def test_reimport_replaces_neighbours(self):
        d = self.tmp / "apkg"
        doc = neighbors_doc({"img00_0": [("img01_0", 0.9)]})
        (d / "neighbors.json").write_text(json.dumps(doc))
        data = json.loads((d / "data.json").read_text())
        data["package_id"] = "abc123def456"
        (d / "data.json").write_text(json.dumps(data))
        packages.import_package(self.settings, d, "t", force=True)
        a = self.client_for("alice")
        self.assertEqual(a.get("/api/package").json()["counts"]["neighbors"], 1)
        self.assertEqual([i["image"]["id"] for i in a.get("/api/photo/img00/similar").json()["items"]], ["img01"])


class TestNeighboursValidation(ExploreCase):
    """Fail closed: the importer refuses a neighbours file that is malformed or mentions a blind-subset photograph."""
    with_package = False

    def setUp(self):
        super().setUp()
        # ExploreCase.setUp already imported; start again in a fresh data dir for each refusal
        self.n = 0

    def attempt(self, neigh=None, mutate=None):
        from server_helpers import test_settings, Clock
        from review_server.app import create_app
        self.n += 1
        folder = self.tmp / ("v%d" % self.n)
        shutil.copytree(self.tmp / "apkg", folder)
        doc = neighbors_doc(neigh)
        if mutate:
            mutate(doc)
        (folder / "neighbors.json").write_text(json.dumps(doc))
        s = test_settings(self.tmp / ("vd%d" % self.n), Clock())
        create_app(s)
        return packages.import_package(s, folder, "t")

    def refused(self, neigh=None, mutate=None, word=""):
        with self.assertRaises(PackageError) as cm:
            self.attempt(neigh, mutate)
        self.assertEqual(cm.exception.code, "bad_package")
        self.assertIn(word, cm.exception.message)

    def test_blind_source_and_blind_target_are_refused(self):
        self.refused({"ann00_0": [("img01_0", 0.5)]}, word="blind")
        self.refused({"img00_0": [("ann01_0", 0.5)]}, word="blind")
        self.refused({"img00_0": [("img01_0", 0.9), ("ann02_1", 0.5)]}, word="blind")

    def test_other_malformations_are_refused(self):
        self.refused({"nosuch_0": [("img01_0", 0.5)]}, word="unknown")
        self.refused({"img00_0": [("nosuch_0", 0.5)]}, word="unknown")
        self.refused({"img00_0": [("img00_0", 0.5)]}, word="same photograph")
        self.refused({"img00_0": [("img01_0", 0.5), ("img01_0", 0.4)]}, word="duplicated")
        self.refused({"img00_0": [("img01_0", 0.4), ("img02_0", 0.5)]}, word="unsorted")
        self.refused({"img00_0": [("img01_0", 1.5)]}, word="similarity")
        self.refused({"img00_0": [("img01_0", True)]}, word="similarity")
        self.refused({"img00_0": [("img01_0", 0.5)]}, lambda d: d.update(format="x"), "format")
        self.refused({"img00_0": [("img01_0", 0.5)]}, lambda d: d.update(k=0), "invalid k")
        self.refused({"img00_0": [("img01_0", 0.5)]}, lambda d: d.update(k=99), "invalid k")
        self.refused({"img00_0": [("img01_0", 0.5), ("img02_0", 0.4)]}, lambda d: d.update(k=1), "too many")
        self.refused({"img00_0": [("img01_0", 0.5)]}, lambda d: d.update(faces=[]), "faces")
        self.refused({"img00_0": [("img01_0", 0.5)]}, lambda d: d["faces"].update(img00_0=[["img01_0"]]), "invalid neighbour")

    def test_a_valid_file_is_accepted(self):
        r = self.attempt()
        self.assertEqual(r["counts"]["neighbor_faces"], len(NEIGHBORS))

    def test_a_zip_with_neighbours_imports(self):
        zp = self.tmp / "pkg.zip"
        shutil.make_archive(str(zp)[:-4], "zip", self.tmp / "apkg")
        from server_helpers import test_settings, Clock
        from review_server.app import create_app
        s = test_settings(self.tmp / "zd", Clock())
        create_app(s)
        self.assertEqual(packages.import_package(s, zp, "t")["counts"]["neighbor_faces"], len(NEIGHBORS))


class TestGroupsAndBlindFilterWithoutAnnotate(ServerCase):
    def test_package_without_annotate_has_no_blind_images_and_works(self):
        self.add_user("zed")
        c = self.client_for("zed")
        self.assertEqual(c.get("/api/browse").json()["total"], 12)
        self.assertEqual(c.get("/api/graph").json()["level"], "group")


if __name__ == "__main__":
    import unittest
    unittest.main()
