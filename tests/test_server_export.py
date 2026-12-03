"""Export parity: decisions made through the API for 3 users -> export CSV -> scripts/analysis/merge_reviews.py, compared with
the offline path (the same decisions written as the review page's own export files)."""
import contextlib
import csv
import importlib.util
import io
import os
import subprocess
import sys
import unittest
from pathlib import Path

from cv_experiments import review_merge as RM
from review_exports import rec, write_csv_export, write_json_export
from server_helpers import ServerCase

from script_path import script_path  # noqa: E402
ROOT = Path(__file__).resolve().parent.parent


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, script_path(name))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def read(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


# (user, task, item, decision, kwargs)
SCRIPT = []
for u, pdec in (("alice", ["same", "same", "different", "cant_tell"]), ("bob", ["same", "different", "different", "skip"]),
                ("carol", ["same", "same", "different", "same"])):
    for k, d in enumerate(pdec):
        SCRIPT.append((u, "pair", "P%03d" % k, d, {}))
    SCRIPT.append((u, "label", "img01", "correct", {"face_id": "img01_0"}))
    SCRIPT.append((u, "label", "img02", "wrong", {"face_id": "img02_0", "corrected_name": "Ann Example"}))
    SCRIPT.append((u, "label", "img03", "wrong" if u != "carol" else "correct", {"face_id": "img03_0", "corrected_name": "Bo Test"} if u != "carol" else {"face_id": "img03_0"}))
    SCRIPT.append((u, "dup", "D000", "same_exposure", {}))
    SCRIPT.append((u, "dup", "D001", "different" if u == "alice" else "same_sitting", {"note": 'quote " , comma\nnewline'}))
    SCRIPT.append((u, "alias", "A000", "same", {}))
    SCRIPT.append((u, "alias", "A001", "unsure" if u == "bob" else "different", {}))


class TestExportParity(ServerCase):
    def setUp(self):
        super().setUp()
        self.add_user("carol", "reviewer")
        self.clients = {u: self.client_for(u) for u in ("alice", "bob", "carol")}

    def run_script(self):
        saved = []
        for u, task, item, dec, kw in SCRIPT:
            self.clock.advance(1)
            r = self.decide(self.clients[u], task, item, dec, client_ts="2026-02-01T00:00:00Z", **kw)
            self.assertEqual(r.status_code, 200, r.text)
            saved.append((u, task, item, dec, kw, r.json()["updated_at"]))
        # details opened by bob on P002 (answer set aside), comment and flag by alice
        self.clients["bob"].get("/api/tasks/pair/items/P002?details=1")
        self.comment_ts = self.clients["alice"].put("/api/comments/img05", json={"comment": "nice photo", "flag": True, "flag_note": "box off", "flag_extra": "bad_box"},
                                  headers=self.clients["alice"].h).json()["updated_at"]
        return saved

    def offline_files(self, saved, out):
        """What each reviewer's page would have exported, built independently of review_server.export."""
        d = self.data
        by_user = {}
        for u, task, item, dec, kw, ts in saved:
            ra = rb = extra = ""
            if task == "pair":
                p = next(x for x in d["pairs"] if x["id"] == item)
                ra, rb = p["fa"], p["fb"]
            elif task == "label":
                x = next(x for x in d["labels"] if x["id"] == item)
                ra, rb, extra = x["id"], x["key"], x["kind"]
            elif task == "dup":
                x = next(x for x in d["dups"] if x["id"] == item)
                ra, rb, extra = x["a"], x["b"], x["src"]
            elif task == "alias":
                x = next(x for x in d["aliases"] if x["id"] == item)
                ra, rb = x["a"], x["b"]
            r = rec(u, task, item, dec, ts=ts, ref_a=ra, ref_b=rb, extra=extra, package_id=d["package_id"],
                    details_used="1" if (u, task, item) == ("bob", "pair", "P002") else "0", **{k: v for k, v in kw.items()})
            by_user.setdefault(u, []).append(r)
        alice_ts = self.comment_ts
        by_user["alice"].append(rec("alice", "comment", "img05", "comment", ts=alice_ts, note="nice photo", ref_a="img05", package_id=d["package_id"]))
        by_user["alice"].append(rec("alice", "flag", "img05", "flag", ts=alice_ts, note="box off", extra="bad_box", ref_a="img05", package_id=d["package_id"]))
        out.mkdir(parents=True)
        for u, recs in by_user.items():
            (write_csv_export if u != "bob" else write_json_export)(out / ("%s.%s" % (u, "csv" if u != "bob" else "json")), recs)

    def test_export_rows_and_merge_parity(self):
        saved = self.run_script()
        adm = self.client_for("admin1")
        r = adm.get("/api/admin/export.csv")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.headers["content-type"].startswith("text/csv"))
        self.assertIn("attachment", r.headers["content-disposition"])
        text = r.text
        self.assertEqual(text.split("\n", 1)[0], ",".join(RM.COLUMNS))
        srv_dir = self.tmp / "srv_export"
        srv_dir.mkdir()
        (srv_dir / "server.csv").write_text(text, newline="")
        # details flag survived into the export for bob P002 only
        rows = read(srv_dir / "server.csv")
        self.assertEqual({(x["reviewer"], x["item_id"]) for x in rows if x["details_used"] == "1" and x["task"] == "pair"}, {("bob", "P002")})
        self.assertTrue(all(x["package_id"] == self.data["package_id"] for x in rows))
        self.assertEqual(sum(1 for x in rows if x["task"] in ("comment", "flag")), 2)
        off_dir = self.tmp / "off_export"
        self.offline_files(saved, off_dir)

        merge = load_script("merge_reviews")
        outs = {}
        for name, d in (("srv", srv_dir), ("off", off_dir)):
            outs[name] = self.tmp / ("merged_" + name)
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                rep = merge.main(["--in-dir", str(d), "--out-dir", str(outs[name])])
            self.assertEqual(rep["skipped_files"], [])
            self.assertEqual(sorted(rep["reviewers"]), ["alice", "bob", "carol"])
        for f in ("review_consensus.csv", "review_agreement.csv", "verified_identities.csv", "person_aliases_confirmed.csv",
                  "same_photo_confirmed.csv", "review_notes.csv"):
            a, b = read(outs["srv"] / f), read(outs["off"] / f)
            self.assertEqual(a, b, f)
        da = [{k: v for k, v in r.items() if k not in ("source_file",)} for r in read(outs["srv"] / "review_decisions.csv")]
        db_ = [{k: v for k, v in r.items() if k not in ("source_file",)} for r in read(outs["off"] / "review_decisions.csv")]
        self.assertEqual(da, db_)
        # the analysis is not vacuous
        cons = {(r["task"], r["item_id"]): r for r in read(outs["srv"] / "review_consensus.csv")}
        self.assertEqual(cons[("pair", "P000")]["status"], "consensus")
        self.assertEqual(cons[("pair", "P001")]["status"], "conflict")
        self.assertEqual(cons[("dup", "D001")]["status"], "conflict")
        self.assertEqual(cons[("pair", "P002")]["n_details_excluded"], "1")
        ver = read(outs["srv"] / "verified_identities.csv")
        self.assertEqual([(v["face_id"], v["person_key"]) for v in ver], [("img01_0", "name surname1"), ("img02_0", "ann example")])
        self.assertEqual(len(read(outs["srv"] / "person_aliases_confirmed.csv")), 1)
        self.assertGreaterEqual(len(read(outs["srv"] / "review_agreement.csv")), 3)
        # live agreement endpoint equals the offline function
        ag = adm.get("/api/admin/agreement").json()
        recs, _ = RM.read_exports(off_dir)[0], None
        recs, _ = RM.dedupe_latest(recs)
        self.assertEqual(ag["agreement"], RM.agreement(recs))
        self.assertEqual(ag["status_counts"]["pair"], {"consensus": 2, "conflict": 2})

    def test_cli_export_feeds_merge_unchanged(self):
        self.run_script()
        env = dict(os.environ, REVIEW_DATA_DIR=str(self.settings.data_dir), PYTHONPATH=str(ROOT))
        out = self.tmp / "cli_export"
        r = subprocess.run([sys.executable, "-m", "review_server", "export", "--out-dir", str(out)], env=env, capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        files = list(out.glob("*.csv"))
        self.assertEqual(len(files), 1)
        r = subprocess.run([sys.executable, str(script_path("merge_reviews.py")), "--in-dir", str(out), "--out-dir", str(self.tmp / "m")],
                           capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("reviewers: 3", r.stdout)

    def test_export_is_latest_record_only_and_excludes_undone(self):
        a = self.clients["alice"]
        self.decide(a, "pair", "P001", "same")
        self.decide(a, "pair", "P001", "different")
        self.decide(a, "pair", "P002", "same")
        a.delete("/api/decisions/pair/P002", headers=a.h)
        adm = self.client_for("admin1")
        rows = list(csv.DictReader(io.StringIO(adm.get("/api/admin/export.csv").text)))
        self.assertEqual([(r["item_id"], r["decision"]) for r in rows], [("P001", "different")])


if __name__ == "__main__":
    unittest.main()
