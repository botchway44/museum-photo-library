"""Unit tests for cv_experiments.aliases and the alias precedence in people.py (synthetic names/embeddings only)."""
import unittest

import numpy as np

from cv_experiments import aliases as A
from cv_experiments import people as P


def emb_of(vecs):
    e = np.array(vecs, dtype=float)
    return e / np.linalg.norm(e, axis=1, keepdims=True)


def run_detect(keys, faces, vecs, groups=None, external=(), rej=(), conf=()):
    """faces: key -> [face idx]. vecs: one vector per face. Each face is its own photograph unless groups given."""
    emb = emb_of(vecs)
    fg = groups or list(range(len(vecs)))
    n_img = {k: max(1, len(faces.get(k, []))) for k in keys}
    return A.detect(keys, n_img, faces, emb, fg, external, {frozenset(p) for p in rej}, {frozenset(p) for p in conf})


def tier_of(cands, a, b):
    for c in cands:
        if {c.a, c.b} == {a, b}:
            return c.tier
    return None


class TestNames(unittest.TestCase):
    def test_nickname_equivalence(self):
        for x, y in [("gracie", "grace"), ("lillie", "lillian"), ("will", "william"), ("nat", "nathaniel"), ("sue", "susan"),
                     ("kate", "katherine"), ("lizzie", "elizabeth"), ("hattie", "harriet"), ("wm", "william"), ("geo", "george"),
                     ("chas", "charles"), ("thos", "thomas"), ("jas", "james"), ("fred", "frederick"), ("molly", "mary"), ("annie", "hannah")]:
            self.assertTrue(A.nickname_equivalent(x, y), (x, y))
            self.assertTrue(A.nickname_equivalent(y, x))
        # not transitive: ed ~ edward and ed ~ edwin, but edward != edwin
        self.assertTrue(A.nickname_equivalent("ed", "edward") and A.nickname_equivalent("ed", "edwin"))
        self.assertFalse(A.nickname_equivalent("edward", "edwin"))
        self.assertFalse(A.nickname_equivalent("mary", "mark"))
        self.assertFalse(A.nickname_equivalent("grace", "grace"))

    def test_edit_distance(self):
        self.assertEqual(A.dl_distance("george", "geroge"), 1)  # transposition
        self.assertEqual(A.dl_distance("gilpatric", "gilpatrick"), 1)
        self.assertEqual(A.dl_distance("abc", "xyz"), 3)
        self.assertGreater(A.jaro_winkler("martha", "marhta"), 0.95)

    def rel(self, a, b):
        return A.compare_names(A.parse_key(a), A.parse_key(b))

    def test_titles_initials_middle_names(self):
        r = self.rel("capt wm symonds", "captain william symonds")
        self.assertEqual((r.strength, r.relation), ("M", "nickname"))
        self.assertEqual(self.rel("captain franklin thompson", "franklin thompson").strength, "S")
        self.assertEqual(self.rel("daniel c lord", "daniel cleaves lord").strength, "S")
        self.assertEqual(self.rel("horace burbank", "horace h burbank").strength, "S")
        self.assertEqual(self.rel("aunt lizzie bourne", "lizzie bourne").strength, "S")
        self.assertEqual(self.rel("gracie thompson", "grace thompson").strength, "M")

    def test_surname_rules(self):
        self.assertEqual(self.rel("grace thompson", "grace moody").strength, "")  # different surname: no relation
        self.assertEqual(self.rel("sarah perkins", "sarah lord barry").strength, "")
        self.assertEqual(self.rel("george gilpatrick", "george gilpatric").strength, "W")  # spelling only: weak
        self.assertEqual(self.rel("john smith", "smith john").relation, "swapped given/surname")
        self.assertEqual(self.rel("john smith", "james smith").strength, "")

    def test_married_woman_pattern(self):
        r = self.rel("olive lord (mrs edward morton)", "olive morton")
        self.assertTrue(r.married and r.strength)
        r = self.rel("mrs george lord (olive jefferds)", "olive jefferds")
        self.assertTrue(r.married and r.strength)

    def test_title_and_sex_clash(self):
        self.assertTrue(self.rel("mrs george little", "mr george little").clash)
        self.assertTrue(self.rel("capt ivory lord", "mrs ivory lord").clash)
        self.assertTrue(self.rel("mrs daniel lord", "daniel lord").clash)
        self.assertEqual(self.rel("mrs elsa hanson", "mrs elsie hanson").strength, "M")  # own names, not husbands

    def test_generation_suffix_is_weak(self):
        r = self.rel("will hackett", "will hackett jr")
        self.assertEqual(r.strength, "W")
        self.assertEqual(self.rel("edward e bourne 2nd", "edward emerson bourne jr").strength, "S")  # 2nd ~ jr


