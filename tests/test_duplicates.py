import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cv_experiments import duplicates as D  # noqa: E402


def scene(seed, size=(320, 240)):
    rng = np.random.RandomState(seed)
    small = rng.randint(0, 256, (6, 8, 3), dtype=np.uint8)
    return Image.fromarray(small).resize(size, Image.BICUBIC)


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        (self.root / "imgs").mkdir()

    def make_manifest(self, files):
        """files: {image_id: (relpath, (w,h))}"""
        p = self.root / "manifest.csv"
        with open(p, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["image_id", "path", "aliases", "width", "height"])
            for iid, (rel, (wd, ht)) in files.items():
                w.writerow([iid, rel, json.dumps([rel]), wd, ht])
        return p


class HashTests(Base):
    def test_resized_rotated_unrelated(self):
        base = scene(1)
        base.save(self.root / "imgs/a.png")
        base.resize((160, 120)).save(self.root / "imgs/a_small.jpg", quality=80)
        # EXIF-rotated copy: pixels stored rotated, orientation tag restores them
        rot = base.rotate(90, expand=True)  # stored 240x320; tag 8 = rotate 90 CW? use transpose to be exact
        exif = Image.Exif()
        exif[0x0112] = 6  # display needs 90 CW rotation: stored image is base rotated 90 CCW
        rot.save(self.root / "imgs/a_exif.jpg", exif=exif, quality=95)
        scene(2).save(self.root / "imgs/other.png")
        h = {n: D.hash_image(self.root / "imgs" / n) for n in
             ["a.png", "a_small.jpg", "a_exif.jpg", "other.png"]}
        d = lambda x, y: (D.hamming(h[x][0], h[y][0]), D.hamming(h[x][1], h[y][1]))
        self.assertLessEqual(max(d("a.png", "a_small.jpg")), 6)
        self.assertLessEqual(max(d("a.png", "a_exif.jpg")), 8)
        self.assertGreater(min(d("a.png", "other.png")), 14)

    def test_hash_pairs_matches_bruteforce(self):
        rng = np.random.RandomState(0)
        p = rng.randint(0, 2**63, 300, dtype=np.int64).astype(np.uint64)
        d = p ^ rng.randint(0, 2**8, 300, dtype=np.int64).astype(np.uint64)
        p[100] = p[5]; d[100] = d[5]
        got = D.hash_pairs(p, d, 8, 10, chunk=64)
        want = [(i, j, D.hamming(p[i], p[j]), D.hamming(d[i], d[j]))
                for i in range(300) for j in range(i + 1, 300)
                if D.hamming(p[i], p[j]) <= 8 and D.hamming(d[i], d[j]) <= 10]
        self.assertEqual(got, sorted(want))
        self.assertIn((5, 100, 0, 0), got)

    def test_candidates_and_sheets(self):
        scene(1).save(self.root / "imgs/1965.401 Lizzie Bourne.jpg")
        scene(1).resize((160, 120)).save(self.root / "imgs/x.jpg")
        scene(7).save(self.root / "imgs/65_401 Lizzie Bourne.png")  # stem-only
        scene(9).save(self.root / "imgs/solo.png")
        files = {"aa": ("imgs/1965.401 Lizzie Bourne.jpg", (320, 240)),
                 "bb": ("imgs/x.jpg", (160, 120)),
                 "cc": ("imgs/65_401 Lizzie Bourne.png", (320, 240)),
                 "dd": ("imgs/solo.png", (320, 240))}
        man = self.make_manifest(files)
        rows = D.read_manifest(man)
        hashes = D.hash_paths([self.root / r["path"] for r in rows])
        c = {(x["image_id_a"], x["image_id_b"]): x for x in D.build_candidates(rows, hashes)}
        self.assertEqual(c[("aa", "bb")]["reason"], "hash")
        self.assertEqual(c[("aa", "cc")]["reason"], "filename-stem")
        self.assertFalse(any("dd" in k for k in c))
        out = self.root / "sheets"
        pages = D.write_contact_sheets(list(c.values()), rows, self.root, out)
        self.assertEqual(pages, ["sheet_001.html"])
        html = (out / pages[0]).read_text()
        self.assertIn('src="pairs/aa_bb.jpg"', html)
        self.assertIn("1965.401 Lizzie Bourne.jpg", html)
        self.assertTrue((out / "pairs/aa_bb.jpg").exists())

    def test_pagination(self):
        rows = [dict(image_id="i%02d" % i, path="imgs/p.png", aliases=["imgs/p.png"]) for i in range(70)]
        scene(3).save(self.root / "imgs/p.png")
        cands = [dict(image_id_a="i%02d" % i, image_id_b="i%02d" % (i + 1), phash_dist=1,
                      dhash_dist=1, reason="hash") for i in range(65)]
        pages = D.write_contact_sheets(cands, rows, self.root, self.root / "o")
        self.assertEqual(len(pages), 3)


class StemTests(unittest.TestCase):
    def test_normalisation(self):
        n = D.normalise_stem
        self.assertEqual(n("1965.401 Lizzie Bourne.jpg"), n("65_401 Lizzie Bourne.tif"))
        self.assertEqual(n("Lizzie Bourne (1024x683).jpg"), n("Lizzie Bourne.jpg"))
        self.assertNotEqual(n("1965.401 Lizzie Bourne.jpg"), n("1965.402 Lizzie Bourne.jpg"))
        self.assertEqual(n("image00009.jpg"), "")  # scanner names are not evidence
        self.assertEqual(n("65_401.jpg"), "")  # bare id too generic
        self.assertNotEqual(n("1978.M.d.52 (573) Bob.jpg"), n("78_52 Bob.jpg"))


