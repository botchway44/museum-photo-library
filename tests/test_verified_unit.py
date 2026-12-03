"""Verified labels (task A7), unit level: alias precedence, status rules, auto-alias rule, controls, kappa, readers, recognition, report wording.
Synthetic data only; hand-computed expectations."""
import contextlib
import csv
import importlib.util
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

import numpy as np

from cv_experiments import annotate
from cv_experiments import verified as V
from cv_experiments import verified_eval as VE
from review_exports import rec

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, script_path(name))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def ann(reviewer, face, name, mode="assisted", status="accepted", certainty="certain", source="model", image=None, ts="2026-01-01T00:00:00.000Z", set_="pilot"):
    return dict(reviewer=reviewer, mode=mode, set=set_, image_id=image or face.split("_")[0], face_id=face, source=source, status=status, person_name=name,
                certainty=certainty, updated_at=ts)


def answer(reviewer, face, action, control="0", accepted_key="", source="looks_like", shown="a b c", typed="", band="0.4-0.6", ts="2026-01-01T00:00:00.000Z"):
    return dict(reviewer=reviewer, set="pilot", image_id=face.split("_")[0], face_id=face, suggested_keys=shown, filename_key="", caption_name="", accepted_key=accepted_key,
                accepted_source=source if action == "accepted" else "", typed_name=typed, action=action, control=control, top_score="0.5", score_band=band, updated_at=ts)


def mk(ann_rows=(), answers=(), review=()):
    return V.Inputs(review=list(review), ann=list(ann_rows), answers=list(answers))


def build(inp, aliases=None, leads=(), captions=(), faces_of_image=None, **kw):
    fi = {f: im for im, fs in (faces_of_image or {}).items() for f in fs}
    return V.build(inp, aliases or V.AliasMap(), leads, captions, fi, faces_of_image, **kw)


def by_face(res):
    return {r["face_id"]: r for r in res["faces"]}


def lead(key, images, name=None):
    return dict(person_key=key, display_name=name or key.title(), kind="single", image_ids=json.dumps(images), source="identified", album="")


class TestAliasMap(unittest.TestCase):
    def test_precedence_rejected_confirmed_manual_auto(self):
        m = V.AliasMap(manual=[("a", "m"), ("b", "m"), ("x", "y")], confirmed=[("a", "c")], auto=[("a", "u"), ("b", "u"), ("d", "u"), ("x", "z")],
                       rejected=[("x", "y"), ("q", "r")])
        self.assertEqual(m.resolve("a"), ("c", "confirmed"))   # confirmed beats manual and auto
        self.assertEqual(m.resolve("b"), ("m", "manual"))      # manual beats auto
        self.assertEqual(m.resolve("d"), ("u", "auto"))
        self.assertEqual(m.resolve("d", allow_auto=False), ("d", "none"))
        self.assertEqual(m.resolve("x")[0], "z")               # manual x->y is rejected, the auto edge x->z survives
        self.assertEqual(m.dropped["rejected_manual"], 1)
        self.assertEqual(m.resolve("nobody"), ("nobody", "none"))

    def test_chain_reports_worst_status_and_cycles_stop(self):
        m = V.AliasMap(manual=[("a", "b")], auto=[("b", "c")])
        self.assertEqual(m.resolve("a"), ("c", "auto"))
        self.assertEqual(m.resolve("a", allow_auto=False), ("b", "manual"))
        cyc = V.AliasMap(manual=[("p", "q"), ("q", "p")])
        self.assertIn(cyc.resolve("p")[0], ("p", "q"))  # terminates

    def test_load_reports_files_and_only_provisional_auto_rows(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "m.csv").write_text("alias_key,canonical_key,note\nA One,a1,\n")
            (t / "a.csv").write_text("alias_key,canonical_key,note,tier,evidence,status\nq,r,,1,e,provisional\ns,t,,1,e,withdrawn\n")
            m, rep = V.load_alias_map(t / "m.csv", t / "missing_confirmed.csv", t / "a.csv", t / "missing_rej.csv")
            self.assertTrue(rep["person_aliases"]["used"])
            self.assertFalse(rep["person_aliases_confirmed"]["exists"])
            self.assertEqual(rep["person_aliases_auto"]["rows_provisional"], 1)
            self.assertEqual(m.resolve("a one"), ("a1", "manual"))
            self.assertEqual(m.resolve("s"), ("s", "none"))
            _, rep2 = V.load_alias_map(t / "m.csv", None, t / "a.csv", None, use_auto=False)
            self.assertFalse(rep2["person_aliases_auto"]["used"])


