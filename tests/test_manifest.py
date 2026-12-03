import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from cv_experiments.manifest import ALBUM_NAME_LEAD_ALBUMS, build, parse_album_lead, parse_name_lead, scan

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parents[1]


class ParseNameLead(unittest.TestCase):
    def test_cases(self):
        cases = {
            "1965.401 Lizzie Bourne.jpg": ("Lizzie Bourne", 0),
            "1197 Captain Charles Thompson, Susan Lord Thompson (1024x683).jpg":
                ("Captain Charles Thompson, Susan Lord Thompson", 0),
            "1978.M.d.52 (573) Mary Ingraham and baby (567x800).jpg": ("Mary Ingraham and baby", 0),
            "Album_80_L_88_MaryBryant.tif": ("Mary Bryant", 0),
            "Album_80_L_88 Seth Bryant.tif": ("Seth Bryant", 0),
            "1194 (1024x683).jpg": ("", 1),
            "65_401 Lizzie Bourne.tif": ("Lizzie Bourne", 0),
            "KFL.1.23 Ann Smith.png": ("Ann Smith", 0),
            "1978.M.i.403 Possibly Lillan Moody (608x800).jpg": ("Possibly Lillan Moody", 1),
            "Mary Cleaves.jpg": ("Mary Cleaves", 0),
            "Edward Emerson Bourne Jr..jpg": ("Edward Emerson Bourne Jr.", 0),
            "Who is this?.jpg": ("Who is this?", 1),
        }
        for name, expected in cases.items():
            self.assertEqual(parse_name_lead(name), expected, name)


