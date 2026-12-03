"""'Looks like' suggestions, the second annotate set ('groups') and the suggestion log (task A5): import validation, authz, blind rule,
control secrecy, answer validation and storage, exports, scoring with the groups set. Synthetic data only."""
import contextlib
import csv
import importlib.util
import io
import json
from pathlib import Path

from annotate_helpers import AnnotateCase, WEAK_KEY, WEAK_SCORE, annotate_images, make_annotate_package
from cv_experiments import annotate
from review_server import packages
from server_helpers import ServerCase

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent
CONTROLS = ["ann04_0", "ann00_1", "grp00_1"]


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, script_path(name))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class SuggestCase(AnnotateCase):
    n_blind = 3
    n_plain = 3
    n_groups = 2
    suggest = {"controls": CONTROLS, "file_faces": {"ann05_0": "fiona file"}, "caption": {"ann05_1": "Cora Caption"}}

    def setUp(self):
        super().setUp()
        self.alice = self.client_for("alice")
        self.bob = self.client_for("bob")

    def sug(self, client, iid):
        r = client.get("/api/annotate/images/%s?mode=assisted" % iid)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["image"]["suggestions"], r.json()

    def answer(self, client, iid, face_idx, action, base="", **kw):
        faces = [self.model(iid, j) for j in range(2)]
        faces[face_idx] = dict(faces[face_idx], suggest=dict(action=action, **kw))
        return self.put(client, iid, "assisted", faces, base=base)

    def unlock_blind(self, client, iid):
        r = self.put(client, iid, "blind", [self.manual(iid, 1, [41, 42, 80, 80])], "done")
        self.assertEqual(r.status_code, 200, r.text)
        r = client.post("/api/annotate/images/%s/unlock" % iid, json={}, headers=client.h)
        self.assertEqual(r.status_code, 200, r.text)


class TestImport(SuggestCase):
    def test_counts_tables_and_sets(self):
        c = self.conn()
        try:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM annotate_suggest").fetchone()[0], 16)  # 8 images x 2 faces
            self.assertEqual(c.execute("SELECT COUNT(*) FROM annotate_suggest WHERE control=1").fetchone()[0], 3)
            self.assertEqual({r[0]: r[1] for r in c.execute("SELECT set_name, COUNT(*) FROM annotate_images GROUP BY set_name")}, {"pilot": 6, "groups": 2})
            m = c.execute("SELECT groups_fingerprint, detections_fingerprint FROM annotate_meta").fetchone()
            self.assertTrue(m[0] and m[0] != m[1])
        finally:
            c.close()

    def _import(self, name, mutate, code="bad_package"):
        import tempfile
        d = Path(tempfile.mkdtemp(dir=self.tmp))
        make_annotate_package(d / "p", annotate_images(3, 3, None, 2), section_mutator=mutate, package_id=name, suggest=self.suggest)
        with self.assertRaises(packages.PackageError) as cm:
            packages.import_package(self.settings, d / "p", "t", force=True)
        self.assertEqual(cm.exception.code, code)

    def test_refused_sections(self):
        self._import("bad000000001", lambda s: s["suggest"]["faces"].__setitem__("nope_0", {"c": [], "file": "", "caption_name": ""}))
        self._import("bad000000002", lambda s: s["suggest"]["faces"]["ann00_0"]["c"].append(dict(s["suggest"]["faces"]["ann00_0"]["c"][0], k="fiona file")))  # 4 candidates
        self._import("bad000000003", lambda s: s["suggest"]["faces"]["ann03_0"]["c"].__setitem__(0, {"k": "quentin sugg", "crop": "ann00_0", "s": 0.5}))  # crop of a blind image
        self._import("bad000000004", lambda s: s["suggest"]["controls"].append("ann01_0x"))
        self._import("bad000000005", lambda s: s["suggest"].__setitem__("score_bands", [0.5, 0.1]))
        self._import("bad000000006", lambda s: s["suggest"]["faces"]["ann03_0"]["c"][0].__setitem__("k", "not in people"))
        self._import("bad000000007", lambda s: s.__setitem__("groups_fingerprint", "0" * 64))
        self._import("bad000000008", lambda s: [i.update(blind=True) for i in s["images"] if i["id"] == "grp00"])  # a groups image cannot be blind
        self._import("bad000000009", lambda s: s["suggest"]["faces"]["ann03_0"].update(caption_name="x\x00y"))
        self._import("bad000000010", lambda s: [i.update(set="other") for i in s["images"][:1]])

    def test_missing_reference_crop_refused(self):
        import tempfile
        d = Path(tempfile.mkdtemp(dir=self.tmp))
        make_annotate_package(d / "p", annotate_images(3, 3, None, 2), package_id="miss00000001", suggest=self.suggest)
        (d / "p" / "crops" / "sup1_0.jpg").unlink()
        with self.assertRaises(packages.PackageError) as cm:
            packages.import_package(self.settings, d / "p", "t", force=True)
        self.assertIn("reference crop", cm.exception.message)

    def test_package_without_suggestions_still_imports(self):
        import tempfile
        d = Path(tempfile.mkdtemp(dir=self.tmp))
        make_annotate_package(d / "p", annotate_images(2, 2, None, 0), package_id="nosug0000001")
        r = packages.import_package(self.settings, d / "p", "t", force=True)
        self.assertNotIn("suggestions", r["counts"])
        c = self.client_for("alice")
        j = c.get("/api/annotate/images/ann02?mode=assisted").json()
        self.assertEqual(j["image"]["suggestions"], {})


