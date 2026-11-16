"""Face labelling on the server: import of the annotate section, per-user storage, optimistic conflicts, the BLIND RULE (no model
boxes for a blind image before this user finished it blind: list, detail, save, browse, media, export), user isolation, exports."""
import io
import json
import os
import shutil
import sqlite3
import unittest
import zipfile
from pathlib import Path

from cv_experiments import annotate
from review_server import db, packages
from annotate_helpers import AnnotateCase, DEFAULT_FACES, annotate_images, make_annotate_package
from server_helpers import ServerCase, jpeg_bytes, make_package
from test_server_import import zip_dir


class TestImport(ServerCase):
    with_package = False

    def counts(self):
        c = self.conn()
        try:
            return {t: c.execute("SELECT COUNT(*) FROM " + t).fetchone()[0] for t in ("packages", "items", "media", "annotate_images", "annotate_meta")}
        finally:
            c.close()

    def build(self, name="apkg", **kw):
        d = self.tmp / name
        return make_annotate_package(d, **kw), d

    def test_import_folder_and_zip(self):
        (data, section), d = self.build()
        r = packages.import_package(self.settings, d, "t")
        self.assertEqual(r["counts"]["annotate"], 6)
        self.assertEqual(r["display"], 6)
        c = self.conn()
        try:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM media WHERE kind='display'").fetchone()[0], 6)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM annotate_images WHERE blind=1").fetchone()[0], 3)
            meta = c.execute("SELECT * FROM annotate_meta").fetchone()
            self.assertEqual(meta["policy_sha256"], section["policy"]["sha256"])
            self.assertEqual(meta["detections_fingerprint"], section["detections_fingerprint"])
            self.assertIn("&lt;b&gt;profiles&lt;/b&gt;", meta["policy_html"])  # policy text is escaped, never markup
            self.assertNotIn("<b>profiles</b>", meta["policy_html"])
        finally:
            c.close()
        z = zip_dir(d, self.tmp / "a.zip")
        self.assertEqual(packages.import_package(self.settings, z, "t", force=True)["counts"]["annotate"], 6)
        files = sorted(str(p.relative_to(self.settings.data_dir / "media")) for p in (self.settings.data_dir / "media").rglob("*") if p.is_file())
        self.assertEqual(sum(1 for f in files if "/display/" in f), 6)

    def test_package_without_annotate_still_imports(self):
        d = self.tmp / "plain"
        make_package(d)
        r = packages.import_package(self.settings, d, "t")
        self.assertNotIn("annotate", r["counts"])
        self.assertEqual(self.counts()["annotate_images"], 0)

    def rejected(self, mutator=None, files=None, code="bad_package", pre=None):
        before = self.counts()
        d = self.tmp / "bad"
        if d.exists():
            shutil.rmtree(d)
        make_annotate_package(d, section_mutator=mutator)
        if pre:
            pre(d)
        with self.assertRaises(packages.PackageError) as cm:
            packages.import_package(self.settings, d, "t")
        self.assertEqual(cm.exception.code, code)
        self.assertEqual(self.counts(), before, "a rejected import must leave the database untouched")
        media = self.settings.data_dir / "media"
        self.assertEqual([p for p in media.rglob("*") if p.is_file()] if media.exists() else [], [])
        return cm.exception

    def test_strict_validation_rejects_and_rolls_back(self):
        def tamper_box(s):
            s["images"][0]["faces"][0]["box"][0] += 1.0  # fingerprint no longer matches the boxes
        self.rejected(tamper_box)

        def tamper_policy(s):
            s["policy"]["text"] += " edited"
        self.rejected(tamper_policy)

        def tamper_blind(s):
            s["images"][4]["blind"] = True  # blind fingerprint no longer matches
        self.rejected(tamper_blind)

        def bad_scale(s):
            s["images"][0]["scale"] = 0.9
        self.rejected(bad_scale)

        def bad_file(s):
            s["images"][0]["file"] = "annotate/images/other.jpg"
        self.rejected(bad_file)

        def traversal(s):
            s["images"][0]["file"] = "annotate/images/../../x.jpg"
        self.rejected(traversal)

        def outside(s):
            s["images"][0]["faces"][0]["box"] = [390.0, 10.0, 50.0, 50.0]
            s["detections_fingerprint"] = annotate.fingerprint_from_metas([{"id": i["id"], "faces": i["faces"]} for i in s["images"]])
        self.rejected(outside)

        def blind_flag(s):
            s["images"][0]["blind"] = "yes"
        self.rejected(blind_flag)

        def dup_id(s):
            s["images"][1]["id"] = s["images"][0]["id"]
        self.rejected(dup_id)

        def ctrl(s):
            s["images"][0]["album"] = "bad\x00name"
        self.rejected(ctrl)

        def not_json(d):
            (d / "annotate" / "annotate.json").write_text("{nope")
        self.rejected(pre=not_json)

        def missing_display(d):
            (d / "annotate" / "images" / "ann00.jpg").unlink()
        self.rejected(pre=missing_display)

        def extra_display(d):
            (d / "annotate" / "images" / "zzz.jpg").write_bytes(jpeg_bytes(1))
        self.rejected(pre=extra_display)

        def not_jpeg(d):
            (d / "annotate" / "images" / "ann00.jpg").write_bytes(b"GIF89a....")
        self.rejected(pre=not_jpeg)

        def display_without_section(d):
            (d / "annotate" / "annotate.json").unlink()
        self.rejected(pre=display_without_section)

    def test_blind_image_in_a_review_task_is_refused(self):
        for key, fix in (("pairs", lambda d, i: d["pairs"][0].update(ia=i, fa=i + "_0")), ("labels", lambda d, i: d["labels"][0].update(id=i)),
                         ("dups", lambda d, i: d["dups"][0].update(a=i)), ("aliases", lambda d, i: d["aliases"][0].update(ia=[i]))):
            before = self.counts()
            d = self.tmp / ("t_" + key)
            data, section = make_annotate_package(d)
            data = json.loads((d / "data.json").read_text())
            fix(data, "ann00")  # ann00 is a blind image; thumb/crop exist for it
            (d / "crops" / "ann00_0.jpg").write_bytes(jpeg_bytes(3))
            (d / "data.json").write_text(json.dumps(data))
            with self.assertRaises(packages.PackageError, msg=key) as cm:
                packages.import_package(self.settings, d, "t")
            self.assertEqual(cm.exception.code, "bad_package", key)
            self.assertIn("blind", cm.exception.message)
            self.assertEqual(self.counts(), before)

    def test_zip_slip_in_annotate_part(self):
        d = self.tmp / "z"
        make_annotate_package(d)
        for bad in ("museum-review/annotate/../../evil.jpg", "annotate/images/..\\evil.jpg", "/annotate/images/x.jpg"):
            z = zip_dir(d, self.tmp / "slip.zip", extra=[(bad, b"x")])
            with self.assertRaises(packages.PackageError) as cm:
                packages.import_package(self.settings, z, "t")
            self.assertEqual(cm.exception.code, "unsafe_archive", bad)
            os.remove(z)
        # odd names inside annotate/images are ignored, not copied
        z = zip_dir(d, self.tmp / "o.zip", extra=[("museum-review/annotate/images/.x.jpg", jpeg_bytes()), ("museum-review/annotate/images/a b.jpg", jpeg_bytes()),
                                                  ("museum-review/annotate/other.json", b"{}")])
        packages.import_package(self.settings, z, "t")
        self.assertEqual(self.counts()["annotate_images"], 6)

    def test_replacing_a_package_keeps_users_annotations_safe(self):
        (data, section), d = self.build()
        packages.import_package(self.settings, d, "t")
        c = self.client_for("alice")
        r = c.put("/api/annotate/images/ann03", json=dict(mode="assisted", base_updated_at="", image_decision="skip", skip_reason="hard", faces=[]), headers=c.h)
        self.assertEqual(r.status_code, 200, r.text)
        d2 = self.tmp / "second"
        make_annotate_package(d2, package_id="zzz999zzz999")
        with self.assertRaises(packages.PackageError) as cm:
            packages.import_package(self.settings, d2, "t")
        self.assertEqual(cm.exception.code, "has_decisions")
        packages.import_package(self.settings, d2, "t", force=True)
        cn = self.conn()
        try:
            self.assertEqual(cn.execute("SELECT COUNT(*) FROM annotations WHERE package_id='abc123def456'").fetchone()[0], 1)
        finally:
            cn.close()
        # the old package is inactive but its annotations can still be exported by the admin
        self.add_user("zed", "admin")
        adm = self.client_for("zed")
        t = adm.get("/api/admin/annotate/export.csv?user=alice&mode=assisted&package_id=abc123def456")
        self.assertEqual(t.status_code, 200)
        self.assertIn("ann03", t.text)
        self.assertNotIn("ann03", adm.get("/api/admin/annotate/export.csv?user=alice&mode=assisted").text)  # active (new) package: nothing yet
        self.assertEqual(adm.get("/api/admin/annotate/export.csv?user=alice&mode=assisted&package_id=nosuchpkg1").status_code, 404)
        self.assertEqual(adm.get("/api/admin/annotate/export.csv?user=alice&mode=assisted&package_id=../x").status_code, 422)


