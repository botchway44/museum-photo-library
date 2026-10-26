import json
import unittest

from cv_experiments.people import build_people_leads, normalize_lead, summarize


def N(t, u=0):
    return normalize_lead(t, u)


class TestNormalize(unittest.TestCase):
    def test_clean_single(self):
        l = N("Lizzie Bourne")
        self.assertEqual((l.kind, l.person_key), ("single", "lizzie bourne"))

    def test_case_merge_only(self):
        self.assertEqual(N("lizzie bourne").person_key, N("Lizzie Bourne").person_key)
        self.assertEqual(N("Mrs. A.C. Taylor").person_key, N("Mrs. A.C.Taylor").person_key)
        # no fuzzy merging
        self.assertNotEqual(N("August Mendum").person_key, N("Augustus Mendum").person_key)
        self.assertNotEqual(N("Capt Wm Symonds").person_key, N("Captain William Symonds").person_key)
        self.assertNotEqual(N("Mrs. Elsa Hanson").person_key, N("Mrs. Elsie Hanson").person_key)

    def test_trailing_digits_and_descriptors(self):
        for t, k in [("Bessie Harmon Waterhouse025", "bessie harmon waterhouse"),
                     ("Ethel Furbish 3", "ethel furbish"),
                     ("Ethel Furbish holding pail", "ethel furbish"),
                     ("Sally Bourne left", "sally bourne"),
                     ("Joseph Dane Navy Uniform (1)", "joseph dane"),
                     ("Mr. George Little 1898", "mr george little"),
                     ("Henry Ward Beecher 2013.122.003", "henry ward beecher"),
                     ("Silas H Perkins 89.I.12.1", "silas h perkins"),
                     ("Lillie Lord Daughter of Hartly Lord", "lillie lord"),
                     ("Annie Nason - People Files", "annie nason"),
                     ("People_File_Horatio Moody", "horatio moody"),
                     ("KFL 193 Julia E. Moody", "julia e moody"),
                     ("Mabel Kelley back row, 1st on the left", "mabel kelley")]:
            l = N(t)
            self.assertEqual((l.kind, l.person_key), ("single", k), t)

    def test_ordinal_and_jr_kept(self):
        self.assertEqual(N("Edward E Bourne 2nd").person_key, "edward e bourne 2nd")
        self.assertNotEqual(N("Edward E Bourne 2nd").person_key, N("Edward E Bourne").person_key)

    def test_surname_first(self):
        self.assertEqual(N("Ross, Louisa").person_key, "louisa ross")
        self.assertEqual(N("Ross, Frank, Dr").person_key, "dr frank ross")
        self.assertEqual(N("Ross, Rodney E 1889").person_key, "rodney e ross")

    def test_maiden_forms(self):
        l = N("Mrs. Nathaniel Thompson (Jane Stone Lord)")
        self.assertEqual((l.kind, l.person_key), ("single", "mrs nathaniel thompson (jane stone lord)"))
        l = N("Mrs George Lord -Olive Jefferds")
        self.assertEqual((l.kind, l.person_key), ("single", "mrs george lord (olive jefferds)"))
        self.assertEqual(N("George Lord (from Lord book)").person_key, "george lord")

    def test_uncertain(self):
        for t in ["Possibly Julia Moody", "Elizabeth Watts Lord or Mrs. Nathaniel Lord Thompson",
                  "Mrs. Hannah Hill or Will"]:
            l = N(t)
            self.assertEqual(l.kind, "uncertain", t)
            self.assertTrue(l.person_key.startswith("uncertain:"))
        self.assertEqual(N("Julia Moody", 1).kind, "uncertain")  # manifest flag
        self.assertNotEqual(N("Possibly Julia Moody").person_key, N("Julia Moody").person_key)

    def test_group(self):
        for t in ["Fairfield Family", "Furbish Twins", "The Bournes", "Mr. and Mrs. Daniel Lord",
                  "Bertelle Smith and Josephine Pollard back row", "Mary Ingraham and baby",
                  "Captain Charles Thompson, Susan Lord Thompson", "Janet & Eleanor Burr",
                  "Francis Gilpatrick grp", "Warren, Elizabeth and Mary Mendum"]:
            self.assertEqual(N(t).kind, "group", t)

    def test_surname_only(self):
        for t in ["Goodwin", "Mrs. Cross", "Miss Ross", "Dr. Barker", "Rev. Mr. Powers", "H.M. Wilshire",
                  "Mrs. R. Goodwin", "Russell the Barber"]:
            self.assertEqual(N(t).kind, "surname_only", t)

    def test_none(self):
        self.assertEqual(N("image00022").kind, "none")
        self.assertEqual(N("").kind, "none")

    def test_build_and_summary(self):
        rows = [dict(image_id=str(i), category="identified", name_lead=n, name_lead_uncertain=0)
                for i, n in enumerate(["Lizzie Bourne", "lizzie bourne", "Possibly Lizzie Bourne",
                                       "Fairfield Family", "Goodwin", "Ann Lee", "image0001"])]
        rows.append(dict(image_id="x", category="unidentified", name_lead="Zed Zed", name_lead_uncertain=0))
        people, leads = build_people_leads(rows)
        self.assertNotIn("x", leads)
        self.assertEqual(len(leads), 6)
        lb = [p for p in people if p["person_key"] == "lizzie bourne"][0]
        self.assertEqual(json.loads(lb["image_ids"]), ["0", "1"])
        self.assertEqual(lb["display_name"], "Lizzie Bourne")
        s = summarize(people)
        self.assertEqual(s["single_keys_in_2plus_images"], ["lizzie bourne"])
        self.assertEqual(s["keys_per_kind"]["uncertain"], 1)


