"""Name cleanup (cv_experiments/name_cleanup.py): rules, safe/unsafe split, mapping apply. Synthetic names only."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cv_experiments import name_cleanup as NC  # noqa: E402
from cv_experiments import people as P  # noqa: E402


def rec(raw, clean=None, kind="person", conf="high", ch="none", why="x", var=None):
    r = dict(raw=raw, clean=raw if clean is None else clean, kind=kind, confidence=conf, change_type=ch, reason=why)
    if var:
        r["possible_variant_of"] = var
    return r


class Stage1Test(unittest.TestCase):
    def check(self, raw, clean, *codes):
        s = NC.stage1(raw)
        self.assertEqual(s.clean, clean)
        for c in codes:
            self.assertIn(c, s.codes)

    def test_people_file_prefix_and_suffix(self):
        self.check("People_File_Ann Example", "Ann Example", "prefix_people_file")
        self.check("People File Ann Example", "Ann Example", "prefix_people_file")
        self.check("Ann Example - People Files", "Ann Example", "suffix_people_files")

    def test_apostrophe_and_whitespace(self):
        self.check("House at Sam Test_s Place", "House at Sam Test's Place", "apostrophe_s")
        self.check("  Ann   Example ", "Ann Example", "whitespace")

    def test_counters_conservative(self):
        self.check("Ann Example (1)", "Ann Example", "counter_parenthesis")
        self.check("Ann Example 42", "Ann Example", "counter_trailing_number")
        self.check("Ann Example025", "Ann Example", "counter_glued_digits")
        # years, ranges, ordinals and dates are meaningful and stay
        self.check("Ann Example 1898", "Ann Example 1898")
        self.check("Ann Example (1819-1851)", "Ann Example (1819-1851)")
        self.check("Ann Example (1898)", "Ann Example (1898)")
        self.check("Ann Example 2nd", "Ann Example 2nd")
        self.check("Ann Example c.1890", "Ann Example c.1890")

    def test_catalog_ids(self):
        self.check("KFL 193 Ann Example", "Ann Example", "catalog_id_prefix")
        self.check("1965.401 Ann Example", "Ann Example", "catalog_id_prefix")
        self.check("Ann Example 89.I.12.1", "Ann Example", "catalog_id_suffix")

    def test_title_case_only_when_all_lower(self):
        self.check("ann example", "Ann Example", "case_title")
        self.check("pat mcdonnell", "Pat McDonnell", "case_title")
        self.check("jan van der berg", "Jan van der Berg")
        self.check("Ann example", "Ann example")  # already has a capital: untouched
        self.check("Pat McDonnell", "Pat McDonnell")

    def test_scanner_names(self):
        for raw in ("image00008", "IMG_0042", "scan 12"):
            s = NC.stage1(raw)
            self.assertEqual((s.clean, s.kind_hint), ("", "not_a_name"), raw)
        self.assertEqual(NC.stage1("Imagine Dragon").kind_hint, "")

    def test_rules_never_change_letters(self):
        for raw in ("People_File_Ann Example", "Ann Exmple 42", "KFL 12 Wm Tset (1)", "ann example", "Geroge A Smith453", "Mr. and Mrs. A B Cee"):
            self.assertEqual(NC.letters(NC.stage1(raw).clean).replace("peoplefile", ""), NC.letters(raw).replace("peoplefile", "").replace("kfl", ""))

    def test_untouched(self):
        for raw in ("Mrs. Ann Example (Jo Maiden)", "Capt Wm Test", "Possibly Ann Example", "Ann & Bo Example"):
            self.assertEqual(NC.stage1(raw).clean, raw)
            self.assertEqual(NC.stage1(raw).codes, [])


class MetaTest(unittest.TestCase):
    def meta(self, raw):
        return [(m["type"], m["text"]) for m in NC.stage1(raw).meta]

    def test_removed_fragments_are_recorded(self):
        self.assertEqual(self.meta("People_File_Ann Example"), [("folder_code", "People_File")])
        self.assertEqual(self.meta("Ann Example - People Files"), [("folder_code", "People Files")])
        self.assertEqual(self.meta("KFL 193 Ann Example"), [("catalog_id", "KFL 193")])
        self.assertEqual(self.meta("1965.401 Ann Example"), [("catalog_id", "1965.401")])
        self.assertEqual(self.meta("Ann Example 89.I.12.1"), [("catalog_id", "89.I.12.1")])
        self.assertEqual(self.meta("Ann Example (1)"), [("counter", "1")])
        self.assertEqual(self.meta("Ann Example 42"), [("counter", "42")])
        self.assertEqual(self.meta("Ann Example025"), [("counter", "025")])
        self.assertEqual(self.meta("image00008"), [("other", "image00008")])
        self.assertEqual(self.meta("ann example"), [])          # case and punctuation remove nothing
        self.assertEqual(self.meta("Sam Test_s Place"), [])

    def test_years_are_never_stripped_and_are_recorded(self):
        for raw in ("Ann Example 1898", "Ann Example (1819-1851)", "Ann Example c.1890", "Group 1921 1924 Board"):
            s = NC.stage1(raw)
            self.assertEqual(s.clean, raw)
            self.assertEqual(s.meta, [])
        self.assertEqual(NC.year_meta("Ann Example 1898"), [{"type": "year", "text": "1898"}])
        self.assertEqual(NC.year_meta("Ann Example (1819-1851)"), [{"type": "year", "text": "1819-1851"}])
        self.assertEqual(NC.year_meta("Ann Example c.1890"), [{"type": "year", "text": "1890"}])
        self.assertEqual([y["text"] for y in NC.year_meta("Group 1921 1924 Board")], ["1921", "1924"])
        self.assertEqual(NC.year_meta("Ann Example 42"), [])
        self.assertEqual(NC.year_meta("Ann Example 17999"), [])

    def test_no_year_lost_by_any_rule(self):
        for raw in ("People_File_Ann Example 1898", "KFL 193 Ann Example (1)", "Ann Example 1898 (2)", "ann example 1900"):
            self.assertEqual(NC.year_meta(NC.stage1(raw).clean), NC.year_meta(raw), raw)

    def test_mapping_carries_meta_and_rows_get_name_meta(self):
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / "mapping.json"
            s = NC.stage1("People_File_Ann Example 1898")
            NC.write_mapping(path, [dict(raw=s.raw, clean=s.clean, meta=s.meta)])
            rows = [dict(image_id="1", name_lead=s.raw), dict(image_id="2", name_lead="Bo Test 1901"), dict(image_id="3", name_lead="Cy Test")]
            rep = NC.apply_to_rows(rows, NC.load_mapping(path), NC.load_meta(path))
            self.assertEqual(rows[0]["name_meta"], {"folder_codes": ["People_File"], "dates": [{"text": "1898", "kind": "year"}]})   # typed fragments are migrated
            self.assertEqual(rows[1]["name_meta"], {"dates": [{"text": "1901", "kind": "year"}]})
            self.assertNotIn("name_meta", rows[2])
            self.assertEqual(rep["rows_with_meta"], 2)

    def test_applied_csv_has_a_meta_column(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "a.csv"
            NC.write_csv(p, NC.APPLIED_COLUMNS, [dict(raw="a b 3", clean="a b", reason="r", meta=[{"type": "counter", "text": "3"}])])
            import csv as _csv
            row = next(_csv.DictReader(open(p)))
            self.assertEqual(json.loads(row["meta"]), [{"type": "counter", "text": "3"}])


class SafeSplitTest(unittest.TestCase):
    def run_split(self, recs, second=None):
        s1 = {r["raw"]: NC.stage1(r["raw"]) for r in recs}
        return NC.split_judgments(recs, s1, second)

    def test_safe_and_unsafe(self):
        recs = [
            rec("People_File_Ann Example", "Ann Example", ch="prefix_suffix_junk"),
            rec("ann example", "Ann Example", ch="case"),
            rec("Ann Example 42", "Ann Example", ch="counter"),
            rec("Ann Example 42", "Ann Example", ch="counter", conf="medium") | {"raw": "Bo Test 7", "clean": "Bo Test"},
            rec("image00008", "", kind="not_a_name", ch="other"),
            rec("Ann Example holding pail", "Ann Example", kind="description", ch="description_removed"),
            rec("Ann and Bo Example (1)", "Ann and Bo Example", kind="group", ch="counter"),
            rec("one 12", "One", ch="counter"),
            rec("Cy Test", "Cy Test", var="Cy Tesst"),
            rec("Dee Test", "Dee Teste", ch="punctuation"),  # the judge may not change letters
        ]
        applied, review = self.run_split(recs)
        got = {a["raw"]: a["clean"] for a in applied}
        self.assertEqual(got, {"People_File_Ann Example": "Ann Example", "ann example": "Ann Example",
                               "Ann Example 42": "Ann Example", "image00008": ""})
        why = {r["raw"]: r["reason"] for r in review}
        self.assertIn("confidence medium", why["Bo Test 7"])
        self.assertIn("kind description", why["Ann Example holding pail"])
        self.assertIn("kind group", why["Ann and Bo Example (1)"])
        self.assertIn("one-word", why["one 12"])
        self.assertIn("variant", why["Cy Test"])
        self.assertIn("letters differ", why["Dee Test"])

    def test_second_pass_disagreement_blocks(self):
        recs = [rec("ann example", "Ann Example", ch="case")]
        self.assertEqual(len(self.run_split(recs, {"ann example": dict(raw="ann example", clean="Ann Example", kind="person")})[0]), 1)
        self.assertEqual(len(self.run_split(recs, {"ann example": dict(raw="ann example", clean="Ann Example", kind="group")})[0]), 0)

    def test_unchanged_clean_person_is_not_listed(self):
        applied, review = self.run_split([rec("Ann Example"), rec("Smith", kind="ambiguous", conf="medium")])
        self.assertEqual(applied, [])
        self.assertEqual([r["raw"] for r in review], ["Smith"])

    def test_validate_record(self):
        self.assertEqual(NC.validate_record(rec("a b")), [])
        self.assertTrue(NC.validate_record(dict(raw="a")))
        self.assertTrue(NC.validate_record(rec("a b", kind="nope")))


class DecisionsTest(unittest.TestCase):
    def setUp(self):
        self.s1 = {r: NC.stage1(r) for r in ("Ann and Bo Example 762", "Cy Test holding pail", "Dee Test_s House", "Eve Test")}
        self.review = [dict(raw="Ann and Bo Example 762", suggested="Ann and Bo Example", kind="group", confidence="high", reason="r", possible_variant_of=""),
                       dict(raw="Cy Test holding pail", suggested="Cy Test", kind="description", confidence="medium", reason="r", possible_variant_of=""),
                       dict(raw="Dee Test_s House", suggested="Dee Test's House", kind="description", confidence="medium", reason="r", possible_variant_of=""),
                       dict(raw="Eve Test", suggested="Eve Test", kind="ambiguous", confidence="medium", reason="r", possible_variant_of="")]

    def test_apply_keep_and_no_action(self):
        dec = {"Ann and Bo Example 762": dict(decision="apply", note="n"), "Dee Test_s House": dict(decision="apply"),
               "Cy Test holding pail": dict(decision="keep", note="drops info")}
        applied, review, no_action = NC.apply_decisions([], self.review, dec, self.s1)
        self.assertEqual({a["raw"]: a["clean"] for a in applied}, {"Ann and Bo Example 762": "Ann and Bo Example", "Dee Test_s House": "Dee Test's House"})
        self.assertEqual([(r["raw"], r["status"]) for r in review], [("Cy Test holding pail", "kept as is")])
        self.assertEqual([r["raw"] for r in no_action], ["Eve Test"])

    def test_open_rows_stay_in_review(self):
        _, review, _ = NC.apply_decisions([], self.review[:3], {}, self.s1)
        self.assertEqual([r["status"] for r in review], ["open"] * 3)

    def test_approval_may_not_change_letters(self):
        bad = [dict(self.review[1], suggested="Cy Test")]  # dropping words is not the rule output
        with self.assertRaises(ValueError):
            NC.apply_decisions([], bad, {"Cy Test holding pail": dict(decision="apply")}, self.s1)
        with self.assertRaises(ValueError):
            NC.apply_decisions([], self.review, {"Nobody": dict(decision="apply")}, self.s1)


class ApplyTest(unittest.TestCase):
    def test_mapping_roundtrip_and_rows(self):
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / "mapping.json"
            NC.write_mapping(path, [dict(raw="ann example", clean="Ann Example"), dict(raw="image00008", clean="")])
            m = NC.load_mapping(path)
            rows = [dict(image_id="1", name_lead="ann example"), dict(image_id="2", name_lead="Ann Example"),
                    dict(image_id="3", name_lead="image00008"), dict(image_id="4", name_lead="Other Name"), dict(image_id="5", name_lead="")]
            rep = NC.apply_to_rows(rows, m)
            self.assertEqual([r["name_lead"] for r in rows], ["Ann Example", "Ann Example", "", "Other Name", ""])
            self.assertEqual(rows[0]["name_lead_raw"], "ann example")
            self.assertNotIn("name_lead_raw", rows[1])
            self.assertEqual((rep["rows_changed"], rep["rows_cleared"], rep["distinct_before"], rep["distinct_after"]), (2, 1, 4, 2))
            path.write_text(json.dumps(dict(version=99, map={})))
            with self.assertRaises(ValueError):
                NC.load_mapping(path)

    def test_person_keys_survive_cosmetic_fixes(self):
        # the accepted-label logic keys on people.normalize_lead: a cosmetic fix must not change key or kind
        for raw, clean in (("People_File_Ann Example", "Ann Example"), ("ann example", "Ann Example"), ("Ann Example (1)", "Ann Example"),
                           ("Ann Example 42", "Ann Example"), ("Ann Example - People Files", "Ann Example")):
            a, b = P.normalize_lead(raw), P.normalize_lead(clean)
            self.assertEqual((a.person_key, a.kind), (b.person_key, b.kind), raw)


if __name__ == "__main__":
    unittest.main()
