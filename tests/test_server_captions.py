"""Caption crops and caption names in the labelling task (task A6): import validation, the 'caption' media kind (auth, cache, strict keys,
size limits), the blind rule for crops/names/links, the reviewer payload (typed name only for typed captions, never OCR text for handwriting),
answers, admin exports and the v3 -> v4 migration. Synthetic data only."""
import csv
import io
import json
import tempfile
from pathlib import Path

from annotate_helpers import AnnotateCase, annotate_images, make_annotate_package
from cv_experiments import annotate
from review_server import packages
from server_helpers import ServerCase, jpeg_bytes

# ann00..ann02 are blind; ann03..ann05 plain pilot; grp00, grp01 groups.
SUGGEST = {"controls": ["ann04_0"], "file_faces": {"ann05_0": "fiona file"},
           "caption": {"ann05_1": "Cora Caption", "ann01_1": "Blind Typed", "grp00_0": "Gina Group"},          # typed captions (name + crop)
           "caption_crops": {"ann04_1": ("linked", "unlabelled"),        # handwriting: crop only
                             "ann04_0": ("ambiguous", "unlabelled"),     # unsure link: crop + note, no name
                             "ann00_0": ("linked", "light_region"),      # a blind image
                             "grp00_1": ("group", "typed_label")}}       # a group caption whose parse gave no name

GOOD_WIDE = None


def jpeg_of(width, height):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (width, height), (200, 200, 200)).save(b, "JPEG")
    return b.getvalue()


class CaptionCase(AnnotateCase):
    n_blind = 3
    n_plain = 3
    n_groups = 2
    suggest = SUGGEST

    def setUp(self):
        super().setUp()
        self.alice = self.client_for("alice")
        self.bob = self.client_for("bob")

    def sug(self, client, iid):
        r = client.get("/api/annotate/images/%s?mode=assisted" % iid)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["image"]["suggestions"]

    def unlock_blind(self, client, iid):
        r = self.put(client, iid, "blind", [self.manual(iid, 1, [41, 42, 80, 80])], "done")
        self.assertEqual(r.status_code, 200, r.text)
        r = client.post("/api/annotate/images/%s/unlock" % iid, json={}, headers=client.h)
        self.assertEqual(r.status_code, 200, r.text)