class TestSets(SuggestCase):
    def test_lists_are_per_set_with_own_progress(self):
        j = self.alice.get("/api/annotate/images").json()
        self.assertEqual(j["set"], "pilot")
        self.assertEqual([i["id"] for i in j["images"]], self.blind + self.plain)
        self.assertEqual(j["sets"], [{"name": "pilot", "total": 6}, {"name": "groups", "total": 2}])
        g = self.alice.get("/api/annotate/images?set=groups").json()
        self.assertEqual([i["id"] for i in g["images"]], self.groups)
        self.assertEqual(g["progress"]["assisted"], {"total": 2, "done": 0, "skipped": 0})
        self.assertEqual(g["progress"]["blind"]["total"], 0)
        self.assertEqual(self.alice.get("/api/annotate/images?set=nope").status_code, 422)
        r = self.put(self.alice, "grp00", "assisted", [self.model("grp00", 0), self.model("grp00", 1)], "done")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.alice.get("/api/annotate/images?set=groups").json()["progress"]["assisted"]["done"], 1)
        self.assertEqual(self.alice.get("/api/annotate/images").json()["progress"]["assisted"]["done"], 0)  # the pilot's progress is untouched

    def test_groups_images_are_never_blind(self):
        r = self.put(self.alice, "grp00", "blind", [], "done")
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.alice.get("/api/annotate/images/grp00?mode=blind").status_code, 422)
        self.assertEqual(self.alice.get("/api/annotate/images/grp00").json()["mode"], "assisted")

    def test_exports_are_per_set(self):
        self.put(self.alice, "ann03", "assisted", [self.model("ann03", 0), self.model("ann03", 1)], "done")
        self.put(self.alice, "grp00", "assisted", [self.model("grp00", 0), self.model("grp00", 1)], "done")
        adm = self.client_for("admin1")
        pil = adm.get("/api/admin/annotate/export.csv?user=alice&mode=assisted").text
        grp = adm.get("/api/admin/annotate/export.csv?user=alice&mode=assisted&set=groups").text
        mp, rp = annotate.decode_csv(pil)
        mg, rg = annotate.decode_csv(grp)
        self.assertEqual({r["image_id"] for r in rp}, {"ann03"})
        self.assertEqual({r["image_id"] for r in rg}, {"grp00"})
        self.assertNotIn("set", mp)
        self.assertEqual(mg["set"], "groups")
        c = self.conn()
        try:
            gfp = c.execute("SELECT groups_fingerprint FROM annotate_meta").fetchone()[0]
        finally:
            c.close()
        self.assertEqual(mg["box_set_sha256"], gfp)
        self.assertEqual(mg["page_id"], annotate.page_id(self.groups))
        self.assertEqual(adm.get("/api/admin/annotate/export.csv?user=alice&mode=assisted&set=x").status_code, 422)
        self.assertEqual(self.alice.get("/api/admin/annotate/export.csv?user=alice&mode=assisted&set=groups").status_code, 403)
        pr = adm.get("/api/admin/annotate/progress").json()
        u = {x["username"]: x for x in pr["users"]}["alice"]
        self.assertEqual((pr["n_groups"], u["groups"]), (2, {"total": 2, "done": 1, "skipped": 0}))
        self.assertEqual(u["assisted"]["total"], 3)


