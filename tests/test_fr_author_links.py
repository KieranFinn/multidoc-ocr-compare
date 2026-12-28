"""Isolated behavior of French author/appointment correction."""

import copy
import unittest

from layoutx.ru.source import Article
from layoutx.latin.french_author_links import apply
from layoutx.latin.french_scanned_marks import _bracketed_pair, _index_widths


def sample(names, lines, units=None):
    rows = [[20, 50 + 14 * j, 280, 62 + 14 * j, 12, 0, j, t] for j, t in enumerate(lines)]
    a = Article({"sha256": "synthetic", "pages": [{"w": 600, "h": 810, "lines": rows}]}, ".")
    a.language = "fr"
    a.flags = {"author_affiliation": "待核", "issue": "刊期有冲突"}
    m = dict(
        authors=[
            dict(
                name=u,
                markers=[],
                affiliation=None,
                page=1,
                box=[20, 50, 280, 62],
                evidence=dict(parser="fr_byline", line=lines[0]),
            )
            for u in names
        ],
        affiliations=units or [],
    )
    return a, m


class TestFrenchLinks(unittest.TestCase):
    def test_signed_profession(self):
        a, m = sample(["Jeanne Leroux"], ["Jeanne LEROUX", "Directeur technique IF Consultants"])
        apply(a, m)
        self.assertEqual(m["authors"][0]["affiliation"], "IF Consultants")
        self.assertNotIn("author_affiliation", a.flags)
        self.assertIn("issue", a.flags)
        self.assertEqual(a.evidence["authors"]["signed_affiliations"][0]["page"], 1)
        baseline = copy.deepcopy(m)
        apply(a, m)
        self.assertEqual(baseline, m)

    def test_signed_post_guard(self):
        a, m = sample(
            ["Jeanne Leroux", "Marc Durand"],
            ["Jeanne Leroux", "Marc Durand", "Directeur technique IF Consultants"],
        )
        apply(a, m)
        self.assertIsNone(m["authors"][0]["affiliation"])
        self.assertEqual(m["authors"][1]["affiliation"], "IF Consultants")
        self.assertIn("author_affiliation", a.flags)

    def test_manual_and_language(self):
        a, m = sample(["Jeanne Leroux"], ["Jeanne Leroux", "Directeur technique IF Consultants"])
        m["authors"][0]["evidence"]["parser"] = "manual"
        old = copy.deepcopy(m)
        apply(a, m)
        self.assertEqual(old, m)
        a.language = "pt"
        m["authors"][0]["evidence"]["parser"] = "fr_byline"
        apply(a, m)
        self.assertIsNone(m["authors"][0]["affiliation"])

    def test_email_does_not_transfer_institution(self):
        a, m = sample(
            ["Jeanne Leroux", "Marc Durand"],
            ["Jeanne Leroux", "jeanne@univ.example", "Marc Durand", "md@univ.example"],
            ["Université de Paris"],
        )
        m["authors"][0]["affiliation"] = "Université de Paris"
        apply(a, m)
        self.assertIsNone(m["authors"][1]["affiliation"])
        self.assertIn("待核", a.flags["author_affiliation"])
        self.assertTrue(a.evidence["link_review"]["quote"])

    def test_institute_in_register_is_not_an_author_unit(self):
        a, m = sample(
            ["Marc Benet", "Anne Roulot"],
            [
                "ZooBank article",
                "(1) 5 avenue K, mb@ex.fr",
                "(2) 7 allée L, ar@ex.fr",
                "Introduction",
                "Some note",
                "1 Collection X",
                "2 Muséum national",
                "3 Collection A",
            ],
            ["Muséum national"],
        )
        m["authors"][1]["affiliation"] = "Muséum national"
        a.evidence["affiliations"] = {"notes": [{"text": "Muséum national"}]}
        apply(a, m)
        self.assertEqual([], m["affiliations"])
        self.assertIsNone(m["authors"][1]["affiliation"])
        self.assertIn("affiliations", a.flags)
        self.assertIn("issue", a.flags)
        self.assertEqual(a.evidence["link_review"]["previous_units"], ["Muséum national"])
        self.assertIn("prior_evidence", a.evidence["affiliations"])

    def test_unassigned_two_units_remain_disputed(self):
        a, m = sample(
            ["Xavier Dupré", "France Beau"],
            ["Xavier Dupré et France Beau", "Université de Paris, JRP Editions"],
            ["Université de Paris", "JRP Editions"],
        )
        apply(a, m)
        self.assertTrue(all(not u["affiliation"] for u in m["authors"]))
        self.assertIn("author_affiliation", a.flags)

    def test_marks_must_match(self):
        line = [(0, 0, 2, 6, 0.2), (3, 0, 3, 3, 0.55), (7, 0, 3, 3, 0.55), (10, 0, 2, 6, 0.2)]
        self.assertTrue(_bracketed_pair(line))
        self.assertFalse(_bracketed_pair(line[1:]))
        indices = [line[0], (4, 0, 2.6, 5.2, 0.5), line[-1]]
        self.assertEqual([0.5], list(_index_widths(indices)))
        self.assertFalse(list(_index_widths(line)))


if __name__ == "__main__":
    unittest.main()
