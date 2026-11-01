"""Find similar faces from a photograph (review_server/photosearch.py, routes_photosearch.py): off by default (404, no navigation entry), the admin
toggle, upload validation (size, type by content, pixel limits, safe decoding), nothing stored or logged, per-user limits, one search at a time,
blind-subset canaries (names, files, albums and ids never appear, even when the gallery file itself contains blind faces), proposals not identities.
Synthetic data and a fake engine only: no model is loaded and no real photograph is used."""
import hashlib
import io
import json
import logging
import os
import struct
import threading
import zlib

import numpy as np
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from explore_helpers import CANARY_ALBUM, CANARY_FILE, CANARY_LEAD, ExploreCase
from review_server import db, photosearch as PS
from review_server.cli import main as cli_main
from review_server.routes_explore import Index

MARKER = "UPLOADMARKER7f3a91c2"


def unit(seed):
    v = np.random.default_rng(seed).normal(size=512).astype(np.float32)
    return v / np.linalg.norm(v)


def emb_for(face_id):
    return unit(int(hashlib.sha1(face_id.encode()).hexdigest()[:8], 16))


def picture(size=(120, 90), fmt="JPEG", orient=None, marker=True):
    im = Image.new("RGB", size, (90, 130, 170))
    for x in range(0, size[0], 7):
        for y in range(0, size[1], 5):
            im.putpixel((x, y), ((x * 3) % 256, (y * 5) % 256, 200))
    b = io.BytesIO()
    if fmt == "JPEG":
        kw = {"comment": MARKER.encode()} if marker else {}
        if orient:
            ex = im.getexif()
            ex[0x0112] = orient
            kw["exif"] = ex.tobytes()
        im.save(b, "JPEG", **kw)
    elif fmt == "PNG":
        info = PngInfo()
        if marker:
            info.add_text("note", MARKER)
        im.save(b, "PNG", pnginfo=info)
    else:
        im.save(b, fmt)
    return b.getvalue()


def png_header_only(w, h):
    """A PNG that claims w x h pixels but holds no pixel data (what a decompression bomb's header looks like)."""
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IEND", b"")


class FakeEngine:
    """Returns the detections it was given and remembers what it saw (the shape of the picture)."""

    def __init__(self, dets=None):
        self.dets, self.shapes, self.calls = dets or [], [], 0

    def faces(self, rgb):
        self.calls += 1
        self.shapes.append(rgb.shape)
        return [dict(d) for d in self.dets]


class PhotoCase(ExploreCase):
    def setUp(self):
        super().setUp()
        self.settings.photo_search_env = True
        self.settings.photo_search_model_dir = self.tmp / "no-models"
        self.engine = FakeEngine()
        self.app.state.photo_engine = self.engine
        c = self.conn()
        try:
            self.idx = Index(c, self.summary["package_id"])
            self.pkg_id = self.summary["package_id"]
            self.all_faces = {}
            for r in c.execute("SELECT item_id, payload_json FROM items WHERE task='image'"):
                for f in json.loads(r["payload_json"]).get("faces") or []:
                    self.all_faces[f["id"]] = r["item_id"]
        finally:
            c.close()
        self.admin = self.client_for("admin1")
        self.alice = self.client_for("alice")

    def make_gallery(self, with_blind=False, package_id=None):
        """A gallery file for the package. with_blind=True writes blind-subset faces INTO the file (bypassing build_gallery's filter) to prove the second filter."""
        fids = sorted(self.all_faces if with_blind else self.idx.face_image)
        iids = [self.all_faces[f] for f in fids]
        d = self.settings.data_dir
        npz, js = PS.gallery_paths(d)
        npz.parent.mkdir(parents=True, exist_ok=True)
        np.savez(npz, emb=np.stack([emb_for(f) for f in fids]), face_ids=np.array(fids), image_ids=np.array(iids))
        js.write_text(json.dumps({"format": PS.GALLERY_FORMAT, "package_id": package_id or self.pkg_id, "n_faces": len(fids), "n_images": len(set(iids))}))

    def limits(self, per_min=1000, per_hour=1000):
        self.app.state.photo_limiter = PS.RateLimit(per_min, per_hour)
        self.app.state.photo_sem = threading.Lock()

    def turn_on(self):
        r = self.admin.put("/api/admin/photo-search", json={"enabled": True}, headers=self.admin.h)
        self.assertEqual(r.status_code, 200, r.text)

    def ready(self, with_blind=False, dets=None):
        self.make_gallery(with_blind=with_blind)
        self.turn_on()
        self.engine.dets = dets if dets is not None else [{"box": [10, 10, 40, 50], "score": 0.99, "emb": emb_for("img00_0")}]

    def search(self, client=None, data=None, ct="image/jpeg", **kw):
        c = client or self.alice
        return c.post("/api/photo-search", content=data if data is not None else picture(), headers=dict(c.h, **{"Content-Type": ct}), **kw)


