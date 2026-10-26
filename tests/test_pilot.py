import csv
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from cv_experiments import pilot


def synthetic(n=300):
    recs = []
    cats = ["identified", "unidentified", "album"]
    for i in range(n):
        k = i % 11
        scores = [] if k == 0 else [0.65] if k == 1 else [0.9] * (k % 5 + 1)
        recs.append({"image_id": f"{i:04x}", "category": cats[i % 3], "width": [600, 1000, 2500][i % 3 if i % 2 else 1],
                     "height": 700, "scores": scores})
    return recs


class TestPilot(unittest.TestCase):
    def setUp(self):
        self.recs = synthetic()
        # pairs: image i and i+1 are the same photo for i multiple of 10
        self.pairs = [(f"{i:04x}", f"{i + 1:04x}") for i in range(0, 300, 10)]
        self.groups = pilot.build_groups([r["image_id"] for r in self.recs], None, self.pairs)

    def run_sel(self, **kw):
        return pilot.select_pilot(self.recs, self.groups, kw.pop("leads", ()), **{"n": 40, "seed": 3, **kw})

    def test_bins(self):
        self.assertEqual([pilot.face_bin(n) for n in (0, 1, 2, 3, 4, 9)], ["0", "1", "2-3", "2-3", "4+", "4+"])
        self.assertEqual([pilot.size_bin(*s) for s in ((800, 10), (801, 10), (1500, 5), (10, 1501))],
                         ["small", "medium", "medium", "large"])

    def test_deterministic_and_seeded(self):
        a, b = self.run_sel(), self.run_sel()
        self.assertEqual(a, b)
        self.assertNotEqual([x[0] for x in a], [x[0] for x in self.run_sel(seed=4)])
        self.assertEqual(len(a), 40)
        self.assertEqual(len({x[0] for x in a}), 40)

    def test_one_per_source_group(self):
        sel = self.run_sel(n=80)
        g = [self.groups[i] for i, _, _ in sel]
        self.assertEqual(len(g), len(set(g)))

    def test_union_groups_from_pairs_chain(self):
        g = pilot.build_groups(["a", "b", "c", "d"], None, [("a", "b"), ("b", "c")])
        self.assertEqual(g["a"], g["c"])
        self.assertNotEqual(g["a"], g["d"])
        g2 = pilot.build_groups(["a", "b"], {"a": "G", "b": "G"}, [])
        self.assertEqual(g2["a"], g2["b"])

    def test_includes_zero_and_low_score_and_strata(self):
        sel = self.run_sel(min_zero_face=5, min_low_score=4, low_score_max=0.7)
        by = {r["image_id"]: r for r in self.recs}
        self.assertGreaterEqual(sum(1 for i, _, _ in sel if not by[i]["scores"]), 5)
        self.assertGreaterEqual(sum(1 for i, _, _ in sel if by[i]["scores"] and max(by[i]["scores"]) < 0.7), 4)
        cats = Counter(by[i]["category"] for i, _, _ in sel)
        self.assertEqual(set(cats), set(pilot.CATEGORIES))
        self.assertEqual(sum(pilot.stratum_counts(sel).values()), 40)

    def test_prefers_leads(self):
        leads = {r["image_id"] for r in self.recs[::7]}
        with_l = self.run_sel(n=30, leads=leads)
        no_l = self.run_sel(n=30)
        c = lambda s: sum(1 for i, _, _ in s if i in leads)
        self.assertGreater(c(with_l), c(no_l))
        self.assertTrue(all("repeated_lead" in r for i, _, r in with_l if i in leads))

    def test_lead_image_ids(self):
        rows = [{"kind": "single", "image_ids": json.dumps(["a", "b"])}, {"kind": "single", "image_ids": json.dumps(["c"])},
                {"kind": "group", "image_ids": json.dumps(["d", "e"])}]
        self.assertEqual(pilot.lead_image_ids(rows), {"a", "b"})

    def test_csv_writer(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "pilot.csv"
            pilot.write_pilot_csv([("a", "album|small|faces1", "stratum_fill")], p)
            self.assertEqual(pilot.read_pilot_csv(p), [{"image_id": "a", "stratum": "album|small|faces1", "reason": "stratum_fill"}])


if __name__ == "__main__":
    unittest.main()