class TestImportValidation(CaptionCase):
    def _import(self, name, mutate=None, files=None, code="bad_package", suggest=SUGGEST, keep=False):
        d = Path(tempfile.mkdtemp(dir=self.tmp))
        make_annotate_package(d / "p", annotate_images(3, 3, None, 2), section_mutator=mutate, package_id=name, suggest=suggest)
        if files:
            files(d / "p")
        if keep:
            return packages.import_package(self.settings, d / "p", "t", force=True)
        with self.assertRaises(packages.PackageError) as cm:
            packages.import_package(self.settings, d / "p", "t", force=True)
        self.assertEqual(cm.exception.code, code)
        return cm.exception

    def test_good_package_counts_and_media_rows(self):
        c = self.conn()
        try:
            kinds = {r[0]: r[1] for r in c.execute("SELECT kind, COUNT(*) FROM media GROUP BY kind")}
            self.assertEqual(kinds["caption"], 7)
            self.assertEqual(c.execute("SELECT path FROM media WHERE kind='caption' AND key='ann05_cap1'").fetchone()[0].endswith("/captions/ann05_cap1.jpg"), True)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM annotate_suggest WHERE json_extract(payload_json, '$.cap') != ''").fetchone()[0], 7)
        finally:
            c.close()
        r = self._import("capgood000001", keep=True)
        self.assertEqual((r["captions"], r["counts"]["caption_crops"], r["counts"]["caption_faces"]), (7, 7, 7))

    def test_refused_sections(self):
        s = lambda f: (lambda sec: f(sec["suggest"]["faces"]))  # noqa: E731
        self._import("capbad0000001", s(lambda f: f["ann05_1"].__setitem__("cap", "ann04_cap1")))                       # crop of another image
        self._import("capbad0000002", s(lambda f: f["ann05_1"].__setitem__("cap", "../ann05_cap1")))                    # not the strict pattern
        self._import("capbad0000003", s(lambda f: f["ann05_1"].__setitem__("cap", "ann05_capX")))
        self._import("capbad0000004", s(lambda f: f["ann05_1"].__setitem__("cap_link", "maybe")))
        self._import("capbad0000005", s(lambda f: f["ann05_1"].__setitem__("cap_cls", "handwriting")))
        self._import("capbad0000006", s(lambda f: f["ann04_1"].__setitem__("caption_name", "Hand Written")))             # a name needs a typed_label caption
        self._import("capbad0000012", s(lambda f: f["ann05_1"].__setitem__("cap_cls", "light_region")))                  # typed name on a non-typed class
        self._import("capbad0000007", s(lambda f: f["ann04_0"].__setitem__("caption_name", "Ambiguous Name")))           # a name on an ambiguous link
        self._import("capbad0000008", s(lambda f: f["ann03_0"].update(caption_name="No Crop")))                          # a name without any crop
        self._import("capbad0000009", s(lambda f: f["ann03_0"].update(cap_link="linked")))                               # link without a crop
        self._import("capbad0000010", s(lambda f: f["ann04_1"].__setitem__("cap", 5)))
        self._import("capbad0000011", s(lambda f: f["ann04_1"].__setitem__("cap", "ann04_cap9")))                        # file missing from the package

    def test_extra_or_missing_caption_files_refuse_the_package(self):
        self._import("capfile000001", files=lambda p: (p / "annotate" / "captions" / "ann04_cap7.jpg").write_bytes(jpeg_bytes(1)))        # unreferenced file
        self._import("capfile000002", files=lambda p: (p / "annotate" / "captions" / "ann05_cap1.jpg").unlink())                         # missing file
        self._import("capfile000003", files=lambda p: [f.unlink() for f in (p / "annotate" / "captions").glob("*.jpg")])
        self._import("capfile000004", suggest={"controls": []}, files=lambda p: (p / "annotate" / "captions").mkdir(exist_ok=True) or
                     (p / "annotate" / "captions" / "ann04_cap0.jpg").write_bytes(jpeg_bytes(1)))                                       # crops without any reference

    def test_file_content_and_size_limits(self):
        def put(name, data):
            return lambda p: (p / "annotate" / "captions" / name).write_bytes(data)
        self._import("capsize000001", files=put("ann05_cap1.jpg", b"GIF89a not a jpeg"))
        self._import("capsize000002", files=put("ann05_cap1.jpg", jpeg_of(701, 40)))                                                  # wider than 700 px
        self._import("capsize000003", files=put("ann05_cap1.jpg", jpeg_of(100, 1401)))
        self._import("capsize000004", files=put("ann05_cap1.jpg", b"\xff\xd8\xff\xe0" + b"0" * 10))                                    # no size marker
        big = jpeg_of(10, 10)
        self._import("capsize000005", files=put("ann05_cap1.jpg", big + b"\0" * (1024 * 1024 + 1)), code="too_large")                                    # over the 1 MiB limit
        self._import("capsize000006", files=put("ann05_cap1.jpg", b""))
        r = self._import("capsize000007", files=put("ann05_cap1.jpg", jpeg_of(700, 500)), keep=True)                                   # the limits themselves are fine
        self.assertEqual(r["captions"], 7)

    def test_caption_crops_without_annotate_section_refused(self):
        d = Path(tempfile.mkdtemp(dir=self.tmp))
        from server_helpers import make_package
        make_package(d / "p", package_id="capnoann0001")
        (d / "p" / "annotate" / "captions").mkdir(parents=True)
        (d / "p" / "annotate" / "captions" / "x_cap0.jpg").write_bytes(jpeg_bytes(1))
        with self.assertRaises(packages.PackageError) as cm:
            packages.import_package(self.settings, d / "p", "t", force=True)
        self.assertEqual(cm.exception.code, "bad_package")

    def test_zip_import_and_traversal_names(self):
        import zipfile
        d = Path(tempfile.mkdtemp(dir=self.tmp))
        make_annotate_package(d / "p", annotate_images(3, 3, None, 2), package_id="capzip0000001", suggest=SUGGEST)
        zp = d / "pkg.zip"
        with zipfile.ZipFile(zp, "w") as z:
            for f in sorted((d / "p").rglob("*")):
                if f.is_file():
                    z.write(f, "museum-review/" + f.relative_to(d / "p").as_posix())
        r = packages.import_package(self.settings, zp, "t", force=True)
        self.assertEqual(r["captions"], 7)
        with zipfile.ZipFile(d / "bad.zip", "w") as z:
            z.writestr("data.json", "{}")
            z.writestr("annotate/captions/../../evil_cap0.jpg", jpeg_bytes(1))
        with self.assertRaises(packages.PackageError) as cm:
            packages.import_package(self.settings, d / "bad.zip", "t", force=True)
        self.assertEqual(cm.exception.code, "unsafe_archive")


