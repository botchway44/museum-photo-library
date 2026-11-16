"""Second security pass over the face-labelling code (annotate_store, routes_annotate, policy_page): numeric and string limits,
SQL injection attempts, hostile policy text, per-user write rate limits, and the unlock flow (race, replay, two tabs)."""
import json
import threading
import unittest
from html.parser import HTMLParser

from review_server import policy_page
from annotate_helpers import AnnotateCase, DEFAULT_FACES
from server_helpers import ServerCase

SQLI = ["' OR 1=1 --", "x'; DROP TABLE annotations; --", "\" OR \"\"=\"", "%", "_", "\\", "ann00' UNION SELECT password_hash FROM users --"]


class TestPayloadLimits(AnnotateCase):
    def raw(self, c, iid, faces_json, mode="assisted", extra=""):
        body = '{"mode":"%s","base_updated_at":"","image_decision":"","skip_reason":""%s,"faces":%s}' % (mode, extra, faces_json)
        return c.put("/api/annotate/images/" + iid, content=body, headers=dict(c.h, **{"Content-Type": "application/json"}))

    def face(self, iid, x="10", y="10", w="20", h="20", **kw):
        d = {"face_id": iid + "_m1", "source": "manual", "model_face_id": "", "status": "accepted"}
        d.update(kw)
        return "{" + ",".join('"%s":%s' % (k, json.dumps(v)) for k, v in d.items()) + ',"x":%s,"y":%s,"w":%s,"h":%s}' % (x, y, w, h)

    def test_non_finite_and_absurd_numbers_are_422_never_500(self):
        a = self.client_for("alice")
        iid = self.plain[0]
        for name, nums in {
            "NaN": dict(x="NaN"), "Infinity": dict(w="Infinity"), "-Infinity": dict(y="-Infinity"),
            "400-digit integer": dict(x="1" + "0" * 400), "negative 400-digit integer": dict(h="-1" + "0" * 400),
            "1e308": dict(w="1e308"), "1e400 (parses to inf)": dict(w="1e400"), "just over the pydantic bound": dict(x="10000001"),
            "negative x": dict(x="-0.5"), "negative y": dict(y="-3"), "zero width": dict(w="0"), "below minimum size": dict(w="1.99"),
            "outside right edge": dict(x="390", w="20"), "outside bottom edge": dict(y="290", h="20"), "string number": dict(x='"10"'),
            "boolean": dict(x="true"), "null": dict(x="null"), "array": dict(x="[10]"), "object": dict(x="{}"),
        }.items():
            r = self.raw(a, iid, "[" + self.face(iid, **nums) + "]")
            self.assertEqual(r.status_code, 422, (name, r.status_code, r.text[:200]))
        # the boundaries themselves are fine
        for k, nums in enumerate((dict(x="0", y="0", w="2", h="2"), dict(x="380", y="280", w="20", h="20"), dict(x="1e1", y="1.005", w="20.0", h="20"))):
            iid = self.plain[k]  # one image each: a second save of the same image would need the first one's updated_at
            r = self.raw(a, iid, "[" + self.face(iid, **nums) + "]")
            self.assertEqual(r.status_code, 200, (nums, r.text))

    def test_nothing_hostile_was_stored(self):
        a = self.client_for("alice")
        iid = self.plain[0]
        self.raw(a, iid, "[" + self.face(iid, x="NaN") + "]")
        self.raw(a, iid, "[" + self.face(iid, x="1" + "0" * 400) + "]")
        c = self.conn()
        try:
            for t in ("annotations", "annotation_faces", "annotation_log"):
                self.assertEqual(c.execute("SELECT COUNT(*) FROM " + t).fetchone()[0], 0, t)
        finally:
            c.close()

    def test_string_lengths_and_characters(self):
        a = self.client_for("alice")
        iid = self.plain[0]
        cases = {
            "name 201": dict(person_name="n" * 201), "evidence 2001": dict(evidence="e" * 2001), "face id 81": dict(face_id="f" * 81),
            "model id 81": dict(model_face_id="m" * 81), "certainty 21": dict(certainty="c" * 21), "NUL in name": dict(person_name="a\u0000b"),
            "newline in name": dict(person_name="a\nb"), "bell in evidence": dict(evidence="a\u0007b"), "DEL in name": dict(person_name="a\u007fb"),
            "slash in face id": dict(face_id=iid + "_m1/../x"), "unknown certainty": dict(certainty="sure"),
        }
        for name, kw in cases.items():
            r = self.put(a, iid, "assisted", [self.manual(iid, 1, [10, 10, 20, 20], **kw)])
            self.assertEqual(r.status_code, 422, (name, r.status_code, r.text[:160]))
        body = dict(mode="assisted", faces=[])
        for name, extra in {"reason 31": dict(skip_reason="r" * 31), "base 41": dict(base_updated_at="b" * 41), "unknown key": dict(admin=True),
                            "decision": dict(image_decision="DONE"), "mode": dict(mode="Assisted"), "faces null": dict(faces=None), "faces string": dict(faces="x"),
                            "face not an object": dict(faces=[1])}.items():
            r = a.put("/api/annotate/images/" + iid, json=dict(body, **extra), headers=a.h)
            self.assertEqual(r.status_code, 422, (name, r.status_code))
        # long but legal text is kept verbatim, including unicode and tabs/newlines in the evidence
        ok = self.manual(iid, 1, [10, 10, 20, 20], person_name="Zoë é 中" + "n" * 190, evidence="line1\n\ttabbed\r\n" + "e" * 1980)
        r = self.put(a, iid, "assisted", [ok])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["record"]["faces"][2]["evidence"], ok["evidence"])

    def test_face_count_limits(self):
        a = self.client_for("alice")
        iid = self.plain[0]
        for n, code in ((120, 200), (121, 422), (500, 413 if False else None)):
            faces = [self.manual(iid, k, [1 + k, 1, 20, 20]) for k in range(1, n + 1)]
            r = self.put(a, iid, "assisted", faces)
            if code:
                self.assertEqual(r.status_code, code, (n, r.status_code))
            else:
                self.assertIn(r.status_code, (413, 422))  # over the 64 KiB body limit or the face limit, whichever comes first

    def test_sql_injection_strings_are_data(self):
        a, adm = self.client_for("alice"), self.client_for("admin1")
        for p in SQLI:
            for path in ("/api/annotate/images/" + p, "/api/annotate/images/%s?mode=%s" % (self.plain[0], p), "/api/browse/images?q=" + p,
                         "/api/browse/images?cat=" + p, "/api/browse/images/" + p, "/media/display/" + p):
                r = a.get(path)
                self.assertIn(r.status_code, (200, 404, 422), (path, r.status_code))
            r = adm.get("/api/admin/annotate/export.csv", params={"user": p, "mode": "blind"})
            self.assertIn(r.status_code, (404, 422), (p, r.status_code))
            r = adm.get("/api/admin/annotate/export.csv", params={"user": "alice", "mode": "blind", "package_id": p})
            self.assertIn(r.status_code, (404, 422), (p, r.status_code))
            r = a.put("/api/annotate/images/" + self.plain[0], json=dict(mode="assisted", base_updated_at=p, faces=[self.manual(self.plain[0], 1, [10, 10, 20, 20], person_name=p, evidence=p)]), headers=a.h)
            self.assertIn(r.status_code, (200, 409, 422), (p, r.status_code))
        c = self.conn()
        try:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM users").fetchone()[0], 3)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM annotate_images").fetchone()[0], 6)
            names = [r[0] for r in c.execute("SELECT person_name FROM annotation_faces")]
        finally:
            c.close()
        self.assertTrue(set(names) <= set(SQLI))  # stored as plain text if at all

    def test_every_annotate_query_is_parameterised(self):
        import re
        from pathlib import Path
        for f in ("annotate_store.py", "routes_annotate.py", "routes_data.py", "repo.py", "routes_admin.py", "retention.py"):
            src = (Path(__file__).resolve().parent.parent / "review_server" / f).read_text()
            for m in re.finditer(r'(?:execute|executemany)\(\s*(f"|f\'|"[^"\n]*"\s*%|\'[^\'\n]*\'\s*%|"[^"\n]*"\s*\.format)', src):
                self.fail("%s: SQL built by string formatting near %r" % (f, src[m.start():m.start() + 80]))


