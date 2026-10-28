"""Reviewer shares (shared core, then own order, items nobody answered first), the person's own measured pace and the team coverage.
Synthetic package only (tests/server_helpers.py)."""
import unittest

from review_server import routes_home, tasks
from server_helpers import ServerCase

ITEMS = [("I%03d" % k, None) for k in range(100)]


class TestReviewerOrder(unittest.TestCase):
    def test_is_a_permutation_and_deterministic(self):
        a = tasks.reviewer_order(ITEMS, "alice")
        self.assertEqual(sorted(a), sorted(i for i, _ in ITEMS))
        self.assertEqual(a, tasks.reviewer_order(list(reversed(ITEMS)), "  ALICE "))   # input order and name spelling do not matter

    def test_core_is_shared_in_the_same_order_then_reviewers_part(self):
        a, b = tasks.reviewer_order(ITEMS, "alice"), tasks.reviewer_order(ITEMS, "bob")
        self.assertEqual(tasks.core_size(100), 20)
        self.assertEqual(a[:20], b[:20])
        self.assertNotEqual(a[20:], b[20:])
        self.assertTrue(len(set(a[20:40]) & set(b[20:40])) < 20, "the items after the core differ between reviewers")
        # stopping anywhere after the core still leaves the 20 shared items answered by both
        self.assertEqual(len(set(a[:60]) & set(b[:60])) >= 20, True)

    def test_small_pools_keep_half_for_sharing_out(self):
        self.assertEqual([tasks.core_size(n) for n in (0, 1, 3, 12, 36, 40, 400)], [0, 1, 1, 6, 18, 20, 20])

    def test_items_nobody_else_answered_come_first_after_the_core(self):
        base = tasks.reviewer_order(ITEMS, "bob")
        core, rest = base[:20], base[20:]
        answered = {i: 1 for i in rest[:10]}          # somebody else answered the ten that bob would meet first
        q = tasks.reviewer_order(ITEMS, "bob", answered)
        self.assertEqual(q[:20], core)
        self.assertEqual(set(q[20:90]), set(rest) - set(answered))
        self.assertEqual(set(q[90:]), set(answered))
        # the order inside each group is still bob's own
        self.assertEqual(q[20:90], [i for i in rest if i not in answered])

    def test_answers_on_core_items_do_not_move_the_core(self):
        core = tasks.reviewer_order(ITEMS, "bob")[:20]
        self.assertEqual(tasks.reviewer_order(ITEMS, "bob", {i: 3 for i in core})[:20], core)

    def test_package_rank_decides_the_core_and_its_order(self):
        items = [("I%03d" % k, 99 - k) for k in range(100)]            # I099 is the most informative
        q = tasks.reviewer_order(items, "alice")
        self.assertEqual(q[:20], ["I%03d" % k for k in range(99, 79, -1)])
        self.assertEqual(q[:20], tasks.reviewer_order(items, "bob")[:20])
        self.assertNotEqual(q[20:], tasks.reviewer_order(items, "bob")[20:])


class TestQueuesOnTheServer(ServerCase):
    def setUp(self):
        super().setUp()
        self.alice, self.bob = self.client_for("alice"), self.client_for("bob")

    def q(self, c, task="pair"):
        return c.get("/api/tasks/%s/queue" % task).json()["item_ids"]

    def test_core_shared_and_up_next_is_the_first_unanswered_of_the_own_queue(self):
        qa, qb = self.q(self.alice), self.q(self.bob)
        n = tasks.core_size(len(qa))
        self.assertEqual(qa[:n], qb[:n])
        for k in (0, 1):
            self.decide(self.alice, "pair", qa[k], "same")
        self.assertEqual(self.alice.get("/api/overview").json()["tasks"]["pair"]["next_item_id"], self.q(self.alice)[2])

    def test_later_reviewer_is_sent_to_items_nobody_answered(self):
        qa = self.q(self.alice)
        n = tasks.core_size(len(qa))
        first_rest = [i for i in self.q(self.bob)[n:]][:3]
        for i in first_rest:                      # alice answers exactly what bob would have met first after the core
            self.decide(self.alice, "pair", i, "same")
        qb = self.q(self.bob)
        self.assertEqual(qb[:n], qa[:n])
        self.assertTrue(set(qb[n:n + len(qb) - n - 3]).isdisjoint(first_rest))
        self.assertEqual(set(qb[-3:]), set(first_rest))
        # a skip does not count as covered
        self.decide(self.alice, "pair", qb[n], "skip")
        self.assertEqual(self.q(self.bob)[n], qb[n])

    def test_own_answers_do_not_reorder_the_own_queue(self):
        before = self.q(self.alice)
        for i in before[:4]:
            self.decide(self.alice, "pair", i, "different")
        self.assertEqual(self.q(self.alice), before)

    def test_package_rank_is_never_sent_to_reviewers(self):
        self.data["pairs"][0]["pri"] = 1
        c = self.conn()
        try:
            import json
            c.execute("UPDATE items SET payload_json=? WHERE task='pair' AND item_id=?", (json.dumps(self.data["pairs"][0]), self.data["pairs"][0]["id"]))
            c.commit()
        finally:
            c.close()
        pid = self.data["pairs"][0]["id"]
        self.assertEqual(self.q(self.alice)[0], pid)           # the only item with a rank is in the core, first
        self.assertEqual(self.q(self.bob)[0], pid)
        self.assertNotIn("pri", self.alice.get("/api/tasks/pair/items/%s" % pid).json())
        self.assertNotIn("pri", self.alice.get("/api/tasks/pair/items/%s?details=1" % pid).json())


