"""'Is the name right?' after the owner's decision (2026-11-11): a name from a FILE NAME was written on purpose by the museum and is accepted, so it is
never asked again; the task now covers ONLY names the computer read off a typed caption on the photograph. Synthetic data only.

* the queue holds caption-read items only (item id cap_<face>), a retired file-name item is not served, counted or answerable (404), and its stored
  decision survives untouched and still exports (old exports must keep importing)
* the blind canary: a caption name on a blind-subset image is in no item, queue, count, name list, cover or export of the task
* an empty queue is a clean state (counts 0, the Home tile has nothing to show)
* the old addresses still redirect to the task page"""
import json

from annotate_helpers import AnnotateCase
from review_server import legacy

BLIND_NAME = "Blind Typed"
SUGGEST = {"controls": ["ann04_0"],
           "caption": {"ann05_1": "Cora Caption", "ann01_1": BLIND_NAME, "ann03_0": "Dora Docket"}}   # ann01 is in the blind subset (ann00..ann02)


class NameTaskCase(AnnotateCase):
    n_blind = 3
    n_plain = 3
    n_groups = 2
    suggest = SUGGEST

    def setUp(self):
        super().setUp()
        self.alice = self.client_for("alice")
        self.adm = self.client_for("admin1")

    def legacy_item(self, with_decision=True):
        """A file-name 'Is the name right?' item as old packages stored it (no source), plus alice's old decision on it."""
        c = self.conn()
        try:
            pid = c.execute("SELECT package_id FROM packages WHERE active=1").fetchone()[0]
            c.execute("INSERT INTO items(package_id, task, item_id, payload_json, dbl, search) VALUES (?,?,?,?,0,NULL)",
                      (pid, "label", "ann03", json.dumps(dict(id="ann03", name="Old Filename", key="old filename", kind="single", unc=0, nf=1, src="identified")), ))
            if with_decision:
                c.execute("INSERT INTO decisions(user_id, package_id, task, item_id, decision, note, details_used, face_id, corrected_name, client_ts, updated_at) "
                          "VALUES (?,?,?,?,?,?,0,?,?,?,?)", (self.users["alice"], pid, "label", "ann03", "correct", "", "ann03_0", "", "", "2026-01-01T00:00:00.000Z"))
            c.commit()
        finally:
            c.close()


class TestQueue(NameTaskCase):
    def test_items_are_caption_reads_only_and_blind_images_have_none(self):
        q = self.alice.get("/api/tasks/label/queue").json()["item_ids"]
        caps = [i for i in q if i.startswith("cap_")]
        self.assertEqual(sorted(caps), ["cap_ann03_0", "cap_ann05_1"])
        it = self.alice.get("/api/tasks/label/items/cap_ann05_1").json()["item"]
        self.assertEqual((it["name"], it["source"], it["face"], it["id"], it["cap"]), ("Cora Caption", "caption", "ann05_1", "ann05", "ann05_cap1"))
        self.assertNotIn("cap_ann01_1", q)
        self.assertEqual(self.alice.get("/api/tasks/label/items/cap_ann01_1").status_code, 404)

    def test_blind_canary_in_no_response_of_the_task(self):
        texts = [self.alice.get(u).text for u in ("/api/tasks/label/queue", "/api/package", "/api/progress", "/api/overview", "/api/names")]
        texts += [self.alice.get("/api/tasks/label/items/" + i).text for i in self.alice.get("/api/tasks/label/queue").json()["item_ids"]]
        for t in texts:
            self.assertNotIn(BLIND_NAME, t)
        self.assertNotIn(BLIND_NAME, self.adm.get("/api/admin/export.csv").text)

    def test_answer_with_the_face_and_a_corrected_name(self):
        r = self.decide(self.alice, "label", "cap_ann05_1", "wrong", face_id="ann05_1", corrected_name="Cora Captain")
        self.assertEqual(r.status_code, 200, r.text)
        r = self.decide(self.alice, "label", "cap_ann03_0", "correct", face_id="ann05_1")        # a face of ANOTHER photograph is refused
        self.assertEqual(r.status_code, 422)
        r = self.decide(self.alice, "label", "cap_ann03_0", "correct", face_id="ann03_0")
        self.assertEqual(r.status_code, 200, r.text)
        prog = self.alice.get("/api/progress").json()["tasks"]["label"]
        self.assertEqual((prog["done"], prog["skipped"]), (2, 0))


class TestRetiredFileNameItems(NameTaskCase):
    def test_not_served_counted_or_answerable_and_nothing_deleted(self):
        before = self.alice.get("/api/progress").json()["tasks"]["label"]
        self.legacy_item()
        self.assertEqual(self.alice.get("/api/progress").json()["tasks"]["label"], before)                 # not counted, its decision not counted
        self.assertNotIn("ann03", self.alice.get("/api/tasks/label/queue").json()["item_ids"])
        self.assertEqual(self.alice.get("/api/tasks/label/queue").json()["decisions"].get("ann03"), None)
        self.assertEqual(self.alice.get("/api/tasks/label/items/ann03").status_code, 404)
        self.assertEqual(self.decide(self.alice, "label", "ann03", "wrong", corrected_name="X Y").status_code, 404)    # no dead route that still accepts decisions
        self.assertEqual(self.alice.delete("/api/decisions/label/ann03", headers=self.alice.h).status_code, 404)
        self.assertEqual(self.adm.get("/api/admin/team").json()["tasks"]["label"]["answers"], 0)
        c = self.conn()
        try:
            self.assertEqual(c.execute("SELECT decision FROM decisions WHERE task='label' AND item_id='ann03'").fetchone()[0], "correct")   # kept
        finally:
            c.close()

    def test_old_decision_still_exports(self):
        self.legacy_item()
        rows = self.adm.get("/api/admin/export.csv").text
        self.assertIn("ann03,correct", rows.replace('"', ""))
        self.assertIn("label", rows)

    def test_restart_backfill_is_additive_and_idempotent(self):
        from review_server import packages
        self.legacy_item()
        self.assertEqual(packages.sync_active_caption_items(self.settings.data_dir), 0)
        c = self.conn()
        try:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM items WHERE task='label' AND json_extract(payload_json,'$.source')='caption' AND item_id LIKE 'cap_%'").fetchone()[0], 2)
            c.execute("DELETE FROM items WHERE item_id LIKE 'cap_%'")
            c.commit()
        finally:
            c.close()
        self.assertEqual(packages.sync_active_caption_items(self.settings.data_dir), 2)           # a package imported before the rule gets its items at start-up


class TestEmptyAndRedirect(AnnotateCase):
    n_blind = 3
    n_plain = 3
    suggest = {"controls": ["ann04_0"]}      # no caption names at all

    def test_no_caption_names_means_an_empty_but_clean_task(self):
        c = self.conn()
        try:
            c.execute("DELETE FROM items WHERE task='label'")      # also the fixture's generic items: nothing at all
            c.commit()
        finally:
            c.close()
        a = self.client_for("alice")
        self.assertEqual(a.get("/api/tasks/label/queue").json()["item_ids"], [])
        t = a.get("/api/overview").json()["tasks"]["label"]
        self.assertEqual((t["total"], t["done"], t["remaining"], t["next_item_id"]), (0, 0, 0, None))
        self.assertEqual(a.get("/api/progress").json()["tasks"]["label"]["total"], 0)

    def test_old_addresses_go_to_the_task_page(self):
        self.assertEqual(legacy.target("review", "task=label&item=cap_x"), "/app/review/label?item=cap_x")
        self.assertEqual(legacy.target("review", "task=label"), "/app/review/label")
        self.assertIn("review", legacy.PAGES)
