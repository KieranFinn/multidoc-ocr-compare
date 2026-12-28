"""A serial match does not create or renumber works and cannot override a curator."""

import tempfile
import unittest
from pathlib import Path

from copy import deepcopy


from layoutx.ru import ref_parts as parts
from layoutx.ru.source import Article


def sample(raw, page_text=None, **fields):
    text = page_text if page_text is not None else raw.replace("*", "")
    a = Article(
        {"sha256": "1" * 64, "pages": [{"w": 500, "h": 760, "lines": [[40, 80, 470, 100, 9, 0, 0, text]]}]},
        ".",
    )
    row = {
        "uid": "u0_5",
        "page": 1,
        "num": 8,
        "box": [40, 80, 470, 100],
        "raw": raw,
        "style": "authoryear",
        **fields,
    }
    links = [{"index": 0, "num": 8, "uid": "u0_5"}]
    return a, {"references": [row], "citation_spans": [{"linked_refs": links}]}


_CASES_TEST_CHECKED_SERIALS = [
        (
            "fr",
            "DUPONT L. (2004), « La revue et son « public » », *Revue de Grenoble*, n° 19, pp. 35-49.",
            "La revue et son « public »",
            "Revue de Grenoble",
            "2004",
            "19",
        ),
        (
            "pt",
            "SILVA, N. M.; CARDOSO, Lima. Pesquisa das cidades brasileiras. *Revista de História*, v. 4, n. 3, p. 35-49, 2020.",
            "Pesquisa das cidades brasileiras",
            "Revista de História",
            "2020",
            "3",
        ),
        (
            "fr",
            "DUBOIS (P.), YVON (A.). — Les forêts de Normandie. — *Revue des forêts*, n° 3, 1990, pp. 35–49.",
            "Les forêts de Normandie",
            "Revue des forêts",
            "1990",
            "3",
        ),
        (
            "pt",
            "ROCHA, S. (2005). Estudos do solo e das águas. *Geografia Brasileira* 9 (1), 35–49.",
            "Estudos do solo e das águas",
            "Geografia Brasileira",
            "2005",
            "1",
        ),
        (
            "ru",
            "Андреев В. В. Итоги работы за 1999 год // *Экономическое обозрение.* 2021. № 2. С. 35–49. URL: https://test.invalid/2012 (дата обращения: 11.11.2023).",
            "Итоги работы за 1999 год",
            "Экономическое обозрение",
            "2021",
            "2",
        ),
    ]

_CASES_TEST_AMBIGUOUS_BOUNDARIES = [
        ("fr", "MARTIN L. (2012), Le manuscrit « ancien » et ses variantes. *Éditions de Paris*, 2, 34-59."),
        ("fr", "MARTIN L. (2012), « Une longue étude », in *Actes de Grenoble*, n° 1, p. 10-30."),
        (
            "pt",
            "SILVA, M. Pesquisa das águas. In G. Melo. *História do Brasil* (Vol. 1, pp. 35-49). Rio: Editora, 2010.",
        ),
        ("pt", "CARVALHO, M. Uma longa dissertação. *Revista do Sul*, v. 4, n. 3, p. 24-40, 2019."),
        ("ru", "Иванов И. (2011) Региональная наука // Вестник России. 2012. № 1. С. 12–15."),
        (
            "ru",
            "Петров А. (2011). Первая статья. Иванов И. (2012). Вторая статья // Вестник России. №1. С. 25-42.",
        ),
        (
            "ru",
            "Андреев А.В. Исследование регионов // Журнал. URL: https://test.invalid/2/2020 (дата обращения: 05.03.2023).",
        ),
    ]


class PrintedJournalPartsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_path = Path(tmp.name)

    def test_checked_serials(self):
        for _case_index, (language, text, title, journal, year, issue) in enumerate(_CASES_TEST_CHECKED_SERIALS):
            with self.subTest(language=language, text=text, title=title, journal=journal, year=year, issue=issue):
                a, m = sample(text, title=journal)
                before = deepcopy(m)
                parts.apply(a, m, language)
                r = m["references"][0]
                assert (r["title"], r["source"], r["year"], r["issue"], r["pages"]) == (
                    title,
                    journal,
                    year,
                    issue,
                    "35-49",
                )
                assert m["citation_spans"] == before["citation_spans"]
                assert r["raw"] == text and (r["num"], r["uid"]) == (8, "u0_5")
                proof = a.evidence["reference_fields"]["changes"]
                assert len(proof) == 1 and proof[0]["before"]["title"] == journal
                snapshot = deepcopy(m)
                parts.apply(a, m, language)
                assert m == snapshot

    def test_ambiguous_boundaries(self):
        for _case_index, (language, text) in enumerate(_CASES_TEST_AMBIGUOUS_BOUNDARIES):
            with self.subTest(language=language, text=text):
                a, m = sample(text)
                before = deepcopy(m)
                parts.apply(a, m, language)
                assert m == before and not a.changes

    def test_same_page_anchor_and_existing_review_are_required(self):
        raw = "ROCHA, S. (2005). Estudos do solo e das águas. *Geografia Brasileira* 9 (1), 35–49."
        printed = raw.replace("*", "")
        for p, tag in [
            (printed[:-6], {}),
            (printed * 2, {}),
            (printed, {"source_review": True}),
            (printed, {"manual": True}),
            (printed, {"printed_structure": {"rule": "earlier"}}),
            (printed, {"style": "footnote"}),
        ]:
            a, m = sample(raw, p, **tag)
            before = deepcopy(m)
            parts.apply(a, m, "pt")
            assert m == before

    def test_unchanged_linked_year_and_no_reconstructed_page_numbers(self):
        text = "ROCHA, S. (2005). Estudos do solo e das águas. *Geografia Brasileira* 9 (1), 350–9."
        a, m = sample(text, year="2002")
        parts.apply(a, m, "pt")
        r = m["references"][0]
        assert r["pages"] == "350-9" and r["year"] == "2002"
        assert parts._range("550", "430") is None