class TestSwitch(PhotoCase):
    def test_off_by_default_is_404_and_no_navigation_flag(self):
        self.make_gallery()
        self.engine.dets = [{"box": [1, 1, 5, 5], "score": 0.9, "emb": emb_for("img00_0")}]
        for c in (self.alice, self.admin):
            self.assertEqual(c.get("/api/photo-search").status_code, 404)
            self.assertEqual(self.search(c).status_code, 404)
            self.assertNotIn("features", c.get("/api/package").json())
        self.assertEqual(self.engine.calls, 0)
        r = self.admin.get("/api/admin/photo-search").json()
        self.assertEqual((r["env_flag"], r["enabled"], r["effective"]), (True, False, False))

    def test_same_404_body_as_an_unknown_route(self):
        r1 = self.alice.get("/api/photo-search")
        r2 = self.alice.get("/api/photo-searchx")
        self.assertEqual((r1.status_code, r1.json()), (r2.status_code, r2.json()))

    def test_environment_flag_missing_means_the_toggle_cannot_be_turned_on(self):
        self.settings.photo_search_env = False
        r = self.admin.put("/api/admin/photo-search", json={"enabled": True}, headers=self.admin.h)
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "env_flag_off"))
        self.assertEqual(self.alice.get("/api/photo-search").status_code, 404)
        self.assertFalse(self.admin.get("/api/admin/photo-search").json()["enabled"])

    def test_turning_off_the_environment_flag_overrides_a_stored_on(self):
        self.ready()
        self.assertEqual(self.alice.get("/api/photo-search").status_code, 200)
        self.settings.photo_search_env = False
        self.assertEqual(self.alice.get("/api/photo-search").status_code, 404)
        self.assertEqual(self.search().status_code, 404)
        self.assertNotIn("features", self.alice.get("/api/package").json())

    def test_admin_toggle_roundtrip_is_audited_and_visible_in_package_features(self):
        self.ready()
        self.assertEqual(self.alice.get("/api/package").json()["features"], {"photo_search": True})
        self.assertEqual(self.search().status_code, 200)
        r = self.admin.put("/api/admin/photo-search", json={"enabled": False}, headers=self.admin.h)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.search().status_code, 404)
        self.assertNotIn("features", self.alice.get("/api/package").json())
        c = self.conn()
        try:
            acts = [r["action"] for r in c.execute("SELECT action FROM audit_log WHERE action LIKE 'photo_search%' ORDER BY id")]
        finally:
            c.close()
        self.assertEqual(acts, ["photo_search_on", "photo_search", "photo_search_off"])

    def test_only_admins_flip_it_and_it_needs_csrf_json_and_strict_body(self):
        a = self.alice
        self.assertEqual(a.put("/api/admin/photo-search", json={"enabled": True}, headers=a.h).status_code, 403)
        self.assertEqual(a.get("/api/admin/photo-search").status_code, 403)
        anon = self.new_client()
        self.assertEqual(anon.get("/api/admin/photo-search").status_code, 401)
        self.assertEqual(anon.get("/api/photo-search").status_code, 401)
        self.assertEqual(anon.post("/api/photo-search", content=picture(), headers={"Content-Type": "image/jpeg"}).status_code, 401)
        ad = self.admin
        self.assertEqual(ad.put("/api/admin/photo-search", json={"enabled": True}).status_code, 403)
        for bad in ({"enabled": "yes"}, {"enabled": 1}, {}, {"enabled": True, "x": 1}):
            self.assertEqual(ad.put("/api/admin/photo-search", json=bad, headers=ad.h).status_code, 422, bad)
        self.assertFalse(ad.get("/api/admin/photo-search").json()["enabled"])

    def test_forced_password_change_blocks_it(self):
        self.ready()
        self.add_user("newbie", must_change=True)
        n = self.client_for("newbie")
        self.assertEqual(n.get("/api/photo-search").status_code, 403)
        self.assertEqual(self.search(n).status_code, 403)

    def test_admin_view_describes_engine_and_gallery_without_a_gallery(self):
        self.app.state.photo_engine = None
        v = self.admin.get("/api/admin/photo-search").json()
        self.assertFalse(v["engine"]["available"])
        self.assertFalse(v["gallery"]["available"])
        self.assertIn("museum", v["approval_note"].lower())
        self.make_gallery()
        self.assertTrue(self.admin.get("/api/admin/photo-search").json()["gallery"]["available"])