class TestRoutes(AnnotateCase):
    def test_list_names_omit_a_name_found_only_on_blind_photographs(self):
        conn = self.conn()        # canary: "Alma Test" becomes the file-name lead of a blind photograph and of no other
        try:
            for iid in self.blind[:1]:
                row = conn.execute("SELECT payload_json FROM items WHERE task='image' AND item_id=?", (iid,)).fetchone()
                p = json.loads(row["payload_json"]); p["lead"] = "Alma Test"
                conn.execute("UPDATE items SET payload_json=? WHERE task='image' AND item_id=?", (json.dumps(p), iid))
            conn.commit()
        finally:
            conn.close()
        j = self.client_for("alice").get("/api/annotate/images").json()
        self.assertEqual(j["names"], ["Bo Tester"])
        self.assertNotIn("Alma Test", json.dumps(j))

    def test_list_blind_first_without_any_box_data(self):
        a = self.client_for("alice")
        r = a.get("/api/annotate/images")
        self.assertEqual(r.status_code, 200)
        j = r.json()
        self.assertEqual([i["id"] for i in j["images"]], self.blind + self.plain)
        self.assertTrue(all(i["blind"] for i in j["images"][:3]) and not any(i["blind"] for i in j["images"][3:]))
        self.assertEqual(j["names"], ["Alma Test", "Bo Tester"])
        self.assertEqual(j["policy"]["sha256"], self.section["policy"]["sha256"])
        self.assertEqual(j["progress"]["blind"], {"total": 3, "done": 0, "skipped": 0})
        txt = r.text
        for forbidden in ('"box"', '"faces"', '"score"', "ann00_0"):
            self.assertNotIn(forbidden, txt)
        self.assertEqual({i["mode"] for i in j["images"][:3]}, {"blind"})
        self.assertEqual({i["mode"] for i in j["images"][3:]}, {"assisted"})

    def test_detail_and_display_media(self):
        a = self.client_for("alice")
        pl = self.plain[0]
        j = a.get("/api/annotate/images/" + pl).json()
        self.assertEqual(j["mode"], "assisted")
        self.assertEqual([f["id"] for f in j["image"]["faces"]], [pl + "_0", pl + "_1"])
        self.assertEqual(j["image"]["faces"][0]["box"], DEFAULT_FACES[0])
        self.assertEqual((j["image"]["w"], j["image"]["dw"], j["image"]["scale"]), (400, 200, 0.5))
        self.assertIsNone(j["record"])
        self.assertEqual((j["image"]["display"], j["policy_sha256"]), ("/media/display/" + pl, self.section["policy"]["sha256"]))
        m = a.get("/media/display/" + pl)
        self.assertEqual(m.status_code, 200)
        self.assertEqual(m.headers["content-type"], "image/jpeg")
        self.assertTrue(m.headers["cache-control"].startswith("private"))
        self.assertEqual(a.get("/media/display/nope").status_code, 404)
        self.assertEqual(a.get("/media/display/..%2Fx").status_code, 404)
        self.assertEqual(self.new_client().get("/media/display/" + pl).status_code, 401)  # signed-in users only
        self.assertEqual(self.new_client().get("/api/annotate/policy").status_code, 401)

    def test_policy_old_address_redirects_to_the_react_page(self):
        r = self.client_for("alice").get("/api/annotate/policy", follow_redirects=False)
        self.assertEqual(r.status_code, 307)
        self.assertEqual(r.headers["location"], "/app/policy")
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertEqual(self.new_client().get("/api/annotate/policy", follow_redirects=False).status_code, 401)

    def test_policy_json_is_structured_plain_data(self):
        a = self.client_for("alice")
        r = a.get("/api/annotate/policy.json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["content-type"], "application/json")
        self.assertEqual(r.headers["cache-control"], "no-store")
        j = r.json()
        self.assertEqual(set(j), {"sha256", "line", "blocks"})
        kinds = [b["type"] for b in j["blocks"]]
        self.assertEqual(kinds, ["h", "h", "p", "table"])
        self.assertEqual(j["blocks"][0]["level"], 2)
        self.assertEqual(j["blocks"][2]["runs"], [{"t": "Tight box; <b>profiles</b> count."}])  # markup stays text
        self.assertEqual(j["blocks"][3]["rows"][0][1], [{"t": "Box extent "}, {"t": "tight", "b": True}])
        self.assertEqual(len({b["id"] for b in j["blocks"] if b["type"] == "h"}), 2)
        self.assertEqual(self.new_client().get("/api/annotate/policy.json").status_code, 401)

    def test_save_validation(self):
        a = self.client_for("alice")
        pl = self.plain[0]
        ok = [self.model(pl, 0), self.model(pl, 1, "rejected")]
        self.assertEqual(self.put(a, pl, "assisted", ok, "done").status_code, 200)
        cases = {
            "pending + done": lambda: self.put(a, self.plain[1], "assisted", [self.model(self.plain[1], 0, "pending")], "done"),
            "unknown model face": lambda: self.put(a, self.plain[1], "assisted", [dict(self.model(self.plain[1], 0), face_id="x_9", model_face_id="x_9")]),
            "manual id": lambda: self.put(a, self.plain[1], "assisted", [self.manual(self.plain[1], 1, [1, 1, 20, 20], face_id="evil")]),
            "box outside": lambda: self.put(a, self.plain[1], "assisted", [self.manual(self.plain[1], 1, [390, 1, 50, 20])]),
            "box tiny": lambda: self.put(a, self.plain[1], "assisted", [self.manual(self.plain[1], 1, [1, 1, 1, 1])]),
            "box nan": lambda: a.put("/api/annotate/images/" + self.plain[1], content='{"mode":"assisted","base_updated_at":"","image_decision":"","skip_reason":"","faces":[{"face_id":"%s_m1","source":"manual","model_face_id":"","status":"accepted","x":NaN,"y":1,"w":10,"h":10}]}' % self.plain[1],
                                     headers=dict(a.h, **{"Content-Type": "application/json"})),
            "status": lambda: self.put(a, self.plain[1], "assisted", [self.manual(self.plain[1], 1, [1, 1, 20, 20], status="maybe")]),
            "manual pending": lambda: self.put(a, self.plain[1], "assisted", [self.manual(self.plain[1], 1, [1, 1, 20, 20], status="pending")]),
            "certainty": lambda: self.put(a, self.plain[1], "assisted", [self.manual(self.plain[1], 1, [1, 1, 20, 20], certainty="sure")]),
            "name ctrl": lambda: self.put(a, self.plain[1], "assisted", [self.manual(self.plain[1], 1, [1, 1, 20, 20], person_name="a\nb")]),
            "extra field": lambda: self.put(a, self.plain[1], "assisted", [self.manual(self.plain[1], 1, [1, 1, 20, 20], edited=0)]),
            "skip reason": lambda: self.put(a, self.plain[1], "assisted", [], "skip", "because"),
            "reason without skip": lambda: self.put(a, self.plain[1], "assisted", [], "done", "hard"),
            "decision": lambda: self.put(a, self.plain[1], "assisted", [], "maybe"),
            "dup face": lambda: self.put(a, self.plain[1], "assisted", [self.manual(self.plain[1], 1, [1, 1, 20, 20]), self.manual(self.plain[1], 1, [30, 1, 20, 20])]),
            "mode": lambda: self.put(a, self.plain[1], "other"),
            "plain image in blind mode": lambda: self.put(a, self.plain[1], "blind"),
            "unknown image": lambda: self.put(a, "nope", "assisted"),
            "huge evidence": lambda: self.put(a, self.plain[1], "assisted", [self.manual(self.plain[1], 1, [1, 1, 20, 20], evidence="x" * 2001)]),
        }
        for name, fn in cases.items():
            r = fn()
            self.assertIn(r.status_code, (404, 422), (name, r.status_code, r.text))
        self.assertEqual(a.get("/api/annotate/images/" + self.plain[1] + "?mode=assisted").json()["record"], None)

    def test_face_count_and_body_size_limits(self):
        a = self.client_for("alice")
        pl = self.plain[0]
        many = [self.manual(pl, k, [1 + k, 1, 20, 20]) for k in range(1, 122)]
        r = self.put(a, pl, "assisted", many)
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (422, "invalid_input"))
        self.assertEqual(self.put(a, pl, "assisted", many[:120]).status_code, 200)
        huge = self.put(a, pl, "assisted", [self.manual(pl, 1, [1, 1, 20, 20], evidence="x" * 2000)] * 40)  # > 64 KiB body
        self.assertEqual(huge.status_code, 413)

    def test_server_recomputes_edited_and_fills_missing_model_boxes(self):
        a = self.client_for("alice")
        pl = self.plain[0]
        moved = [DEFAULT_FACES[0][0] + 5, DEFAULT_FACES[0][1], DEFAULT_FACES[0][2], DEFAULT_FACES[0][3]]
        r = self.put(a, pl, "assisted", [self.model(pl, 0, box=moved, person_name="  Alma Test "), self.manual(pl, 1, [300, 200, 30, 30], evidence="line1\nline2")])
        self.assertEqual(r.status_code, 200, r.text)
        rec = r.json()["record"]
        self.assertEqual([f["face_id"] for f in rec["faces"]], [pl + "_0", pl + "_1", pl + "_m1"])  # model order, missing one added as pending, then manual
        self.assertEqual([f["status"] for f in rec["faces"]], ["accepted", "pending", "accepted"])
        self.assertEqual([f["edited"] for f in rec["faces"]], [1, 0, 1])
        self.assertEqual(rec["faces"][0]["person_name"], "  Alma Test ")  # stored verbatim (hostile text is only ever rendered as text)
        self.assertEqual(rec["faces"][2]["evidence"], "line1\nline2")

    def test_optimistic_conflict_returns_newer_record_and_is_idempotent(self):
        a1, a2 = self.client_for("alice"), self.client_for("alice")
        pl = self.plain[0]
        r1 = self.put(a1, pl, "assisted", [self.model(pl, 0), self.model(pl, 1)], "done")
        rec1 = r1.json()["record"]
        # retry of the very same request after a "lost response": identical content -> 200, nothing changes
        again = self.put(a1, pl, "assisted", [self.model(pl, 0), self.model(pl, 1)], "done")
        self.assertEqual(again.status_code, 200)
        self.assertFalse(again.json()["changed"])
        self.assertEqual(again.json()["record"]["updated_at"], rec1["updated_at"])
        # second device still holds the old base ("" = never saved) and sends something else
        c = self.put(a2, pl, "assisted", [self.model(pl, 0, "rejected"), self.model(pl, 1)], "done", base="")
        self.assertEqual(c.status_code, 409)
        j = c.json()
        self.assertEqual(j["error"]["code"], "conflict")
        self.assertEqual(j["current"]["updated_at"], rec1["updated_at"])
        self.assertEqual([f["status"] for f in j["current"]["faces"]], ["accepted", "accepted"])
        # with the right base the update goes through and updated_at moves forward even with a frozen test clock
        ok = self.put(a2, pl, "assisted", [self.model(pl, 0, "rejected"), self.model(pl, 1)], "done", base=rec1["updated_at"])
        self.assertEqual(ok.status_code, 200)
        self.assertGreater(ok.json()["record"]["updated_at"], rec1["updated_at"])
        # the old base is stale now
        stale = self.put(a1, pl, "assisted", [self.model(pl, 0), self.model(pl, 1)], "skip", "hard", base=rec1["updated_at"])
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["current"]["updated_at"], ok.json()["record"]["updated_at"])
        # a client that thinks a record exists when the server has none also conflicts (and gets current=null)
        none = self.put(a1, self.plain[1], "assisted", [], "skip", "hard", base="2020-01-01T00:00:00.000Z")
        self.assertEqual(none.status_code, 409)
        self.assertIsNone(none.json()["current"])

    def test_append_only_log_and_face_rows(self):
        a = self.client_for("alice")
        pl = self.plain[0]
        r = self.put(a, pl, "assisted", [self.model(pl, 0), self.model(pl, 1)])
        self.put(a, pl, "assisted", [self.model(pl, 0), self.model(pl, 1, "rejected")], "done", base=r.json()["record"]["updated_at"])
        c = self.conn()
        try:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM annotation_log WHERE action='save'").fetchone()[0], 2)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM annotation_faces").fetchone()[0], 2)
            with self.assertRaises(sqlite3.DatabaseError):
                c.execute("UPDATE annotation_log SET at='x'")
            with self.assertRaises(sqlite3.DatabaseError):
                c.execute("DELETE FROM annotation_log")
        finally:
            c.close()

    def test_users_cannot_see_each_others_annotations(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        pl = self.plain[0]
        self.put(a, pl, "assisted", [self.model(pl, 0, person_name="alice-secret-name"), self.model(pl, 1, "rejected", evidence="alice-secret-evidence")], "done")
        self.put(a, self.blind[0], "blind", [self.manual(self.blind[0], 1, [10, 10, 30, 30], person_name="alice-blind-name")], "done")
        for path in ("/api/annotate/images", "/api/annotate/images/" + pl, "/api/annotate/images/" + self.blind[0], "/api/browse/images",
                     "/api/browse/images/" + pl, "/api/progress", "/api/comments", "/api/tasks/pair/queue"):
            txt = b.get(path).text
            self.assertNotIn("alice-secret", txt, path)
            self.assertNotIn("alice-blind-name", txt, path)
        j = b.get("/api/annotate/images").json()
        self.assertTrue(all(i["blind_status"] is None and i["assisted_status"] is None for i in j["images"]))
        self.assertEqual(j["progress"]["assisted"]["done"], 0)
        self.assertIsNone(b.get("/api/annotate/images/" + pl).json()["record"])
        # bob writing the same image does not touch alice's record, and does not conflict with it
        r = self.put(b, pl, "assisted", [self.model(pl, 0, "rejected"), self.model(pl, 1, "rejected")], "done")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(a.get("/api/annotate/images/" + pl).json()["record"]["faces"][0]["status"], "accepted")
        # admin routes are closed to reviewers
        for p in ("/api/admin/annotate/progress", "/api/admin/annotate/export.csv?user=alice&mode=assisted", "/api/admin/annotate/export-combined.csv"):
            self.assertEqual(b.get(p).status_code, 403, p)

    def test_package_without_annotate_section(self):
        d = self.tmp / "plain"
        make_package(d, package_id="plain1plain1")
        packages.import_package(self.settings, d, "t", force=True)
        a = self.client_for("alice")
        self.assertEqual(a.get("/api/annotate/images").status_code, 404)
        self.assertEqual(a.get("/api/annotate/images").json()["error"]["code"], "no_annotate")
        self.assertNotIn("annotate", a.get("/api/package").json()["counts"])
        self.assertEqual(self.client_for("admin1").get("/api/admin/annotate/progress").json()["available"], False)


class TestBlindRule(AnnotateCase):
    def all_text(self, client, ids):
        """Everything a user can fetch about the given images through any route, concatenated."""
        paths = ["/api/annotate/images", "/api/package", "/api/browse/images?limit=200", "/api/browse/images?q=ann&limit=200", "/api/progress", "/api/annotate/policy.json"]
        for i in ids:
            paths += ["/api/annotate/images/" + i, "/api/annotate/images/%s?mode=blind" % i, "/api/browse/images/" + i]
        return "\n".join(client.get(p).text for p in paths)

    def secrets_in(self, text, iid):
        return [s for s in ("%s_0" % iid, "%s_1" % iid, "203.75", "41.5") if s in text]

    def test_no_model_boxes_for_a_blind_image_before_finishing_it_blind(self):
        a = self.client_for("alice")
        iid = self.blind[0]
        # direct id guessing: assisted mode, no mode, other ids
        r = a.get("/api/annotate/images/%s?mode=assisted" % iid)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["error"]["code"], "blind_locked")
        self.assertNotIn("box", r.text)
        d = a.get("/api/annotate/images/" + iid).json()
        self.assertEqual((d["mode"], d["image"]["faces"]), ("blind", []))
        self.assertEqual(a.get("/api/annotate/images/%s?mode=ASSISTED" % iid).status_code, 422)
        self.assertEqual(a.get("/api/annotate/images/%s?mode=assisted%%20" % iid).status_code, 422)
        for guess in ("ANN00", "ann00%2f", "ann00;", "..%2fann00", "ann00%00", "%20ann00", "ann00%20"):
            r = a.get("/api/annotate/images/" + guess + "?mode=assisted")
            self.assertIn(r.status_code, (403, 404, 422), guess)  # (a redirected trailing slash lands on the normal 403)
            self.assertNotIn('"box"', r.text, guess)
        # save in assisted mode is refused too (it would also reveal the model faces by echoing them)
        r = self.put(a, iid, "assisted", [self.model(iid, 0)])
        self.assertEqual(r.status_code, 403)
        self.assertNotIn(iid + "_0", r.text)
        # blind records carry no model data: a model face in a blind save is refused
        self.assertEqual(self.put(a, iid, "blind", [self.model(iid, 0)]).status_code, 422)
        # browse: boxes, scores, counts hidden
        lst = a.get("/api/browse/images?limit=200").json()["items"]
        row = [i for i in lst if i["id"] == iid][0]
        self.assertEqual((row["n_faces"], row["blind_locked"]), (None, True))
        det = a.get("/api/browse/images/" + iid).json()["image"]
        self.assertEqual((det["faces"], det["blind_locked"]), ([], True))
        # a non-blind image is not hidden anywhere
        self.assertEqual(len(a.get("/api/browse/images/" + self.plain[0]).json()["image"]["faces"]), 2)
        self.assertEqual(len(a.get("/api/annotate/images/" + self.plain[0]).json()["image"]["faces"]), 2)
        # nothing a reviewer can fetch contains the model boxes of the blind images
        text = self.all_text(a, self.blind)
        for b in self.blind:
            self.assertEqual(self.secrets_in(text, b), [], b)
        # the checks apply to admins as reviewers too (no role bypass)
        adm = self.client_for("admin1")
        self.assertEqual(adm.get("/api/annotate/images/%s?mode=assisted" % iid).status_code, 403)

    def test_skip_or_unfinished_blind_does_not_unlock(self):
        a = self.client_for("alice")
        iid = self.blind[0]
        r = self.put(a, iid, "blind", [self.manual(iid, 1, [10, 10, 30, 30])])  # drawn but not done
        self.assertEqual(r.status_code, 200)
        u = a.post("/api/annotate/images/%s/unlock" % iid, json={}, headers=a.h)
        self.assertEqual((u.status_code, u.json()["error"]["code"]), (409, "blind_not_done"))
        r = self.put(a, iid, "blind", [self.manual(iid, 1, [10, 10, 30, 30])], "skip", "hard", base=r.json()["record"]["updated_at"])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(a.post("/api/annotate/images/%s/unlock" % iid, json={}, headers=a.h).status_code, 409)  # skipping is not finishing
        self.assertEqual(a.get("/api/annotate/images/%s?mode=assisted" % iid).status_code, 403)
        self.assertEqual(a.get("/api/browse/images/" + iid).json()["image"]["faces"], [])
        # a plain image cannot be "unlocked" and blind mode does not exist for it
        self.assertEqual(a.post("/api/annotate/images/%s/unlock" % self.plain[0], json={}, headers=a.h).status_code, 422)
        self.assertEqual(a.get("/api/annotate/images/%s?mode=blind" % self.plain[0]).status_code, 422)
        self.assertEqual(a.post("/api/annotate/images/nope/unlock", json={}, headers=a.h).status_code, 404)

    def test_unlock_after_done_is_per_user_and_freezes_the_blind_pass(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        iid = self.blind[0]
        r = self.put(a, iid, "blind", [self.manual(iid, 1, [10, 10, 30, 30])], "done")
        blind_rec = r.json()["record"]
        u = a.post("/api/annotate/images/%s/unlock" % iid, json={}, headers=a.h)
        self.assertEqual((u.status_code, u.json()), (200, {"unlocked": True, "created": True}))
        self.assertEqual(a.post("/api/annotate/images/%s/unlock" % iid, json={}, headers=a.h).json()["created"], False)  # idempotent
        d = a.get("/api/annotate/images/" + iid).json()
        self.assertEqual(d["mode"], "assisted")
        self.assertEqual([f["id"] for f in d["image"]["faces"]], [iid + "_0", iid + "_1"])
        self.assertEqual(d["blind_record"]["updated_at"], blind_rec["updated_at"])
        # browse shows the boxes to alice now, still not to bob
        self.assertEqual(len(a.get("/api/browse/images/" + iid).json()["image"]["faces"]), 2)
        self.assertEqual(b.get("/api/browse/images/" + iid).json()["image"]["faces"], [])
        self.assertEqual(b.get("/api/annotate/images/%s?mode=assisted" % iid).status_code, 403)
        self.assertEqual(self.put(b, iid, "assisted", [self.model(iid, 0)]).status_code, 403)
        # assisted data is stored separately (mode column), and the blind record is frozen
        r2 = self.put(a, iid, "assisted", [self.model(iid, 0), self.model(iid, 1, "rejected"), self.manual(iid, 1, [10, 10, 30, 30])], "done")
        self.assertEqual(r2.status_code, 200, r2.text)
        fr = self.put(a, iid, "blind", [], "", base=blind_rec["updated_at"])
        self.assertEqual((fr.status_code, fr.json()["error"]["code"]), (409, "blind_frozen"))
        c = self.conn()
        try:
            self.assertEqual(sorted(r[0] for r in c.execute("SELECT mode FROM annotations WHERE user_id=?", (self.users["alice"],))), ["assisted", "blind"])
            self.assertEqual(c.execute("SELECT COUNT(*) FROM annotate_unlocks").fetchone()[0], 1)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM annotation_log WHERE action='unlock'").fetchone()[0], 1)
        finally:
            c.close()
        p = a.get("/api/annotate/images").json()["progress"]
        self.assertEqual((p["blind"]["done"], p["assisted"]["done"], p["assisted"]["total"]), (1, 1, 4))  # 3 plain + the unlocked blind one

    def test_only_admin_exports_and_they_hold_only_what_the_user_saved(self):
        a = self.client_for("alice")
        iid = self.blind[0]
        self.put(a, iid, "blind", [self.manual(iid, 1, [10, 10, 30, 30])], "done")
        adm = self.client_for("admin1")
        for mode in ("blind", "assisted"):
            t = adm.get("/api/admin/annotate/export.csv?user=alice&mode=" + mode).text
            self.assertNotIn(iid + "_0", t)  # no model rows for a locked image, in either file
        self.assertIn(iid + "_m1", adm.get("/api/admin/annotate/export.csv?user=alice&mode=blind").text)
        self.assertEqual(a.get("/api/admin/annotate/export.csv?user=alice&mode=blind").status_code, 403)
        # the review export (decisions) has no annotation or box data at all
        self.assertNotIn(iid, adm.get("/api/admin/export.csv").text)


class TestExport(AnnotateCase):
    def test_export_is_the_local_tools_csv(self):
        a = self.client_for("alice")
        b0, p0 = self.blind[0], self.plain[0]
        self.put(a, b0, "blind", [self.manual(b0, 1, [10, 10, 30.5, 30]), self.manual(b0, 2, [100, 100, 40, 40], person_name='A "Q", B', certainty="probable", evidence="line1\nline2")], "done")
        a.post("/api/annotate/images/%s/unlock" % b0, json={}, headers=a.h)
        self.put(a, b0, "assisted", [self.model(b0, 0), self.model(b0, 1, "unassessable")], "done")
        self.put(a, p0, "assisted", [self.model(p0, 0, box=[45, 40, 80, 80]), self.model(p0, 1, "pending")])  # touched, pending model box
        self.put(a, self.plain[1], "assisted", [], "skip", "hard")
        self.put(a, self.plain[2], "assisted", [self.model(self.plain[2], 0, "pending"), self.model(self.plain[2], 1, "pending")])  # untouched: not exported
        adm = self.client_for("admin1")
        r = adm.get("/api/admin/annotate/export.csv?user=alice&mode=blind")
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r.headers["content-disposition"])
        meta, rows = annotate.decode_csv(r.text)
        self.assertEqual({k: meta[k] for k in ("annotation_csv_version", "mode", "reviewer", "policy_sha256", "box_set_sha256", "page_id")},
                         {"annotation_csv_version": "2", "mode": "blind", "reviewer": "alice", "policy_sha256": self.section["policy"]["sha256"],
                          "box_set_sha256": annotate.blind_fingerprint(self.blind), "page_id": self.section["page_id"]})
        lines = r.text.split("\r\n")
        self.assertTrue(all(l.startswith("# ") for l in lines[:7]))
        self.assertEqual(lines[7], ",".join(annotate.FIELDS))  # exact local columns
        self.assertEqual([(x["image_id"], x["face_id"], x["x"], x["w"], x["source"], x["status"], x["edited"], x["reviewer"]) for x in rows],
                         [(b0, b0 + "_m1", 10.0, 30.5, "manual", "accepted", "1", "alice"), (b0, b0 + "_m2", 100.0, 40.0, "manual", "accepted", "1", "alice")])
        self.assertEqual(rows[1]["person_name"], 'A "Q", B')
        self.assertEqual(rows[1]["evidence"], "line1\nline2")
        self.assertEqual(rows[1]["image_decision"], "done")
        # assisted file
        meta, rows = annotate.decode_csv(adm.get("/api/admin/annotate/export.csv?user=alice&mode=assisted").text)
        self.assertEqual(meta["mode"], "assisted")
        self.assertEqual(meta["box_set_sha256"], self.section["detections_fingerprint"])
        got = [(x["image_id"], x["face_id"], x["status"], x["edited"], x["image_decision"], x["skip_reason"]) for x in rows]
        p1 = self.plain[1]  # a skipped image keeps its (pending) model boxes, like the local tool's export
        self.assertEqual(got, [(b0, b0 + "_0", "accepted", "0", "done", ""), (b0, b0 + "_1", "unassessable", "0", "done", ""),
                               (p0, p0 + "_0", "accepted", "1", "", ""), (p0, p0 + "_1", "", "0", "", ""),
                               (p1, p1 + "_0", "", "0", "skip", "hard"), (p1, p1 + "_1", "", "0", "skip", "hard")])
        # round trip through the local tool's own writer: byte for byte
        text = adm.get("/api/admin/annotate/export.csv?user=alice&mode=assisted").text
        m2, r2 = annotate.decode_csv(text)
        again = annotate.encode_rows(r2, [(k, v) for k, v in m2.items()])
        self.assertEqual(again.replace("exported_at=" + m2["exported_at"], ""), text.replace("exported_at=" + m2["exported_at"], ""))
        # unknown user / mode
        self.assertEqual(adm.get("/api/admin/annotate/export.csv?user=nobody&mode=blind").status_code, 404)
        self.assertEqual(adm.get("/api/admin/annotate/export.csv?user=alice&mode=x").status_code, 422)

    @unittest.skipIf(shutil.which("node") is None, "node not installed")
    def test_export_is_byte_identical_to_the_js_encoder(self):
        """Decode the server's CSV with the local tool's JS (decodeCsv) and encode it again with the local tool's encodeCsv: same bytes."""
        import subprocess
        a = self.client_for("alice")
        b0, p0 = self.blind[0], self.plain[0]
        self.put(a, b0, "blind", [self.manual(b0, 1, [10, 10, 30.5, 30]), self.manual(b0, 2, [100, 100, 40, 40], person_name='A "Q", B', certainty="probable", evidence="l1\nl2")], "done")
        a.post("/api/annotate/images/%s/unlock" % b0, json={}, headers=a.h)
        self.put(a, b0, "assisted", [self.model(b0, 0), self.model(b0, 1, "unassessable")], "done")
        self.put(a, p0, "assisted", [self.model(p0, 0, box=[45, 40, 80, 80]), self.model(p0, 1, "pending")])
        self.put(a, self.plain[1], "assisted", [], "skip", "hard")
        adm = self.client_for("admin1")
        script = ("const M=require(%s);const inp=JSON.parse(require('fs').readFileSync(0,'utf8'));"
                  "const doc=M.decodeCsv(inp.text,inp.metas,M.newState());"
                  "const pairs=Object.keys(doc.meta).map(k=>[k,doc.meta[k]]);"
                  "process.stdout.write(M.encodeCsv(doc.state,inp.metas,pairs));" % json.dumps(str(Path(__file__).resolve().parent.parent / "cv_experiments" / "js" / "annmath.js")))
        for mode in ("assisted", "blind"):
            text = adm.get("/api/admin/annotate/export.csv?user=alice&mode=" + mode).text
            metas = [{"id": i["id"], "faces": [dict(id=f["id"], box=f["box"], score=f["score"]) for f in i["faces"]] if mode == "assisted" else []} for i in self.images]
            r = subprocess.run(["node", "-e", script], input=json.dumps({"text": text, "metas": metas}).encode("utf-8"), capture_output=True)  # bytes: keep CRLF
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.decode("utf-8"), text, mode)

    def test_combined_export_and_progress(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        self.put(a, self.plain[0], "assisted", [self.model(self.plain[0], 0), self.model(self.plain[0], 1)], "done")
        self.put(b, self.plain[0], "assisted", [self.model(self.plain[0], 0, "rejected"), self.model(self.plain[0], 1)], "done")
        self.put(b, self.blind[0], "blind", [], "skip", "no-faces-visible")
        adm = self.client_for("admin1")
        t = adm.get("/api/admin/annotate/export-combined.csv").text
        meta, rows = annotate.decode_csv(t)
        self.assertEqual(meta["kind"], "combined")
        self.assertNotIn("mode", meta)  # so that score_annotations.py cannot mistake it for a per-user file
        self.assertEqual(meta["users"], "admin1,alice,bob")
        self.assertEqual(t.split("\r\n")[9], ",".join(annotate.FIELDS + ["mode", "set", "suggested_keys", "accepted_key", "action", "control", "caption_name", "caption_crop"]))
        self.assertEqual(sorted((r["reviewer"], r["image_id"], r["face_id"], r["status"]) for r in rows),
                         sorted([("alice", self.plain[0], self.plain[0] + "_0", "accepted"), ("alice", self.plain[0], self.plain[0] + "_1", "accepted"),
                                 ("bob", self.plain[0], self.plain[0] + "_0", "rejected"), ("bob", self.plain[0], self.plain[0] + "_1", "accepted"),
                                 ("bob", self.blind[0], "", "")]))
        pr = adm.get("/api/admin/annotate/progress").json()
        users = {u["username"]: u for u in pr["users"]}
        self.assertEqual(users["alice"]["assisted"], {"total": 3, "done": 1, "skipped": 0})
        self.assertEqual(users["bob"]["blind"], {"total": 3, "done": 0, "skipped": 1})
        self.assertEqual((pr["n_images"], pr["n_blind"]), (6, 3))
        # exports are audited
        c = self.conn()
        try:
            self.assertGreaterEqual(c.execute("SELECT COUNT(*) FROM audit_log WHERE action='annotate_export'").fetchone()[0], 1)
        finally:
            c.close()


class TestMigration(unittest.TestCase):
    def test_v1_database_upgrades_in_place(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / "r.sqlite3"
            conn = db.connect(path)
            conn.execute("BEGIN IMMEDIATE")
            for stmt in [s for s in db.MIGRATIONS[0].split(";\n") if s.strip()]:
                conn.execute(stmt)
            conn.execute("PRAGMA user_version=1")
            conn.execute("COMMIT")
            conn.execute("INSERT INTO packages(package_id, imported_at, imported_by, item_counts_json, active) VALUES ('p1','t','x','{}',1)")
            conn.execute("INSERT INTO media(package_id, kind, key, path, content_type) VALUES ('p1','thumb','a','media/p1/thumbs/a.jpg','image/jpeg')")
            db.migrate(conn)
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], len(db.MIGRATIONS))
            self.assertEqual(tuple(conn.execute("SELECT kind, key FROM media").fetchall()[0]), ("thumb", "a"))
            conn.execute("INSERT INTO media(package_id, kind, key, path, content_type) VALUES ('p1','display','a','media/p1/display/a.jpg','image/jpeg')")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO media(package_id, kind, key, path, content_type) VALUES ('p1','other','a','x','image/jpeg')")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO media(package_id, kind, key, path, content_type) VALUES ('p1','display','a','x','image/jpeg')")  # unique kept
            conn.close()


if __name__ == "__main__":
    unittest.main()