class TestDetect(unittest.TestCase):
    keys = ["gracie thompson", "grace thompson", "will hackett", "william hackett", "mary moody", "mary wise moody"]

    def test_faces_support_auto(self):
        faces = {"gracie thompson": [0], "grace thompson": [1]}
        c = run_detect(["gracie thompson", "grace thompson"], faces, [[1, 0, 0], [0.9, 0.1, 0]])
        self.assertEqual(tier_of(c, "gracie thompson", "grace thompson"), "auto")

    def test_no_faces_still_auto_for_strong_name(self):
        c = run_detect(["gracie thompson", "grace thompson"], {}, [[1, 0, 0]])
        self.assertEqual(tier_of(c, "gracie thompson", "grace thompson"), "auto")

    def test_contradicting_faces_block_merge(self):
        faces = {"will hackett": [0, 1], "william hackett": [2, 3]}
        vecs = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]  # all pairs cosine 0
        c = run_detect(["will hackett", "william hackett"], faces, vecs)
        self.assertEqual(tier_of(c, "will hackett", "william hackett"), "reject")
        self.assertEqual(A.candidates_to_auto_rows(c), [])

    def test_single_low_pair_is_not_auto_for_a_variant(self):
        faces = {"will hackett": [0], "william hackett": [1]}
        c = run_detect(["will hackett", "william hackett"], faces, [[1, 0], [0, 1]])
        self.assertEqual(tier_of(c, "will hackett", "william hackett"), "review")

    def test_same_photograph_pairs_are_not_evidence(self):
        faces = {"gracie thompson": [0], "grace thompson": [1]}
        # identical vectors but the same exclusion group: no usable face pair
        c = run_detect(["gracie thompson", "grace thompson"], faces, [[1, 0], [1, 0]], groups=["g", "g"])
        self.assertEqual(c[0].face.n_pairs, 0)
        self.assertEqual(c[0].face.state, "none")

    def test_weak_name_needs_very_strong_faces(self):
        keys = ["george gilpatrick", "george gilpatric"]
        faces = {keys[0]: [0], keys[1]: [1]}
        self.assertEqual(tier_of(run_detect(keys, faces, [[1, 0], [0.7, 0.714]]), *keys), "auto")   # cos 0.70 -> very strong
        c = run_detect(keys, faces, [[1, 0], [1, 0.01]])
        self.assertEqual(tier_of(c, *keys), "auto")
        c = run_detect(keys, faces, [[1, 0, 0], [0.6, 0.8, 0]])  # cos 0.6: only support
        self.assertEqual(tier_of(c, *keys), "review")

    def test_married_pattern_needs_supporting_faces(self):
        keys = ["olive lord (mrs edward morton)", "olive morton"]
        faces = {keys[0]: [0], keys[1]: [1]}
        self.assertEqual(tier_of(run_detect(keys, faces, [[1, 0], [1, 0.01]]), *keys), "auto")
        self.assertEqual(tier_of(run_detect(keys, {}, [[1, 0]]), *keys), "review")
        self.assertEqual(tier_of(run_detect(keys, faces, [[1, 0], [0.3, 0.95]]), *keys), "review")

    def test_different_surname_never_merged_even_with_identical_faces(self):
        keys = ["sarah perkins", "sarah lord barry"]
        faces = {keys[0]: [0], keys[1]: [1]}
        c = run_detect(keys, faces, [[1, 0], [1, 0]], external=[(keys[0], keys[1], "x")])
        self.assertEqual(tier_of(c, *keys), "reject")

    def test_ambiguous_middle_names_not_auto(self):
        keys = ["charles barry", "charles dummer barry", "charles edward barry"]
        c = run_detect(keys, {}, [[1, 0]])
        self.assertEqual(tier_of(c, "charles barry", "charles dummer barry"), "review")
        self.assertEqual(tier_of(c, "charles barry", "charles edward barry"), "review")
        self.assertIsNone(tier_of(c, "charles dummer barry", "charles edward barry"))

    def test_decided_pairs_are_not_reevaluated(self):
        keys = ["gracie thompson", "grace thompson"]
        self.assertEqual(run_detect(keys, {}, [[1, 0]], rej=[tuple(keys)]), [])
        self.assertEqual(run_detect(keys, {}, [[1, 0]], conf=[tuple(keys)]), [])

    def test_deterministic(self):
        faces = {"gracie thompson": [0], "grace thompson": [1], "mary moody": [2], "mary wise moody": [3]}
        vecs = [[1, 0, 0], [0.9, 0.1, 0], [0, 1, 0], [0, 0.9, 0.1]]
        keys = ["gracie thompson", "grace thompson", "mary moody", "mary wise moody"]
        r1 = A.candidates_to_rows(run_detect(keys, faces, vecs))
        r2 = A.candidates_to_rows(run_detect(list(reversed(keys)), faces, vecs))
        self.assertEqual(r1, r2)

    def test_canonical_prefers_more_images(self):
        self.assertEqual(A.choose_canonical("lillie moody", "lillian moody", {"lillie moody": 1, "lillian moody": 7}),
                         ("lillie moody", "lillian moody"))