class TestSearch(PhotoCase):
    def setUp(self):
        super().setUp()
        self.limits()

    def test_nearest_faces_proposals_with_names_thumbnails_and_scores(self):
        self.ready(dets=[{"box": [12, 9, 36, 45], "score": 0.98, "emb": emb_for("img02_0")}])
        r = self.search()
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json()
        f = j["faces"][0]
        top = f["matches"][0]
        self.assertEqual((top["image"]["id"], top["face_id"], top["score"]), ("img02", "img02_0", 1.0))
        self.assertEqual(top["image"]["name"], "Grace Hopper")
        self.assertEqual(top["image"]["name_note"], "file name says (provisional)")
        self.assertEqual(top["image"]["thumb"], "/media/thumb/img02")
        self.assertEqual(f["box"], {"x": 10.0, "y": 10.0, "w": 30.0, "h": 50.0})
        scores = [m["cos"] for m in f["matches"]]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertEqual(len({m["image"]["id"] for m in f["matches"]}), len(f["matches"]), "one match per photograph")
        self.assertLessEqual(len(f["matches"]), PS.PER_FACE)
        self.assertEqual((j["n_faces_found"], j["n_faces_searched"], j["kept"]), (1, 1, False))

    def test_wording_is_a_proposal_never_an_identity(self):
        self.ready()
        j = self.search().json()
        text = json.dumps({k: j[k] for k in ("note", "similarity_note", "notice")})
        self.assertIn("looks closer to", j["note"].lower())
        self.assertIn("not kept", j["notice"].lower())
        self.assertIn("museum allows", j["notice"].lower())
        for bad in ("is the same", "is the person", "identified as", "match found", "this is "):
            self.assertNotIn(bad, text.lower())
        self.assertFalse({"identity", "person", "is", "name_is"} & set(j["faces"][0]["matches"][0]))

    def test_blind_subset_is_excluded_even_if_the_gallery_file_contains_blind_faces(self):
        # the upload's face is exactly a blind face; the gallery file (wrongly) holds the blind faces too
        blind_face = [f for f, i in self.all_faces.items() if i in self.blind][0]
        self.ready(with_blind=True, dets=[{"box": [5, 5, 30, 30], "score": 0.99, "emb": emb_for(blind_face)}])
        r = self.search()
        self.assertEqual(r.status_code, 200)
        j = r.json()
        shown = {m["image"]["id"] for f in j["faces"] for m in f["matches"]}
        self.assertFalse(shown & set(self.blind))
        self.assertTrue(shown, "other photographs are still returned")
        for w in self.leak_words() + [blind_face]:
            self.assertNotIn(w.lower(), r.text.lower(), w)
        for w in (CANARY_LEAD, CANARY_FILE, CANARY_ALBUM):
            self.assertNotIn(w, r.text)

    def test_build_gallery_leaves_blind_faces_out_and_records_it(self):
        index_rows = sorted((f, i) for f, i in self.all_faces.items())
        emb = np.stack([emb_for(f) for f, _ in index_rows])
        p = self.tmp / "emb.npy"
        np.save(p, emb)
        meta = PS.build_gallery(self.settings.data_dir, self.pkg_id, self.idx.face_image, set(self.blind), p, index_rows, "2026-11-01T00:00:00Z")
        blind_faces = [f for f, i in index_rows if i in self.blind]
        self.assertEqual(meta["dropped_blind_subset"], len(blind_faces))
        g = PS.load_gallery(self.settings.data_dir)
        self.assertFalse(set(g.image_ids) & set(self.blind))
        self.assertFalse(set(g.face_ids) & set(blind_faces))
        self.assertEqual(meta["n_faces"], len(g.face_ids))
        self.assertEqual(meta["source_embeddings_sha256"], hashlib.sha256(p.read_bytes()).hexdigest())
        npz, js = PS.gallery_paths(self.settings.data_dir)
        self.assertEqual(oct(npz.stat().st_mode & 0o777), "0o600")

    def test_build_gallery_refuses_bad_inputs(self):
        rows = sorted(self.idx.face_image.items())
        good = np.stack([emb_for(f) for f, _ in rows])
        d = self.settings.data_dir

        def run(arr, idx_rows=rows):
            p = self.tmp / "e.npy"
            np.save(p, arr)
            return PS.build_gallery(d, self.pkg_id, self.idx.face_image, set(self.blind), p, idx_rows, "t")
        with self.assertRaises(ValueError):
            run(good * 2)                                   # not unit length
        with self.assertRaises(ValueError):
            run(good[:-1])                                  # row count differs from the index
        bad = good.copy()
        bad[0, 0] = np.nan
        with self.assertRaises(ValueError):
            run(bad)
        with self.assertRaises(ValueError):
            run(good[:, :100])
        with self.assertRaises(ValueError):
            run(good, [(rows[0][0], rows[0][1])] * len(rows))   # duplicate face ids
        with self.assertRaises(ValueError):
            run(good[:1], [("unknown_face", "img00")])           # nothing belongs to the package

    def test_cli_import_gallery(self):
        index_rows = sorted(self.all_faces.items())
        np.save(self.tmp / "e.npy", np.stack([emb_for(f) for f, _ in index_rows]))
        with open(self.tmp / "i.csv", "w") as fh:
            fh.write("embedding_index,face_id,image_id\n")
            for n, (f, i) in enumerate(index_rows):
                fh.write("%d,%s,%s\n" % (n, f, i))
        rc = cli_main(["--data-dir", str(self.settings.data_dir), "import-gallery", "--embeddings", str(self.tmp / "e.npy"), "--index", str(self.tmp / "i.csv")])
        self.assertEqual(rc, 0)
        g = PS.load_gallery(self.settings.data_dir)
        self.assertEqual(g.meta["package_id"], self.pkg_id)
        self.assertFalse(set(g.image_ids) & set(self.blind))
        self.turn_on()
        self.engine.dets = [{"box": [1, 1, 20, 20], "score": 0.9, "emb": emb_for("img00_0")}]
        self.assertEqual(self.search().status_code, 200)

    def test_faces_below_the_detector_threshold_are_not_searched_and_at_most_five_are(self):
        dets = [{"box": [i, i, 20, 20], "score": 0.99 - i / 100, "emb": emb_for("img0%d_0" % (i % 9))} for i in range(7)] + [{"box": [0, 0, 9, 9], "score": 0.3, "emb": emb_for("img01_0")}]
        self.ready(dets=dets)
        j = self.search().json()
        self.assertEqual((j["n_faces_found"], j["n_faces_searched"]), (7, PS.MAX_FACES))
        self.assertEqual([f["index"] for f in j["faces"]], [1, 2, 3, 4, 5])

    def test_no_face_found_is_an_empty_answer_not_an_error(self):
        self.ready(dets=[])
        j = self.search().json()
        self.assertEqual((j["faces"], j["n_faces_found"], j["n_matches"]), ([], 0, 0))

    def test_not_ready_cases_are_503_and_never_run_the_engine(self):
        self.turn_on()
        r = self.search()
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (503, "no_gallery"))
        self.make_gallery(package_id="someotherpackage")
        self.assertEqual(self.search().json()["error"]["code"], "no_gallery")
        s = self.alice.get("/api/photo-search").json()
        self.assertFalse(s["ready"])
        self.app.state.photo_engine = None                        # no engine injected, model folder empty (see setUp)
        self.make_gallery()
        r = self.search()
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (503, "engine_unavailable"))
        self.assertEqual(self.engine.calls, 0)
        self.assertFalse(self.alice.get("/api/photo-search").json()["ready"])

    def test_status_route_for_reviewers(self):
        self.ready()
        s = self.alice.get("/api/photo-search").json()
        self.assertTrue(s["ready"] and s["enabled"])
        self.assertEqual(s["limits"]["types"], ["JPEG", "PNG", "WebP"])
        self.assertIn("not kept", s["notice"].lower())


