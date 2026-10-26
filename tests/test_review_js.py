"""Python <-> JS parity for the review page's hashing and queue ordering, and syntax checks of the page scripts.
(The node unit tests themselves run through test_annotate_js.test_node_suite: `node --test tests/js`.)"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from cv_experiments import review_build as RB

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


@unittest.skipIf(NODE is None, "node not installed")
class TestReviewJs(unittest.TestCase):
    def test_scripts_parse(self):
        for f in ("reviewlogic.js", "review_app.js"):
            r = subprocess.run([NODE, "--check", str(ROOT / "cv_experiments" / "js" / f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_queue_order_parity_with_python(self):
        items = [dict(id="P%04x%s" % (i * 7919 % 65536, "é" if i % 9 == 0 else ""), dbl=int(i % 4 == 0)) for i in range(300)]
        script = ("const R=require(%s);const items=JSON.parse(process.argv[1]);const names=JSON.parse(process.argv[2]);"
                  "const out={};names.forEach(n=>out[n]=R.orderQueue(items,n).map(x=>x.id));console.log(JSON.stringify(out));"
                  % json.dumps(str(ROOT / "cv_experiments" / "js" / "reviewlogic.js")))
        names = ["Alice Smith", "  bob   JONES ", "Zoë O'Neil", ""]
        r = subprocess.run([NODE, "-e", script, json.dumps(items), json.dumps(names)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        js = json.loads(r.stdout)
        for n in names:
            self.assertEqual(js[n], [x["id"] for x in RB.queue_order(items, n)], n)


if __name__ == "__main__":
    unittest.main()
