"""End-to-end test of detect_aliases.py + normalize_leads.py on synthetic data in a temp dir (no real data, no network)."""
import csv
import hashlib
import io
import json
import socket
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts" / "pipeline"))
import detect_aliases as D  # noqa: E402
import normalize_leads as N  # noqa: E402

NAMES = ["Gracie Thompson", "Grace Thompson", "Will Hackett", "William Hackett", "Mary Moody", "Capt Wm Symonds", "William Symonds"]
VECS = {  # one face per image; Gracie/Grace alike, Will/William different, others unrelated
    "Gracie Thompson": [1, 0, 0, 0, 0, 0], "Grace Thompson": [0.95, 0.1, 0, 0, 0, 0],
    "Will Hackett": [0, 1, 0, 0, 0, 0], "William Hackett": [0, 0, 1, 0, 0, 0], "Mary Moody": [0, 0, 0, 1, 0, 0],
    "Capt Wm Symonds": [0, 0, 0, 0, 1, 0], "William Symonds": [0, 0, 0, 0, 1, 0.05]}


def rd(p):
    with open(p, newline="") as f:
        return list(csv.DictReader(f))


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def build(d):
    d = Path(d)
    rows, vecs, idx = [], [], []
    for i, n in enumerate(NAMES * 2):  # two images per name so each key has 2 faces in different photographs
        im = "img%02d" % i
        rows.append(dict(image_id=im, sha256="", path="x/%s %s.jpg" % (i, n), aliases="[]", category="identified", album="",
                         width=100, height=100, format="JPEG", frames=1, name_lead=n, name_lead_uncertain=0, name_lead_note=""))
        v = np.array(VECS[n], dtype=float) + np.random.RandomState(i).normal(0, 0.01, 6)
        vecs.append(v / np.linalg.norm(v))
        idx.append((len(idx), im + "_0", im))
    with open(d / "manifest.csv", "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    np.save(d / "embeddings.npy", np.array(vecs))
    with open(d / "embeddings_index.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["embedding_index", "face_id", "image_id"])
        w.writerows(idx)
    (d / "person_aliases.csv").write_text("alias_key,canonical_key,note\n")


class TestPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        build(self.d)

    def tearDown(self):
        self.tmp.cleanup()

    def detect(self, **kw):
        a = mock.Mock(data_dir=str(self.d), manifest=str(self.d / "manifest.csv"), embeddings=str(self.d / "embeddings.npy"),
                      index=str(self.d / "embeddings_index.csv"), same_photo_pairs=None, confirmed=str(self.d / "person_aliases_confirmed.csv"),
                      rejected=str(self.d / "person_aliases_rejected.csv"), out_auto=None)
        a.__dict__.update(kw)
        vars_ = dict(data_dir=a.data_dir, manifest=a.manifest, embeddings=a.embeddings, index=a.index, same_photo_pairs=None,
                     confirmed=a.confirmed, rejected=a.rejected, out_auto=None)

        class NS:
            pass
        ns = NS()
        ns.__dict__.update(vars_)
        return D.run(ns)

    def normalize(self, out, *flags):
        with redirect_stdout(io.StringIO()):
            N.main(["--manifest", str(self.d / "manifest.csv"), "--out", str(self.d / out), "--aliases", str(self.d / "person_aliases.csv"),
                    "--aliases-auto-file", str(self.d / "person_aliases_auto.csv"),
                    "--aliases-confirmed", str(self.d / "person_aliases_confirmed.csv"),
                    "--aliases-rejected", str(self.d / "person_aliases_rejected.csv"),
                    "--album-review", str(self.d / "album_review.csv"), *flags])
        return self.d / out

    def test_no_network_and_manual_file_untouched(self):
        before = sha(self.d / "person_aliases.csv")

        def boom(*a, **k):
            raise AssertionError("network access attempted")
        with mock.patch.object(socket, "socket", boom), mock.patch.object(socket, "create_connection", boom), \
                mock.patch.object(socket, "getaddrinfo", boom):
            self.detect()
            self.normalize("people_leads.csv")
        self.assertEqual(sha(self.d / "person_aliases.csv"), before)

    def test_tiers_and_outputs(self):
        cands, cfg = self.detect()
        tiers = {frozenset((c.a, c.b)): c.tier for c in cands}
        self.assertEqual(tiers[frozenset(("gracie thompson", "grace thompson"))], "auto")
        self.assertEqual(tiers[frozenset(("will hackett", "william hackett"))], "reject")  # faces clearly differ
        self.assertEqual(tiers[frozenset(("capt wm symonds", "william symonds"))], "auto")
        auto = list(rd((self.d / "person_aliases_auto.csv")))
        self.assertTrue(all(r["tier"] == "auto" and r["status"] == "provisional" for r in auto))
        self.assertEqual(len(auto), 2)
        sugg = list(rd((self.d / "person_alias_suggestions.csv")))
        self.assertEqual({r["source"] for r in sugg}, {"alias_detect_auto"})  # every auto pair is asked in the review task
        self.assertTrue((self.d / "person_aliases_auto.csv.config.json").exists())
        self.assertEqual(json.loads((self.d / "person_aliases_auto.csv.config.json").read_text())["tiers"], dict(cfg["tiers"]))

    def test_deterministic(self):
        self.detect()
        h1 = [sha(self.d / f) for f in ("person_aliases_auto.csv", "person_alias_candidates.csv", "person_alias_suggestions.csv")]
        self.detect()  # re-run replaces its own earlier rows, never duplicates them
        h2 = [sha(self.d / f) for f in ("person_aliases_auto.csv", "person_alias_candidates.csv", "person_alias_suggestions.csv")]
        self.assertEqual(h1, h2)

    def test_reversible(self):
        plain = self.normalize("plain.csv")  # no auto file yet
        plain_bytes = plain.read_bytes()
        self.detect()
        off = self.normalize("off.csv", "--no-aliases-auto")
        self.assertEqual(off.read_bytes(), plain_bytes)  # --no-aliases-auto reproduces the old output byte for byte
        on = self.normalize("on.csv")
        rows = list(rd((on)))
        self.assertIn("merged_from", rows[0])
        merged = {r["person_key"]: r for r in rows if r["alias_status"]}
        self.assertEqual({r["alias_status"] for r in merged.values()}, {"auto"})
        all_merged = {k for r in merged.values() for k in json.loads(r["merged_from"])}
        self.assertEqual(len(rows), len(list(rd((plain)))) - 2)
        # the original variants stay recoverable
        self.assertTrue(any("grace thompson" in json.loads(r["merged_from"]) or "gracie thompson" in json.loads(r["merged_from"]) for r in merged.values()))

    def test_reviewer_rejected_is_never_merged(self):
        self.detect()
        (self.d / "person_aliases_rejected.csv").write_text("alias_key,canonical_key,note\ngrace thompson,gracie thompson,no\n")
        rows = list(rd((self.normalize("rej.csv"))))
        keys = {r["person_key"] for r in rows}
        self.assertIn("gracie thompson", keys)
        self.assertIn("grace thompson", keys)
        # and the detector does not propose it again
        self.detect()
        self.assertNotIn("grace thompson", {r["alias_key"] for r in rd((self.d / "person_aliases_auto.csv"))})

    def test_confirmed_applies_and_precedes_auto(self):
        self.detect()
        (self.d / "person_aliases_confirmed.csv").write_text("alias_key,canonical_key,note\ngracie thompson,grace thompson,ok\n")
        rows = {r["person_key"]: r for r in rd((self.normalize("conf.csv")))}
        self.assertIn("grace thompson", rows)  # confirmed direction decides the canonical key
        self.assertNotIn("gracie thompson", rows)

    def test_manual_file_has_precedence_over_auto(self):
        self.detect()
        (self.d / "person_aliases.csv").write_text("alias_key,canonical_key,note\ngrace thompson,gracie thompson,curator\n")
        before = sha(self.d / "person_aliases.csv")
        rows = {r["person_key"]: r for r in rd((self.normalize("man.csv")))}
        self.assertEqual(rows["gracie thompson"]["alias_status"], "manual")
        self.assertEqual(sha(self.d / "person_aliases.csv"), before)


if __name__ == "__main__":
    unittest.main()