class TestPrecedence(unittest.TestCase):
    def test_rejected_beats_everything(self):
        m, s, skipped = P.resolve_aliases(rejected=[("a x", "b x")], confirmed=[("a x", "b x")], manual=[("a x", "b x")], auto=[("a x", "b x")])
        self.assertEqual(m, {})
        self.assertEqual(len(skipped), 3)

    def test_confirmed_over_manual_over_auto_status(self):
        m, s, _ = P.resolve_aliases(confirmed=[("a x", "b x")], manual=[("c x", "d x")], auto=[("e x", "f x")])
        self.assertEqual(m, {"a x": "b x", "c x": "d x", "e x": "f x"})
        self.assertEqual(s, {"a x": "confirmed", "c x": "manual", "e x": "auto"})

    def test_conflicting_canonical_manual_wins_over_auto(self):
        m, s, skipped = P.resolve_aliases(manual=[("a x", "b x")], auto=[("a x", "c x")])
        # the manual canonical key stays the representative; the auto-linked key joins it
        self.assertEqual(m, {"a x": "b x", "c x": "b x"})
        self.assertEqual(s, {"a x": "auto", "c x": "auto"})  # a is also touched by the auto edge: the weakest source counts

    def test_rejected_pair_blocks_chain(self):
        # a~b and b~c would put a and c together; the reviewer rejected a/c
        m, s, skipped = P.resolve_aliases(rejected=[("a x", "c x")], auto=[("a x", "b x"), ("b x", "c x")])
        self.assertEqual(m, {"a x": "b x"})
        self.assertEqual(skipped[0][3], "would join keys a reviewer rejected")

    def test_chain_resolved_and_weakest_status(self):
        m, s, _ = P.resolve_aliases(manual=[("a x", "b x")], auto=[("b x", "c x")])
        self.assertEqual(m, {"a x": "b x", "c x": "b x"})
        self.assertEqual(s, {"a x": "manual", "c x": "auto"})

    def test_no_cycle_error(self):
        m, _, _ = P.resolve_aliases(auto=[("a x", "b x"), ("b x", "a x")])
        self.assertEqual(len(m), 1)


class TestPeopleRows(unittest.TestCase):
    def rows(self):
        return [dict(image_id="i%d" % i, category="identified", name_lead=n, name_lead_uncertain="0", album="", path="p%d.jpg" % i)
                for i, n in enumerate(["Gracie Thompson", "Grace Thompson", "Grace Thompson", "Mary Moody"])]

    def test_merged_from_and_status(self):
        people, leads = P.build_people_leads(self.rows(), {"grace thompson": "gracie thompson"}, {"grace thompson": "auto"})
        by = {p["person_key"]: p for p in people}
        self.assertEqual(set(by), {"gracie thompson", "mary moody"})
        self.assertEqual(by["gracie thompson"]["merged_from"], '["grace thompson"]')
        self.assertEqual(by["gracie thompson"]["alias_status"], "auto")
        self.assertEqual(by["mary moody"]["alias_status"], "")
        self.assertEqual(len(__import__("json").loads(by["gracie thompson"]["image_ids"])), 3)

    def test_default_status_is_manual_and_no_alias_is_unchanged(self):
        people, _ = P.build_people_leads(self.rows(), {"grace thompson": "gracie thompson"})
        self.assertEqual({p["alias_status"] for p in people if p["merged_from"] != "[]"}, {"manual"})
        plain, _ = P.build_people_leads(self.rows())
        self.assertEqual(len(plain), 3)
        self.assertTrue(all(p["alias_status"] == "" and p["merged_from"] == "[]" for p in plain))


if __name__ == "__main__":
    unittest.main()
