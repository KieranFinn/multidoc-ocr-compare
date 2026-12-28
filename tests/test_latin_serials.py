"""Numeric series are identified by labels, the journal and the article's own folios."""

import tempfile
import unittest
from pathlib import Path

from layoutx.latin import french, portuguese
from layoutx.ru.source import Article


def row(y, text):
    return [12, y, 540, y + 12, 11, 0, int(y), text]


_CASES_TEST_COMPACT_JOURNAL_SERIES = [
        ("Revue de botanique, XXXI (1), 2013", "Revue de botanique", 2013, (31, 1)),
        ("Arts & critiques, XXXV, 1 (2010)", "Arts et critiques. Revue internationale", 2010, (35, 1)),
        ("La vie des villes, 9(2), 2012", "La vie des villes", 2012, (9, 2)),
        ("Une revue, 9(2), 2012", "Une autre revue", 2012, None),
        ("Revue de botanique, IIII (2), 2012", "Revue de botanique", 2012, None),
        ("Revue de botanique, XXXI (1), 2013", "Revue de botanique", 2014, None),
    ]

_CASES_TEST_REFERENCE_IS_NOT_A_PUBLICATION_MONTH = ["JUNIOR, 2012).", "Martins Fontes, 2001.", "set. 2014. Disponível em: http://example.org"]


class LatinSerialsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_path = Path(tmp.name)

    def test_compact_journal_series(self):
        for _case_index, (text, name, year, expected) in enumerate(_CASES_TEST_COMPACT_JOURNAL_SERIES):
            with self.subTest(text=text, name=name, year=year, expected=expected):
                assert french._masthead_pair(text, name, year) == expected

    def test_series_label_after_folios(self):
        pages, locator = french._pages("pp. 308-321 (vol. 45)")
        assert pages == "308-321"
        assert french._serial(locator, "2015") == (45, None)

    def test_volume_slash_issue_only_on_printed_imprint(self):
        m = portuguese._read_imprint("ALEA | Rio de Janeiro | vol. 25/1 | p. 87-101 | jan.-abr. 2023")
        assert str(m["issue"]) == "1" and str(m["volume"]) == "25"

    def test_reference_is_not_a_publication_month(self):
        for _case_index, text in enumerate(_CASES_TEST_REFERENCE_IS_NOT_A_PUBLICATION_MONTH):
            with self.subTest(text=text):
                a = Article({"sha256": "a" * 64, "pages": [{"w": 600, "h": 800, "lines": [row(24, text)]}]}, ".")
                a._ocr = {1: {}}
                picks = {"journal": ("Revista Perspectiva", a.first)}
                portuguese._other_imprint(a, 1, picks)
                assert "year" not in picks

    def test_month_in_a_foreign_language_on_its_own_line(self):
        a = Article({"sha256": "a" * 64, "pages": [{"w": 600, "h": 800, "lines": [row(24, "June, 2001")]}]}, ".")
        a._ocr = {1: {}}
        picks = {"journal": ("A journal", a.first)}
        portuguese._other_imprint(a, 1, picks)
        assert picks["year"][0] == 2001

    def test_ambiguous_number_replaces_prior_absence_and_stays_pending(self):
        a = Article(
            {
                "sha256": "a" * 64,
                "pages": [{"w": 600, "h": 800, "lines": [row(24, "Botanique, 2020, 31(2) : 21-39.")]}],
            },
            ".",
        )
        a._ocr = {1: {}}
        a.article_start = 1
        m = {
            k: {"value": v}
            for k, v in {"journal": "Botanique", "year": 2020, "issue": 31, "pages": "21-39"}.items()
        }
        a.absent(m, "volume", "初步未见卷号。", "fr_no_serial", [1])
        french._crosscheck_locator(a, m, [])
        assert "volume" in a.flags and "volume" not in a.absences
        assert m["volume"]["value"] is None

    def test_separate_running_issue_needs_a_matching_citation_and_two_mastheads(self):
        def page(texts):
            return {"w": 600, "h": 800, "lines": [row(40 + 30 * j, s) for j, s in enumerate(texts)]}

        heading = "Numéro 12 : Juin 2020"
        for other in (heading, "Numéro 14 : Juin 2020"):
            pages = [
                page(
                    [
                        heading,
                        "Pour citer cet article :",
                        "Botanique, Numéro 12 : Juin 2020 / Volume 5 : numéro 2, pp. 21-39",
                    ]
                ),
                page([other]),
            ]
            a = Article({"sha256": "a" * 64, "pages": pages}, ".")
            a._ocr = {1: {}, 2: {}}
            a.article_start = 1
            m = {
                k: {"value": v}
                for k, v in {"journal": "Botanique", "year": 2020, "issue": 12, "pages": "21-39"}.items()
            }
            french._crosscheck_locator(a, m, [])
            assert (m["volume"]["value"], m["issue"]["value"]) == (5, 2)
            if other == heading:
                assert "issue" not in a.flags
                assert a.evidence["issue"]["running_issue"]["value"] == 12
            else:
                assert "issue" in a.flags