class TestPayload(CaptionCase):
    def test_typed_name_with_crop_handwriting_crop_only_ambiguous_note(self):
        s = self.sug(self.alice, "ann05")
        self.assertEqual((s["ann05_1"]["caption_name"], s["ann05_1"]["caption"]), ("Cora Caption", {"url": "/media/caption/ann05_cap1", "link": "linked"}))
        s = self.sug(self.alice, "ann04")
        self.assertEqual((s["ann04_1"]["caption_name"], s["ann04_1"]["caption"]), ("", {"url": "/media/caption/ann04_cap1", "link": "linked"}))   # handwriting
        self.assertEqual((s["ann04_0"]["caption_name"], s["ann04_0"]["caption"]["link"]), ("", "ambiguous"))
        g = self.sug(self.alice, "grp00")
        self.assertEqual((g["grp00_0"]["caption_name"], g["grp00_1"]["caption_name"], g["grp00_1"]["caption"]["link"]), ("Gina Group", "", "group"))
        self.assertIsNone(self.sug(self.alice, "ann03")["ann03_0"]["caption"])      # a face without a caption

    def test_no_class_key_or_text_beyond_the_typed_name(self):
        for iid in ("ann04", "ann05", "grp00"):
            r = self.alice.get("/api/annotate/images/%s?mode=assisted" % iid)
            for w in ("cap_cls", "cap_link", "light_region", "unlabelled", "typed_label", '"cap"', "caption_class"):
                self.assertNotIn(w, r.text, w)
        # the typed name is the ONLY machine-read caption text: every other caption entry has an empty caption_name
        every = {}
        for iid in self.plain + self.groups:
            every.update(self.sug(self.alice, iid))
        named = {f for f, e in every.items() if e["caption_name"]}
        self.assertEqual(named, {"ann05_1", "grp00_0"})
        self.assertTrue(all(every[f]["caption"] for f in named))               # never a name without its crop

    def test_browse_payloads_never_mention_captions(self):
        lst = self.alice.get("/api/browse/images?limit=200").json()
        bodies = [json.dumps(lst)] + [self.alice.get("/api/browse/images/" + it["id"]).text for it in lst["items"]]
        for b in bodies + [self.alice.get("/api/annotate/images").text, self.alice.get("/api/annotate/images?set=groups").text, self.alice.get("/api/package").text]:
            self.assertNotIn("_cap", b)
            self.assertNotIn("Cora Caption", b)