class GroupTests(Base):
    ids = ["a", "b", "c", "d", "e"]

    def test_transitivity_and_singletons(self):
        g, conf = D.source_groups(self.ids, {("a", "b"), ("b", "c")}, set())
        self.assertEqual(g["a"], g["b"]); self.assertEqual(g["b"], g["c"])
        self.assertEqual((g["d"], g["e"]), ("d", "e"))
        self.assertEqual(conf, [])
        self.assertEqual(set(g), set(self.ids))

    def test_reject_respected(self):
        g, conf = D.source_groups(self.ids, {("a", "b")}, {("c", "d")})
        self.assertNotEqual(g["c"], g["d"])
        g, conf = D.source_groups(self.ids, {("a", "b"), ("b", "c")}, {("a", "c")})
        self.assertEqual(conf, [("a", "c")])

    def test_cli_end_to_end(self):
        man = self.make_manifest({i: ("imgs/%s.png" % i, (1, 1)) for i in self.ids})
        dec = self.root / "dec.csv"
        dec.write_text("image_id_a,image_id_b,decision\nb,a,confirm\nb,c,Confirm\nd,e,reject\nc,e,\n")
        out = self.root / "sg.csv"
        r = subprocess.run([sys.executable, str(ROOT / "scripts/pipeline/apply_dup_decisions.py"), "--manifest",
                            str(man), "--decisions", str(dec), "--out", str(out)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = list(csv.DictReader(open(out)))
        m = {x["image_id"]: x["source_group_id"] for x in rows}
        self.assertEqual(m, {"a": "a", "b": "a", "c": "a", "d": "d", "e": "e"})

    def test_find_duplicates_cli(self):
        scene(1).save(self.root / "imgs/p.png")
        scene(1).resize((160, 120)).save(self.root / "imgs/q.png")
        man = self.make_manifest({"p1": ("imgs/p.png", (320, 240)), "q1": ("imgs/q.png", (160, 120))})
        r = subprocess.run([sys.executable, str(ROOT / "scripts/pipeline/find_duplicates.py"), "--root", str(self.root),
                            "--manifest", str(man), "--out-csv", str(self.root / "c/dup_candidates.csv"),
                            "--decisions", str(self.root / "c/dup_decisions.csv"),
                            "--sheet-dir", str(self.root / "sh"), "--workers", "1"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = list(csv.DictReader(open(self.root / "c/dup_candidates.csv")))
        self.assertEqual(len(rows), 1)
        self.assertEqual(open(self.root / "c/dup_decisions.csv").read().splitlines()[1], "p1,q1,")
        self.assertTrue((self.root / "sh/sheet_001.html").exists())

    def test_refresh_keeps_decisions(self):
        cands = [dict(image_id_a="a", image_id_b="b"), dict(image_id_a="c", image_id_b="d"), dict(image_id_a="n", image_id_b="m")]
        old = [dict(image_id_a="b", image_id_b="a", decision="confirm"),   # still present, reversed order
               dict(image_id_a="c", image_id_b="d", decision=""),          # present blank: kept
               dict(image_id_a="x", image_id_b="y", decision=""),          # stale blank: dropped
               dict(image_id_a="p", image_id_b="q", decision="reject")]    # stale decided: never dropped
        rows, dropped = D.refresh_decisions(old, cands)
        got = {frozenset((r["image_id_a"], r["image_id_b"])): r["decision"] for r in rows}
        self.assertEqual(dropped, 1)
        self.assertEqual(got[frozenset("ab")], "confirm")
        self.assertEqual(got[frozenset("pq")], "reject")
        self.assertNotIn(frozenset("xy"), got)
        self.assertEqual(got[frozenset("nm")], "")
        self.assertEqual(len(rows), 4)

    def test_find_duplicates_rerun_preserves_decisions_and_backs_up(self):
        scene(1).save(self.root / "imgs/p.png")
        scene(1).resize((160, 120)).save(self.root / "imgs/q.png")
        man = self.make_manifest({"p1": ("imgs/p.png", (320, 240)), "q1": ("imgs/q.png", (160, 120))})
        args = [sys.executable, str(ROOT / "scripts/pipeline/find_duplicates.py"), "--root", str(self.root), "--manifest", str(man),
                "--out-csv", str(self.root / "c/dup_candidates.csv"), "--decisions", str(self.root / "c/dup_decisions.csv"),
                "--sheet-dir", str(self.root / "sh"), "--workers", "1"]
        self.assertEqual(subprocess.run(args, capture_output=True, text=True).returncode, 0)
        dec = self.root / "c/dup_decisions.csv"
        dec.write_text("image_id_a,image_id_b,decision\np1,q1,confirm\nzz,yy,reject\nold,gone,\n")
        r = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = dec.read_text().splitlines()
        self.assertIn("p1,q1,confirm", lines)
        self.assertIn("zz,yy,reject", lines)  # stale but decided: kept
        self.assertNotIn("old,gone,", lines)    # stale blank: dropped
        self.assertTrue((self.root / "c/dup_decisions.csv.bak").exists())


if __name__ == "__main__":
    unittest.main()