class TestBlindRuleAndSecrecy(SuggestCase):
    def test_locked_blind_image_exposes_no_suggestion(self):
        b0 = self.blind[0]
        r = self.alice.get("/api/annotate/images/%s?mode=assisted" % b0)
        self.assertEqual(r.status_code, 403)
        self.assertNotIn("suggest", r.text.lower())
        for name in ("Quentin Suggested", "Rosa Candidate", "sup0_0", "Wanda"):
            self.assertNotIn(name, r.text)
        j = self.alice.get("/api/annotate/images/%s?mode=blind" % b0).json()
        self.assertEqual((j["image"]["faces"], j["image"]["suggestions"]), ([], {}))
        # saving answers for a locked blind image is refused (403), also with a forged suggest block
        faces = [dict(self.model(b0, 0), suggest=dict(action="accepted", accepted_key="quentin sugg", accepted_source="looks_like"))]
        r = self.put(self.alice, b0, "assisted", faces)
        self.assertEqual(r.status_code, 403)
        r = self.put(self.alice, b0, "blind", [dict(self.manual(b0, 1, [41, 42, 80, 80]), suggest=dict(action="skipped"))])
        self.assertEqual(r.status_code, 422)  # blind mode: no suggestions at all

    def test_unlock_delivers_them_for_that_user_only(self):
        b0 = self.blind[0]
        self.unlock_blind(self.alice, b0)
        s, _ = self.sug(self.alice, b0)
        self.assertEqual(sorted(s), [b0 + "_0", b0 + "_1"])
        self.assertEqual(self.bob.get("/api/annotate/images/%s?mode=assisted" % b0).status_code, 403)
        self.assertEqual(self.bob.get("/api/annotate/images/%s?mode=blind" % b0).json()["image"]["suggestions"], {})

    def test_no_other_response_carries_suggestion_data_of_a_locked_blind_image(self):
        """List, browse (list + every detail), comments, progress, tasks: no suggestion names, crop ids or blind-face ids."""
        needles = ["Quentin Suggested", "Rosa Candidate", "Sven Thirdman", "Wanda Weakling", "Fiona Filename", "Cora Caption", "sup0_0", "sup3_0"]
        bodies = [self.alice.get("/api/annotate/images").text, self.alice.get("/api/annotate/images?set=groups").text, self.alice.get("/api/package").text,
                  self.alice.get("/api/progress").text, self.alice.get("/api/comments").text, self.alice.get("/api/annotate/policy.json").text]
        lst = self.alice.get("/api/browse/images?limit=200").json()
        bodies.append(json.dumps(lst))
        for it in lst["items"]:
            bodies.append(self.alice.get("/api/browse/images/" + (it.get("id") or it.get("image_id"))).text)
        for task in ("pair", "label", "dup", "alias"):
            q = self.alice.get("/api/tasks/%s/queue" % task).json()
            bodies.append(json.dumps(q))
        for body in bodies:
            for n in needles:
                self.assertNotIn(n, body, n)
        # and for blind images no body names the blind images' face ids except their own (locked) entries
        for body in bodies[1:]:
            for b in self.blind:
                self.assertNotIn(b + "_0", body)

    def test_reviewer_never_sees_scores_flags_or_bands(self):
        faces = [self.model("ann04", 0), self.model("ann04", 1)]
        r = self.put(self.alice, "ann04", "assisted", faces)
        _, full = self.sug(self.alice, "ann04")
        texts = [json.dumps(full), self.alice.get("/api/annotate/images").text, json.dumps(r.json())]
        ctl = full["image"]["suggestions"]["ann04_0"]
        self.assertEqual([c["name"] for c in ctl["candidates"]], ["Wanda Weakling", "Rosa Candidate", "Sven Thirdman"])  # the weak one is first
        for face in full["image"]["suggestions"].values():
            self.assertEqual(sorted(face), ["candidates", "caption", "caption_name", "filename"])
            for c in face["candidates"]:
                self.assertEqual(sorted(c), ["crop", "key", "name"])
        for t in texts:
            for w in ("control", "top_score", "score_band", "-0.0517", "0.61", "0.52", "0.43"):
                self.assertNotIn(w, t.replace('"score": 0.9', "").replace('"score": 0.8', ""), w)
        # controls are indistinguishable by shape from non-controls
        plain = full["image"]["suggestions"]["ann04_1"]
        self.assertEqual(sorted(ctl), sorted(plain))
        # a client cannot send a control flag or a score
        bad = [dict(self.model("ann04", 0), suggest=dict(action="skipped", control=1)), self.model("ann04", 1)]
        self.assertEqual(self.put(self.alice, "ann04", "assisted", bad).status_code, 422)

    def test_group_images_suggestions_follow_the_same_rule(self):
        s, _ = self.sug(self.alice, "grp00")
        self.assertEqual(sorted(s), ["grp00_0", "grp00_1"])
        self.assertEqual(self.client_for("admin1").get("/api/annotate/images/grp00?mode=assisted").status_code, 200)
        self.assertEqual(self.new_client().get("/api/annotate/images/grp00?mode=assisted").status_code, 401)