class TestStatusRules(unittest.TestCase):
    def test_two_reviewers_verified_one_reviewer_single(self):
        r = build(mk([ann("a", "i1_0", "Ann Aaa"), ann("b", "i1_0", "Ann Aaa"), ann("a", "i2_0", "Bob Bbb")]))
        f = by_face(r)
        self.assertEqual((f["i1_0"]["status"], f["i1_0"]["person_key"], f["i1_0"]["n_reviewers"], f["i1_0"]["n_agree"]), ("verified", "ann aaa", 2, 2))
        self.assertEqual((f["i2_0"]["status"], f["i2_0"]["n_reviewers"]), ("single_reviewer", 1))
        self.assertEqual(f["i1_0"]["independent_status"], "unverified")   # assisted names without a suggestion log may be accepted suggestions
        self.assertEqual(f["i1_0"]["evidence_sources"], "annotation_typed")
        self.assertEqual(r["report"]["assisted_votes_without_suggestion_log"], 3)
        rb = build(mk([ann("a", "i1_0", "Ann Aaa", mode="blind", source="manual"), ann("b", "i1_0", "Ann Aaa", mode="blind", source="manual")]))
        self.assertEqual({x["independent_status"] for x in rb["faces"]}, {"single_reviewer"})   # manual faces of two reviewers never merge

    def test_three_reviewers_two_agree_is_conflict(self):
        r = build(mk([ann("a", "i1_0", "Ann Aaa"), ann("b", "i1_0", "Ann Aaa"), ann("c", "i1_0", "Cy Ccc")]))
        f = by_face(r)["i1_0"]
        self.assertEqual((f["status"], f["person_key"], f["n_agree"], f["n_disagree"]), ("conflict", "", 2, 1))
        self.assertEqual(f["candidate_keys"], "ann aaa|cy ccc")

    def test_one_reviewer_plus_filename_or_caption(self):
        leads = [lead("ann aaa", ["i1"]), lead("bob bbb", ["i2"]), lead("cy ccc", ["i3"])]
        faces = {"i1": {"i1_0"}, "i2": {"i2_0"}, "i3": {"i3_0"}, "i4": {"i4_0"}}
        caps = [dict(image_id="i4", face_id="", caption_name="Dee Ddd")]
        r = build(mk([ann("a", "i1_0", "Ann Aaa"), ann("a", "i2_0", "Not Bob"), ann("a", "i4_0", "Dee Ddd")]), leads=leads, captions=caps, faces_of_image=faces)
        f = by_face(r)
        self.assertEqual(f["i1_0"]["status"], "verified_by_source")
        self.assertEqual(f["i1_0"]["evidence_sources"], "annotation_typed|filename")
        self.assertEqual(f["i2_0"]["status"], "single_reviewer")   # the file name disagrees
        self.assertEqual(f["i4_0"]["status"], "verified_by_source")
        self.assertEqual(f["i4_0"]["evidence_sources"], "annotation_typed|caption_typed")
        # a clean file-name name nobody contradicts is ACCEPTED as the museum wrote it: its own status and provenance, not reviewer-verified
        self.assertEqual((f["i3_0"]["status"], f["i3_0"]["label_source"], f["i3_0"]["person_key"]), ("museum_filename", "museum_filename", "cy ccc"))
        self.assertEqual(f["i3_0"]["filename_key"], "cy ccc")
        self.assertEqual(f["i1_0"]["label_source"], "reviewer+museum_filename")
        self.assertNotIn(f["i3_0"]["status"], V.GOOD)
        self.assertIn(f["i3_0"]["status"], V.ACCEPTED)
        self.assertEqual(f["i3_0"]["independent_status"], "museum_filename")   # the museum, not the model, wrote it

    def test_filename_name_acceptance_rules(self):
        faces = {"i1": {"i1_0"}, "i2": {"i2_0"}, "blindimg": {"blindimg_0"}, "i4": {"i4_0", "i4_1"}, "i5": {"i5_0"}}
        leads = [lead("ann aaa", ["i1"]), lead("bob bbb", ["i2"]), lead("bli ind", ["blindimg"]), lead("dee ddd", ["i4"]), lead("eve eee", ["i5"])]
        leads.append(dict(person_key="uncertain:possibly fay", display_name="Possibly Fay", kind="uncertain", image_ids=json.dumps(["i6"]), source="identified", album=""))
        faces["i6"] = {"i6_0"}
        revs = [rec("a", "label", "i2", "wrong", ref_a="i2", ref_b="bob bbb", extra="single", face_id="i2_0"),
                rec("a", "label", "i5", "wrong", ref_a="i5", ref_b="eve eee", extra="single", face_id="i5_0", corrected_name="Eva Other")]
        # multi-face photograph: the reviewer taps the face the file-name name belongs to (i4_1); that tap is not an identity vote
        inp = mk([ann("a", "i4_1", "Dee Ddd")], [answer("a", "i4_1", "accepted", accepted_key="dee ddd", source="filename")], revs)
        r = build(inp, leads=leads, faces_of_image=faces, blind_images={"blindimg"})
        f = by_face(r)
        self.assertEqual((f["i1_0"]["status"], f["i1_0"]["label_source"]), ("museum_filename", "museum_filename"))
        self.assertNotEqual(f["i2_0"]["status"], "museum_filename")         # a reviewer called it wrong: not accepted
        self.assertNotIn("blindimg_0", f)                                   # a blind image never gets the file-name name
        self.assertNotIn("i6_0", f)                                         # an ambiguous ('Possibly') name is never accepted
        self.assertEqual((f["i4_1"]["status"], f["i4_1"]["label_source"], f["i4_1"]["person_key"], f["i4_1"]["n_reviewers"]), ("museum_filename", "museum_filename", "dee ddd", 0))
        self.assertNotIn("i4_0", f)                                         # the other face of that photograph gets nothing
        self.assertEqual(r["report"]["ambiguous_leads_not_accepted"], 1)
        self.assertEqual(r["report"]["blind_image_filename_lead_withheld"], 1)

    def test_uncertain_votes_and_unassessable(self):
        r = build(mk([ann("a", "i1_0", "Ann Aaa", certainty="uncertain"), ann("b", "i1_0", "Ann Aaa", certainty="probable"),
                      ann("a", "i2_0", "Bob Bbb"), ann("b", "i2_0", "", status="unassessable"), ann("a", "i3_0", "Cy Ccc", status="rejected")]))
        f = by_face(r)
        self.assertEqual((f["i1_0"]["status"], f["i1_0"]["n_reviewers"], f["i1_0"]["certainty"]), ("single_reviewer", 1, "probable"))
        self.assertNotIn("i2_0", f)   # unassessable: excluded
        self.assertNotIn("i3_0", f)   # rejected box: no face
        self.assertEqual(r["report"]["n_unassessable_faces_excluded"], 1)

    def test_min_certainty_over_reviewers(self):
        r = build(mk([ann("a", "i1_0", "Ann Aaa", certainty="certain"), ann("b", "i1_0", "Ann Aaa", certainty="probable")]))
        self.assertEqual(by_face(r)["i1_0"]["certainty"], "probable")

    def test_label_task_confirm_correct_and_refuted_source(self):
        leads = [lead("ann aaa", ["i1"]), lead("bob bbb", ["i2"])]
        faces = {"i1": {"i1_0"}, "i2": {"i2_0"}}
        revs = [rec("a", "label", "i1", "correct", ref_a="i1", ref_b="ann aaa", extra="single", face_id="i1_0"),
                rec("a", "label", "i2", "wrong", ref_a="i2", ref_b="bob bbb", extra="single", face_id="i2_0", corrected_name="Bobby Bbb"),
                rec("b", "label", "i2", "wrong", ref_a="i2", ref_b="bob bbb", extra="single", face_id="i2_0", corrected_name="Bobby Bbb")]
        r = build(mk(review=revs), leads=leads, faces_of_image=faces)
        f = by_face(r)
        self.assertEqual(f["i1_0"]["status"], "verified_by_source")
        self.assertEqual((f["i2_0"]["status"], f["i2_0"]["person_key"], f["i2_0"]["filename_key"]), ("verified", "bobby bbb", "bob bbb"))
        err = VE.source_error(r["faces"])["filename"]
        self.assertEqual((err["k"], err["n"]), (1, 1))   # the verified person differs from the file name

    def test_blind_rows_in_combined_file_never_carry_suggestions(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            head = list(annotate.FIELDS) + ["mode", "set", "suggested_keys", "accepted_key", "action", "control"]
            rows = []
            for mode, action in (("blind", "accepted"), ("assisted", "accepted")):
                r = dict.fromkeys(head, "")
                r.update(image_id="i1", face_id="i1_0", source="model", status="accepted", person_name="Ann Aaa", certainty="certain", reviewer="a", mode=mode,
                         set="pilot", updated_at="2026-01-01T00:00:00.000Z" if mode == "blind" else "2026-01-02T00:00:00.000Z", action=action, accepted_key="ann aaa", control="0")
                rows.append(r)
            with open(t / "combined.csv", "w", newline="") as f:
                f.write("# kind=combined\n")
                w = csv.DictWriter(f, head)
                w.writeheader()
                w.writerows(rows)
            inp = V.read_exports(t)
            self.assertEqual(inp.anomalies["blind_row_with_suggestion_answer_ignored"], 1)
            self.assertEqual(len(inp.answers), 1)   # only the assisted answer survives
            self.assertEqual(inp.answers[0]["accepted_key"], "ann aaa")

    def test_excel_safe_export_is_decoded_only_when_declared(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            rows = [dict(image_id="i1", face_id="i1_0", source="model", status="accepted", person_name="+Plus Person", certainty="certain", reviewer="a", updated_at="x")]
            (t / "safe.csv").write_text(annotate.encode_rows(rows, [("mode", "assisted")], safe=True))
            (t / "raw.csv").write_text(annotate.encode_rows([dict(rows[0], face_id="i2_0", person_name="'Quote Name")], [("mode", "assisted")]))
            inp = V.read_exports(t)
            names = {a["face_id"]: a["person_name"] for a in inp.ann}
            self.assertEqual(names, {"i1_0": "+Plus Person", "i2_0": "'Quote Name"})


class TestAutoAliasRule(unittest.TestCase):
    def setUp(self):
        self.leads = [lead("name one", ["i1"]), lead("name two", ["i2"])]
        self.faces = {"i1": {"i1_0"}, "i2": {"i2_0"}}

    def run_with(self, aliases, rows):
        return by_face(build(mk(rows), aliases, leads=self.leads, faces_of_image=self.faces))

    def test_one_reviewer_plus_filename_through_auto_alias_is_not_verified(self):
        auto = V.AliasMap(auto=[("nomm one", "name one")])
        f = self.run_with(auto, [ann("a", "i1_0", "Nomm One")])["i1_0"]
        self.assertEqual((f["status"], f["person_key"], f["alias_status"]), ("single_reviewer", "name one", "auto"))

    def test_same_through_manual_or_confirmed_alias_is_verified_by_source(self):
        for kw, st in ((dict(manual=[("nomm one", "name one")]), "manual"), (dict(confirmed=[("nomm one", "name one")]), "confirmed")):
            f = self.run_with(V.AliasMap(**kw), [ann("a", "i1_0", "Nomm One")])["i1_0"]
            self.assertEqual((f["status"], f["alias_status"]), ("verified_by_source", st))

    def test_two_reviewers_agreeing_after_auto_mapping_are_verified(self):
        auto = V.AliasMap(auto=[("nomm one", "name one")])
        f = self.run_with(auto, [ann("a", "i1_0", "Nomm One"), ann("b", "i1_0", "Name One")])["i1_0"]
        self.assertEqual((f["status"], f["person_key"], f["alias_status"], f["n_reviewers"]), ("verified", "name one", "auto", 2))

    def test_rejected_pair_removes_the_auto_alias(self):
        auto = V.AliasMap(auto=[("nomm one", "name one")], rejected=[("name one", "nomm one")])
        f = self.run_with(auto, [ann("a", "i1_0", "Nomm One"), ann("b", "i1_0", "Name One")])["i1_0"]
        self.assertEqual(f["status"], "conflict")

    def test_no_alias_reports_none(self):
        f = self.run_with(V.AliasMap(), [ann("a", "i2_0", "Name Two")])["i2_0"]
        self.assertEqual((f["status"], f["alias_status"]), ("verified_by_source", "none"))


class TestControlsAndReliability(unittest.TestCase):
    def rows(self):
        a = [ann("rub", "i1_0", "Ann Aaa"), ann("ok", "i1_0", "Ann Aaa"),                       # rubber-stamper + honest agree
             ann("rub", "i2_0", "Bob Bbb"),                                                       # only the rubber-stamper accepted
             ann("rub", "i3_0", "Cy Ccc"), ann("ok", "i3_0", "Cy Ccc"), ann("ok2", "i3_0", "Cy Ccc"),
             ann("rub", "i4_0", "Dee Ddd", ), ann("rub", "i5_0", "Eve Eee")]
        s = [answer("rub", "i1_0", "accepted", accepted_key="ann aaa"), answer("ok", "i1_0", "accepted", accepted_key="ann aaa"),
             answer("rub", "i2_0", "accepted", accepted_key="bob bbb"), answer("ok", "i2_0", "rejected_all"),
             answer("rub", "i3_0", "accepted", accepted_key="cy ccc"), answer("ok", "i3_0", "typed", typed="Cy Ccc"), answer("ok2", "i3_0", "typed", typed="Cy Ccc"),
             answer("rub", "i4_0", "accepted", accepted_key="dee ddd", control="1"),     # accepted a CONTROL suggestion: reliability failure
             answer("ok", "i4_0", "rejected_all", control="1"), answer("ok2", "i4_0", "skipped", control="1")]
        # i5_0: typed by the rubber-stamper without a suggestion answer: independent evidence, counts
        return a, s

    def test_flag_and_weights(self):
        a, s = self.rows()
        r = build(mk(a, s))
        f = by_face(r)
        rel = {x["reviewer_id"]: x for x in r["reliability"]}
        ids = {m["reviewer"]: m["reviewer_id"] for m in r["reviewer_map"]}
        self.assertEqual(ids, {"ok": "reviewer_01", "ok2": "reviewer_02", "rub": "reviewer_03"})
        self.assertEqual([rel[i]["flagged"] for i in sorted(rel)], [0, 0, 1])
        self.assertEqual((rel["reviewer_03"]["n_control_answers"], rel["reviewer_03"]["n_control_accepted"], rel["reviewer_03"]["control_accept_rate"]), (1, 1, 1.0))
        self.assertEqual((rel["reviewer_01"]["n_control_answers"], rel["reviewer_01"]["control_accept_rate"]), (1, 0.0))   # the skipped control is not an answer
        self.assertEqual(rel["reviewer_02"]["n_control_answers"], 0)
        self.assertEqual(rel["reviewer_02"]["control_accept_rate"], "")
        # the rubber-stamper's accepted answers carry no weight
        self.assertEqual((f["i1_0"]["status"], f["i1_0"]["n_reviewers"], f["i1_0"]["n_flagged"]), ("single_reviewer", 1, 1))
        self.assertEqual((f["i2_0"]["status"], f["i2_0"]["person_key"]), ("flagged_reviewer", "bob bbb"))
        self.assertEqual((f["i3_0"]["status"], f["i3_0"]["n_reviewers"]), ("verified", 2))   # two independent typed answers
        self.assertNotIn("i4_0", f)    # the control's accepted answer is never a vote
        self.assertEqual(f["i5_0"]["status"], "single_reviewer")   # typed by the flagged reviewer, not an accepted suggestion: counts as a vote
        self.assertEqual(f["i5_0"]["n_reviewers"], 1)

    def test_flagging_can_be_switched_off(self):
        a, s = self.rows()
        f = by_face(build(mk(a, s), flag_min_control_accepts=0))
        self.assertEqual((f["i1_0"]["status"], f["i1_0"]["n_reviewers"]), ("verified", 2))
        self.assertEqual(f["i2_0"]["status"], "single_reviewer")

    def test_kappa_refused_below_ten_and_hand_computed_at_twelve(self):
        xs, ys = "Xavier Xx", "Yolanda Yy"
        a_keys = [xs] * 6 + [ys] * 6
        b_keys = [xs] * 6 + [ys] * 3 + [xs] * 3                 # agree on 9 of 12
        ann_rows = []
        for i in range(12):
            ann_rows += [ann("a", "f%02d_0" % i, a_keys[i]), ann("b", "f%02d_0" % i, b_keys[i])]
        # third reviewer overlaps on only 5 faces
        ann_rows += [ann("c", "f%02d_0" % i, a_keys[i]) for i in range(5)]
        r = build(mk(ann_rows))
        ab = [x for x in r["agreement"] if (x["reviewer_a"], x["reviewer_b"], x["items"]) == ("reviewer_01", "reviewer_02", "faces")][0]
        self.assertEqual((ab["n_overlap"], ab["n_agree"], ab["pct_agreement"], ab["kappa"]), (12, 9, 75.0, 0.5))   # po .75, pe .5
        ac = [x for x in r["agreement"] if (x["reviewer_a"], x["reviewer_b"], x["items"]) == ("reviewer_01", "reviewer_03", "faces")][0]
        self.assertEqual((ac["n_overlap"], ac["kappa"]), (5, ""))
        self.assertIn("only 5 overlapping items", ac["note"])
        rel = {x["reviewer_id"]: x for x in r["reliability"]}
        self.assertEqual((rel["reviewer_01"]["n_kappa_pairs_computed"], rel["reviewer_01"]["n_kappa_pairs_refused"], rel["reviewer_01"]["mean_kappa"]), (1, 1, 0.5))
        self.assertEqual((rel["reviewer_03"]["n_kappa_pairs_computed"], rel["reviewer_03"]["mean_kappa"]), (0, ""))
        self.assertEqual((rel["reviewer_01"]["n_overlap_faces"], rel["reviewer_01"]["n_agree_faces"]), (12, 9))


class TestPairsAndGroups(unittest.TestCase):
    def test_same_source_pair_excluded_and_duplicates_collapsed(self):
        revs = []
        meta = {}
        for pid, fa, fb in (("P1", "x1_0", "y1_0"), ("P2", "x2_0", "y1_0"), ("P3", "x1_0", "x2_0")):
            meta[pid] = dict(id=pid, ia=fa.split("_")[0], ib=fb.split("_")[0], prov="sug_unid", rank=1, score=0.3, bin="0.30-0.40")
            for rv in ("a", "b"):
                revs.append(rec(rv, "pair", pid, "same", ref_a=fa, ref_b=fb))
        groups = {"x1": "G", "x2": "G", "y1": "Y"}   # x1 and x2 are the same photograph
        r = build(mk(review=revs), pair_meta=meta, groups=groups)
        rows = {p["pair_id"]: p for p in r["pairs"]}
        self.assertEqual(rows["P3"]["status"], "excluded_same_source")
        self.assertEqual((rows["P1"]["status"], rows["P1"]["n_collapsed"]), ("verified", 2))   # P2 is the same evidence again
        self.assertNotIn("P2", rows)

    def test_control_pairs_never_vote_and_are_counted(self):
        meta = {"C1": dict(id="C1", ia="x1", ib="y1", prov="ctrl_low", rank=0, score=0.0, bin="<0.20")}
        leads = [lead("ann aaa", ["x1"])]
        revs = [rec("a", "pair", "C1", "same", ref_a="x1_0", ref_b="y1_0"), rec("b", "pair", "C1", "different", ref_a="x1_0", ref_b="y1_0")]
        r = build(mk(review=revs), leads=leads, faces_of_image={"x1": {"x1_0"}, "y1": {"y1_0"}}, pair_meta=meta)
        self.assertNotIn("y1_0", by_face(r))
        rel = {x["reviewer_id"]: x for x in r["reliability"]}
        self.assertEqual((rel["reviewer_01"]["n_pair_control_judged"], rel["reviewer_01"]["n_pair_control_same"]), (1, 1))
        self.assertEqual(rel["reviewer_02"]["n_pair_control_same"], 0)
        self.assertEqual(r["pairs"], [])   # controls are not in the verified pairs

    def test_details_opened_pair_answers_are_set_aside(self):
        meta = {"P1": dict(id="P1", ia="x1", ib="y1", prov="sug_unid", rank=1, score=0.3, bin="0.30-0.40")}
        revs = [rec("a", "pair", "P1", "same", ref_a="x1_0", ref_b="y1_0"), rec("b", "pair", "P1", "same", ref_a="x1_0", ref_b="y1_0", details_used="1")]
        r = build(mk(review=revs), pair_meta=meta)
        self.assertEqual(r["pairs"][0]["status"], "single_reviewer")


class TestRecognition(unittest.TestCase):
    def world(self, n_people):
        dim = 32
        e = np.eye(dim, dtype=np.float32)
        emb, ids, groups, faces = [], [], [], []
        for k in range(n_people):
            a = e[k]
            b = e[k] if k >= 3 else (e[k + 3] + 0.3 * e[k])
            for tag, v in (("A", a), ("B", b)):
                fid = "p%02d%s_0" % (k, tag)
                emb.append(v / np.linalg.norm(v))
                ids.append(fid)
                groups.append("img_" + fid)
                faces.append(dict(face_id=fid, person_key="person %02d" % k, independent_status="verified", status="verified"))
        return np.array(emb, dtype=np.float32), {f: i for i, f in enumerate(ids)}, groups, faces

    def test_top1_top5_hand_computed(self):
        emb, idx, groups, faces = self.world(24)
        res = VE.recognition(emb, idx, groups, faces, seed=0)
        self.assertTrue(res["supported"])
        self.assertEqual((res["n_people"], res["n_people_2plus"], res["n_faces"]), (24, 24, 48))
        v, t = res["validation"], res["test"]
        self.assertEqual((v["n_queries"], t["n_queries"]), (24, 24))
        # people 0,1,2: the second photograph looks like person k+3: its top-1 is wrong (3 misses in all), top-5 still contains the right person
        self.assertEqual(v["top1"]["k"] + t["top1"]["k"], 45)
        self.assertEqual(v["topk"]["k"] + t["topk"]["k"], 48)
        self.assertEqual(set(res["split"]["validation"]) & set(res["split"]["test"]), set())
        self.assertEqual(len(res["split"]["validation"]) + len(res["split"]["test"]), 24)
        self.assertIn("value", res["threshold"])
        again = VE.recognition(emb, idx, groups, faces, seed=0)
        self.assertEqual(again["split"], res["split"])   # deterministic

    def test_unsupported_below_twenty_people_and_non_independent_faces_ignored(self):
        emb, idx, groups, faces = self.world(19)
        res = VE.recognition(emb, idx, groups, faces)
        self.assertFalse(res["supported"])
        self.assertNotIn("test", res)
        emb, idx, groups, faces = self.world(24)
        for f in faces[:8]:   # 4 people lose their model-independent evidence
            f["independent_status"] = "unverified"
        res = VE.recognition(emb, idx, groups, faces)
        self.assertEqual(res["n_people_2plus"], 20)
        self.assertTrue(res["supported"])
        faces[8]["independent_status"] = "unverified"
        self.assertFalse(VE.recognition(emb, idx, groups, faces)["supported"])

    def test_same_photograph_faces_do_not_count_as_two_photographs(self):
        emb, idx, groups, faces = self.world(24)
        groups = ["g_%s" % faces[i // 2]["person_key"] for i in range(len(groups))]   # both faces of everyone share one group
        self.assertFalse(VE.recognition(emb, idx, groups, faces)["supported"])


class TestReportWording(unittest.TestCase):
    def test_small_cells_say_insufficient_data(self):
        self.assertEqual(VE.fmt(VE.rate(3, 4)), "insufficient data (3/4; fewer than 20 items)")
        self.assertEqual(VE.fmt(VE.rate(0, 0)), "no data (0 items)")
        s = VE.fmt(VE.rate(10, 20))
        self.assertTrue(s.startswith("10/20 = 50.0% [29.9, 70.1]"), s)

    def test_empty_run_writes_a_report_that_claims_nothing(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            b = load_script("build_verified_labels")
            with contextlib.redirect_stdout(io.StringIO()):
                res = b.main(["--exports-dir", str(t / "nope"), "--out-dir", str(t / "out"), "--people-leads", str(t / "x1"), "--caption-names", str(t / "x2"),
                              "--aliases", str(t / "x3"), "--aliases-confirmed", str(t / "x4"), "--aliases-auto", str(t / "x5"), "--aliases-rejected", str(t / "x6"),
                              "--manifest", str(t / "x7"), "--index", str(t / "x8"), "--package-data", str(t / "x9"), "--dup-candidates", str(t / "y1"),
                              "--dup-decisions", str(t / "y2"), "--same-photo", str(t / "y3"), "--same-photo-confirmed", str(t / "y4")])
            self.assertEqual((res["faces"], res["pairs"], res["reliability"]), ([], [], []))
            e = load_script("eval_verified")
            out = t / "report.md"
            with contextlib.redirect_stdout(io.StringIO()):
                e.main(["--verified-dir", str(t / "out"), "--manifest", str(t / "x7"), "--people-leads", str(t / "x1"), "--embeddings", str(t / "x"), "--index", str(t / "x8"),
                        "--out", str(out), "--split-out", str(t / "split.json"), "--aliases"])
            md = out.read_text()
            self.assertIn("No verified-label data found", md)
            self.assertIn("Unsupported", md)
            self.assertIsNone(re.search(r"\bnan\b", md.lower()))
            self.assertTrue((Path(str(out) + ".config.json")).exists())
            self.assertTrue((t / "out" / "verified_labels.config.json").exists())


class TestOutputSafety(unittest.TestCase):
    def test_protected_and_input_paths_refused(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            for name in ("person_aliases.csv", "person_aliases_confirmed.csv", "same_photo_confirmed.csv", "people_leads.csv", "dup_decisions.csv"):
                with self.assertRaises(ValueError):
                    V.check_outputs([t / name], [])
            with self.assertRaises(ValueError):
                V.check_outputs([t / "mine.csv"], [t / "mine.csv"])
            V.check_outputs([t / "verified_faces.csv"], [t / "other.csv"])


if __name__ == "__main__":
    unittest.main()