class TestUploadValidation(PhotoCase):
    def setUp(self):
        super().setUp()
        self.ready()
        self.limits()

    def code(self, r):
        return r.status_code, r.json()["error"]["code"]

    def test_type_is_decided_from_the_bytes_not_the_header(self):
        for fmt in ("JPEG", "PNG", "WEBP"):
            r = self.search(data=picture(fmt=fmt), ct="application/octet-stream")
            self.assertEqual(r.status_code, 200, (fmt, r.text))
        # a JPEG that claims to be a PNG is still a JPEG; a text file that claims to be a JPEG is refused
        self.assertEqual(self.search(data=picture(), ct="image/png").status_code, 200)
        for blob in (b"hello world, this is not a picture" * 20, b"<svg xmlns='http://www.w3.org/2000/svg' width='50' height='50'></svg>" * 3,
                     b"<html><script>alert(1)</script></html>" * 5, b"GIF89a" + b"\x00" * 200, b"%PDF-1.4\n" + b"0" * 200, b"PK\x03\x04" + b"0" * 200,
                     b"II*\x00" + b"0" * 200, b"\x00\x00\x00\x18ftypheic" + b"0" * 200, b"MZ" + b"0" * 200, b""):
            r = self.search(data=blob, ct="image/jpeg")
            self.assertIn(r.status_code, (415, 422), blob[:12])
            self.assertEqual(r.json()["error"]["message"] in ("Use a JPEG, PNG or WebP photograph.", "No photograph was sent."), True)

    def test_sniffing_unit(self):
        self.assertEqual(PS.sniff(picture()), "jpeg")
        self.assertEqual(PS.sniff(picture(fmt="PNG")), "png")
        self.assertEqual(PS.sniff(picture(fmt="WEBP")), "webp")
        self.assertIsNone(PS.sniff(b"RIFF\x00\x00\x00\x00WAVEfmt "))
        self.assertIsNone(PS.sniff(b""))

    def test_declared_content_types_that_are_not_images_are_415(self):
        for ct in ("application/json", "text/plain", "multipart/form-data; boundary=x", "application/x-www-form-urlencoded", "application/zip"):
            self.assertEqual(self.search(ct=ct).status_code, 415, ct)

    def test_size_cap_with_and_without_content_length(self):
        self.settings.photo_search_max_bytes = 1500
        big = picture(size=(300, 300))
        self.assertGreater(len(big), 1500)
        r = self.search(data=big)
        self.assertEqual(r.status_code, 413)

        def chunks():
            for i in range(0, len(big), 400):
                yield big[i:i + 400]
        r = self.search(data=chunks())
        self.assertEqual(r.status_code, 413)
        self.assertEqual(self.engine.calls, 0)

    def test_pixel_limits_are_checked_from_the_header_before_decoding(self):
        r = self.search(data=png_header_only(60000, 60000), ct="image/png")
        self.assertEqual(self.code(r), (422, "too_many_pixels"))
        self.settings.photo_search_max_pixels = 10_000
        r = self.search(data=picture(size=(200, 200)))
        self.assertEqual(self.code(r), (422, "too_many_pixels"))
        self.assertEqual(self.engine.calls, 0)

    def test_tiny_truncated_and_corrupt_pictures_are_refused_politely(self):
        self.assertEqual(self.code(self.search(data=picture(size=(20, 20)))), (422, "too_small"))
        whole = picture(size=(300, 300))
        self.assertEqual(self.code(self.search(data=whole[: len(whole) // 2])), (422, "bad_image"))
        self.assertEqual(self.code(self.search(data=b"\xff\xd8\xff" + os.urandom(500))), (422, "bad_image"))
        self.assertEqual(self.code(self.search(data=picture(fmt="PNG")[:60], ct="image/png")), (422, "bad_image"))

    def test_error_messages_never_echo_the_input(self):
        r = self.search(data=b"\xff\xd8\xff" + MARKER.encode() * 4)
        self.assertNotIn(MARKER, r.text)

    def test_exif_orientation_is_applied_and_big_pictures_are_shrunk(self):
        self.search(data=picture(size=(160, 80), orient=6))                 # rotated by 90 degrees: tall
        self.assertEqual(self.engine.shapes[-1], (160, 80, 3))
        self.search(data=picture(size=(160, 80)))
        self.assertEqual(self.engine.shapes[-1], (80, 160, 3))
        big = Image.new("RGB", (3000, 2000), (50, 60, 70))
        b = io.BytesIO()
        big.save(b, "PNG")
        self.search(data=b.getvalue(), ct="image/png")
        self.assertEqual(max(self.engine.shapes[-1][:2]), PS.MAX_EDGE)

    def test_animated_picture_uses_only_the_first_frame(self):
        frames = [Image.new("RGB", (64, 64), (i * 40, 0, 0)) for i in range(4)]
        b = io.BytesIO()
        frames[0].save(b, "WEBP", save_all=True, append_images=frames[1:], duration=50)
        r = self.search(data=b.getvalue(), ct="image/webp")
        self.assertEqual(r.status_code, 200)

    def test_decode_returns_rgb_uint8(self):
        a = PS.decode_image(picture(fmt="PNG"), 10_000_000)
        self.assertEqual((a.dtype, a.ndim, a.shape[2]), (np.uint8, 3, 3))
        im = Image.new("RGBA", (64, 64), (1, 2, 3, 100))
        b = io.BytesIO()
        im.save(b, "PNG")
        self.assertEqual(PS.decode_image(b.getvalue(), 10_000_000).shape, (64, 64, 3))


class TestNothingKept(PhotoCase):
    def setUp(self):
        super().setUp()
        self.limits()

    def snapshot(self):
        files = {}
        for root, _, names in os.walk(self.settings.data_dir):
            for n in names:
                p = os.path.join(root, n)
                if n.startswith("review.sqlite3"):
                    continue
                files[os.path.relpath(p, self.settings.data_dir)] = (os.path.getsize(p), os.stat(p).st_mtime_ns)
        c = self.conn()
        try:
            tables = [r["name"] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            counts = {t: c.execute('SELECT COUNT(*) AS n FROM "%s"' % t).fetchone()["n"] for t in tables if t not in ("audit_log", "sessions")}
        finally:
            c.close()
        return files, counts

    def test_nothing_is_written_to_disk_database_or_log_and_the_audit_line_is_counts_only(self):
        self.ready(dets=[{"box": [10, 10, 40, 50], "score": 0.99, "emb": emb_for("img00_0")}])
        records = []

        class H(logging.Handler):
            def emit(self, rec):
                records.append(rec.getMessage())
        h = H(level=logging.DEBUG)
        root = logging.getLogger()
        old = root.level
        root.addHandler(h)
        root.setLevel(logging.DEBUG)
        before = self.snapshot()
        try:
            r = self.search(data=picture(fmt="PNG"), ct="image/png")
            r2 = self.search(data=picture(), ct="image/jpeg")
            bad = self.search(data=b"\xff\xd8\xff" + MARKER.encode() * 3)
        finally:
            root.removeHandler(h)
            root.setLevel(old)
        self.assertEqual((r.status_code, r2.status_code, bad.status_code), (200, 200, 422))
        self.assertEqual(self.snapshot(), before)
        self.assertFalse([m for m in records if MARKER in m])
        c = self.conn()
        try:
            rows = [(x["action"], x["detail_json"]) for x in c.execute("SELECT action, detail_json FROM audit_log WHERE action LIKE 'photo_search%' ORDER BY id")]
            dump = " ".join(str(tuple(x)) for x in c.execute("SELECT * FROM audit_log"))
        finally:
            c.close()
        self.assertNotIn(MARKER, dump)
        self.assertEqual([a for a, _ in rows], ["photo_search_on", "photo_search", "photo_search", "photo_search_refused"])
        self.assertEqual(json.loads(rows[1][1]), {"faces": 1, "matches": r.json()["n_matches"]})
        self.assertEqual(json.loads(rows[3][1]), {"code": "bad_image"})
        self.assertNotIn(MARKER, r.text)

    def test_no_temporary_file_is_created_for_the_upload(self):
        import tempfile
        self.ready()
        tmpdir = tempfile.gettempdir()
        before = set(os.listdir(tmpdir))
        self.search(data=picture(size=(400, 300)))
        after = set(os.listdir(tmpdir))
        self.assertFalse([n for n in after - before if os.path.getsize(os.path.join(tmpdir, n)) > 0 and os.path.isfile(os.path.join(tmpdir, n)) and n.startswith("tmp")])

    def test_responses_are_no_store(self):
        self.ready()
        r = self.search()
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertEqual(self.alice.get("/api/photo-search").headers["cache-control"], "no-store")


class TestLimits(PhotoCase):
    def setUp(self):
        super().setUp()
        self.ready()

    def test_per_minute_limit_is_per_user_and_refused_requests_do_not_count(self):
        self.limits(3, 100)
        codes = [self.search().status_code for _ in range(5)]
        self.assertEqual(codes, [200, 200, 200, 429, 429])
        r = self.search()
        self.assertEqual(r.json()["error"]["code"], "rate_limited")
        self.assertGreaterEqual(int(r.headers["retry-after"]), 1)
        self.assertEqual(self.search(self.client_for("bob")).status_code, 200, "the limit is per user")
        self.clock.advance(61)
        self.assertEqual(self.search().status_code, 200)

    def test_per_hour_limit(self):
        self.limits(100, 5)
        codes = []
        for _ in range(7):
            codes.append(self.search().status_code)
            self.clock.advance(20)
        self.assertEqual(codes, [200] * 5 + [429, 429])
        self.clock.advance(3600)
        self.assertEqual(self.search().status_code, 200)

    def test_a_refused_upload_still_uses_up_an_attempt(self):
        self.limits(2, 100)
        self.assertEqual(self.search(data=b"nope" * 30).status_code, 415)
        self.assertEqual(self.search(data=b"nope" * 30).status_code, 415)
        self.assertEqual(self.search().status_code, 429)

    def test_default_limits_are_strict(self):
        self.assertEqual((self.settings.photo_search_per_min, self.settings.photo_search_per_hour), (3, 12))

    def test_only_one_search_runs_at_a_time(self):
        sem, _ = __import__("review_server.routes_photosearch", fromlist=["_runtime"])._runtime(self.app)
        self.assertTrue(sem.acquire(blocking=False))
        try:
            r = self.search()
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (503, "busy"))
            self.assertEqual(r.headers["retry-after"], "5")
        finally:
            sem.release()
        self.assertEqual(self.search().status_code, 200)
        self.assertTrue(sem.acquire(blocking=False), "the lock is released after a search")
        sem.release()

    def test_lock_is_released_after_a_failed_search(self):
        self.search(data=b"x" * 50)
        sem, _ = __import__("review_server.routes_photosearch", fromlist=["_runtime"])._runtime(self.app)
        self.assertTrue(sem.acquire(blocking=False))
        sem.release()

    def test_rate_limit_unit(self):
        rl = PS.RateLimit(2, 3)
        self.assertEqual([rl.hit(1, t) for t in (0, 1)], [0, 0])
        self.assertGreater(rl.hit(1, 2), 0)
        self.assertEqual(rl.hit(1, 61), 0)
        self.assertGreater(rl.hit(1, 62), 0)           # 3 in the hour
        self.assertEqual(rl.hit(2, 62), 0)
        self.assertEqual(rl.hit(1, 3700), 0)


class TestEngineStatus(PhotoCase):
    def test_engine_status_needs_both_packages_and_the_model_files(self):
        ok, why = PS.engine_status(self.settings)
        self.assertFalse(ok)                                  # model dir is an empty folder in this test
        self.assertTrue(why)
        d = self.tmp / "no-models" / "models" / "buffalo_l"
        d.mkdir(parents=True)
        for f in PS.NEEDED_MODELS:
            (d / f).write_bytes(b"x")
        ok2, why2 = PS.engine_status(self.settings)
        try:
            import insightface, onnxruntime  # noqa: F401
            self.assertTrue(ok2, why2)
        except ImportError:
            self.assertFalse(ok2)
