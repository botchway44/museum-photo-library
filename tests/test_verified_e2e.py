"""Verified labels (task A7), end to end: four simulated reviewers (alice, bob, carol = rubber-stamper, dave = noisy) work in the REAL server
(tests/annotate_helpers.py + server_helpers.py), every export format is downloaded exactly as the admin page would, then
scripts/analysis/build_verified_labels.py and scripts/analysis/eval_verified.py run on the files. Synthetic data; every expected value is worked out in the comments.

Faces (A = alice, B = bob, C = carol, D = dave; ctl = control suggestion, whose first candidate is the deliberately weak 'wanda weak'):
  ann03_0  A,B,C accept 'quentin sugg'                -> verified (A,B); C is flagged (accepted ann04_0, a control), so her answer weighs 0
  ann03_1  C accepts 'rosa cand'                      -> flagged_reviewer
  ann04_0  ctl: A,B reject all, C accepts the weak candidate -> never a vote; C flagged
  ann04_1  A,B type 'Yan Typed', C accepts quentin    -> verified yan typed (C ignored)
  ann05_0  A,B type 'Yan Typed'                       -> verified yan typed (second photograph of the same person)
  ann05_1  A 'Jo Alias' certain, B 'Joan Aliased' probable, manual alias joan aliased -> jo alias: verified, alias manual, certainty probable
  grp00_0  A accepts quentin, B rejects all           -> single_reviewer
  grp00_1  ctl: A,D reject all
  grp01_0  A 'Hal Typed', D 'Ian Noisy'               -> conflict
  grp01_1  A accepts quentin                          -> single_reviewer
  ann00_m1 A and B draw their own box blind and name 'Pia Blind': two private faces, each single_reviewer. ann01_m1: A unassessable -> left out
Label task (img00..img05, file-name lead 'name surnameK'):  img00 A correct -> verified_by_source | img01 A corrects to a variant (auto alias) -> single_reviewer
  img02 A variant + B correct -> verified through the AUTO alias (alias_status auto) | img03 A,B both correct it to 'other persn' -> verified, file name wrong
  img04 A variant (alias auto, but REJECTED) + B correct -> conflict | img05 A,B correct -> verified
Pairs: Q01 img00-img07 (A,B same) | Q02 img01-img08 (A same, B different) | Q03 img02-img06 and Q07 img02-img08 (A,B same; img06 and img08 are the same photograph)
  Q04 img03-img09 (A,B different, rank 2) | Q05 img09-img10 sug_ident (A,B,C same) | Q06 img10-img11 (confirmed same exposure) | Q08 img06-img09 (A same only)
  Q09 control img05-img09 (A same, B different, C same)"""
import contextlib
import csv
import hashlib
import importlib.util
import io
import json
import tempfile
from pathlib import Path

import numpy as np