class TestPace(unittest.TestCase):
    def rows(self, gaps, task="pair", start=1_800_000_000.0):
        out, t = [], start
        for g in [0] + list(gaps):
            t += g
            out.append((task, routes_home.repo.iso(t)))
        return out

    def test_median_of_own_gaps_with_breaks_dropped(self):
        p = routes_home.pace_stats(self.rows([20, 30, 25, 400, 22, 28, 900, 26]))
        self.assertEqual(p["all"], {"n": 6, "median_sec": 25.5})        # the two breaks (> 180 s) are not working time
        self.assertEqual(p["tasks"]["pair"]["median_sec"], 25.5)

    def test_too_few_samples_give_no_median(self):
        p = routes_home.pace_stats(self.rows([20, 20, 20]))
        self.assertEqual((p["all"]["n"], p["all"]["median_sec"]), (3, None))
        self.assertIsNone(p["tasks"]["pair"]["median_sec"])
        self.assertEqual(routes_home.pace_stats([])["all"], {"n": 0, "median_sec": None})

    def test_switching_task_counts_for_all_but_not_for_a_task(self):
        rows = self.rows([10, 10, 10, 10], "pair") + [("alias", routes_home.repo.iso(1_800_000_050.0))]
        p = routes_home.pace_stats(rows)
        self.assertEqual(p["all"]["n"], 5)
        self.assertEqual(p["tasks"]["pair"]["n"], 4)
        self.assertNotIn("alias", p["tasks"])

    def test_bad_times_are_ignored(self):
        self.assertEqual(routes_home.pace_stats([("pair", "nonsense"), ("pair", None)])["all"]["n"], 0)


class TestPaceAndCoverageOnTheServer(ServerCase):
    def setUp(self):
        super().setUp()
        self.alice, self.bob, self.admin = self.client_for("alice"), self.client_for("bob"), self.client_for("admin1")

    def q(self, c, task="pair"):
        return c.get("/api/tasks/%s/queue" % task).json()["item_ids"]

    def test_overview_reports_the_persons_own_median_after_enough_answers(self):
        q = self.q(self.alice)
        pace = self.alice.get("/api/overview").json()["pace"]
        self.assertEqual((pace["default_sec"], pace["all"]["median_sec"]), (25, None))
        for k in range(6):
            self.clock.advance(18)
            self.decide(self.alice, "pair", q[k], "same")
        pace = self.alice.get("/api/overview").json()["pace"]
        self.assertEqual(pace["tasks"]["pair"], {"n": 5, "median_sec": 18.0})
        self.assertEqual(pace["all"]["median_sec"], 18.0)
        self.assertIsNone(self.bob.get("/api/overview").json()["pace"]["all"]["median_sec"], "nobody else's timing leaks")

    def test_team_coverage_counts_items_by_number_of_answers(self):
        qa = self.q(self.alice)
        t = self.admin.get("/api/admin/team").json()["coverage"]["pair"]
        self.assertEqual(t, {"total": 12, "zero": 12, "one": 0, "two_plus": 0})
        self.decide(self.alice, "pair", qa[0], "same")
        self.decide(self.alice, "pair", qa[1], "same")
        self.decide(self.bob, "pair", qa[1], "different")
        self.decide(self.bob, "pair", qa[2], "skip")                 # skips do not cover an item
        t = self.admin.get("/api/admin/team").json()["coverage"]["pair"]
        self.assertEqual(t, {"total": 12, "zero": 10, "one": 1, "two_plus": 1})
        self.assertEqual(self.admin.get("/api/admin/team").json()["coverage"]["alias"]["total"], 3)


class TestWhyPrefs(ServerCase):
    def setUp(self):
        super().setUp()
        self.alice, self.bob = self.client_for("alice"), self.client_for("bob")

    def test_closing_a_why_banner_is_remembered_per_person(self):
        self.assertEqual(self.alice.get("/api/me/prefs").json()["prefs"], {"intro_done": False, "why_hidden": []})
        self.assertEqual(self.alice.put("/api/me/prefs", json={"why_hidden": ["dup"]}).status_code, 403)   # CSRF
        r = self.alice.put("/api/me/prefs", json={"why_hidden": ["pair", "dup", "pair"]}, headers=self.alice.h)
        self.assertEqual(r.json()["prefs"], {"intro_done": False, "why_hidden": ["pair", "dup"]})
        self.assertEqual(self.alice.get("/api/overview").json()["prefs"]["why_hidden"], ["pair", "dup"])
        self.assertEqual(self.bob.get("/api/me/prefs").json()["prefs"]["why_hidden"], [])
        # setting one preference leaves the other alone
        self.alice.put("/api/me/prefs", json={"intro_done": True}, headers=self.alice.h)
        self.assertEqual(self.alice.get("/api/me/prefs").json()["prefs"], {"intro_done": True, "why_hidden": ["pair", "dup"]})
        self.assertEqual(self.alice.put("/api/me/prefs", json={"why_hidden": []}, headers=self.alice.h).json()["prefs"]["why_hidden"], [])

    def test_only_known_tasks_and_at_least_one_field(self):
        for bad in ({}, {"why_hidden": ["nonsense"]}, {"why_hidden": "pair"}, {"why_hidden": ["pair"] * 7}, {"why_hidden": [1]}, {"why_hidden": None, "intro_done": None}):
            self.assertEqual(self.alice.put("/api/me/prefs", json=bad, headers=self.alice.h).status_code, 422, bad)


if __name__ == "__main__":
    unittest.main()