class TestMedia(CaptionCase):
    def test_auth_headers_and_strict_keys(self):
        r = self.alice.get("/media/caption/ann05_cap1")
        self.assertEqual((r.status_code, r.headers["content-type"], r.headers["cache-control"]), (200, "image/jpeg", "private, max-age=3600"))
        self.assertIn("cookie", r.headers["vary"].lower())
        self.assertTrue(r.headers.get("etag"))
        self.assertEqual(self.alice.get("/media/caption/ann05_cap1", headers={"If-None-Match": r.headers["etag"]}).status_code, 304)
        self.assertEqual(r.content, (self.tmp / "apkg" / "annotate" / "captions" / "ann05_cap1.jpg").read_bytes())
        self.assertEqual(self.new_client().get("/media/caption/ann05_cap1").status_code, 401)                      # anonymous
        for bad in ("ann05_cap9", "ann05_1", "ann05", "..%2Fann05_cap1", "ann05_cap1.jpg", "ann05_cap01234", "ANN05_cap1", "nope_cap1", "ann05_cap-1"):
            self.assertEqual(self.alice.get("/media/caption/" + bad).status_code, 404, bad)
        self.assertEqual(self.alice.get("/media/captions/ann05_cap1").status_code, 404)                            # the kind is exactly 'caption'
        self.assertEqual(self.alice.get("/media/crop/ann05_cap1").status_code, 404)                                # not a crop key
        self.assertEqual(self.alice.get("/media/display/ann05_cap1").status_code, 404)

    def test_disabled_user_and_other_user(self):
        self.assertEqual(self.bob.get("/media/caption/grp00_cap0").status_code, 200)
        adm = self.client_for("admin1")
        self.assertEqual(adm.post("/api/admin/users/%d/disable" % self.users["bob"], json={}, headers=adm.h).status_code, 200)
        self.assertEqual(self.bob.get("/media/caption/grp00_cap0").status_code, 401)

    def test_caption_crops_of_non_blind_images_are_served(self):
        for key in ("ann04_cap0", "ann04_cap1", "ann05_cap1", "grp00_cap0", "grp00_cap1"):
            self.assertEqual(self.alice.get("/media/caption/" + key).status_code, 200, key)


class TestBlindRule(CaptionCase):
    def test_locked_blind_image_withholds_crop_name_and_link(self):
        b0, b1 = "ann00", "ann01"
        for key in ("ann00_cap0", "ann01_cap1"):
            self.assertEqual(self.alice.get("/media/caption/" + key).status_code, 404, key)          # same answer as an unknown key
        r = self.alice.get("/api/annotate/images/%s?mode=assisted" % b1)
        self.assertEqual(r.status_code, 403)
        for w in ("cap", "Blind Typed", "caption"):
            self.assertNotIn(w, r.text.replace("Finish this image in blind mode first.", ""), w)
        j = self.alice.get("/api/annotate/images/%s?mode=blind" % b1).json()
        self.assertEqual((j["image"]["faces"], j["image"]["suggestions"]), ([], {}))
        self.assertNotIn("Blind Typed", json.dumps(j))
        # skipping the blind pass is not enough: only done + unlock opens the crop
        self.put(self.alice, b1, "blind", [self.manual(b1, 1, [41, 42, 80, 80])], "skip", "no_face_visible" if "no_face_visible" in annotate.SKIP_REASONS else sorted(annotate.SKIP_REASONS)[0])
        self.assertEqual(self.alice.get("/media/caption/ann01_cap1").status_code, 404)
        self.assertEqual(self.alice.post("/api/annotate/images/%s/unlock" % b1, json={}, headers=self.alice.h).status_code, 409)
        self.assertEqual(self.alice.get("/media/caption/ann01_cap1").status_code, 404)

    def test_unlock_opens_it_for_that_user_only(self):
        b1 = "ann01"
        self.unlock_blind(self.alice, b1)
        s = self.sug(self.alice, b1)
        self.assertEqual((s["ann01_1"]["caption_name"], s["ann01_1"]["caption"]["url"]), ("Blind Typed", "/media/caption/ann01_cap1"))
        self.assertEqual(self.alice.get("/media/caption/ann01_cap1").status_code, 200)
        self.assertEqual(self.alice.get("/media/caption/ann00_cap0").status_code, 404)                 # another blind image: still locked
        self.assertEqual(self.bob.get("/media/caption/ann01_cap1").status_code, 404)                   # another user: still locked
        self.assertEqual(self.bob.get("/api/annotate/images/%s?mode=assisted" % b1).status_code, 403)
        self.assertEqual(self.new_client().get("/media/caption/ann01_cap1").status_code, 401)
        self.assertEqual(self.client_for("admin1").get("/media/caption/ann01_cap1").status_code, 404)  # an admin account is a user too

    def test_no_reviewer_facing_response_mentions_locked_blind_caption_data(self):
        needles = ["Blind Typed", "ann00_cap", "ann01_cap", "ann02_cap"]
        bodies = [self.alice.get(u).text for u in ("/api/annotate/images", "/api/annotate/images?set=groups", "/api/package", "/api/progress", "/api/comments",
                                                   "/api/annotate/policy.json", "/api/me")]
        lst = self.alice.get("/api/browse/images?limit=200").json()
        bodies.append(json.dumps(lst))
        bodies += [self.alice.get("/api/browse/images/" + it["id"]).text for it in lst["items"]]
        for task in ("pair", "label", "dup", "alias"):
            bodies.append(json.dumps(self.alice.get("/api/tasks/%s/queue" % task).json()))
        for iid in self.plain + self.groups:
            bodies.append(self.alice.get("/api/annotate/images/%s?mode=assisted" % iid).text)
        for b in self.blind:
            bodies.append(self.alice.get("/api/annotate/images/%s?mode=assisted" % b).text)
            bodies.append(self.alice.get("/api/annotate/images/%s?mode=blind" % b).text)
        for body in bodies:
            for n in needles:
                self.assertNotIn(n, body, n)

    def test_unlock_after_done_adds_crops_to_the_assisted_pass_only(self):
        b0 = "ann00"
        self.unlock_blind(self.alice, b0)
        self.assertEqual(self.alice.get("/api/annotate/images/%s?mode=blind" % b0).json()["image"]["suggestions"], {})   # the frozen blind pass stays clean
        s = self.sug(self.alice, b0)
        self.assertEqual(s["ann00_0"]["caption"], {"url": "/media/caption/ann00_cap0", "link": "linked"})
        self.assertEqual(s["ann00_0"]["caption_name"], "")


