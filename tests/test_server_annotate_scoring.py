"""End to end: annotations made through the API by two users (blind pass, unlock, assisted pass), exported by the admin as the local
tool's CSV, scored by scripts/analysis/score_annotations.py UNCHANGED (assisted CSV + blind CSV + --blind-file), and the numbers checked
against values worked out by hand below. Synthetic data only."""
import contextlib
import importlib.util
import io
import json
import re
from pathlib import Path

from cv_experiments import annotate
from annotate_helpers import AnnotateCase, POLICY

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent
M0 = [10.0, 10.0, 100.0, 100.0]
M1 = [200.0, 10.0, 100.0, 100.0]
EXTRA = [300.0, 200.0, 50.0, 50.0]   # a face the model missed (image ann00)
EXTRA2 = [20.0, 150.0, 60.0, 60.0]   # a face the model missed (image ann03)
M0_MOVED = [12.0, 12.0, 100.0, 100.0]  # IoU with M0 = 9604 / 10396 = 0.92: still a match


def load_scorer():
    spec = importlib.util.spec_from_file_location("score_annotations", script_path("score_annotations.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class TestTwoUsersThroughTheApiScoredByTheUnchangedScript(AnnotateCase):
    n_blind = 2
    n_plain = 4
    face_boxes = [M0, M1]

    def mod(self, iid, j, status="accepted", box=None):
        b = box or (M0, M1)[j]
        return dict(face_id="%s_%d" % (iid, j), source="model", model_face_id="%s_%d" % (iid, j), status=status, x=b[0], y=b[1], w=b[2], h=b[3])

    def man(self, iid, n, box):
        return self.manual(iid, n, box)

    def save(self, c, iid, mode, faces, decision="", reason=""):
        r = self.put(c, iid, mode, faces, decision, reason, base=self._base.get((id(c), iid, mode), ""))
        self.assertEqual(r.status_code, 200, r.text)
        self._base[(id(c), iid, mode)] = r.json()["record"]["updated_at"]

    def unlock(self, c, iid):
        r = c.post("/api/annotate/images/%s/unlock" % iid, json={}, headers=c.h)
        self.assertEqual(r.status_code, 200, r.text)

    def setUp(self):
        super().setUp()
        self._base = {}
        b0, b1, p2, p3, p4, p5 = self.blind + self.plain
        a, b = self.client_for("alice"), self.client_for("bob")
        # ---- alice: blind pass, unlock, assisted pass
        self.save(a, b0, "blind", [self.man(b0, 1, M0), self.man(b0, 2, M1), self.man(b0, 3, EXTRA)], "done")
        self.save(a, b1, "blind", [self.man(b1, 1, M0)], "done")
        self.unlock(a, b0)
        self.unlock(a, b1)
        self.save(a, b0, "assisted", [self.mod(b0, 0), self.mod(b0, 1), self.man(b0, 1, EXTRA)], "done")
        self.save(a, b1, "assisted", [self.mod(b1, 0), self.mod(b1, 1)], "done")
        self.save(a, p2, "assisted", [self.mod(p2, 0), self.mod(p2, 1, "rejected")], "done")
        self.save(a, p3, "assisted", [self.mod(p3, 0), self.mod(p3, 1), self.man(p3, 1, EXTRA2)], "done")
        self.save(a, p4, "assisted", [self.mod(p4, 0, box=M0_MOVED), self.mod(p4, 1, "unassessable")], "done")
        self.save(a, p5, "assisted", [], "skip", "hard")
        # ---- bob: blind pass (one done, one skipped), unlock the done one, assisted pass on three images
        self.save(b, b0, "blind", [self.man(b0, 1, M0)], "done")
        self.save(b, b1, "blind", [], "skip", "ambiguous")
        self.unlock(b, b0)
        self.assertEqual(b.post("/api/annotate/images/%s/unlock" % b1, json={}, headers=b.h).status_code, 409)  # skipping does not unlock
        self.save(b, b0, "assisted", [self.mod(b0, 0), self.mod(b0, 1)], "done")
        self.save(b, p2, "assisted", [self.mod(p2, 0), self.mod(p2, 1)], "done")
        self.save(b, p3, "assisted", [self.mod(p3, 0, "rejected"), self.mod(p3, 1, "rejected"), self.man(p3, 1, M0)], "done")
        # ---- files the scorer needs
        d = self.tmp / "score"
        (d / "det").mkdir(parents=True)
        for im in self.images:
            (d / "det" / (im["id"] + ".json")).write_text(json.dumps({"image_id": im["id"], "model": {"name": "test-model"}, "det_size": 640,
                                                                       "faces": [{"face_id": f["id"], "box": f["box"], "score": f["score"]} for f in im["faces"]]}))
        ids = [im["id"] for im in self.images]
        (d / "manifest.csv").write_text("image_id,category\n" + "".join("%s,%s\n" % (i, "album") for i in ids))
        (d / "pilot.csv").write_text("image_id,stratum,reason\n" + "".join("%s,s,r\n" % i for i in ids))
        (d / "blind.csv").write_text("image_id,seed,n\n" + "".join("%s,0,2\n" % i for i in self.blind))
        (d / "policy.md").write_text(POLICY, encoding="utf-8")
        self.d = d
        self.adm = self.client_for("admin1")

    def export(self, user, mode):
        r = self.adm.get("/api/admin/annotate/export.csv?user=%s&mode=%s" % (user, mode))
        self.assertEqual(r.status_code, 200)
        p = self.d / ("%s_%s.csv" % (user, mode))
        p.write_bytes(r.content)  # bytes exactly as downloaded
        return p

    def score(self, user):
        files = [self.export(user, "assisted"), self.export(user, "blind")]
        out, so, se = self.d / ("report_%s.md" % user), io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            rc = load_scorer().main([*map(str, files), "--detections", str(self.d / "det"), "--manifest", str(self.d / "manifest.csv"),
                                     "--pilot", str(self.d / "pilot.csv"), "--blind-file", str(self.d / "blind.csv"), "--policy", str(self.d / "policy.md"),
                                     "--out", str(out), "--n-boot", "20", "--min-done", "1"])
        return rc, out.read_text() if out.exists() else "", se.getvalue()

    @staticmethod
    def row(text, name):
        """(images, tp, fp, fn) of the table row whose first cell starts with name."""
        for ln in text.splitlines():
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if ln.startswith("|") and cells[0].startswith(name):
                return tuple(int(c) for c in cells[1:5])
        raise AssertionError("no row %r in report" % name)

    def test_alice(self):
        rc, text, err = self.score("alice")
        self.assertEqual(rc, 0, err)
        # assisted ground truth. ann00 TP2 FN1 | ann01 TP2 | ann02 TP1 FP1 | ann03 TP2 FN1 | ann04 TP1 (+1 ignored) | ann05 skipped
        self.assertEqual(self.row(text, "all assisted images"), (5, 8, 1, 2))
        self.assertEqual(self.row(text, "non-blind images only"), (3, 4, 1, 1))                 # ann02, ann03, ann04
        self.assertEqual(self.row(text, "blind-subset images, assisted"), (2, 4, 0, 1))        # ann00, ann01
        # blind ground truth: ann00 {M0, M1, extra} TP2 FN1 | ann01 {M0}: TP1 and the M1 detection is a false detection
        self.assertEqual(self.row(text, "blind-subset images, BLIND"), (2, 3, 1, 1))
        self.assertIn("Blind images scored: 2 (2 also reviewed with model boxes).", text)
        self.assertIn("Faces annotated blind: 4; of these the model missed 1 (25.0%)", text)
        self.assertIn("Recall on model misses: 1 of 1 faces the model missed (in the blind-plus-assisted truth) were found blind (100.0%).", text)
        self.assertIn("Faces found only with assist (no blind counterpart): 1, of which the model had boxed 1 and nobody had boxed 0. Faces drawn blind but absent after assist: 0.", text)
        self.assertIn("- all images: 7 of 8 accepted model boxes were left unedited (87.5%); 1 model boxes rejected.", text)
        self.assertIn("- non-blind images: 3 of 4 accepted model boxes were left unedited (75.0%); 1 model boxes rejected.", text)
        self.assertIn("- blind-subset images (assisted pass): 4 of 4 accepted model boxes were left unedited (100.0%); 0 model boxes rejected.", text)
        self.assertIn("- assisted: 1 skipped of 6 finished (16.7%); reasons: hard: 1.", text)
        self.assertIn("- blind: 0 skipped of 2 finished (0.0%)", text)
        self.assertIn("Unassessable faces excluded: 1 (and 1 unmatched predictions overlapping them ignored).", text)
        self.assertIn("Ground-truth faces: 10; predicted faces on scored images: 10.", text)
        # nothing else to complain about except the >10% skip rate; fingerprints and policy hash verified by the scorer itself
        self.assertEqual([l for l in err.splitlines() if l.startswith("WARNING")], ["WARNING: assisted: 1 of 6 finished images skipped (16.7% > 10%)"], err)
        self.assertNotIn("REFUSING", err)

    def test_bob(self):
        rc, text, err = self.score("bob")
        self.assertEqual(rc, 0, err)
        # ann00 TP2 | ann02 TP2 | ann03: rejected model boxes are detections, GT = his own box on M0: TP1, M1 is a false detection
        self.assertEqual(self.row(text, "all assisted images"), (3, 5, 1, 0))
        self.assertEqual(self.row(text, "non-blind images only"), (2, 3, 1, 0))
        self.assertEqual(self.row(text, "blind-subset images, assisted"), (1, 2, 0, 0))
        self.assertEqual(self.row(text, "blind-subset images, BLIND"), (1, 1, 1, 0))            # ann00 blind {M0}; ann01 was skipped
        self.assertIn("Blind images scored: 1 (1 also reviewed with model boxes).", text)
        self.assertIn("Faces annotated blind: 1; of these the model missed 0 (0.0%)", text)
        self.assertIn("Faces found only with assist (no blind counterpart): 1, of which the model had boxed 1 and nobody had boxed 0. Faces drawn blind but absent after assist: 0.", text)
        self.assertIn("- all images: 4 of 4 accepted model boxes were left unedited (100.0%); 2 model boxes rejected.", text)
        self.assertIn("- blind: 1 skipped of 2 finished (50.0%); reasons: ambiguous: 1.", text)
        self.assertNotIn("alice", text)

    def test_exports_carry_each_users_own_rows_only_and_the_header_the_scorer_checks(self):
        for user, other in (("alice", "bob"), ("bob", "alice")):
            for mode in ("assisted", "blind"):
                meta, rows = annotate.decode_csv(self.export(user, mode).read_text())
                self.assertEqual((meta["mode"], meta["reviewer"]), (mode, user))
                self.assertEqual({r["reviewer"] for r in rows}, {user})
        meta, _ = annotate.decode_csv(self.export("alice", "assisted").read_text())
        self.assertEqual(meta["box_set_sha256"], annotate.fingerprint_from_detection_dir(self.d / "det", [i["id"] for i in self.images]))
        meta, _ = annotate.decode_csv(self.export("alice", "blind").read_text())
        self.assertEqual(meta["box_set_sha256"], annotate.blind_fingerprint(self.blind))

    def test_scorer_refuses_a_csv_made_against_other_detections(self):
        files = [self.export("alice", "assisted")]
        (self.d / "det" / (self.images[2]["id"] + ".json")).write_text(json.dumps({"image_id": self.images[2]["id"], "model": {"name": "x"}, "det_size": 640,
                                                                                     "faces": [{"face_id": "z_0", "box": [1, 1, 5, 5], "score": 0.5}]}))
        so, se = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            rc = load_scorer().main([str(files[0]), "--detections", str(self.d / "det"), "--manifest", str(self.d / "manifest.csv"), "--pilot", str(self.d / "pilot.csv"),
                                     "--blind-file", str(self.d / "blind.csv"), "--policy", str(self.d / "policy.md"), "--out", str(self.d / "x.md"), "--min-done", "1"])
        self.assertEqual(rc, 3)