from annotate_helpers import AnnotateCase, annotate_images, make_annotate_package
from review_server import packages
from server_helpers import ServerCase

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent
CONTROLS = ["ann04_0", "grp00_1"]
PAIRS = [("Q01", "img00", "img07", "sug_unid", 1, "0.30-0.40"), ("Q02", "img01", "img08", "sug_unid", 1, "0.30-0.40"),
         ("Q03", "img02", "img06", "sug_unid", 1, "<0.20"), ("Q07", "img02", "img08", "sug_unid", 1, "<0.20"),
         ("Q04", "img03", "img09", "sug_unid", 2, "<0.20"), ("Q05", "img09", "img10", "sug_ident", 1, "0.30-0.40"),
         ("Q06", "img10", "img11", "sug_unid", 1, "<0.20"), ("Q08", "img06", "img09", "sug_unid", 1, "0.30-0.40"),
         ("Q09", "img05", "img09", "ctrl_low", 0, "<0.20")]


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, script_path(name))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def read(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def write(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class World(AnnotateCase):
    n_blind = 3
    n_plain = 3
    n_groups = 2
    suggest = {"controls": CONTROLS}

    def setUp(self):
        ServerCase.setUp(self)
        self.images = annotate_images(self.n_blind, self.n_plain, None, self.n_groups)
        self.data, self.section = make_annotate_package(self.tmp / "apkg", self.images, suggest=self.suggest)
        dj = json.loads((self.tmp / "apkg" / "data.json").read_text())
        dj["pairs"] = [dict(id=i, fa=a + "_0", fb=b + "_0", ia=a, ib=b, prov=p, rank=r, score=0.3, bin=bn, sn=0, dbl=1) for i, a, b, p, r, bn in PAIRS]
        (self.tmp / "apkg" / "data.json").write_text(json.dumps(dj))
        packages.import_package(self.settings, self.tmp / "apkg", "test")
        self.blind = [i["id"] for i in self.images if i["blind"]]
        self.plain = [i["id"] for i in self.images if not i["blind"] and i["set"] == "pilot"]
        self.groups = [i["id"] for i in self.images if i["set"] == "groups"]
        self.add_user("carol")
        self.add_user("dave")
        self.cl = {u: self.client_for(u) for u in ("alice", "bob", "carol", "dave")}
        self.adm = self.client_for("admin1")
        self.simulate()

    # ---- the four reviewers ----
    def face(self, iid, j, name="", cert="certain", action=None, **kw):
        sg = dict(action=action, **kw) if action else None
        d = self.model(iid, j, person_name=name, certainty=cert if name else "")
        if sg:
            d["suggest"] = sg
        return d

    def save(self, user, iid, f0, f1):
        r = self.put(self.cl[user], iid, "assisted", [f0, f1], "done")
        self.assertEqual(r.status_code, 200, r.text)

    def acc(self, key, name):
        return dict(name=name, action="accepted", accepted_key=key, accepted_source="looks_like")

    def simulate(self):
        F = self.face
        Q = dict(accepted_key="quentin sugg", accepted_source="looks_like")
        # blind pilot images
        for u in ("alice", "bob"):
            r = self.put(self.cl[u], "ann00", "blind", [self.manual("ann00", 1, [41, 42, 80, 80], person_name="Pia Blind", certainty="certain")], "done")
            self.assertEqual(r.status_code, 200, r.text)
        r = self.put(self.cl["alice"], "ann01", "blind", [self.manual("ann01", 1, [41, 42, 80, 80], status="unassessable")], "done")
        self.assertEqual(r.status_code, 200, r.text)
        # alice
        self.save("alice", "ann03", F("ann03", 0, "Quentin Suggested", action="accepted", **Q), F("ann03", 1))
        self.save("alice", "ann04", F("ann04", 0, action="rejected_all"), F("ann04", 1, "Yan Typed", action="rejected_all"))
        self.save("alice", "ann05", F("ann05", 0, "Yan Typed", action="rejected_all"), F("ann05", 1, "Jo Alias", action="typed", typed_name="Jo Alias"))
        self.save("alice", "grp00", F("grp00", 0, "Quentin Suggested", action="accepted", **Q), F("grp00", 1, action="rejected_all"))
        self.save("alice", "grp01", F("grp01", 0, "Hal Typed", action="typed", typed_name="Hal Typed"), F("grp01", 1, "Quentin Suggested", action="accepted", **Q))
        # bob
        self.save("bob", "ann03", F("ann03", 0, "Quentin Suggested", action="accepted", **Q), F("ann03", 1))
        self.save("bob", "ann04", F("ann04", 0, action="rejected_all"), F("ann04", 1, "Yan Typed", action="rejected_all"))
        self.save("bob", "ann05", F("ann05", 0, "Yan Typed", action="typed", typed_name="Yan Typed"), F("ann05", 1, "Joan Aliased", "probable", action="typed", typed_name="Joan Aliased"))
        self.save("bob", "grp00", F("grp00", 0, action="rejected_all"), F("grp00", 1))
        # carol, the rubber-stamper: accepts whatever is first, including the control's weak candidate
        self.save("carol", "ann03", F("ann03", 0, "Quentin Suggested", action="accepted", **Q),
                  F("ann03", 1, "Rosa Candidate", action="accepted", accepted_key="rosa cand", accepted_source="looks_like"))
        self.save("carol", "ann04", F("ann04", 0, "Wanda Weakling", action="accepted", accepted_key="wanda weak", accepted_source="looks_like"),
                  F("ann04", 1, "Quentin Suggested", action="accepted", **Q))
        # dave, noisy
        self.save("dave", "grp00", F("grp00", 0), F("grp00", 1, action="rejected_all"))
        self.save("dave", "grp01", F("grp01", 0, "Ian Noisy", action="typed", typed_name="Ian Noisy"), F("grp01", 1))
        # review tasks
        for u, item, d in (("alice", "Q01", "same"), ("bob", "Q01", "same"), ("alice", "Q02", "same"), ("bob", "Q02", "different"),
                           ("alice", "Q03", "same"), ("bob", "Q03", "same"), ("alice", "Q07", "same"), ("bob", "Q07", "same"),
                           ("alice", "Q04", "different"), ("bob", "Q04", "different"), ("alice", "Q05", "same"), ("bob", "Q05", "same"), ("carol", "Q05", "same"),
                           ("alice", "Q06", "same"), ("bob", "Q06", "same"), ("alice", "Q08", "same"),
                           ("alice", "Q09", "same"), ("bob", "Q09", "different"), ("carol", "Q09", "same")):
            r = self.decide(self.cl[u], "pair", item, d)
            self.assertEqual(r.status_code, 200, r.text)
        for u, item, d, kw in (("alice", "img00", "correct", {}), ("alice", "img01", "wrong", dict(corrected_name="Nomm Onee")),
                               ("alice", "img02", "wrong", dict(corrected_name="Nomm Twoo")), ("bob", "img02", "correct", {}),
                               ("alice", "img03", "wrong", dict(corrected_name="Other Persn")), ("bob", "img03", "wrong", dict(corrected_name="Other Persn")),
                               ("alice", "img04", "wrong", dict(corrected_name="Nomm Fourr")), ("bob", "img04", "correct", {}),
                               ("alice", "img05", "correct", {}), ("bob", "img05", "correct", {})):
            r = self.decide(self.cl[u], "label", item, d, face_id=item + "_0", **kw)
            self.assertEqual(r.status_code, 200, r.text)
        self.export_all()
        self.make_inputs()

    def export_all(self):
        self.ex = self.tmp / "exports"
        self.ex.mkdir()
        (self.ex / "review.csv").write_bytes(self.adm.get("/api/admin/export.csv").content)
        for u in ("alice", "bob", "carol", "dave"):
            for mode in ("assisted", "blind"):
                for st in ("", "&set=groups"):
                    if mode == "blind" and st:
                        continue
                    r = self.adm.get("/api/admin/annotate/export.csv?user=%s&mode=%s%s" % (u, mode, st))
                    self.assertEqual(r.status_code, 200, r.text)
                    (self.ex / ("%s_%s%s.csv" % (u, mode, "_groups" if st else ""))).write_bytes(r.content)
        (self.ex / "suggestions.csv").write_bytes(self.adm.get("/api/admin/annotate/suggestions.csv").content)
        (self.ex / "combined.csv").write_bytes(self.adm.get("/api/admin/annotate/export-combined.csv").content)

    def make_inputs(self):
        d = self.tmp / "private"
        d.mkdir()
        self.d = d
        img = ["img%02d" % i for i in range(12)]
        write(d / "people_leads.csv", ["person_key", "display_name", "kind", "image_ids", "source", "album"],
              [["name surname%d" % k, "Name Surname%d" % k, "single", json.dumps([img[k]]), "identified", ""] for k in range(6)])
        faces = [(i + "_0", i) for i in img] + [("%s_%d" % (a, j), a) for a in ("ann00", "ann01", "ann02", "ann03", "ann04", "ann05", "grp00", "grp01") for j in (0, 1)]
        write(d / "index.csv", ["embedding_index", "face_id", "image_id"], [[n, f, i] for n, (f, i) in enumerate(faces)])
        np.save(d / "emb.npy", np.random.RandomState(0).randn(len(faces), 8).astype(np.float32))
        cat = {i: ("identified" if k < 6 else "unidentified") for k, i in enumerate(img)}
        cat.update({a: "album" for a in ("ann00", "ann01", "ann02", "ann03", "ann04", "ann05", "grp00", "grp01")})
        write(d / "manifest.csv", ["image_id", "path", "aliases", "category"], [[i, "p/%s_x.jpg" % i, "[]", c] for i, c in cat.items()])
        write(d / "person_aliases.csv", ["alias_key", "canonical_key", "note"], [["joan aliased", "jo alias", "manual"]])
        write(d / "person_aliases_auto.csv", ["alias_key", "canonical_key", "note", "tier", "evidence", "status"],
              [["nomm %s" % w, "name surname%d" % k, "", "1", "e", "provisional"] for w, k in (("onee", 1), ("twoo", 2), ("fourr", 4))])
        write(d / "person_aliases_rejected.csv", ["alias_key", "canonical_key", "note"], [["nomm fourr", "name surname4", "reviewer rejected"]])
        write(d / "same_photo_pairs.csv", ["image_a", "image_b", "kind"], [["img06", "img08", "same_photo"], ["img00", "img05", "adjacent_exposure"]])
        write(d / "same_photo_confirmed.csv", ["image_id_a", "image_id_b", "decision", "source", "n_reviewers"], [["img10", "img11", "confirm", "x", "2"]])
        self.pkgdata = self.tmp / "apkg" / "data.json"

    def args(self, exports=None, out=None):
        d = self.d
        return ["--exports-dir", str(exports or self.ex), "--out-dir", str(out or (self.tmp / "out")), "--people-leads", str(d / "people_leads.csv"),
                "--caption-names", str(d / "none.csv"), "--aliases", str(d / "person_aliases.csv"), "--aliases-confirmed", str(d / "person_aliases_confirmed.csv"),
                "--aliases-auto", str(d / "person_aliases_auto.csv"), "--aliases-rejected", str(d / "person_aliases_rejected.csv"),
                "--manifest", str(d / "manifest.csv"), "--index", str(d / "index.csv"), "--package-data", str(self.pkgdata),
                "--dup-candidates", str(d / "none.csv"), "--dup-decisions", str(d / "none.csv"), "--same-photo", str(d / "same_photo_pairs.csv"),
                "--same-photo-confirmed", str(d / "same_photo_confirmed.csv")]

    def build(self, **kw):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            res = load_script("build_verified_labels").main(self.args(**kw))
        return res, out.getvalue()


class TestBuild(World):
    def test_statuses_hand_computed(self):
        res, text = self.build()
        got = {r["face_id"]: (r["status"], r["person_key"], r["n_reviewers"]) for r in res["faces"]}
        expect = {
            "ann03_0": ("verified", "quentin sugg", 2), "ann03_1": ("flagged_reviewer", "rosa cand", 0),
            "ann04_1": ("verified", "yan typed", 2), "ann05_0": ("verified", "yan typed", 2), "ann05_1": ("verified", "jo alias", 2),
            "grp00_0": ("single_reviewer", "quentin sugg", 1), "grp01_0": ("conflict", "", 2), "grp01_1": ("single_reviewer", "quentin sugg", 1),
            "ann00_m1@reviewer_01": ("single_reviewer", "pia blind", 1), "ann00_m1@reviewer_02": ("single_reviewer", "pia blind", 1),
            "img00_0": ("verified_by_source", "name surname0", 1), "img01_0": ("single_reviewer", "name surname1", 1),
            "img02_0": ("verified", "name surname2", 2), "img03_0": ("verified", "other persn", 2), "img04_0": ("conflict", "", 2),
            "img05_0": ("verified", "name surname5", 2),
            "img06_0": ("verified", "name surname2", 2), "img07_0": ("verified", "name surname0", 2), "img08_0": ("verified", "name surname2", 2)}
        self.assertEqual(got, expect)
        self.assertEqual(res["report"]["n_unassessable_faces_excluded"], 1)
        self.assertNotIn("ann04_0", got)   # the control: its accepted answer is never evidence
        self.assertEqual(res["report"]["flagged_reviewers"], 1)

    def test_columns_sets_certainty_aliases_independence(self):
        res, _ = self.build()
        f = {r["face_id"]: r for r in res["faces"]}
        self.assertEqual(list(f["ann03_0"].keys())[:13], ["face_id", "image_id", "person_key", "display_name", "evidence_sources", "n_reviewers", "n_agree", "n_disagree",
                                                         "status", "certainty", "set", "first_ts", "last_ts"])
        self.assertEqual((f["ann03_0"]["set"], f["grp00_0"]["set"], f["img02_0"]["set"], f["img06_0"]["set"]), ("pilot", "groups", "review", "review"))
        self.assertEqual((f["ann03_0"]["n_agree"], f["ann03_0"]["n_disagree"], f["ann03_0"]["n_flagged"]), (2, 0, 1))
        self.assertEqual((f["grp01_0"]["n_agree"], f["grp01_0"]["n_disagree"], f["grp01_0"]["candidate_keys"]), (1, 1, "hal typed|ian noisy"))
        self.assertEqual((f["ann05_1"]["certainty"], f["ann05_1"]["alias_status"]), ("probable", "manual"))
        self.assertEqual(f["ann04_1"]["certainty"], "certain")
        self.assertEqual(f["ann03_0"]["evidence_sources"], "annotation_accepted")
        self.assertEqual(f["img00_0"]["evidence_sources"], "filename|reviewer_label")
        self.assertEqual(f["img03_0"]["display_name"], "Other Persn")
        self.assertEqual(f["img00_0"]["display_name"], "Name Surname0")
        # independence: accepted looks-like suggestions and pair answers do not count as model-independent evidence
        self.assertEqual({k: f[k]["independent_status"] for k in ("ann03_0", "ann04_1", "ann05_0", "img00_0", "img06_0", "img07_0", "img02_0", "ann03_1")},
                         {"ann03_0": "unverified", "ann04_1": "verified", "ann05_0": "verified", "img00_0": "verified_by_source", "img06_0": "unverified",
                          "img07_0": "unverified", "img02_0": "verified", "ann03_1": "unverified"})
        self.assertEqual((f["img06_0"]["pair_anchor"], f["img06_0"]["evidence_sources"]), ("verified", "reviewer_pair"))
        # alias status relied on: img02_0 went through the AUTO alias (A's variant), img04_0 did not (the alias pair was rejected)
        self.assertEqual((f["img02_0"]["alias_status"], f["img01_0"]["alias_status"], f["img05_0"]["alias_status"]), ("auto", "auto", "none"))
        self.assertEqual(f["img06_0"]["alias_status"], "auto")   # inherited from the anchor's identity (img02 went through the auto alias)
        self.assertEqual(f["img04_0"]["status"], "conflict")
        self.assertEqual(f["img04_0"]["candidate_keys"], "name surname4|nomm fourr")

    def test_auto_alias_alone_never_verifies(self):
        res, _ = self.build()
        f = {r["face_id"]: r for r in res["faces"]}
        # img01: ONE reviewer corrected to a variant that only an auto alias maps to the file-name person: not verified_by_source
        self.assertEqual((f["img01_0"]["status"], f["img01_0"]["alias_status"]), ("single_reviewer", "auto"))
        # img02: two reviewers agree on the canonical key after the mapping: verified
        self.assertEqual((f["img02_0"]["status"], f["img02_0"]["n_reviewers"]), ("verified", 2))
        # without the auto file both are different: img01 stays single, img02 becomes a conflict
        res2, _ = self.build_variant(extra=["--no-auto-aliases"])
        g = {r["face_id"]: r for r in res2["faces"]}
        self.assertEqual(g["img02_0"]["status"], "conflict")
        self.assertEqual(g["img01_0"]["alias_status"], "none")

    def build_variant(self, extra=(), **kw):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            res = load_script("build_verified_labels").main(self.args(out=self.tmp / ("out_" + str(len(list(self.tmp.glob("out_*"))))), **kw) + list(extra))
        return res, out.getvalue()

    def test_reliability_hand_computed(self):
        res, text = self.build()
        rel = {r["reviewer_id"]: r for r in res["reliability"]}
        self.assertEqual(sorted(rel), ["reviewer_01", "reviewer_02", "reviewer_03", "reviewer_04"])   # alice, bob, carol, dave
        a, b, c, d = (rel["reviewer_0%d" % i] for i in (1, 2, 3, 4))
        self.assertEqual([x["flagged"] for x in (a, b, c, d)], [0, 0, 1, 0])
        self.assertEqual([(x["n_control_answers"], x["n_control_accepted"]) for x in (a, b, c, d)], [(2, 0), (1, 0), (1, 1), (1, 0)])
        self.assertEqual((c["control_accept_rate"], a["control_accept_rate"]), (1.0, 0.0))
        self.assertEqual([x["n_suggestion_answers"] for x in (a, b, c, d)], [9, 6, 4, 2])
        # pair controls (Q09): alice and carol said Same
        self.assertEqual([(x["n_pair_control_judged"], x["n_pair_control_same"]) for x in (a, b, c, d)], [(1, 1), (1, 0), (1, 1), (0, 0)])
        self.assertEqual([x["n_pair_judgments"] for x in (a, b, c, d)], [9, 8, 2, 0])
        # face agreement, counting the label and pair-derived votes too: alice vs bob overlap on 11 faces (ann03_0 ann04_1 ann05_0 ann05_1 img02 img03 img04 img05 img06
        # img07 img08) and agree on 10 (img04: alice's variant is NOT mapped, the alias pair was rejected); alice vs dave overlap on grp01_0 and disagree
        self.assertEqual([(x["n_overlap_faces"], x["n_agree_faces"]) for x in (a, b, c, d)], [(12, 10), (11, 10), (0, 0), (1, 0)])
        ab = [r for r in res["agreement"] if (r["reviewer_a"], r["reviewer_b"], r["items"]) == ("reviewer_01", "reviewer_02", "faces")][0]
        # po = 10/11; chance agreement = (1 + 4 + 1 + 9 + 1 + 1 + 1) / 121 = 18/121; kappa = (0.9091 - 0.1488) / (1 - 0.1488) = 0.893
        self.assertEqual((ab["n_overlap"], ab["n_agree"], ab["kappa"]), (11, 10, 0.893))
        self.assertEqual((a["n_kappa_pairs_computed"], a["n_kappa_pairs_refused"], a["mean_kappa"]), (1, 3, 0.893))   # refused: pairs (7 items), vs carol, vs dave
        pr = [r for r in res["agreement"] if (r["reviewer_a"], r["reviewer_b"], r["items"]) == ("reviewer_01", "reviewer_02", "pairs")][0]
        self.assertEqual((pr["n_overlap"], pr["kappa"]), (7, ""))   # 7 non-control pairs both judged: refused below 10
        self.assertIn("only 7 overlapping items", pr["note"])
        self.assertEqual((c["n_kappa_pairs_computed"], c["mean_kappa"]), (0, ""))

    def test_verified_pairs_hand_computed(self):
        res, _ = self.build()
        p = {r["pair_id"] or "%s~%s" % (r["face_a"], r["face_b"]): r for r in res["pairs"]}
        self.assertNotIn("Q07", p)   # same evidence as Q03 (img06 and img08 are one photograph): collapsed
        self.assertEqual((p["Q03"]["status"], p["Q03"]["verdict"], p["Q03"]["n_collapsed"], p["Q03"]["person_key"]), ("verified", "same", 2, "name surname2"))
        self.assertEqual((p["Q01"]["status"], p["Q01"]["verdict"], p["Q01"]["basis"]), ("verified", "same", "reviewers"))
        self.assertEqual((p["Q02"]["status"], p["Q02"]["verdict"]), ("conflict", ""))
        self.assertEqual((p["Q04"]["status"], p["Q04"]["verdict"], p["Q04"]["rank"]), ("verified", "different", 2))
        self.assertEqual((p["Q05"]["status"], p["Q05"]["n_reviewers"], p["Q05"]["prov"]), ("verified", 3, "sug_ident"))
        self.assertEqual(p["Q06"]["status"], "excluded_same_source")   # confirmed same exposure
        self.assertEqual(p["Q08"]["status"], "single_reviewer")
        self.assertNotIn("Q09", p)   # control pairs are not evidence
        fp = p["ann04_1~ann05_0"]
        self.assertEqual((fp["status"], fp["verdict"], fp["basis"], fp["person_key"]), ("verified", "same", "faces", "yan typed"))
        self.assertEqual(len(res["pairs"]), 8)
        self.assertEqual(sum(r["status"] == "verified" for r in res["pairs"]), 5)

    def test_outputs_idempotent_and_inputs_untouched(self):
        before = {str(p): sha(p) for p in list(self.d.iterdir()) + list(self.ex.iterdir())}
        self.build()
        first = {p.name: sha(p) for p in (self.tmp / "out").iterdir()}
        self.build()
        second = {p.name: sha(p) for p in (self.tmp / "out").iterdir()}
        self.assertEqual(first, second)
        self.assertEqual({"verified_faces.csv", "verified_pairs.csv", "reviewer_reliability.csv", "reviewer_agreement.csv", "reviewer_map.csv",
                          "verified_suggestion_answers.csv", "verified_gallery_leads.csv", "ambiguous_filename_leads.csv", "verified_labels.config.json"}, set(first))
        after = {str(p): sha(p) for p in list(self.d.iterdir()) + list(self.ex.iterdir())}
        self.assertEqual(before, after)
        cfg = json.loads((self.tmp / "out" / "verified_labels.config.json").read_text())
        self.assertTrue(cfg["aliases"]["person_aliases"]["used"])
        self.assertFalse(cfg["aliases"]["person_aliases_confirmed"]["exists"])
        self.assertEqual(cfg["aliases"]["person_aliases_auto"]["rows_provisional"], 3)
        self.assertEqual(cfg["aliases"]["dropped"].get("rejected_auto"), 1)
        self.assertEqual(cfg["counts"]["statuses"], {"conflict": 2, "flagged_reviewer": 1, "single_reviewer": 5, "verified": 10, "verified_by_source": 1})
        self.assertEqual(cfg["counts"]["alias_status_of_good"], {"auto": 3, "manual": 1, "none": 7})

    def test_refuses_to_write_over_curated_inputs(self):
        with self.assertRaises(ValueError):
            load_script("build_verified_labels").main(self.args() + ["--people-leads", str(self.tmp / "out" / "verified_faces.csv")])
        # an output directory that already holds person_aliases.csv is fine: that file is never an output
        (self.tmp / "out").mkdir(exist_ok=True)
        keep = self.tmp / "out" / "person_aliases.csv"
        keep.write_text("alias_key,canonical_key,note\nx,y,keep\n")
        h = sha(keep)
        self.build()
        self.assertEqual(sha(keep), h)

    def test_missing_inputs_are_handled(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        res, text = self.build(exports=empty, out=self.tmp / "out_empty")
        self.assertEqual(res["reliability"], [])
        self.assertEqual({r["status"] for r in res["faces"]}, {"museum_filename"})   # only the file-name leads: accepted as museum-written, nobody looked, none verified
        self.assertEqual({r["label_source"] for r in res["faces"]}, {"museum_filename"})
        self.assertEqual(len(res["faces"]), 6)
        res2, _ = self.build(exports=self.tmp / "does_not_exist", out=self.tmp / "out_missing")
        self.assertEqual(len(res2["faces"]), 6)

    def test_review_only_and_annotation_only_exports(self):
        only_review = self.tmp / "only_review"
        only_review.mkdir()
        (only_review / "review.csv").write_bytes((self.ex / "review.csv").read_bytes())
        res, _ = self.build(exports=only_review, out=self.tmp / "o1")
        self.assertEqual({r["face_id"] for r in res["faces"] if r["set"] != "review"}, set())   # nothing from the face-labelling task
        self.assertEqual(len(res["reliability"]), 3)   # alice, bob, carol
        only_ann = self.tmp / "only_ann"
        only_ann.mkdir()
        for p in self.ex.glob("*_*.csv"):
            (only_ann / p.name).write_bytes(p.read_bytes())
        res, _ = self.build(exports=only_ann, out=self.tmp / "o2")
        self.assertEqual({r["pair_id"] for r in res["pairs"]}, set())   # no review export: no pair items
        self.assertEqual({r["face_id"]: r["status"] for r in res["faces"]}["img02_0"], "museum_filename")   # only its file-name name is left: accepted as museum-written, not reviewer-verified
        # WITHOUT the suggestion log a name typed in assisted mode may really be an accepted suggestion: it is counted, but never as model-independent evidence,
        # and the rubber-stamper cannot be detected (no control answers)
        self.assertEqual(res["report"]["flagged_reviewers"], 0)
        self.assertGreater(res["report"]["assisted_votes_without_suggestion_log"], 0)
        f = {r["face_id"]: r for r in res["faces"]}
        self.assertEqual(f["ann05_0"]["independent_status"], "unverified")
        self.assertEqual(f["ann00_m1@reviewer_01"]["independent_status"], "single_reviewer")   # blind: independent by construction

    def test_combined_export_alone_gives_the_same_statuses(self):
        full, _ = self.build()
        comb = self.tmp / "comb_only"
        comb.mkdir()
        (comb / "review.csv").write_bytes((self.ex / "review.csv").read_bytes())
        (comb / "combined.csv").write_bytes((self.ex / "combined.csv").read_bytes())
        res, _ = self.build(exports=comb, out=self.tmp / "o3")
        a = {r["face_id"]: (r["status"], r["person_key"], r["n_reviewers"]) for r in full["faces"]}
        b = {r["face_id"]: (r["status"], r["person_key"], r["n_reviewers"]) for r in res["faces"]}
        self.assertEqual(a, b)

    def test_duplicate_exports_and_stale_snapshots(self):
        both = self.tmp / "dups"
        both.mkdir()
        for p in self.ex.iterdir():
            (both / p.name).write_bytes(p.read_bytes())
            (both / ("copy_" + p.name)).write_bytes(p.read_bytes())
        res, _ = self.build(exports=both, out=self.tmp / "o4")
        full, _ = self.build()
        self.assertEqual({r["face_id"]: r["status"] for r in res["faces"]}, {r["face_id"]: r["status"] for r in full["faces"]})
        self.assertEqual(res["reliability"], full["reliability"])


def text_names(p):
    return sorted(x.name for x in Path(p).iterdir())


class TestEval(World):
    def test_numbers_hand_computed(self):
        self.build()
        ev = load_script("eval_verified")
        d = self.d
        out = self.tmp / "report.md"
        with contextlib.redirect_stdout(io.StringIO()):
            res = ev.main(["--verified-dir", str(self.tmp / "out"), "--manifest", str(d / "manifest.csv"), "--people-leads", str(d / "people_leads.csv"),
                           "--embeddings", str(d / "emb.npy"), "--index", str(d / "index.csv"), "--dup-candidates", str(d / "none.csv"), "--dup-decisions", str(d / "none.csv"),
                           "--same-photo", str(d / "same_photo_pairs.csv"), "--same-photo-confirmed", str(d / "same_photo_confirmed.csv"),
                           "--out", str(out), "--split-out", str(self.tmp / "split.json"), "--aliases"])
        pp = res["pair_precision"]
        # verified suggestion pairs: Q01 same, Q03 same (Q07 collapsed), Q04 different, Q05 same
        self.assertEqual((pp["overall"]["k"], pp["overall"]["n"]), (3, 4))
        self.assertEqual({b: (r["k"], r["n"]) for b, r in pp["by_bin"].items()}, {"<0.20": (1, 2), "0.30-0.40": (2, 2)})
        self.assertEqual({k: (r["k"], r["n"]) for k, r in pp["by_rank"].items()}, {1: (3, 3), 2: (0, 1)})
        self.assertEqual({k: (r["k"], r["n"]) for k, r in pp["by_prov"].items()}, {"sug_unid": (2, 3), "sug_ident": (1, 1)})
        self.assertAlmostEqual(pp["overall"]["lo"], 0.301, places=2)    # Wilson 3/4
        self.assertAlmostEqual(pp["overall"]["hi"], 0.954, places=2)
        # face-labelling answers: faces judged by >= 2 unflagged reviewers: ann03_0 (right), ann04_1, ann05_0, ann05_1, grp01_0 (all candidates wrong)
        v = res["answer_precision"]["verified"]
        self.assertEqual({k: (r["k"], r["n"]) for k, r in v["by_rank"].items()}, {1: (1, 5), 2: (0, 6), 3: (0, 6)})
        self.assertEqual({b: (r["k"], r["n"]) for b, r in v["by_band"].items()}.values().__iter__().__next__(), (1, 5))
        s = res["answer_precision"]["single"]
        self.assertEqual({k: (r["k"], r["n"]) for k, r in s["by_rank"].items()}, {1: (1, 1), 2: (0, 1), 3: (0, 1)})   # grp01_1, alice alone
        ac = res["acceptance"]
        self.assertEqual((ac["all"]["non_control"]["k"], ac["all"]["non_control"]["n"]), (7, 16))
        self.assertEqual((ac["all"]["control"]["k"], ac["all"]["control"]["n"]), (1, 5))           # carol's one
        self.assertEqual((ac["unflagged"]["non_control"]["k"], ac["unflagged"]["non_control"]["n"]), (4, 13))
        self.assertEqual((ac["unflagged"]["control"]["k"], ac["unflagged"]["control"]["n"]), (0, 4))
        # source error: img02 and img05 agree with the file name, img03 does not
        self.assertEqual((res["source_error"]["filename"]["k"], res["source_error"]["filename"]["n"]), (1, 3))
        self.assertEqual((res["source_error"]["caption"]["k"], res["source_error"]["caption"]["n"]), (0, 0))
        # coverage: 22 unlabelled faces (12 ann, 4 grp, img06..img11); verified among them: ann03_0 ann04_1 ann05_0 ann05_1 img06 img07 img08
        cv = res["coverage"]
        self.assertEqual((cv["n_unlabelled"], cv["verified_unlabelled"]["k"], cv["verified_unlabelled_independent"]["k"]), (22, 7, 3))
        self.assertEqual((cv["unid_pairs"]["k"], cv["unid_pairs"]["n"], cv["unid_faces_with_right_pair_suggestion"]), (2, 3, 2))
        self.assertEqual((cv["answer_faces_judged"], cv["answer_faces_with_right_suggestion"], cv["single_reviewer_right_faces"]), (5, 1, 1))
        # recognition: only 7 model-independent verified people-faces, far below 20 people: unsupported
        rc = res["recognition"]
        self.assertFalse(rc["supported"])
        self.assertEqual((rc["n_faces"], rc["n_people"], rc["n_people_2plus"]), (7, 6, 1))   # img00 img02 img03 img05 jo alias, yan typed x2
        md = out.read_text()
        self.assertIn("Unsupported: at least 20 verified people", md)
        self.assertIn("insufficient data (3/4; fewer than 20 items)", md)
        self.assertIn("reviewer_03 | yes | 1/1", md)
        self.assertIn("Alias status relied on".lower(), md.lower().replace("alias status relied on by verified faces", "alias status relied on"))
        for needle in ("alice", "bob", "carol", "dave", "Surname", "Pia Blind", "Quentin", "img0", "ann0", "/Users"):
            self.assertNotIn(needle, md)
        self.assertFalse((self.tmp / "split.json").exists())   # no split without enough people

    def test_report_is_deterministic(self):
        self.build()
        ev = load_script("eval_verified")
        d = self.d
        base = ["--verified-dir", str(self.tmp / "out"), "--manifest", str(d / "manifest.csv"), "--people-leads", str(d / "people_leads.csv"), "--embeddings", str(d / "emb.npy"),
                "--index", str(d / "index.csv"), "--same-photo", str(d / "same_photo_pairs.csv"), "--split-out", str(self.tmp / "s.json"), "--aliases"]
        outs = []
        for n in (1, 2):
            with contextlib.redirect_stdout(io.StringIO()):
                ev.main(base + ["--out", str(self.tmp / ("r%d.md" % n))])
            outs.append((self.tmp / ("r%d.md" % n)).read_text())
        self.assertEqual(outs[0], outs[1])
