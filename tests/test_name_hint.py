"""Near-match rule behind 'Did you mean ...?' (cv_experiments/namehint.py), its JavaScript port (namematch.js) and the generated nickname table.
Synthetic names only. The port must give the same answer as the Python rule for every pair of a name list."""
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cv_experiments import namehint as NH  # noqa: E402

NODE = shutil.which("node")
NAMES = ["Grace Thompson", "Gracie Thompson", "Gracy Thompson", "grace thompson", "Mrs Grace Thompson", "Grace M. Thompson", "Grace Mary Thompson", "G. Thompson", "Thompson Grace",
         "Will Hackett", "William Hackett", "Wm Hackett", "Willie Hackett", "William Hacket", "Capt Wm Symonds", "William Symonds", "Mary Coleman", "Marian Coleman", "Mary Colman",
         "Mary Ann Coleman", "John Smith Jr", "John Smith Sr", "John Smith", "Jon Smith", "Edward Gray", "Edwin Gray", "Ed Gray", "Lillie Moody", "Lillian Moody", "Lilian Moody",
         "Zoë Brown", "Zoe Brown", "Jean O'Neil", "Jean Oneil", "Olive Lord (Mrs Edward Morton)", "Olive Morton", "Mary", "Smith", "", "Nat Cook", "Nathaniel Cook", "Sue Park", "Susan Park"]


def load_gen():
    spec = importlib.util.spec_from_file_location("gen_name_tables", script_path("gen_name_tables.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class TestNearScore(unittest.TestCase):
    def test_examples(self):
        n = NH.near_score
        self.assertEqual(n("Grace Thompson", "Grace Thompson"), 0)
        self.assertEqual(n("grace  THOMPSON", "Grace Thompson"), 0)             # case and spacing only
        self.assertEqual(n("Mrs Grace Thompson", "Grace Thompson"), 0)         # title ignored
        self.assertEqual(n("Zoë Brown", "Zoe Brown"), 0)                   # accents
        self.assertIsNotNone(n("Gracie Thompson", "Grace Thompson"))            # nickname table
        self.assertIsNotNone(n("Wm Symonds", "William Symonds"))
        self.assertIsNotNone(n("Gracy Thompson", "Grace Thompson"))             # one edit
        self.assertIsNotNone(n("Mary Ann Coleman", "Mary Coleman"))             # missing middle name
        self.assertIsNone(n("John Smith Jr", "John Smith Sr"))                  # Jr and Sr stay apart
        self.assertIsNone(n("Mary Coleman", "Mary Thompson"))
        self.assertIsNone(n("Edward Gray", "Edwin Gray"))                       # short given names: no edit-distance match
        self.assertIsNone(n("Mary", "Mary Coleman"))
        self.assertIsNone(n("", "Mary Coleman"))

    def test_hint_is_only_a_score_nothing_is_rewritten(self):
        # near_score returns a number or None; it has no side effect and does not return a corrected name
        self.assertIsInstance(NH.near_score("Gracie Thompson", "Grace Thompson"), int)


class TestGeneratedTable(unittest.TestCase):
    def test_checked_in_oracle_nicknames_matches_the_generator(self):
        gen = load_gen()
        self.assertEqual((ROOT / "webapp" / "src" / "test" / "oracle" / "nicknames.cjs").read_text(encoding="utf-8"), gen.render(),
                         "run: .venv/bin/python scripts/pipeline/gen_name_tables.py")

    def test_checked_in_nicknames_ts_matches_the_generator(self):
        gen = load_gen()
        self.assertEqual((ROOT / "webapp" / "src" / "names" / "nicknames.generated.ts").read_text(encoding="utf-8"), gen.render_ts(),
                         "run: .venv/bin/python scripts/pipeline/gen_name_tables.py")

    def test_generator_is_deterministic_and_writes_a_config_record(self):
        gen = load_gen()
        with tempfile.TemporaryDirectory() as t:
            out = Path(t) / "n.js"
            ts = Path(t) / "n.ts"
            gen.main(["--out", str(out), "--ts-out", str(ts), "--config", str(Path(t) / "c.json")])
            self.assertEqual(out.read_text(encoding="utf-8"), gen.render())
            self.assertEqual(ts.read_text(encoding="utf-8"), gen.render_ts())
            cfg = json.loads((Path(t) / "c.json").read_text())
            self.assertEqual(cfg["script"], "scripts/pipeline/gen_name_tables.py")


@unittest.skipIf(NODE is None, "node not installed")
class TestJsParity(unittest.TestCase):
    def test_frozen_javascript_port_gives_the_same_scores(self):
        pairs = [(a, b) for a in NAMES for b in NAMES]
        want = [NH.near_score(a, b) for a, b in pairs]
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "pairs.json"
            f.write_text(json.dumps(pairs))
            code = ("const NM=require(%s);const p=JSON.parse(require('fs').readFileSync(%s,'utf8'));"
                    "process.stdout.write(JSON.stringify(p.map(x=>NM.nearScore(x[0],x[1]))))" % (json.dumps(str(ROOT / "webapp/src/test/oracle/namematch.cjs")), json.dumps(str(f))))
            r = subprocess.run([NODE, "-e", code], capture_output=True, text=True, cwd=t)
            self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        bad = [(p, w, g) for p, w, g in zip(pairs, want, got) if w != g]
        self.assertEqual(bad[:5], [], "%d of %d pairs differ" % (len(bad), len(pairs)))
        self.assertGreater(sum(1 for w in want if w is not None), 60)       # the list really has near pairs


if __name__ == "__main__":
    unittest.main()