class TestPolicyPage(AnnotateCase):
    HOSTILE = "\n".join([
        "# <script>alert(1)</script> Title", "", "## \"><img src=x onerror=alert(2)>", "",
        "A paragraph with <b>tags</b>, [a link](javascript:alert(3)), ![img](http://evil.example/x.png), &amp; &lt;, 'quotes' \"dq\" and `<code>` **<i>bold</i>**.", "",
        "| <th onclick=alert(4)> | `<x>` |", "|---|---|", "| javascript:alert(5) | <iframe src=//evil.example> |", "",
        "1. <svg onload=alert(6)>", "- </li></ul><script>alert(7)</script>", "",
        "**unclosed `code and <u>tags", "</main></body><script src=//evil.example/x.js></script>", "\x01"[:0] + " <script>alert(8)</script>",
    ])
    ALLOWED = {"html": {"lang"}, "head": set(), "meta": {"charset", "name", "content"}, "title": set(), "link": {"rel", "href"}, "body": set(),
               "div": {"id", "role", "class"}, "header": {"class"}, "h1": set(), "h2": set(), "h3": set(), "h4": set(), "a": {"class", "href"}, "main": {"class"},
               "p": {"class"}, "code": set(), "strong": set(), "table": set(), "thead": set(), "tbody": set(), "tr": set(), "th": {"scope"}, "td": set(),
               "ol": set(), "ul": set(), "li": set()}

    class Collect(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.tags, self.bad, self.text = [], [], []

        def handle_starttag(self, tag, attrs):
            self.tags.append((tag, dict(attrs)))

        def handle_data(self, data):
            self.text.append(data)

    def parse(self, html):
        p = self.Collect()
        p.feed(html)
        return p

    def test_hostile_markdown_renders_as_text_with_an_allow_list_of_tags_and_attributes(self):
        html = policy_page.render_page(self.HOSTILE, "a" * 64)
        p = self.parse(html)
        for tag, attrs in p.tags:
            self.assertIn(tag, self.ALLOWED, "tag %s is not allowed" % tag)
            self.assertLessEqual(set(attrs), self.ALLOWED[tag], (tag, attrs))
            for k, v in attrs.items():
                if k == "href":
                    self.assertTrue(v.startswith("/"), (tag, v))
                self.assertFalse(k.startswith("on"), (tag, k))
        self.assertEqual([t for t, _ in p.tags if t in ("script", "img", "iframe", "svg", "style", "object", "embed", "form", "input")], [])
        # the hostile markup is visible as TEXT
        text = "".join(p.text)
        for needle in ("<script>alert(1)</script>", "<img src=x onerror=alert(2)>", "[a link](javascript:alert(3))", "<iframe src=//evil.example>", "<svg onload=alert(6)>"):
            self.assertIn(needle, text)
        self.assertNotIn("<script", html.replace("&lt;script", ""))
        self.assertNotIn("onerror=alert(2)>", html.replace("onerror=alert(2)&gt;", ""))

    def test_inline_rendering_escapes_before_adding_its_own_tags(self):
        self.assertEqual(policy_page._inline("a <b>x</b> & `c<d>` **e**"), "a &lt;b&gt;x&lt;/b&gt; &amp; <code>c&lt;d&gt;</code> <strong>e</strong>")
        self.assertNotIn("<", policy_page._inline("<<<<>>>>").replace("&lt;", ""))
        self.assertEqual(policy_page._inline('"\'`'), "&quot;&#x27;`")

    def test_hostile_policy_survives_import_and_is_served_safely(self):
        from annotate_helpers import annotate_images, build_section, make_annotate_package
        from review_server import packages
        import hashlib
        d = self.tmp / "hostile_pkg"
        images = annotate_images(2, 2)
        make_annotate_package(d, images, package_id="hostile123456", section_mutator=lambda s: s.update(policy={"text": self.HOSTILE, "sha256": hashlib.sha256(self.HOSTILE.encode("utf-8")).hexdigest(),
                                                                                                         "line": "<script>alert(9)</script>"}))
        packages.import_package(self.settings, d, "t", force=True)
        a = self.client_for("alice")
        r = a.get("/api/annotate/policy.json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["content-type"], "application/json")
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        self.assertEqual(r.headers["cache-control"], "no-store")
        j = r.json()
        # structured data only: the hostile text is in string fields, never as a tag, an attribute or an HTML entity
        texts = []
        for b in j["blocks"]:
            self.assertIn(b["type"], ("h", "p", "ul", "ol", "table"))
            rs = b.get("runs") or [x for it in b.get("items", []) for x in it] + [x for c in b.get("head", []) for x in c] + [x for row in b.get("rows", []) for c in row for x in c]
            for x in rs:
                self.assertLessEqual(set(x), {"t", "b", "c"})
                texts.append(x["t"])
        text = " ".join(texts)
        for needle in ("<script>alert(1)</script>", "<img src=x onerror=alert(2)>", "[a link](javascript:alert(3))", "<iframe src=//evil.example>", "<svg onload=alert(6)>"):
            self.assertIn(needle, text)
        self.assertIn("&amp; &lt;", text)  # the source's own entities are text too: nothing is escaped or decoded on the way
        self.assertEqual(a.get("/api/annotate/policy", follow_redirects=False).headers["location"], "/app/policy")
        lst = a.get("/api/annotate/images").json()
        self.assertEqual(lst["policy"]["line"], "<script>alert(9)</script>")  # JSON field: the page puts it in with textContent (see annotate.js, test_web_annotate_static)


class TestWriteRateLimit(AnnotateCase):
    def setUp(self):
        super().setUp()
        self.settings.write_limit_per_min = 5
        self.settings.write_limit_per_hour = 8
        self.alice, self.bob = self.client_for("alice"), self.client_for("bob")

    def log_rows(self):
        c = self.conn()
        try:
            return c.execute("SELECT COUNT(*) FROM annotation_log").fetchone()[0]
        finally:
            c.close()

    def save(self, c, k):
        iid = self.plain[0]
        return self.put(c, iid, "assisted", [self.manual(iid, 1, [10 + k, 10, 20, 20])], base=getattr(c, "_base", ""))

    def test_a_flood_of_saves_stops_at_the_limit_and_the_log_stops_growing(self):
        codes = []
        base = ""
        for k in range(30):
            r = self.put(self.alice, self.plain[0], "assisted", [self.manual(self.plain[0], 1, [10 + k, 10, 20, 20])], base=base)
            codes.append(r.status_code)
            if r.status_code == 200:
                base = r.json()["record"]["updated_at"]
            else:
                self.assertEqual(r.status_code, 429)
                self.assertEqual(r.json()["error"]["code"], "rate_limited")
                self.assertGreaterEqual(int(r.headers["retry-after"]), 1)
        self.assertEqual(codes.count(200), 5)
        self.assertEqual(self.log_rows(), 5)
        # another user is unaffected, reads are never limited
        self.assertEqual(self.save(self.bob, 0).status_code, 200)
        for _ in range(20):
            self.assertEqual(self.alice.get("/api/annotate/images").status_code, 200)
        # after the minute the user can save again, but the hourly cap (8) then applies
        self.clock.advance(61)
        ok = 0
        for k in range(10):
            r = self.put(self.alice, self.plain[0], "assisted", [self.manual(self.plain[0], 1, [50 + k, 10, 20, 20])], base=base)
            if r.status_code == 200:
                ok += 1
                base = r.json()["record"]["updated_at"]
        self.assertEqual(ok, 3)  # 8 per hour - 5 already used
        self.clock.advance(3600)
        self.assertEqual(self.put(self.alice, self.plain[0], "assisted", [], base=base).status_code, 200)

    def test_the_limit_covers_every_state_changing_route(self):
        a = self.alice
        n = 0
        while True:
            r = a.put("/api/comments/img01", json={"comment": "c%d" % n}, headers=a.h)
            if r.status_code == 429:
                break
            n += 1
            self.assertLess(n, 20)
        self.assertEqual(n, 5)
        for r in (a.put("/api/decisions/pair/P001", json={"decision": "same"}, headers=a.h), a.delete("/api/decisions/pair/P001", headers=a.h),
                  a.post("/api/annotate/images/%s/unlock" % self.blind[0], json={}, headers=a.h)):
            self.assertEqual(r.status_code, 429)
        c = self.conn()
        rows = c.execute("SELECT COUNT(*) FROM decision_log").fetchone()[0]
        c.close()
        self.assertEqual(rows, 10)  # five comment saves, two log rows each; nothing more was written

    def test_refused_and_unauthenticated_requests_do_not_use_the_quota(self):
        a = self.alice
        for _ in range(20):
            self.assertEqual(self.new_client().put("/api/comments/img01", json={"comment": "x"}).status_code, 401)
            self.assertEqual(a.put("/api/comments/img01", json={"comment": "x"}).status_code, 403)  # no CSRF header
        for _ in range(5):
            self.assertEqual(a.put("/api/comments/img01", json={"comment": "x"}, headers=a.h).status_code, 200)

    def test_byte_budget_stops_maximum_size_bodies(self):
        self.settings.write_limit_per_min = 1000
        self.settings.write_limit_per_hour = 1000
        self.settings.write_bytes_per_hour = 200 * 1024
        a = self.alice
        big = [self.manual(self.plain[0], 1, [10, 10, 20, 20], evidence="e" * 2000)] * 1
        sent = 0
        for k in range(30):
            body = dict(mode="assisted", base_updated_at="", faces=big, image_decision="", skip_reason="")
            pad = json.dumps(body).encode()
            r = a.put("/api/annotate/images/" + self.plain[0], content=pad + b" " * (60000 - len(pad)), headers=dict(a.h, **{"Content-Type": "application/json"}))
            if r.status_code == 429:
                break
            sent += 1
        self.assertEqual(sent, 3)  # 3 x 60 kB fit into 200 kB


class TestUnlockFlow(AnnotateCase):
    def setUp(self):
        super().setUp()
        self.a = self.client_for("alice")
        self.iid = self.blind[0]

    def done_blind(self, c, iid=None, faces=None, base=""):
        iid = iid or self.iid
        r = self.put(c, iid, "blind", faces if faces is not None else [self.manual(iid, 1, [10, 10, 40, 40])], "done", base=base)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["record"]["updated_at"]

    def unlock(self, c, iid=None):
        return c.post("/api/annotate/images/%s/unlock" % (iid or self.iid), json={}, headers=c.h)

    def counts(self):
        c = self.conn()
        try:
            return (c.execute("SELECT COUNT(*) FROM annotate_unlocks").fetchone()[0], c.execute("SELECT COUNT(*) FROM annotation_log WHERE action='unlock'").fetchone()[0],
                    c.execute("SELECT COUNT(*) FROM audit_log WHERE action='annotate_unlock'").fetchone()[0])
        finally:
            c.close()

    def test_unlock_then_immediately_saving_blind_data_is_refused_and_changes_nothing(self):
        ts = self.done_blind(self.a)
        self.assertEqual(self.unlock(self.a).json(), {"unlocked": True, "created": True})
        r = self.put(self.a, self.iid, "blind", [self.manual(self.iid, 1, [100, 100, 40, 40])], "done", base=ts)
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "blind_frozen"))
        r = self.put(self.a, self.iid, "blind", [], "", base=ts)  # also "re-open" is a blind write
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "blind_frozen"))
        rec = self.a.get("/api/annotate/images/%s?mode=blind" % self.iid).json()["record"]
        self.assertEqual((rec["updated_at"], rec["faces"][0]["x"]), (ts, 10.0))
        self.assertEqual(self.put(self.a, self.iid, "assisted", [self.model(self.iid, 0), self.model(self.iid, 1)], "done").status_code, 200)  # assisted data is fine

    def test_replaying_the_unlock_is_harmless(self):
        self.done_blind(self.a)
        first = self.unlock(self.a)
        for _ in range(5):
            r = self.unlock(self.a)
            self.assertEqual((r.status_code, r.json()), (200, {"unlocked": True, "created": False}))
        self.assertEqual(first.json()["created"], True)
        self.assertEqual(self.counts(), (1, 1, 1))

    def test_unlock_needs_this_users_own_done_blind_record(self):
        b = self.client_for("bob")
        self.done_blind(self.a)
        r = self.unlock(b)
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "blind_not_done"))  # alice's work does not unlock bob's view
        self.assertEqual(self.put(b, self.iid, "assisted", []).status_code, 403)
        self.assertEqual(b.get("/api/annotate/images/%s?mode=assisted" % self.iid).status_code, 403)
        self.assertEqual(self.unlock(self.a, self.plain[0]).status_code, 422)  # not a blind image
        self.assertEqual(self.unlock(self.a, "nope").status_code, 404)
        self.assertEqual(self.counts()[0], 0)

    def test_reopened_or_skipped_blind_record_does_not_unlock(self):
        ts = self.done_blind(self.a)
        r = self.put(self.a, self.iid, "blind", [self.manual(self.iid, 1, [10, 10, 40, 40])], "", base=ts)  # re-open
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.unlock(self.a).status_code, 409)
        r2 = self.put(self.a, self.iid, "blind", [], "skip", "hard", base=r.json()["record"]["updated_at"])
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(self.unlock(self.a).status_code, 409)

    def test_two_tabs_of_the_same_user(self):
        tab1, tab2 = self.client_for("alice"), self.client_for("alice")
        ts = self.done_blind(tab1)
        self.assertEqual(tab2.get("/api/annotate/images/%s" % self.iid).json()["unlocked"], False)  # tab 2 loaded before the unlock
        self.assertEqual(self.unlock(tab1).status_code, 200)
        # tab 2 still believes the image is blind and unlocked=false: its blind autosave is refused
        r = self.put(tab2, self.iid, "blind", [self.manual(self.iid, 1, [11, 11, 40, 40])], "done", base=ts)
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "blind_frozen"))
        # its own unlock click is a harmless replay; afterwards it sees the boxes
        self.assertEqual(self.unlock(tab2).json(), {"unlocked": True, "created": False})
        j = tab2.get("/api/annotate/images/%s?mode=assisted" % self.iid).json()
        self.assertEqual([f["id"] for f in j["image"]["faces"]], [self.iid + "_0", self.iid + "_1"])
        # both tabs editing the assisted pass: the second one gets the usual optimistic conflict, not a lost update
        r1 = self.put(tab1, self.iid, "assisted", [self.model(self.iid, 0), self.model(self.iid, 1, "rejected")])
        self.assertEqual(r1.status_code, 200)
        r2 = self.put(tab2, self.iid, "assisted", [self.model(self.iid, 0, "rejected"), self.model(self.iid, 1)])
        self.assertEqual((r2.status_code, r2.json()["error"]["code"]), (409, "conflict"))
        self.assertEqual(self.counts(), (1, 1, 1))

    def test_unlock_races_with_blind_saves_the_frozen_record_is_the_one_the_unlock_saw(self):
        names = ["racer%d" % i for i in range(8)]
        for n in names:
            self.add_user(n)
        clients = {n: self.client_for(n) for n in names}
        stamps = {n: self.done_blind(clients[n]) for n in names}
        results = {}

        def saver(n):
            results[n, "save"] = self.put(clients[n], self.iid, "blind", [self.manual(self.iid, 1, [200, 150, 60, 60])], "done", base=stamps[n]).status_code

        def unlocker(n):
            results[n, "unlock"] = self.unlock(clients[n]).status_code
        threads = []
        for n in names:
            threads += [threading.Thread(target=saver, args=(n,)), threading.Thread(target=unlocker, args=(n,))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        c = self.conn()
        try:
            for n in names:
                uid = self.users[n]
                self.assertEqual(results[n, "unlock"], 200, results)
                self.assertIn(results[n, "save"], (200, 409), results)
                log = json.loads(c.execute("SELECT state_json FROM annotation_log WHERE user_id=? AND action='unlock'", (uid,)).fetchone()[0])
                rec = c.execute("SELECT updated_at, image_decision FROM annotations WHERE user_id=? AND image_id=? AND mode='blind'", (uid, self.iid)).fetchone()
                self.assertEqual(rec["updated_at"], log["blind_updated_at"], (n, results))  # nothing was written to the blind record after the unlock
                self.assertEqual(rec["image_decision"], "done")
                x = c.execute("SELECT x FROM annotation_faces WHERE user_id=? AND image_id=? AND mode='blind'", (uid, self.iid)).fetchone()[0]
                self.assertEqual(x, 200.0 if results[n, "save"] == 200 else 10.0)  # the save either happened before the unlock (and was frozen) or not at all
        finally:
            c.close()


class TestAuthzOfAnnotateRoutes(AnnotateCase):
    """Complements the authz matrix (tests/test_server_api.py, which covers every route): the data-level checks."""

    def test_annotate_and_admin_annotate_routes_by_role(self):
        a, adm, anon = self.client_for("alice"), self.client_for("admin1"), self.new_client()
        reviewer_ok = [("GET", "/api/annotate/images"), ("GET", "/api/annotate/images/" + self.plain[0]), ("GET", "/api/annotate/policy.json"), ("GET", "/media/display/" + self.plain[0])]
        admin_only = [("GET", "/api/admin/annotate/progress"), ("GET", "/api/admin/annotate/export.csv?user=alice&mode=blind"), ("GET", "/api/admin/annotate/export-combined.csv")]
        for m, p in reviewer_ok:
            self.assertEqual(anon.request(m, p).status_code, 401, p)
            self.assertEqual(a.request(m, p).status_code, 200, p)
        for m, p in admin_only:
            self.assertEqual(anon.request(m, p).status_code, 401, p)
            self.assertEqual(a.request(m, p).status_code, 403, p)
            self.assertEqual(adm.request(m, p).status_code, 200, p)
        # a reviewer who still has to change the password reaches nothing
        self.add_user("fresh", must_change=True)
        f = self.new_client()
        r = f.post("/api/login", json={"username": "fresh", "password": "correct horse battery"})
        self.assertEqual(r.status_code, 200)
        for m, p in reviewer_ok:
            rr = f.request(m, p)
            self.assertEqual((rr.status_code, rr.json()["error"]["code"]), (403, "password_change_required"), p)
        # a disabled user's session stops working at once
        c = self.client_for("bob")
        adm.post("/api/admin/users/%d/disable" % self.users["bob"], json={}, headers=adm.h)
        self.assertEqual(c.get("/api/annotate/images").status_code, 401)


if __name__ == "__main__":
    unittest.main()