class TestAnswers(SuggestCase):
    def test_payload_shape_filename_and_caption(self):
        s, _ = self.sug(self.alice, "ann05")
        self.assertEqual(s["ann05_0"]["filename"], {"key": "fiona file", "name": "Fiona Filename"})
        self.assertEqual(s["ann05_0"]["caption_name"], "")
        self.assertIsNone(s["ann05_1"]["filename"])
        self.assertEqual(s["ann05_1"]["caption_name"], "Cora Caption")
        self.assertEqual(s["ann05_1"]["caption"], {"url": "/media/caption/ann05_cap1", "link": "linked"})   # a typed name always comes with its crop
        self.assertIsNone(s["ann05_0"]["caption"])
        self.assertEqual([c["key"] for c in s["ann05_0"]["candidates"]], ["quentin sugg", "rosa cand", "sven third"])
        self.assertEqual(s["ann05_0"]["candidates"][0]["crop"], "sup0_0")
        # the crop is served as a normal media file to signed-in users only
        self.assertEqual(self.alice.get("/media/crop/sup0_0").status_code, 200)
        self.assertEqual(self.new_client().get("/media/crop/sup0_0").status_code, 401)

    def test_every_action_is_stored_and_returned(self):
        iid = "ann05"
        cases = [(0, "accepted", dict(accepted_key="quentin sugg", accepted_source="looks_like")),
                 (1, "accepted", dict(accepted_key="", accepted_source="caption"))]
        faces = [dict(self.model(iid, 0), person_name="Quentin Suggested", suggest=dict(action="accepted", accepted_key="quentin sugg", accepted_source="looks_like")),
                 dict(self.model(iid, 1), person_name="Cora Caption", suggest=dict(action="accepted", accepted_source="caption"))]
        r = self.put(self.alice, iid, "assisted", faces)
        self.assertEqual(r.status_code, 200, r.text)
        rec = r.json()["record"]
        self.assertEqual([f["suggest"]["accepted_source"] for f in rec["faces"]], ["looks_like", "caption"])
        # filename source, typed, rejected_all and skipped on later saves
        base = rec["updated_at"]
        faces = [dict(self.model(iid, 0), suggest=dict(action="accepted", accepted_key="fiona file", accepted_source="filename")),
                 dict(self.model(iid, 1), person_name="Someone Typed", suggest=dict(action="typed", typed_name="  Someone Typed "))]
        rec = self.put(self.alice, iid, "assisted", faces, base=base).json()["record"]
        self.assertEqual(rec["faces"][1]["suggest"], {"action": "typed", "accepted_key": "", "accepted_source": "", "typed_name": "Someone Typed"})
        base = rec["updated_at"]
        for act in ("rejected_all", "skipped"):
            faces = [dict(self.model(iid, 0), suggest=dict(action=act)), self.model(iid, 1)]
            rec = self.put(self.alice, iid, "assisted", faces, base=base).json()["record"]
            base = rec["updated_at"]
            self.assertEqual(rec["faces"][0]["suggest"]["action"], act)
            self.assertIsNone(rec["faces"][1]["suggest"])
        # GET returns the user's own answers; another user sees none
        got = self.alice.get("/api/annotate/images/%s?mode=assisted" % iid).json()["record"]
        self.assertEqual(got["faces"][0]["suggest"]["action"], "skipped")
        self.assertIsNone((self.bob.get("/api/annotate/images/%s?mode=assisted" % iid).json()["record"]))

    def test_invalid_answers_refused(self):
        iid = "ann04"

        def attempt(suggest, face=0, source="model"):
            f = self.model(iid, face) if source == "model" else self.manual(iid, 1, [10, 10, 40, 40])
            faces = [dict(f, suggest=suggest)] + ([self.model(iid, 1)] if source == "model" and face == 0 else [self.model(iid, 0)] if source == "model" else [])
            return self.put(self.alice, iid, "assisted", faces).status_code
        self.assertEqual(attempt(dict(action="accepted", accepted_key="wanda weak", accepted_source="looks_like")), 200)   # offered (it is the control candidate)
        self.assertEqual(attempt(dict(action="accepted", accepted_key="fiona file", accepted_source="looks_like")), 422)    # not offered as looks-like
        self.assertEqual(attempt(dict(action="accepted", accepted_key="fiona file", accepted_source="filename")), 422)       # no filename for this face
        self.assertEqual(attempt(dict(action="accepted", accepted_source="caption")), 422)                                   # no caption
        self.assertEqual(attempt(dict(action="accepted", accepted_key="rosa cand", accepted_source="looks_like", typed_name="x")), 422)
        self.assertEqual(attempt(dict(action="accepted", accepted_key="rosa cand")), 422)                                    # source missing
        self.assertEqual(attempt(dict(action="typed")), 422)
        self.assertEqual(attempt(dict(action="typed", typed_name="a\nb")), 422)
        self.assertEqual(attempt(dict(action="typed", typed_name="x", accepted_key="rosa cand")), 422)
        self.assertEqual(attempt(dict(action="skipped", typed_name="x")), 422)
        self.assertEqual(attempt(dict(action="bogus")), 422)
        self.assertEqual(attempt(dict(action="skipped"), source="manual"), 422)                                              # manual boxes have no suggestions
        self.assertEqual(attempt(dict(action="typed", typed_name="x" * 201)), 422)

    def test_retry_is_idempotent_and_conflicts_still_work(self):
        faces = [dict(self.model("ann04", 0), suggest=dict(action="skipped")), self.model("ann04", 1)]
        r1 = self.put(self.alice, "ann04", "assisted", faces)
        self.assertEqual((r1.status_code, r1.json()["changed"]), (200, True))
        r2 = self.put(self.alice, "ann04", "assisted", faces)  # lost-response retry with the stale base
        self.assertEqual((r2.status_code, r2.json()["changed"]), (200, False))
        faces2 = [dict(self.model("ann04", 0), suggest=dict(action="rejected_all")), self.model("ann04", 1)]
        r3 = self.put(self.alice, "ann04", "assisted", faces2)  # same stale base, different content -> conflict
        self.assertEqual(r3.status_code, 409)
        self.assertEqual(r3.json()["current"]["faces"][0]["suggest"]["action"], "skipped")

    def test_answers_removed_when_the_face_is_saved_without_one(self):
        faces = [dict(self.model("ann04", 0), suggest=dict(action="skipped")), self.model("ann04", 1)]
        rec = self.put(self.alice, "ann04", "assisted", faces).json()["record"]
        self.put(self.alice, "ann04", "assisted", [self.model("ann04", 0), self.model("ann04", 1)], base=rec["updated_at"])
        c = self.conn()
        try:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM annotation_suggest").fetchone()[0], 0)
        finally:
            c.close()