class TestAlbumLeads(unittest.TestCase):
    def test_album_leads(self):
        def row(i, lead, unc=0, cat="album", alb="A1"):
            return dict(image_id=i, category=cat, album=alb, name_lead=lead, name_lead_uncertain=unc)
        rows = [row("1", "Will Hackett"), row("2", "Will Hackett", alb="A2"), row("3", "Will Hackett", cat="identified", alb=""),
                row("4", "Gracie Thompson"), row("5", "Gracie Thompson"),
                row("6", "Will Annie Mary Hackett"), row("7", "Carrie Remich Mary Thompson Margaret Thompson Grace Thompson"),
                row("8", "Alexander Warren and Family"), row("9", "Anna Mendum", 1), row("10", "")]
        people, leads = build_people_leads(rows)
        self.assertEqual(leads["6"].kind, "group")
        self.assertEqual(leads["7"].kind, "group")
        self.assertEqual(leads["8"].kind, "group")
        self.assertEqual(leads["9"].kind, "uncertain")
        self.assertNotIn("10", leads)
        wh = [p for p in people if p["person_key"] == "will hackett"][0]
        self.assertEqual(wh["source"], "album+identified")
        self.assertEqual(wh["album"], "A1; A2")
        self.assertEqual(len(json.loads(wh["image_ids"])), 3)
        gt = [p for p in people if p["person_key"] == "gracie thompson"][0]
        self.assertEqual((gt["source"], gt["album"]), ("album", "A1"))
        self.assertEqual(summarize(people)["single_keys_in_2plus_images"], ["gracie thompson", "will hackett"])


class TestAliases(unittest.TestCase):
    def rows(self):
        return [dict(image_id="1", category="identified", name_lead="Capt Wm Symonds", name_lead_uncertain="0"),
                dict(image_id="2", category="identified", name_lead="William Symonds", name_lead_uncertain="0"),
                dict(image_id="3", category="identified", name_lead="Sally Bourne", name_lead_uncertain="0")]

    def test_no_automatic_merge(self):
        people, leads = build_people_leads(self.rows())
        self.assertEqual(len({l.person_key for l in leads.values()}), 3)

    def test_alias_file_applied_and_chains(self):
        import tempfile
        from pathlib import Path
        from cv_experiments.people import load_aliases
        self.assertEqual(load_aliases("/nonexistent.csv"), {})
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "a.csv"
            f.write_text("alias_key,canonical_key,note\nCapt Wm Symonds,capt william symonds,nick\ncapt william symonds,william symonds,\n,,blank\n")
            al = load_aliases(f)
            self.assertEqual(al["capt wm symonds"], "william symonds")  # chain resolved, keys lower-cased
            people, leads = build_people_leads(self.rows(), al)
            self.assertEqual(leads["1"].person_key, "william symonds")
            self.assertEqual(leads["1"].person_key, leads["2"].person_key)
            self.assertEqual(leads["3"].person_key, "sally bourne")
            self.assertEqual(len(people), 2)
            f.write_text("alias_key,canonical_key,note\na b,c d,\nc d,a b,\n")
            with self.assertRaises(ValueError):
                load_aliases(f)

    def test_aliases_only_touch_single_kind(self):
        rows = [dict(image_id="1", category="identified", name_lead="The Smith Family", name_lead_uncertain="0")]
        _, leads = build_people_leads(rows, {"group:the smith family": "x y"})
        self.assertEqual(leads["1"].person_key, "group:the smith family")

    def test_load_alias_pairs_for_split_grouping_only(self):
        import tempfile
        from pathlib import Path
        from cv_experiments.people import load_alias_pairs
        with tempfile.TemporaryDirectory() as t:
            a, b = Path(t) / "a.csv", Path(t) / "b.csv"
            a.write_text("alias_key,canonical_key,note\nA B,c d,\n,x y,\nq r,q r,\n")
            b.write_text("alias_key,canonical_key,source\ne f,g h,s\n")
            self.assertEqual(load_alias_pairs(a, b, Path(t) / "missing.csv", None), [("a b", "c d"), ("e f", "g h")])
            self.assertEqual(load_alias_pairs(), [])


if __name__ == "__main__":
    unittest.main()