class TestAnswersAndExports(CaptionCase):
    def faces(self, iid, **sug):
        out = [self.model(iid, 0), self.model(iid, 1)]
        for j, s in sug.items():
            out[int(j[1:])] = dict(out[int(j[1:])], suggest=s)
        return out

    def test_accept_typed_caption_name_and_reject_handwriting_caption(self):
        ok = self.put(self.alice, "ann05", "assisted", [self.model("ann05", 0), dict(self.model("ann05", 1), person_name="Cora Caption",
                      suggest=dict(action="accepted", accepted_source="caption"))])
        self.assertEqual(ok.status_code, 200, ok.text)
        # handwriting: no machine reading exists, so 'accepted from caption' is refused
        bad = self.put(self.alice, "ann04", "assisted", [self.model("ann04", 0), dict(self.model("ann04", 1), person_name="X Y",
                       suggest=dict(action="accepted", accepted_source="caption"))])
        self.assertEqual(bad.status_code, 422)
        # the reviewer may still type what they read in the crop
        typed = self.put(self.alice, "ann04", "assisted", [self.model("ann04", 0), dict(self.model("ann04", 1), person_name="Read Byme",
                         suggest=dict(action="typed", typed_name="Read Byme"))])
        self.assertEqual(typed.status_code, 200, typed.text)

    def test_suggestion_log_and_combined_export_have_caption_columns(self):
        self.put(self.alice, "ann05", "assisted", [self.model("ann05", 0), dict(self.model("ann05", 1), person_name="Cora Caption",
                 suggest=dict(action="accepted", accepted_source="caption"))])
        self.put(self.alice, "ann04", "assisted", [dict(self.model("ann04", 0), suggest=dict(action="skipped")),
                 dict(self.model("ann04", 1), person_name="Read Byme", suggest=dict(action="typed", typed_name="Read Byme"))])
        self.put(self.alice, "ann03", "assisted", [dict(self.model("ann03", 0), suggest=dict(action="rejected_all")), self.model("ann03", 1)])
        adm = self.client_for("admin1")
        r = adm.get("/api/admin/annotate/suggestions.csv")
        _, body = annotate.split_header(r.text)
        rows = {x["face_id"]: x for x in csv.DictReader(io.StringIO(body, newline=""))}
        a = rows["ann05_1"]
        self.assertEqual((a["caption_name"], a["accepted_source"], a["action"], a["caption_crop"], a["caption_link"], a["caption_class"]),
                         ("Cora Caption", "caption", "accepted", "1", "linked", "typed_label"))
        h = rows["ann04_1"]
        self.assertEqual((h["caption_name"], h["action"], h["typed_name"], h["caption_crop"], h["caption_link"], h["caption_class"]),
                         ("", "typed", "Read Byme", "1", "linked", "unlabelled"))
        self.assertEqual(rows["ann04_0"]["caption_link"], "ambiguous")
        n = rows["ann03_0"]
        self.assertEqual((n["caption_crop"], n["caption_link"], n["caption_class"]), ("0", "", ""))
        comb = adm.get("/api/admin/annotate/export-combined.csv").text
        lines = comb.split("\r\n")
        hdr = next(i for i, l in enumerate(lines) if l.startswith("image_id,"))
        crows = list(csv.DictReader(io.StringIO("\r\n".join(lines[hdr:]), newline="")))
        c = {(x["image_id"], x["face_id"]): x for x in crows if x["mode"] == "assisted"}
        self.assertEqual((c[("ann05", "ann05_1")]["caption_name"], c[("ann05", "ann05_1")]["caption_crop"]), ("Cora Caption", "1"))
        self.assertEqual((c[("ann04", "ann04_1")]["caption_name"], c[("ann04", "ann04_1")]["caption_crop"]), ("", "1"))
        # the reviewer-facing routes cannot reach the log
        for path in ("/api/admin/annotate/suggestions.csv", "/api/admin/annotate/export-combined.csv"):
            self.assertEqual(self.alice.get(path).status_code, 403)
        # excel-safe variant keeps the new columns
        self.assertIn("caption_crop", adm.get("/api/admin/annotate/suggestions.csv?safe=1").text)

    def test_export_rows_of_a_package_without_captions_have_empty_columns(self):
        d = Path(tempfile.mkdtemp(dir=self.tmp))
        make_annotate_package(d / "p", annotate_images(3, 3, None, 2), package_id="capnone00001", suggest={"controls": []})
        packages.import_package(self.settings, d / "p", "t", force=True)
        c = self.client_for("alice")
        self.assertEqual(self.put(c, "ann04", "assisted", [dict(self.model("ann04", 0), suggest=dict(action="skipped")), self.model("ann04", 1)]).status_code, 200)
        adm = self.client_for("admin1")
        _, body = annotate.split_header(adm.get("/api/admin/annotate/suggestions.csv").text)
        row = next(csv.DictReader(io.StringIO(body, newline="")))
        self.assertEqual((row["caption_crop"], row["caption_link"], row["caption_class"], row["caption_name"]), ("0", "", "", ""))
        self.assertEqual(c.get("/api/annotate/images/ann04?mode=assisted").json()["image"]["suggestions"]["ann04_0"]["caption"], None)


