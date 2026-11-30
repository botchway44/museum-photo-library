"""Album display names: raw folder name stays the ID, the label is a whitespace fix plus an optional curator mapping. Synthetic data only."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from explore_helpers import ExploreCase

from review_server import album_names
from review_server.album_names import album_label, album_meta, clean, derive_meta

ROOT = Path(__file__).resolve().parent.parent


class TestLabel(unittest.TestCase):
    def test_whitespace_only_fix(self):
        self.assertEqual(clean("  Bryant  Wormwood   Wildes Griffen "), "Bryant Wormwood Wildes Griffen")
        self.assertEqual(album_label("Lord Family 5465", {}), "Lord Family 5465")      # numbers and spelling untouched
        self.assertEqual(album_label("Lord Thompson Hacket Warren", {}), "Lord Thompson Hacket Warren")
        self.assertEqual(album_label("", {}), "")

    def test_mapping_wins_and_is_cleaned(self):
        self.assertEqual(album_label("Lord Family 5465", {"Lord Family 5465": " Lord  Family "}), "Lord Family")

    def test_shipped_mapping_takes_a_trailing_year_or_code_out_of_the_label_and_nothing_else(self):
        m = json.loads((ROOT / "review_server/data/album_display_names.json").read_text())
        self.assertEqual(m["Bourne Family 1918"], "Bourne Family")
        self.assertEqual(m["Dudley Family Collection 50"], "Dudley Family Collection")
        self.assertEqual(m["Lord Family 5465"], "Lord Family")
        for raw, shown in m.items():
            self.assertEqual(shown, clean(album_names.TRAILING_NUMBER.sub("", clean(raw))), raw)      # only the number goes, never a letter
            # and the number is kept as metadata, so nothing is lost
            self.assertTrue(album_meta(raw, {}) or shown == clean(raw), raw)
        self.assertEqual(album_meta("Lord Family 5465", {}), [{"type": "folder_code", "text": "5465"}])
        self.assertEqual(album_meta("Bourne Family 1918", {}), [{"type": "year", "text": "1918"}])
        self.assertEqual(album_label("Bourne Family 1918"), "Bourne Family")
        self.assertEqual(album_label("Coleman Deering"), "Coleman Deering")
        self.assertEqual(album_label("Bryant  Wormwood Wildes Griffen"), "Bryant Wormwood Wildes Griffen")

    def test_bad_or_missing_mapping_file_falls_back(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "m.json"
            self.assertEqual(album_names.load_mapping(p), {})
            p.write_text("{not json")
            self.assertEqual(album_names.load_mapping(p), {})
            p.write_text('["x"]')
            self.assertEqual(album_names.load_mapping(p), {})
            p.write_text('{"A": "B", "C": 5, "D": "  "}')
            self.assertEqual(album_names.load_mapping(p), {"A": "B"})


class TestMeta(unittest.TestCase):
    def test_derived_from_the_raw_name(self):
        self.assertEqual(derive_meta("Sample Family 1918"), [{"type": "year", "text": "1918"}])
        self.assertEqual(derive_meta("Sample Family 5465"), [{"type": "folder_code", "text": "5465"}])   # 4 digits but not a year
        self.assertEqual(derive_meta("Sample Family 50"), [{"type": "folder_code", "text": "50"}])
        self.assertEqual(derive_meta("Sample Family 1700"), [{"type": "year", "text": "1700"}])
        self.assertEqual(derive_meta("Sample Family 2030"), [{"type": "year", "text": "2030"}])
        self.assertEqual(derive_meta("Sample Family 2031"), [{"type": "folder_code", "text": "2031"}])
        self.assertEqual(derive_meta("Sample 1918 Family"), [])           # only a trailing number
        self.assertEqual(derive_meta("Project Fall _26"), [])
        self.assertEqual(derive_meta(""), [])
        self.assertEqual(derive_meta("  Sample   Family  50 "), [{"type": "folder_code", "text": "50"}])

    def test_without_a_mapping_entry_the_label_is_unchanged_and_a_shorter_label_keeps_the_code(self):
        self.assertEqual(album_label("Sample Family 1918", {}), "Sample Family 1918")
        self.assertEqual(album_label("Sample Family 50", {}), "Sample Family 50")
        self.assertEqual(album_label("Sample Family 50", {"Sample Family 50": "Sample Family"}), "Sample Family")
        self.assertEqual(album_meta("Sample Family 50", {}), [{"type": "folder_code", "text": "50"}])

    def test_mapping_object_form(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "m.json"
            p.write_text(json.dumps({"A 7": {"label": "Short", "meta": [{"type": "year", "text": "1900"}, {"type": "bogus", "text": "x"}, {"text": ""}]}, "B": "Plain"}))
            self.assertEqual(album_names.load_mapping(p), {"A 7": "Short", "B": "Plain"})
            metas = album_names._load(p)[1]
            self.assertEqual(album_meta("A 7", metas), [{"type": "folder_code", "text": "7"}, {"type": "year", "text": "1900"}, {"type": "other", "text": "x"}])


class TestApi(ExploreCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        p = Path(self._t.name) / "m.json"
        p.write_text(json.dumps({"Album A": "Zebra Folder"}))
        pp = mock.patch.object(album_names, "MAPPING_PATH", p)
        pp.start()
        self.addCleanup(pp.stop)
        super().setUp()

    def test_labels_in_every_payload_and_raw_name_stays_id(self):
        a = self.client_for("alice")
        alb = a.get("/api/browse/albums").json()
        by = {x["name"]: x for x in alb["items"]}
        self.assertEqual(by["Album A"]["label"], "Zebra Folder")
        self.assertEqual(by["Album B"]["label"], "Album B")
        self.assertEqual(alb["no_album_count"] + alb["in_album_count"], a.get("/api/browse").json()["total"])
        self.assertIn("not in any album folder", alb["no_album_note"])
        b = a.get("/api/browse").json()
        self.assertEqual({x["name"]: x["label"] for x in b["albums"]}["Album A"], "Zebra Folder")
        self.assertEqual(b["no_album_count"], alb["no_album_count"])
        self.assertTrue(all(i["album_label"] == ("Zebra Folder" if i["album"] == "Album A" else i["album"]) for i in b["items"]))
        # raw name still filters and searches; the label is searchable too
        self.assertEqual(a.get("/api/browse", params={"album": "Album A"}).json()["total"], by["Album A"]["count"])
        self.assertEqual(a.get("/api/browse", params={"album": "Zebra Folder"}).json()["total"], 0)
        self.assertGreaterEqual(a.get("/api/browse", params={"q": "album a"}).json()["total"], by["Album A"]["count"])    # raw name still searchable
        self.assertEqual(a.get("/api/browse", params={"q": "zebra folder"}).json()["total"], by["Album A"]["count"])
        iid = next(i["id"] for i in b["items"] if i["album"] == "Album A")
        ph = a.get("/api/photo/" + iid).json()
        self.assertEqual((ph["album"], ph["album_label"]), ("Album A", "Zebra Folder"))

    def test_hierarchy_keeps_raw_album_and_adds_label(self):
        a = self.client_for("alice")
        root = a.get("/api/hierarchy").json()
        kids = {k["album"]: k for k in root["children"]}
        self.assertEqual((kids["Album A"]["label"], kids["Album A"]["album_label"]), ("Zebra Folder", "Zebra Folder"))
        self.assertEqual(kids["Album A"]["query"]["album"], "Album A")
        self.assertIn("count_nofolder_photos", root["node"])
        ch = a.get("/api/hierarchy", params={"level": "album", "album": "Album A"}).json()
        self.assertTrue(all(c["album_label"] == "Zebra Folder" for c in ch["children"]))


class TestMetaApi(ExploreCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        p = Path(self._t.name) / "m.json"
        p.write_text(json.dumps({"Album B": {"label": "B Short", "meta": [{"type": "folder_code", "text": "42"}]}}))
        pp = mock.patch.object(album_names, "MAPPING_PATH", p)
        pp.start()
        self.addCleanup(pp.stop)
        super().setUp()

    def test_album_meta_next_to_album_label(self):
        a = self.client_for("alice")
        b = a.get("/api/browse").json()
        self.assertEqual({x["name"]: x.get("album_meta") for x in b["albums"]}["Album B"], [{"type": "folder_code", "text": "42"}])
        self.assertTrue(all(("album_meta" in i) == (i["album"] == "Album B") for i in b["items"]))     # optional: only where there is a code or year
        alb = {x["name"]: x for x in a.get("/api/browse/albums").json()["items"]}
        self.assertEqual(alb["Album B"]["label"], "B Short")
        self.assertEqual(alb["Album B"]["album_meta"], [{"type": "folder_code", "text": "42"}])
        self.assertNotIn("album_meta", alb["Album A"])
        iid = next(i["id"] for i in b["items"] if i["album"] == "Album B")
        self.assertEqual(a.get("/api/photo/" + iid).json()["album_meta"], [{"type": "folder_code", "text": "42"}])
        kids = {k["album"]: k for k in a.get("/api/hierarchy").json()["children"]}
        self.assertEqual(kids["Album B"]["album_meta"], [{"type": "folder_code", "text": "42"}])

    def test_name_meta_on_the_photo_and_never_for_blind_photos(self):
        a = self.client_for("alice")
        ph = a.get("/api/photo/img09").json()
        nm = ph["name_meta"]
        self.assertEqual(nm["catalog_ids"], ["89.I.12.1"])
        self.assertEqual(nm["dates"], [{"text": "1898", "kind": "year"}])
        self.assertEqual((nm["event_or_subject"], nm["place"], nm["is_group"], nm["confidence"]), ("holding pail", "Test House", True, "medium"))
        self.assertEqual(nm["people"], [{"name": "Zed Last", "title": "Mr.", "position": "left"}, {"name": "Pat Test", "role_or_relation": "brother of Zed Last"}])   # people[] for a later 'Who is who?'
        self.assertNotIn("junk", nm)                                                     # unknown keys are dropped
        self.assertEqual(ph["name"], "Zed Last")
        b = a.get("/api/browse").json()
        row = next(i for i in b["items"] if i["id"] == "img09")
        self.assertEqual(row["name_meta"]["catalog_ids"], ["89.I.12.1"])
        self.assertNotIn("name_meta", next(i for i in b["items"] if i["id"] == "img02"))       # optional: only when there is something
        for path in ("/api/browse", "/api/browse/people", "/api/browse/albums", "/api/hierarchy", "/api/names", "/api/photo/img09", "/api/graph?image=img09"):
            body = a.get(path).text
            self.assertNotIn("canary", body.lower(), path)
            self.assertNotIn("89.I.12.1" if path in ("/api/names", "/api/browse/people", "/api/browse/albums") else "zzz-none", body, path)
        for bid in self.blind:
            self.assertEqual(a.get("/api/photo/" + bid).status_code, 404)


class TestCleanNameMeta(unittest.TestCase):
    def test_sanitises_and_migrates(self):
        from review_server.routes_explore import _clean_name_meta as c
        self.assertEqual(c(None), {})
        self.assertEqual(c("x"), {})
        self.assertEqual(c({"people": [{"name": " Ann Test ", "title": "", "uncertain": True, "evil": "x"}], "dates": [{"text": "1898", "kind": "weird"}], "counters": [1, "3"]}),
                         {"people": [{"name": "Ann Test", "uncertain": True}], "dates": [{"text": "1898", "kind": "date"}], "counters": ["3"]})
        self.assertEqual(c([{"type": "catalog_id", "text": "89.I.12.1"}, {"type": "year", "text": "1898"}, {"type": "counter", "text": "3"}]),
                         {"catalog_ids": ["89.I.12.1"], "dates": [{"text": "1898", "kind": "year"}], "counters": ["3"]})        # the earlier typed list
        self.assertEqual(len(c({"people": [{"name": "P%d" % i} for i in range(30)]})["people"]), 12)
        self.assertEqual(len(c({"notes": "x" * 500})["notes"]), 120)
