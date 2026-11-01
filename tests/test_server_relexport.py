"""Admin export of the relationships that reviewers entered (GET /api/admin/relationships.csv): admins only, Excel-safe, one row per entry with the
relationship's status and counts, never a name that exists only on blind photographs, audited. Synthetic data only."""
import csv
import io

from explore_helpers import CANARY_ALBUM, CANARY_FILE, CANARY_LEAD
from test_server_tree import TreeCase, rel
from cv_experiments import csvsafe

URL = "/api/admin/relationships.csv"
COLS = ["person_a", "person_b", "kind", "status", "agree", "disagree", "stance", "entered_by", "created_at", "note"]


def parse(text):
    lines = text.split("\n")
    assert lines[0] == csvsafe.MARKER, lines[0]
    rows = list(csv.reader(io.StringIO("\n".join(lines[1:]))))
    return rows[0], [dict(zip(rows[0], r)) for r in rows[1:] if r]


class TestRelationshipExport(TreeCase):
    def test_only_admins_and_anonymous_is_refused(self):
        self.assertEqual(self.new_client().get(URL).status_code, 401)
        self.assertEqual(self.client_for("alice").get(URL).status_code, 403)
        self.add_user("newadmin", "admin", must_change=True)
        self.assertEqual(self.client_for("newadmin").get(URL).status_code, 403)
        r = self.client_for("admin1").get(URL)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.headers["content-type"].startswith("text/csv"))
        self.assertIn("attachment", r.headers["content-disposition"])
        self.assertIn("excel-safe", r.headers["content-disposition"])
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertEqual(self.client_for("admin1").post(URL, headers=self.client_for("admin1").h).status_code, 405)

    def test_empty_export_is_just_the_header(self):
        header, rows = parse(self.client_for("admin1").get(URL).text)
        self.assertEqual((header, rows), (COLS, []))

    def test_rows_status_counts_username_time_and_note(self):
        a, b, c = self.client_for("alice"), self.client_for("bob"), self.client_for("carol")
        rel(a, "Ada Lovelace", "parent", "Grace Hopper", note="seen in the album")
        self.clock.advance(5)
        rel(b, "Ada Lovelace", "parent", "Grace Hopper")
        rel(a, "Alan Turing", "spouse", "Mary Seacole")
        rel(b, "Grace Hopper", "child", "Zed Last")            # stored the other way round: Zed Last is the parent
        rel(c, "Mary Seacole", "spouse", "Alan Turing", note="maybe")
        text = self.client_for("admin1").get(URL).text
        header, rows = parse(text)
        self.assertEqual(header, COLS)
        self.assertEqual(len(rows), 5)
        conf = [r for r in rows if r["status"] == "confirmed" and r["kind"] == "parent"]
        self.assertEqual({(r["person_a"], r["person_b"], r["kind"]) for r in conf}, {("Ada Lovelace", "Grace Hopper", "parent")})
        self.assertEqual(sorted(r["entered_by"] for r in conf), ["alice", "bob"])
        for r in conf:
            self.assertEqual((r["agree"], r["disagree"], r["stance"]), ("2", "0", "agree"))
        self.assertEqual({r["note"] for r in conf}, {"seen in the album", ""})
        self.assertTrue(all(r["created_at"].endswith("Z") for r in rows))
        sp = [r for r in rows if r["kind"] == "spouse"]
        self.assertEqual(len(sp), 2)
        self.assertTrue(all(r["status"] == "confirmed" for r in sp), "two reviewers agree on the spouse link whichever way round")
        child = [r for r in rows if (r["person_a"], r["person_b"]) == ("Zed Last", "Grace Hopper")]
        self.assertEqual((len(child), child[0]["kind"], child[0]["status"], child[0]["agree"]), (1, "parent", "proposed", "1"))
        self.assertEqual(text, self.client_for("admin1").get(URL).text, "deterministic")

    def test_disagreement_is_exported_with_its_stance_and_rejected_status(self):
        a, b, c = self.client_for("alice"), self.client_for("bob"), self.client_for("carol")
        rel(a, "Ada Lovelace", "sibling", "Alan Turing")
        self.assertEqual(rel(b, "Ada Lovelace", "sibling", "Alan Turing", stance="disagree").status_code, 200)
        _, rows = parse(self.client_for("admin1").get(URL).text)
        self.assertEqual(sorted((r["entered_by"], r["stance"], r["status"], r["agree"], r["disagree"]) for r in rows),
                         [("alice", "agree", "proposed", "1", "1"), ("bob", "disagree", "proposed", "1", "1")])
        rel(c, "Ada Lovelace", "sibling", "Alan Turing", stance="disagree")
        al = self.client_for("alice")
        self.assertEqual(al.delete("/api/relationships/%d" % self.my_id("alice"), headers=al.h).status_code, 200)
        _, rows = parse(self.client_for("admin1").get(URL).text)
        self.assertEqual({r["status"] for r in rows}, {"rejected"})

    def my_id(self, user):
        c = self.conn()
        try:
            return c.execute("SELECT id FROM relationships WHERE entered_by=?", (self.users[user],)).fetchone()["id"]
        finally:
            c.close()

    def test_formula_injection_is_neutralised_in_every_cell(self):
        a = self.client_for("alice")
        for note in ("=HYPERLINK(\"http://x\",\"y\")", "+1+1", "-2+3", "@SUM(A1)", "'quoted", "\t=tab", "plain note"):
            r = rel(a, "Ada Lovelace", "sibling", "Alan Turing", note=note)
            self.assertEqual(r.status_code, 200)
        # one entry per reviewer and relationship: the last note wins. Use several relationships to cover every note
        notes = ["=HYPERLINK(\"http://x\",\"y\")", "+1+1", "-2+3", "@SUM(A1)", "'quoted", "=tab"]
        for k, n in enumerate(notes):
            other = ["Mary Seacole", "Zed Last", "Grace Hopper"][k % 3]
            kind = ["parent", "spouse", "sibling", "child"][k % 4]
            self.assertEqual(rel(a, "Ada Lovelace" if k < 3 else "Alan Turing", kind, other, note=n).status_code, 200, (kind, other))
        text = self.client_for("admin1").get(URL).text
        _, rows = parse(text)
        for r in rows:
            for k, v in r.items():
                self.assertNotIn(v[:1], ("=", "+", "-", "@", "\t", "\r", "\n"), (k, v))
        self.assertTrue(any(r["note"].startswith("'=HYPERLINK") for r in rows))
        self.assertTrue(any(r["note"].startswith("'+1+1") for r in rows))
        self.assertTrue(any(r["note"].startswith("''quoted") for r in rows), "a cell that starts with a quote gets one more, so one can be removed again")
        raw = [r for r in csv.reader(io.StringIO("\n".join(text.split("\n")[1:])))]
        self.assertFalse([c for row in raw for c in row if c[:1] in "=+-@\t"])

    def test_formula_looking_names_are_neutralised_too(self):
        from review_server import routes_tree
        rows = [{"person_a": "=cmd|' /C calc'!A0", "person_b": "+evil", "kind": "parent", "status": "proposed", "agree": 1, "disagree": 0, "stance": "agree",
                 "entered_by": "alice", "created_at": "2026-01-01T00:00:00.000Z", "note": "@x", "_id": 1}]
        text = routes_tree.relationships_csv(rows)
        _, out = parse(text)
        self.assertEqual((out[0]["person_a"][:2], out[0]["person_b"][:2], out[0]["note"][:2]), ("'=", "'+", "'@"))

    def test_blind_only_names_and_notes_never_appear(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        rel(a, "Ada Lovelace", "parent", "Grace Hopper", note="saw %s in the box" % CANARY_FILE)
        rel(b, "Ada Lovelace", "parent", "Grace Hopper", note="album %s" % CANARY_ALBUM)
        # a row that names a person who exists only on blind photographs, written behind the API's back, and a note that names the canary
        self.insert_row(self.users["alice"], "secret canary name", "ada lovelace", "parent", note="old row")
        self.insert_row(self.users["bob"], "ada lovelace", "secret canary name", "spouse")
        self.insert_row(self.users["bob"], "secret canary name", "grace hopper", "sibling", stance="agree")
        r = self.client_for("admin1").get(URL)
        for w in self.leak_words() + [CANARY_LEAD.lower()]:
            self.assertNotIn(w.lower(), r.text.lower(), w)
        _, rows = parse(r.text)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all("not available" in x["note"] for x in rows))

    def test_audit_line_holds_the_row_count_only(self):
        a, b = self.client_for("alice"), self.client_for("bob")
        rel(a, "Ada Lovelace", "parent", "Grace Hopper", note="private words here")
        rel(b, "Ada Lovelace", "parent", "Grace Hopper")
        self.client_for("admin1").get(URL)
        c = self.conn()
        try:
            rows = c.execute("SELECT actor, detail_json FROM audit_log WHERE action='relationships_export'").fetchall()
        finally:
            c.close()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["actor"], "admin1")
        import json
        self.assertEqual(json.loads(rows[0]["detail_json"]), {"package_id": self.summary["package_id"], "rows": 2})
        self.assertNotIn("private words", rows[0]["detail_json"])

    def test_no_package_is_404(self):
        c = self.conn()
        try:
            c.execute("UPDATE packages SET active=0")
        finally:
            c.close()
        self.assertEqual(self.client_for("admin1").get(URL).status_code, 404)
