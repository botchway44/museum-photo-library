import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from cv_experiments.manifest import build, parse_name_lead, scan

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
            subprocess.run([sys.executable, str(ROOT / "scripts" / "build_manifest.py"),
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