class TestMigration(ServerCase):
    def test_v3_database_gets_caption_media_and_log_columns(self):
        import sqlite3
        from review_server import db
        p = self.tmp / "v3.sqlite3"
        conn = sqlite3.connect(p, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        for v in range(3):
            for stmt in [s for s in db.MIGRATIONS[v].split(";\n") if s.strip()]:
                conn.execute(stmt)
        conn.execute("PRAGMA user_version=3")
        conn.execute("INSERT INTO packages(package_id, imported_at, imported_by, item_counts_json, active) VALUES ('p1','t','x','{}',1)")
        conn.execute("INSERT INTO media(package_id, kind, key, path, content_type) VALUES ('p1','display','k','media/p1/display/k.jpg','image/jpeg')")
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO media(package_id, kind, key, path, content_type) VALUES ('p1','caption','k','x','image/jpeg')")
        db.migrate(conn)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], len(db.MIGRATIONS))
        conn.execute("INSERT INTO media(package_id, kind, key, path, content_type) VALUES ('p1','caption','k_cap0','x','image/jpeg')")
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM media").fetchone()[0], 2)               # the old row survived the table rebuild
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(annotation_suggest)")}
        self.assertTrue({"caption_crop", "caption_link", "caption_class"} <= cols)
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO media(package_id, kind, key, path, content_type) VALUES ('p1','evil','k','x','image/jpeg')")
        conn.close()
