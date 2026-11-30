"""Structured name records (cv_experiments/name_structure.py). Synthetic names only."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cv_experiments import name_cleanup as NC  # noqa: E402
from cv_experiments import name_structure as NS  # noqa: E402

P = NS.person


def rec_for(raw, **ov):
    r = NS.default_record(raw, NC.stage1(raw))
    return NS.merge_override(r, ov) if ov else r


class DefaultsTest(unittest.TestCase):
    def test_title_split_and_plain_person(self):
        self.assertEqual(NS.split_title("Mrs. Ann Example"), ("Mrs.", "Ann Example"))
        self.assertEqual(NS.split_title("Rev. Mr. Test"), ("Rev. Mr.", "Test"))
        self.assertEqual(NS.split_title("Dr"), ("", "Dr"))
        self.assertEqual(NS.split_title("Ann Example Jr"), ("", "Ann Example Jr"))
        r = rec_for("Capt Ann Example")
        self.assertEqual((r["people"][0]["title"], r["people"][0]["name"]), ("Capt", "Ann Example"))
        self.assertEqual(rec_for("Moody")["people"][0]["name"], "Moody")        # one-word names stay one word

    def test_rule_fragments_land_in_their_fields(self):
        r = rec_for("KFL 193 Ann Example (1)")
        self.assertEqual((r["catalog_ids"], r["counters"]), (["KFL 193"], ["1"]))
        self.assertEqual(rec_for("People_File_Ann Example")["folder_codes"], ["People_File"])
        s = rec_for("image00008")
        self.assertEqual((s["people"], s["notes"]), ([], "image00008"))

    def test_dates_are_kept_exactly_as_written(self):
        self.assertEqual(NS.date_items("Ann Example 1898"), [{"text": "1898", "kind": "year"}])
        self.assertEqual(NS.date_items("Ann Example (1819-1851)"), [{"text": "1819-1851", "kind": "range"}])
        self.assertEqual(NS.date_items("Group c.1880"), [{"text": "c.1880", "kind": "year"}])
        self.assertEqual(NS.date_items("Ann Example 42"), [])
        self.assertEqual(rec_for("Ann Example 1898")["dates"][0]["text"], "1898")


class LosslessTest(unittest.TestCase):
    def test_every_word_must_be_somewhere(self):
        ok = rec_for("Mrs. Ann Example Wedding Photo", people=[P("Ann Example", "Mrs.")], event_or_subject="Wedding Photo")
        self.assertEqual(NS.coverage_missing("Mrs. Ann Example Wedding Photo", ok), [])
        lost = rec_for("Mrs. Ann Example Wedding Photo", people=[P("Ann Example", "Mrs.")])
        self.assertEqual(NS.coverage_missing("Mrs. Ann Example Wedding Photo", lost), ["wedding", "photo"])

    def test_possibly_and_connectors_and_apostrophe(self):
        r = rec_for("Possibly Ann Example", people=[P("Ann Example", uncertain=True)])
        self.assertEqual(NS.coverage_missing("Possibly Ann Example", r), [])
        r = rec_for("Ann and Bo Example", people=[P("Ann"), P("Bo Example")], is_group=True)
        self.assertEqual(NS.coverage_missing("Ann and Bo Example", r), [])
        r = rec_for("Family at Sam Test_s House", people=[], is_group=True, group_label="Family", place="Sam Test's House")
        self.assertEqual(NS.coverage_missing("Family at Sam Test_s House", r), [])

    def test_validate(self):
        self.assertEqual(NS.validate(rec_for("Ann Example")), [])
        bad = rec_for("Ann Example", dates=[{"text": "1", "kind": "nope"}])
        self.assertIn("date", NS.validate(bad))


class DisplayTest(unittest.TestCase):
    def test_person_split_from_extra_words(self):
        raw = "Mrs. Ann Example Wedding Photo"
        r = rec_for(raw, people=[P("Ann Example", "Mrs.")], event_or_subject="Wedding Photo")
        self.assertEqual(NS.structured_display(raw, r, raw), "Mrs. Ann Example")

    def test_dates_stay_in_the_name(self):
        raw = "Ann Example holding pail 1898"
        r = rec_for(raw, people=[P("Ann Example")], event_or_subject="holding pail")
        self.assertEqual(NS.structured_display(raw, r, raw), "Ann Example 1898")

    def test_not_applied_when_unsafe(self):
        raw = "Ann and Bo Example"
        self.assertIsNone(NS.structured_display(raw, rec_for(raw, people=[P("Ann"), P("Bo Example")], is_group=True), raw))
        raw = "Possibly Ann Example"
        self.assertIsNone(NS.structured_display(raw, rec_for(raw, people=[P("Ann Example", uncertain=True)]), raw))
        raw = "Ann Example (Jo Maiden)"
        self.assertIsNone(NS.structured_display(raw, rec_for(raw, people=[P("Ann Example", maiden="Jo Maiden")]), raw))
        raw = "Ann Example left"
        self.assertIsNone(NS.structured_display(raw, rec_for(raw, people=[P("Ann Example", position="left")], confidence="low"), raw))
        raw = "Test, Ann"        # reordering would add/move letters: not applied
        self.assertIsNone(NS.structured_display(raw, rec_for(raw, people=[P("Ann Test")], notes="written surname first"), raw))
        raw = "Moody left"      # a one-word name stays as it is
        self.assertIsNone(NS.structured_display(raw, rec_for(raw, people=[P("Moody", position="left")]), raw))

    def test_no_change_when_nothing_moves(self):
        self.assertIsNone(NS.structured_display("Ann Example", rec_for("Ann Example"), "Ann Example"))


class PackageObjectTest(unittest.TestCase):
    def test_compact_object_and_group_people(self):
        r = rec_for("Mr. and Mrs. Sam Test", people=[P("Sam Test", "Mr."), P("Sam Test", "Mrs.")], is_group=True, confidence="medium")
        m = NS.to_name_meta(r)
        self.assertEqual((m["is_group"], m["confidence"], len(m["people"])), (True, "medium", 2))
        self.assertEqual(m["people"][0], {"name": "Sam Test", "title": "Mr."})     # empty fields are left out
        self.assertNotIn("event_or_subject", m)
        self.assertNotIn("confidence", NS.to_name_meta(rec_for("Ann Example")))   # high is the default

    def test_typed_fragments_are_migrated_not_duplicated(self):
        old = [{"type": "catalog_id", "text": "89.I.12.1"}, {"type": "counter", "text": "3"}, {"type": "year", "text": "1898"}, {"type": "folder_code", "text": "People_File"}]
        self.assertEqual(NS.from_typed_fragments(old), {"catalog_ids": ["89.I.12.1"], "counters": ["3"], "dates": [{"text": "1898", "kind": "year"}], "folder_codes": ["People_File"]})

    def test_apply_to_rows_carries_the_structured_object_and_migrates_old_files(self):
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / "mapping.json"
            path.write_text(json.dumps(dict(version=1, map={"Ann Example 3": "Ann Example"}, meta={"Ann Example 3": [{"type": "counter", "text": "3"}],
                                                                                            "Bo Test": {"people": [{"name": "Bo Test"}]}})))
            meta = NC.load_meta(path)
            self.assertEqual(meta["Ann Example 3"], {"counters": ["3"]})
            rows = [dict(image_id="1", name_lead="Ann Example 3"), dict(image_id="2", name_lead="Bo Test"), dict(image_id="3", name_lead="Cy Test 1901")]
            NC.apply_to_rows(rows, NC.load_mapping(path), meta)
            self.assertEqual(rows[0]["name_meta"], {"counters": ["3"]})
            self.assertEqual(rows[1]["name_meta"], {"people": [{"name": "Bo Test"}]})
            self.assertEqual(rows[2]["name_meta"], {"dates": [{"text": "1901", "kind": "year"}]})


if __name__ == "__main__":
    unittest.main()