class AlbumLeads(unittest.TestCase):
    def test_cases(self):
        cases = {
            "Aunt Mary Coleman.tif": ("Mary Coleman", 0, "kin:Aunt"),
            "Uncle Will Hackett.tif": ("Will Hackett", 0, "kin:Uncle"),
            "Grampa Warren Alexander.tif": ("Warren Alexander", 0, "kin:Grampa"),
            "Cousin Ida Barry.tif": ("Ida Barry", 0, "kin:Cousin"),
            "Auntie.tif": ("", 0, "kin_only"),
            "Anna Mendum maybe.tif": ("Anna Mendum", 1, "maybe"),
            "Nathaniel Thompson 2.tif": ("Nathaniel Thompson", 0, "number:2"),
            "Gracie Thompson 3.tif": ("Gracie Thompson", 0, "number:3"),
            "Old Gray.tif": ("", 0, "not_a_name:old gray"),
            "Unknown Child person hidden behind.tif": ("", 0, "not_a_name:unknown"),
            "Unknown (2).tif": ("", 0, ""),
            "First Parish Unitarian Church.tif": ("", 0, "not_a_name:place_or_object"),
            "Will Annie Mary Hackett.tif": ("Will Annie Mary Hackett", 0, ""),
            "image00001.tif": ("", 0, ""),
            "Dudley Family album (9).tif": ("", 0, ""),
            "Bourne Family album (17).tif": ("", 0, ""),
            "Coleman Deering Album 2 (3).jpg": ("", 0, ""),
            "1978.M.e.6 (445) (800x630).jpg": ("", 0, ""),
            "002.jpg": ("", 0, ""),
        }
        for name, expected in cases.items():
            self.assertEqual(parse_album_lead(name), expected, name)

    def test_only_name_albums_get_leads_in_build(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "Coll"
            for alb, fn, c in (("Lord Family 5465", "Aunt Sue Hackett.png", "red"),
                               ("Other Family", "Sue Hackett.png", "blue")):
                d = root / "Named Family Albums" / alb
                d.mkdir(parents=True)
                Image.new("RGB", (6, 6), c).save(d / fn)
            rows, _ = build(root)
            by = {r["album"]: r for r in rows}
            self.assertEqual((by["Lord Family 5465"]["name_lead"], by["Lord Family 5465"]["name_lead_note"]), ("Sue Hackett", "kin:Aunt"))
            self.assertEqual(by["Other Family"]["name_lead"], "")

    def test_titcomb_album_names_only_the_three_named_files(self):
        self.assertIn("Titcomb Family", ALBUM_NAME_LEAD_ALBUMS)
        want = {"001 Joseph and Mary Titcomb.jpg": "Joseph and Mary Titcomb", "004 Joseph Titcomb.jpg": "Joseph Titcomb",
                "005 Mary Wise Titcomb.jpg": "Mary Wise Titcomb"}
        for n, lead in want.items():
            self.assertEqual(parse_album_lead(n), (lead, 0, ""), n)
        for n in ("002.jpg", "032.jpg", "image00001.tif"):
            self.assertEqual(parse_album_lead(n)[0], "", n)
        from cv_experiments.people import normalize_lead
        self.assertEqual(normalize_lead("Joseph and Mary Titcomb").kind, "group")  # shown, never a single label
        self.assertEqual(normalize_lead("Mary Wise Titcomb").kind, "single")

    def test_real_titcomb_leads(self):
        mp = ROOT / "data/private/manifest.csv"
        if not mp.exists():
            self.skipTest("no manifest")
        with open(mp, newline="") as f:
            got = {Path(r["path"]).name: r["name_lead"] for r in csv.DictReader(f) if r["album"] == "Titcomb Family"}
        if not got:
            self.skipTest("no Titcomb rows")
        self.assertEqual({k: v for k, v in got.items() if v}, {"001 Joseph and Mary Titcomb.jpg": "Joseph and Mary Titcomb",
                         "004 Joseph Titcomb.jpg": "Joseph Titcomb", "005 Mary Wise Titcomb.jpg": "Mary Wise Titcomb"})

    def test_real_other_albums_have_no_lead(self):
        mp = ROOT / "data/private/manifest.csv"
        if not mp.exists():
            self.skipTest("no manifest")
        with open(mp, newline="") as f:
            rows = [r for r in csv.DictReader(f) if r["category"] == "album" and r["album"] not in ALBUM_NAME_LEAD_ALBUMS]
        if not rows:
            self.skipTest("no album rows")
        for r in rows:
            self.assertEqual(r["name_lead"], "", r["path"])
            for alias in json.loads(r["aliases"]):
                lead = parse_album_lead(Path(alias).name)[0]
                self.assertEqual(lead, "", alias)  # no other album file parses to a name


class ManifestBuild(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.base = Path(t.name)
        self.root = self.base / "Coll"
        for d in ("Identified People", "Unidentified people", "Named Family Albums/Fam A/jpg"):
            (self.root / d).mkdir(parents=True)
        img = Image.new("RGB", (40, 20), "red")
        ident = self.root / "Identified People"
        img.save(ident / "1965.401 Lizzie Bourne.jpg")
        (ident / "65_401 Lizzie Bourne.jpg").write_bytes((ident / "1965.401 Lizzie Bourne.jpg").read_bytes())
        img.resize((20, 10)).save(ident / "1965.401 Lizzie Bourne (20x10).jpg")
        Image.new("RGB", (8, 8), "blue").save(ident / "1194 (1024x683).jpg")
        # EXIF orientation 6 => displayed dims swapped
        ex = Image.new("RGB", (40, 20), "green")
        e = ex.getexif()
        e[0x0112] = 6
        ex.save(self.root / "Unidentified people" / "rot.jpg", exif=e)
        frames = [Image.new("L", (10, 10), v) for v in (0, 100, 200)]
        frames[0].save(self.root / "Named Family Albums" / "Fam A" / "multi.tif",
                       save_all=True, append_images=frames[1:])
        Image.new("RGB", (5, 5), "white").save(self.root / "Named Family Albums" / "Fam A" / "jpg" / "x.png")
        for junk in ("Thumbs.db", ".DS_Store", "._1965.401 Lizzie Bourne.jpg", "notes.txt"):
            (ident / junk).write_bytes(b"junk")

    def test_scan_ignores_junk(self):
        names = [Path(p).name for p, _, _ in scan(self.root)]
        self.assertEqual(len(names), 7)
        self.assertNotIn("Thumbs.db", names)
        self.assertFalse(any(n.startswith("._") for n in names))

    def test_build(self):
        rows, errors = build(self.root)
        self.assertEqual(errors, [])
        self.assertEqual(len(rows), 6)  # one exact duplicate collapsed
        by = {Path(r["path"]).name: r for r in rows}
        dup = by["1965.401 Lizzie Bourne.jpg"]
        self.assertEqual(len(json.loads(dup["aliases"])), 2)
        self.assertEqual(dup["path"], "Coll/Identified People/1965.401 Lizzie Bourne.jpg")
        self.assertEqual(dup["name_lead"], "Lizzie Bourne")
        self.assertEqual(len(dup["image_id"]), 16)
        self.assertEqual(dup["image_id"], dup["sha256"][:16])
        # resized copy is a distinct hash
        self.assertEqual(by["1965.401 Lizzie Bourne (20x10).jpg"]["width"], 20)
        self.assertEqual((by["rot.jpg"]["width"], by["rot.jpg"]["height"]), (20, 40))
        self.assertEqual(by["rot.jpg"]["category"], "unidentified")
        self.assertEqual(by["rot.jpg"]["name_lead"], "")
        self.assertEqual(by["multi.tif"]["frames"], 3)
        self.assertEqual(by["multi.tif"]["category"], "album")
        self.assertEqual(by["multi.tif"]["album"], "Fam A")
        self.assertEqual(by["x.png"]["album"], "Fam A")
        self.assertEqual((by["1194 (1024x683).jpg"]["name_lead"], by["1194 (1024x683).jpg"]["name_lead_uncertain"]), ("", 1))
        self.assertEqual(by["multi.tif"]["name_lead"], "")

    def test_cli_byte_identical_and_untouched(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        outs = []
        for i in range(2):
            out = self.base / f"out{i}" / "manifest.csv"
            subprocess.run([sys.executable, str(script_path("build_manifest.py")),
                            "--root", str(self.root), "--out", str(out)],
                           check=True, capture_output=True)
            outs.append(out.read_bytes())
        self.assertEqual(outs[0], outs[1])
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        with open(self.base / "out0" / "manifest.csv") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 6)


if __name__ == "__main__":
    unittest.main()
