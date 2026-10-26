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


if __name__ == "__main__":
    unittest.main()