class TestControlsAndExports(SuggestCase):
    def setUp(self):
        super().setUp()
        # alice: control face accepted (rubber-stamp), a normal face accepted, one rejected_all, one typed, one skipped
        self.save(self.alice, "ann04", [dict(self.model("ann04", 0), suggest=dict(action="accepted", accepted_key="wanda weak", accepted_source="looks_like")),
                                        dict(self.model("ann04", 1), suggest=dict(action="accepted", accepted_key="rosa cand", accepted_source="looks_like"))])
        self.save(self.alice, "ann03", [dict(self.model("ann03", 0), suggest=dict(action="rejected_all")),
                                        dict(self.model("ann03", 1), suggest=dict(action="typed", typed_name="Typed =Name"))])
        self.save(self.bob, "grp00", [dict(self.model("grp00", 0), suggest=dict(action="accepted", accepted_key="quentin sugg", accepted_source="looks_like")),
                                      dict(self.model("grp00", 1), suggest=dict(action="skipped"))])
        self.adm = self.client_for("admin1")

    def save(self, client, iid, faces):
        r = self.put(client, iid, "assisted", faces)
        self.assertEqual(r.status_code, 200, r.text)

    def test_server_stores_control_flag_scores_and_shown_keys(self):
        c = self.conn()
        try:
            rows = {r["face_id"]: r for r in c.execute("SELECT * FROM annotation_suggest")}
        finally:
            c.close()
        self.assertEqual(sorted(rows), ["ann03_0", "ann03_1", "ann04_0", "ann04_1", "grp00_0", "grp00_1"])
        self.assertEqual((rows["ann04_0"]["control"], rows["ann04_1"]["control"], rows["grp00_1"]["control"]), (1, 0, 1))
        self.assertEqual(json.loads(rows["ann04_0"]["shown_json"]), [WEAK_KEY, "rosa cand", "sven third"])  # ordered keys that were shown
        self.assertEqual(rows["ann04_0"]["top_score"], WEAK_SCORE)
        self.assertEqual(rows["ann04_1"]["top_score"], 0.61)

    def test_suggestion_export_schema_and_bands(self):
        r = self.adm.get("/api/admin/annotate/suggestions.csv")
        self.assertEqual(r.status_code, 200)
        meta, body = annotate.split_header(r.text)
        self.assertEqual((meta["kind"], meta["score_bands"]), ("suggestions", "0.2,0.3,0.4,0.6"))
        rows = list(csv.DictReader(io.StringIO(body, newline="")))
        self.assertEqual(list(rows[0].keys()), ["reviewer", "set", "image_id", "face_id", "suggested_keys", "filename_key", "caption_name", "accepted_key",
                                                "accepted_source", "typed_name", "action", "control", "top_score", "score_band", "updated_at",
                                                "caption_crop", "caption_link", "caption_class"])
        by = {(x["reviewer"], x["face_id"]): x for x in rows}
        self.assertEqual(len(rows), 6)
        a = by[("alice", "ann04_0")]
        self.assertEqual((a["suggested_keys"], a["accepted_key"], a["action"], a["control"], a["score_band"], a["top_score"]),
                         ("wanda weak|rosa cand|sven third", "wanda weak", "accepted", "1", "<0.20", "-0.0517"))
        b = by[("alice", "ann04_1")]
        self.assertEqual((b["control"], b["score_band"], b["accepted_source"]), ("0", ">=0.60", "looks_like"))
        self.assertEqual(by[("alice", "ann03_1")]["typed_name"], "Typed =Name")
        self.assertEqual((by[("bob", "grp00_0")]["set"], by[("bob", "grp00_1")]["control"]), ("groups", "1"))
        # the Excel-safe variant quotes the formula-looking name, and the scorer script removes the quote again
        safe = self.adm.get("/api/admin/annotate/suggestions.csv?safe=1").text
        self.assertIn("# excel_safe=1", safe)
        SS = load_script("score_suggestions")
        _, rs = SS.read_log(self._write("safe.csv", safe))
        self.assertEqual({x["typed_name"] for x in rs if x["action"] == "typed"}, {"Typed =Name"})

    def _write(self, name, text):
        p = self.tmp / name
        p.write_text(text, encoding="utf-8")
        return p

    def test_admin_only(self):
        self.assertEqual(self.alice.get("/api/admin/annotate/suggestions.csv").status_code, 403)
        self.assertEqual(self.new_client().get("/api/admin/annotate/suggestions.csv").status_code, 401)
        self.assertEqual(self.adm.get("/api/admin/annotate/suggestions.csv?package_id=nopenope1").status_code, 404)

    def test_combined_export_has_the_suggestion_columns(self):
        t = self.adm.get("/api/admin/annotate/export-combined.csv").text
        meta, body = annotate.split_header(t)
        rows = list(csv.DictReader(io.StringIO(body, newline="")))
        by = {(r["reviewer"], r["face_id"]): r for r in rows}
        r = by[("alice", "ann04_0")]
        self.assertEqual((r["suggested_keys"], r["accepted_key"], r["action"], r["control"], r["set"], r["mode"]), ("wanda weak|rosa cand|sven third", "wanda weak", "accepted", "1", "pilot", "assisted"))
        self.assertEqual(by[("bob", "grp00_0")]["set"], "groups")
        self.assertIn("groups_box_set_sha256", meta)

    def test_scoring_script_numbers(self):
        SS = load_script("score_suggestions")
        p = self._write("log.csv", self.adm.get("/api/admin/annotate/suggestions.csv").text)
        s = SS.summarise(SS.read_log(p)[1])
        # answered 6: accepted ann04_0 (control), ann04_1, grp00_0; rejected ann03_0; typed ann03_1; skipped grp00_1 (control)
        self.assertEqual((s["answered"], s["accepted"]), (6, 3))
        self.assertEqual(s["controls"], {"n": 2, "accepted": 1, "skipped": 1})
        self.assertEqual(s["non_controls"], {"n": 4, "accepted": 2, "skipped": 0})
        self.assertEqual(s["bands"]["<0.20"], {"n": 0, "accepted": 0, "controls": 2, "controls_accepted": 1})
        self.assertEqual(s["bands"][">=0.60"], {"n": 4, "accepted": 2, "controls": 0, "controls_accepted": 0})
        self.assertEqual(s["sources"], {"looks_like": 3})
        out = self.tmp / "rep.md"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            SS.main([str(p), "--out", str(out)])
        text = out.read_text()
        self.assertIn("Controls (rubber-stamp rate; the top suggestion was deliberately weak): 1/2 = 50.0%", text)
        self.assertIn("Suggestion acceptance rate (accepted / all answered): 3/6 = 50.0%", text)
        self.assertTrue(Path(str(out) + ".config.json").is_file())
        for secret in ("alice", "bob", "Typed"):
            self.assertNotIn(secret, text)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(SS.main([str(p), "--set", "groups"])["answered"], 2)


