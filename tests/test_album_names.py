"""Album display names: raw folder name stays the ID, the label is a whitespace fix plus an optional curator mapping. Synthetic data only."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from explore_helpers import ExploreCase

from review_server import album_names
from review_server.album_names import album_label, clean

ROOT = Path(__file__).resolve().parent.parent


class TestLabel(unittest.TestCase):
    def test_whitespace_only_fix(self):
        self.assertEqual(clean("  Bryant  Wormwood   Wildes Griffen "), "Bryant Wormwood Wildes Griffen")
        self.assertEqual(album_label("Lord Family 5465", {}), "Lord Family 5465")      # numbers and spelling untouched
        self.assertEqual(album_label("Lord Thompson Hacket Warren", {}), "Lord Thompson Hacket Warren")
        self.assertEqual(album_label("", {}), "")

    def test_mapping_wins_and_is_cleaned(self):
        self.assertEqual(album_label("Lord Family 5465", {"Lord Family 5465": " Lord  Family "}), "Lord Family")

    def test_shipped_mapping_has_only_the_whitespace_fix(self):
        m = json.loads((ROOT / "review_server/data/album_display_names.json").read_text())
        for raw, shown in m.items():
            self.assertEqual(shown, clean(raw), raw)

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
