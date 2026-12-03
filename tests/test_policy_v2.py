"""Annotation policy v2 (task A5): mounted prints / cabinet cards / album-page photographs are NORMAL faces, only depicted objects in the
scene are unassessable. The hash is always computed from the file, never pinned as a literal. Also scripts/pipeline/build_groups_set.py."""
import contextlib
import csv
import hashlib
import importlib.util
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from cv_experiments import annotate

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent
POLICY = ROOT / "docs" / "results" / "annotation_policy.md"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, script_path(name))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class TestPolicyText(unittest.TestCase):
    def setUp(self):
        self.text = POLICY.read_text(encoding="utf-8")
        self.rows = {int(m.group(1)): m.group(0) for m in re.finditer(r"^\| (\d+) \|.*$", self.text, re.M)}

    def test_version_line_and_no_stale_rule(self):
        self.assertRegex(self.text, r"Policy version: \*\*v2 ")
        self.assertIn("never initialled", self.text)
        self.assertNotIn("photograph-within-a-photograph", self.text.split("## Decisions")[1])
        self.assertNotIn("Mark `unassessable`", self.rows[4])

    def test_rows_4_and_5(self):
        r4, r5 = self.rows[4], self.rows[5]
        self.assertIn("Normal, assessable faces", r4)
        for term in ("mounted prints", "cabinet cards", "album page"):
            self.assertIn(term, r4)
        self.assertIn("unassessable", r5)
        for term in ("framed", "painting", "statue", "newspaper halftone", "poster"):
            self.assertIn(term, r5)
        self.assertIn("Examples", r4 + r5)

    def test_one_line_reminder_matches_the_rule(self):
        line = annotate.policy_reminder(POLICY)
        self.assertIn("NORMAL faces", line)
        self.assertIn("cabinet cards", line)
        self.assertIn("unassessable", line)
        self.assertNotIn("faces in photos/paintings = unassessable", line)

    def test_embedded_hash_is_computed_from_the_file(self):
        want = hashlib.sha256(POLICY.read_bytes()).hexdigest()
        self.assertEqual(annotate.file_sha256(POLICY), want)
        from cv_experiments import annotate_pkg as AP
        self.assertEqual(AP.policy_record(POLICY)["sha256"], want)
        self.assertEqual(hashlib.sha256(AP.policy_record(POLICY)["text"].encode("utf-8")).hexdigest(), want)

    def test_policy_page_renders_new_rows(self):
        from review_server import policy_page
        html = policy_page.render_page(self.text, annotate.file_sha256(POLICY))
        self.assertIn("cabinet cards", html)
        self.assertNotIn("<script", html.lower())


class TestGroupsSetScript(unittest.TestCase):
    def test_choose_writes_csv_config_and_display_copies(self):
        mod = load_script("build_groups_set")
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "det").mkdir()
            (t / "imgs").mkdir()
            rows = []
            spec = [("a1", "album", "Ann Example", 2), ("a2", "album", "Smith family group", 3), ("a3", "album", "Ann Example", 1),
                    ("i1", "identified", "Bob Person", 4), ("i2", "identified", "image00022", 3), ("u1", "unidentified", "Zed Unknown", 3), ("p1", "identified", "Pia Pilot", 2)]
            for iid, cat, lead, nf in spec:
                Image.new("RGB", (60, 40), "gray").save(t / "imgs" / (iid + ".jpg"))
                (t / "det" / (iid + ".json")).write_text(json.dumps({"faces": [{"face_id": "%s_%d" % (iid, k)} for k in range(nf)]}))
                rows.append(dict(image_id=iid, category=cat, album="Alb" if cat == "album" else "", name_lead=lead, name_lead_uncertain=0,
                                 path="imgs/%s.jpg" % iid, width=60, height=40))
            with open(t / "manifest.csv", "w", newline="") as f:
                w = csv.DictWriter(f, list(rows[0].keys()))
                w.writeheader()
                w.writerows(rows)
            (t / "pilot.csv").write_text("image_id,stratum,reason\np1,s,r\n")
            quiet = contextlib.redirect_stdout(io.StringIO())
            quiet.__enter__()
            chosen = mod.main(["--manifest", str(t / "manifest.csv"), "--detections", str(t / "det"), "--pilot", str(t / "pilot.csv"), "--root", str(t),
                               "--out", str(t / "groups.csv"), "--display-dir", str(t / "disp"), "--person-aliases", str(t / "none.csv")])
            ids = [c[0] for c in chosen]
            self.assertEqual(ids, ["a1", "a2", "i1"])  # >= 2 faces, usable lead, identified/album, not pilot, not unidentified
            with open(t / "groups.csv", newline="") as f:
                self.assertEqual([r["image_id"] for r in csv.DictReader(f)], ids)
            self.assertTrue(all((t / "disp" / (i + ".jpg")).is_file() for i in ids))
            cfg = json.loads((t / "groups.config.json").read_text())
            self.assertEqual((cfg["n_images"], cfg["display_copies_written"]), (3, 3))
            again = mod.main(["--manifest", str(t / "manifest.csv"), "--detections", str(t / "det"), "--pilot", str(t / "pilot.csv"), "--root", str(t),
                              "--out", str(t / "groups2.csv"), "--display-dir", str(t / "disp"), "--person-aliases", str(t / "none.csv"), "--no-images"])
            quiet.__exit__(None, None, None)
            self.assertEqual(again, chosen)


if __name__ == "__main__":
    unittest.main()
