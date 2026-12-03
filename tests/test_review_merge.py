import contextlib
import csv
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

from review_exports import rec, write_csv_export, write_json_export
from cv_experiments import review_merge as RM

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, script_path(name))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def read(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


class TestMergeLogic(unittest.TestCase):
    def test_latest_record_wins_across_exports_of_one_reviewer(self):
        old = [rec("Ann Lee", "pair", "P1", "same", ts="2026-01-01T10:00:00Z"), rec("Ann Lee", "pair", "P2", "same", ts="2026-01-01T10:00:01Z")]
        new = [rec("ann  lee", "pair", "P1", "different", ts="2026-01-02T10:00:00Z"), rec("Ann Lee", "pair", "P2", "same", ts="2026-01-01T10:00:01Z")]
        out, collapsed = RM.dedupe_latest(old + new)
        self.assertEqual(len(out), 2)
        self.assertEqual(collapsed, 2)
        d = {r["item_id"]: r for r in out}
        self.assertEqual(d["P1"]["decision"], "different")
        self.assertEqual(d["P1"]["n_versions"], 2)
        # an OLDER file read later must not override a newer decision
        out2, _ = RM.dedupe_latest(new + old)
        self.assertEqual({r["item_id"]: r["decision"] for r in out2}["P1"], "different")

    def test_consensus_statuses(self):
        recs = [rec("A", "pair", "agree", "same"), rec("B", "pair", "agree", "same"), rec("C", "pair", "agree", "same"),
                rec("A", "pair", "split", "same"), rec("B", "pair", "split", "different"),
                rec("A", "pair", "tell", "same"), rec("B", "pair", "tell", "cant_tell"),
                rec("A", "pair", "alone", "different"),
                rec("A", "pair", "skipped", "skip"), rec("B", "pair", "skipped", "skip"),
                rec("A", "pair", "skip_and_one", "skip"), rec("B", "pair", "skip_and_one", "same"),
                rec("A", "pair", "peek", "same", details_used="1"), rec("B", "pair", "peek", "same")]
        c = {r["item_id"]: r for r in RM.consensus(recs)}
        self.assertEqual((c["agree"]["status"], c["agree"]["consensus"], c["agree"]["n_reviewers"]), ("consensus", "same", 3))
        self.assertEqual(c["split"]["status"], "conflict")
        self.assertEqual(c["tell"]["status"], "conflict")
        self.assertEqual((c["alone"]["status"], c["alone"]["consensus"]), ("single", "different"))
        self.assertEqual(c["skipped"]["status"], "skipped")
        self.assertEqual(c["skip_and_one"]["status"], "single")
        self.assertEqual((c["peek"]["status"], c["peek"]["n_details_excluded"]), ("single", 1))

    def test_kappa_hand_computed(self):
        # 40 items. A: 20 same / 20 different. B flips 2 same->different and 2 different->same: agree 36/40.
        a = ["s"] * 20 + ["d"] * 20
        b = list(a)
        b[0], b[1], b[20], b[21] = "d", "d", "s", "s"
        k, note = RM.cohen_kappa(a, b)
        self.assertAlmostEqual(k, 0.8, places=9)  # po .9, pe .5
        c = list(a)
        for i in (2, 3, 4, 5, 6, 22, 23, 24, 25, 26):
            c[i] = "d" if c[i] == "s" else "s"
        self.assertAlmostEqual(RM.cohen_kappa(a, c)[0], 0.5, places=9)   # po .75
        self.assertAlmostEqual(RM.cohen_kappa(b, c)[0], 0.3, places=9)   # disjoint flips: po .65
        # unbalanced: a = 30 s + 10 d; b = 25 s + 5 d, then 3 s + 7 d  (b has 28 s, 12 d), po = 32/40
        a2 = ["s"] * 30 + ["d"] * 10
        b2 = ["s"] * 25 + ["d"] * 5 + ["s"] * 3 + ["d"] * 7
        pe = (30 / 40) * (28 / 40) + (10 / 40) * (12 / 40)
        self.assertAlmostEqual(RM.cohen_kappa(a2, b2)[0], (0.8 - pe) / (1 - pe), places=9)

    def test_kappa_refused_below_10_and_undefined_without_variation(self):
        k, note = RM.cohen_kappa(["s"] * 9, ["s"] * 9)
        self.assertIsNone(k)
        self.assertIn("9", note)
        self.assertIsNone(RM.cohen_kappa(["s"] * 10, ["s"] * 10)[0])
        self.assertIn("no variation", RM.cohen_kappa(["s"] * 10, ["s"] * 10)[1])
        self.assertIsNotNone(RM.cohen_kappa(["s"] * 5 + ["d"] * 5, ["s"] * 5 + ["d"] * 5)[0])

    def test_agreement_rows_exclude_skips_and_details(self):
        recs = []
        for i in range(12):
            recs += [rec("A", "pair", "i%d" % i, "same"), rec("B", "pair", "i%d" % i, "same" if i < 9 else "different")]
        recs += [rec("A", "pair", "x", "skip"), rec("B", "pair", "x", "same"), rec("A", "pair", "y", "same", details_used="1"), rec("B", "pair", "y", "different")]
        rows = RM.agreement(recs)
        pr = [r for r in rows if r["task"] == "pair"][0]
        self.assertEqual((pr["n_overlap"], pr["n_agree"], pr["pct_agreement"]), (12, 9, 75.0))
        self.assertIsNotNone(pr["kappa"])
        few = RM.agreement([rec("A", "pair", "i", "same"), rec("B", "pair", "i", "same")])
        self.assertIsNone(few[0]["kappa"])
        self.assertIn("< 10", few[0]["note"])

    def test_verified_identities(self):
        def L(who, item, dec, **kw):
            return rec(who, "label", item, dec, ref_b=kw.pop("key", "jane doe"), extra=kw.pop("kind", "single"), **kw)
        recs = [L("A", "ok", "correct", face_id="ok_0"), L("B", "ok", "correct", face_id="ok_0"),
                L("A", "lone", "correct", face_id="lone_0"),
                L("A", "conf", "correct", face_id="conf_0"), L("B", "conf", "wrong", face_id="conf_0", corrected_name="Mary Smith"),
                L("A", "nofc", "correct"), L("B", "nofc", "correct"),
                L("A", "fdis", "correct", face_id="fdis_0"), L("B", "fdis", "correct", face_id="fdis_1"),
                L("A", "fix", "wrong", face_id="fix_0", corrected_name="Mary Q. Smith"), L("B", "fix", "wrong", face_id="fix_0", corrected_name="mary q smith"),
                L("A", "fixd", "wrong", face_id="fixd_0", corrected_name="Mary Smith"), L("B", "fixd", "wrong", face_id="fixd_0", corrected_name="Mary Jones"),
                L("A", "grp", "correct", face_id="grp_0", key="group:smith family", kind="group"), L("B", "grp", "correct", face_id="grp_0", key="group:smith family", kind="group"),
                L("A", "uns", "unsure", face_id="uns_0"), L("B", "uns", "unsure", face_id="uns_0"),
                L("A", "peek", "correct", face_id="peek_0", details_used="1"), L("B", "peek", "correct", face_id="peek_0")]
        rows, rep = RM.verified_identities(recs, 2)
        got = {r["face_id"]: r for r in rows}
        self.assertEqual(set(got), {"ok_0", "fix_0"})
        self.assertEqual((got["ok_0"]["person_key"], got["ok_0"]["source"], got["ok_0"]["n_reviewers"]), ("jane doe", "filename+reviewer confirmed", 2))
        self.assertEqual((got["fix_0"]["person_key"], got["fix_0"]["source"]), ("mary q smith", "reviewer corrected"))
        for k in ("decision_conflict", "no_face_selected", "face_conflict", "caption_or_group_lead", "correction_conflict", "unsure", "too_few_reviewers"):
            self.assertGreaterEqual(rep.get(k, 0), 1, k)
        rows1, _ = RM.verified_identities(recs, 1)
        self.assertIn("lone_0", {r["face_id"] for r in rows1})
        self.assertNotIn("lone_0", got)

    def test_confirmed_outputs(self):
        recs = [rec("A", "alias", "al1", "same", ref_a="x one", ref_b="x"), rec("B", "alias", "al1", "same", ref_a="x one", ref_b="x"),
                rec("A", "alias", "al2", "same", ref_a="y1", ref_b="y"), rec("B", "alias", "al2", "different", ref_a="y1", ref_b="y"),
                rec("A", "dup", "d1", "same_exposure", ref_a="i2", ref_b="i1", extra="dup_candidate:hash"), rec("B", "dup", "d1", "same_exposure", ref_a="i2", ref_b="i1", extra="dup_candidate:hash"),
                rec("A", "dup", "d2", "same_sitting", ref_a="i3", ref_b="i4", extra="adjacent_exposure"), rec("B", "dup", "d2", "same_sitting", ref_a="i3", ref_b="i4", extra="adjacent_exposure"),
                rec("A", "dup", "d3", "different", ref_a="i5", ref_b="i6", extra="same_photo:c1")]
        cons = RM.consensus(recs)
        al = RM.confirmed_aliases(cons, 2)
        self.assertEqual([(r["alias_key"], r["canonical_key"]) for r in al], [("x one", "x")])
        sp = {(r["image_id_a"], r["image_id_b"]): r["decision"] for r in RM.confirmed_same_photo(cons, 2)}
        self.assertEqual(sp, {("i1", "i2"): "confirm", ("i3", "i4"): "same_sitting"})
        self.assertEqual(len(RM.confirmed_same_photo(cons, 1)), 3)


class TestMergeFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.inp, self.out = t / "in", t / "out"
        self.inp.mkdir()
        self.out.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_folder_merge_csv_and_json_duplicates_and_non_overwrite(self):
        (self.out / "person_aliases.csv").write_text("alias_key,canonical_key,note\nkeep me,canon,mine\n")
        (self.out / "dup_decisions.csv").write_text("image_id_a,image_id_b,decision\nz1,z2,confirm\n")
        before = {n: (self.out / n).read_bytes() for n in ("person_aliases.csv", "dup_decisions.csv")}
        a1 = [rec("Ann", "pair", "P1", "same", ts="2026-01-01T00:00:00Z"), rec("Ann", "alias", "A1", "same", ref_a="m1", ref_b="m")]
        a2 = [rec("Ann", "pair", "P1", "different", ts="2026-01-05T00:00:00Z"), rec("Ann", "alias", "A1", "same", ref_a="m1", ref_b="m")]
        b = [rec("Bob", "pair", "P1", "different", ts="2026-01-03T00:00:00Z"), rec("Bob", "alias", "A1", "same", ref_a="m1", ref_b="m"),
             rec("Bob", "comment", "img9", "comment", note="needs a look")]
        write_csv_export(self.inp / "ann_1.csv", a1)
        write_json_export(self.inp / "ann_2.json", a2)
        write_csv_export(self.inp / "ann_2.csv", a2)      # the same export as csv and json
        write_csv_export(self.inp / "bob.csv", b)
        (self.inp / "notes.txt").write_text("ignore me")
        (self.inp / "bad.csv").write_text("x,y\n1,2\n")
        rep = RM.merge_folder(self.inp, self.out, 2)
        self.assertEqual(rep["reviewers"], ["Ann", "Bob"])
        self.assertEqual(rep["n_raw"], 2 + 2 + 2 + 3)
        self.assertEqual(rep["n_records"], 5)
        self.assertEqual([s[0] for s in rep["skipped_files"]], ["bad.csv"])
        dec = read(self.out / "review_decisions.csv")
        p1 = [r for r in dec if r["item_id"] == "P1"]
        self.assertEqual(sorted((r["reviewer"], r["decision"]) for r in p1), [("Ann", "different"), ("Bob", "different")])
        cons = {(r["task"], r["item_id"]): r for r in read(self.out / "review_consensus.csv")}
        self.assertEqual(cons[("pair", "P1")]["status"], "consensus")
        self.assertEqual(cons[("pair", "P1")]["consensus"], "different")
        self.assertNotIn(("comment", "img9"), cons)
        self.assertEqual([(r["alias_key"], r["canonical_key"]) for r in read(self.out / "person_aliases_confirmed.csv")], [("m1", "m")])
        # never overwrites the curator's files
        for n, b0 in before.items():
            self.assertEqual((self.out / n).read_bytes(), b0)
        with self.assertRaises(ValueError):
            RM.write_csv(self.out / "person_aliases.csv", ["a"], [])
        with self.assertRaises(ValueError):
            RM.write_csv(self.out / "dup_decisions.csv", ["a"], [])
        self.assertEqual(len(read(self.out / "review_notes.csv")), 1)

    def test_cli_prints_report(self):
        write_csv_export(self.inp / "a.csv", [rec("A", "pair", "P%d" % i, "same") for i in range(12)])
        write_csv_export(self.inp / "b.csv", [rec("B", "pair", "P%d" % i, "same" if i % 4 else "different") for i in range(12)])
        m = load_script("merge_reviews")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            m.main(["--in-dir", str(self.inp), "--out-dir", str(self.out)])
        text = buf.getvalue()
        self.assertIn("agreement", text)
        self.assertIn("n=12", text)
        self.assertIn("agree 9 (75.0%)", text)
        self.assertTrue((self.out / "review_merge.config.json").exists())

    def test_three_reviewers_planted_agreement(self):
        # A is the reference; B differs on 4 of 40 items, C on 10 of 40 (disjoint). Expected kappas 0.8 / 0.5 / 0.3.
        truth = ["same"] * 20 + ["different"] * 20

        def flip(x):
            return "different" if x == "same" else "same"
        fb, fc = {0, 1, 20, 21}, {2, 3, 4, 5, 6, 22, 23, 24, 25, 26}
        for who, flips in (("A", set()), ("B", fb), ("C", fc)):
            recs = [rec(who, "pair", "P%02d" % i, flip(truth[i]) if i in flips else truth[i]) for i in range(40)]
            write_csv_export(self.inp / (who + ".csv"), recs)
        rep = RM.merge_folder(self.inp, self.out, 2)
        ag = {(r["reviewer_a"], r["reviewer_b"]): r for r in rep["agreement"] if r["task"] == "pair"}
        self.assertEqual((ag[("A", "B")]["kappa"], ag[("A", "B")]["pct_agreement"]), (0.8, 90.0))
        self.assertEqual((ag[("A", "C")]["kappa"], ag[("A", "C")]["pct_agreement"]), (0.5, 75.0))
        self.assertEqual((ag[("B", "C")]["kappa"], ag[("B", "C")]["pct_agreement"]), (0.3, 65.0))
        st = {r["status"] for r in read(self.out / "review_consensus.csv")}
        self.assertEqual(st, {"consensus", "conflict"})


if __name__ == "__main__":
    unittest.main()