class TestGroupsExcludedFromTheBaseline(SuggestCase):
    """Annotations of both sets exported, scored by scripts/analysis/score_annotations.py: the groups set is reported separately and the
    baseline numbers come from the pilot images only (also when a groups image sneaks into a pilot CSV)."""

    def setUp(self):
        super().setUp()
        for iid in ("ann03", "grp00"):
            r = self.put(self.alice, iid, "assisted", [self.model(iid, 0), self.model(iid, 1)], "done")
            self.assertEqual(r.status_code, 200, r.text)
        # grp01: first box accepted, second rejected; an extra face the model missed
        r = self.put(self.alice, "grp01", "assisted", [self.model("grp01", 0), self.model("grp01", 1, "rejected"), self.manual("grp01", 1, [300, 200, 50, 50])], "done")
        self.assertEqual(r.status_code, 200, r.text)
        self.adm = self.client_for("admin1")
        d = self.tmp / "score"
        self.d = d
        (d / "det").mkdir(parents=True)
        for im in self.section["images"]:
            (d / "det" / (im["id"] + ".json")).write_text(json.dumps({"image_id": im["id"], "model": {"name": "m"}, "det_size": 640,
                                                                       "faces": [{"face_id": f["id"], "box": f["box"], "score": f["score"]} for f in im["faces"]]}))
        ids = [i["id"] for i in self.section["images"]]
        (d / "manifest.csv").write_text("image_id,category\n" + "".join("%s,album\n" % i for i in ids))
        pilot = [i["id"] for i in self.section["images"] if i["set"] == "pilot"]
        (d / "pilot.csv").write_text("image_id,stratum,reason\n" + "".join("%s,s,r\n" % i for i in pilot))
        (d / "blind_subset.csv").write_text("image_id,seed,n\n")
        (d / "groups.csv").write_text("image_id,category,lead_kind,n_faces\n" + "".join("%s,album,group,2\n" % i for i in self.groups))
        (d / "policy.md").write_text(self.section["policy"]["text"], encoding="utf-8")
        self.pil = d / "pilot_assisted.csv"
        self.pil.write_text(self.adm.get("/api/admin/annotate/export.csv?user=alice&mode=assisted").text, encoding="utf-8")
        self.grp = d / "groups_assisted.csv"
        self.grp.write_text(self.adm.get("/api/admin/annotate/export.csv?user=alice&mode=assisted&set=groups").text, encoding="utf-8")

    def score(self, files, extra=()):
        so, se = io.StringIO(), io.StringIO()
        d = self.d
        with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            rc = load_script("score_annotations").main([str(f) for f in files] + ["--detections", str(d / "det"), "--manifest", str(d / "manifest.csv"),
                                                        "--pilot", str(d / "pilot.csv"), "--blind-file", str(d / "blind_subset.csv"), "--groups-file", str(d / "groups.csv"),
                                                        "--policy", str(d / "policy.md"), "--out", str(d / "r.md"), "--n-boot", "10", "--min-done", "1"] + list(extra))
        return rc, so.getvalue(), se.getvalue()

    @staticmethod
    def row(text, name):
        for ln in text.splitlines():
            cells = [x.strip() for x in ln.strip().strip("|").split("|")]
            if ln.startswith("|") and cells[0].startswith(name):
                return tuple(int(x) for x in cells[1:5])

    def test_groups_reported_separately(self):
        rc, out, err = self.score([self.pil, self.grp])
        self.assertEqual(rc, 0, err)
        # baseline = ann03 only: 2 detections accepted -> 1 image, TP 2
        self.assertEqual(self.row(out, "all assisted images"), (1, 2, 0, 0))
        self.assertIn("## Groups set (reported separately; NOT part of the baseline above)", out)
        # groups = grp00 {M0, M1} TP2 + grp01 {M0 accepted, M1 rejected -> FP1, extra -> FN1}: 2 images, TP 3, FP 1, FN 1
        self.assertEqual(self.row(out, "groups set"), (2, 3, 1, 1))
        self.assertNotIn("REFUSING", err)
        self.assertNotIn("different annotation_policy", err)

    def test_pilot_numbers_identical_with_and_without_the_groups_file(self):
        _, with_groups, _ = self.score([self.pil, self.grp])
        _, without, _ = self.score([self.pil])
        base = lambda t: t.split("## Groups set")[0].split("wrote ")[0].rstrip()  # noqa: E731
        self.assertEqual(base(with_groups), base(without))
        self.assertNotIn("Groups set", without)

    def test_groups_image_in_a_pilot_csv_is_dropped_with_a_warning(self):
        # a combined hand-made file: the pilot CSV that also carries a groups image
        text = self.pil.read_text()
        gl = self.grp.read_text().splitlines()
        extra_rows = [ln for ln in gl if ln.startswith("grp00,")]
        contaminated = self.d / "contaminated.csv"
        contaminated.write_text(text.rstrip("\r\n") + "\r\n" + "\r\n".join(extra_rows) + "\r\n")
        rc, out, err = self.score([contaminated])
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.row(out, "all assisted images"), (1, 2, 0, 0))
        self.assertIn("groups set", err)

    def test_stale_groups_fingerprint_refused(self):
        det = self.d / "det" / "grp00.json"
        j = json.loads(det.read_text())
        j["faces"][0]["box"][0] += 5
        det.write_text(json.dumps(j))
        rc, out, err = self.score([self.pil, self.grp])
        self.assertEqual(rc, 3)
        self.assertIn("groups set", err)

    def test_groups_csv_alone_is_not_a_baseline(self):
        rc, out, err = self.score([self.grp])
        self.assertEqual(rc, 2)
        self.assertIn("at least one pilot CSV", err)


class TestMigration(ServerCase):
    def test_v3_upgrades_an_existing_database(self):
        from review_server import db
        import sqlite3
        p = self.tmp / "old.sqlite3"
        conn = sqlite3.connect(p, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        for v in range(2):
            for stmt in [s for s in db.MIGRATIONS[v].split(";\n") if s.strip()]:
                conn.execute(stmt)
        conn.execute("PRAGMA user_version=2")
        db.migrate(conn)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], len(db.MIGRATIONS))
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(annotate_images)")}
        self.assertIn("set_name", cols)
        conn.close()
