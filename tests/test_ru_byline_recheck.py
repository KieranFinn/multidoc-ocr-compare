"""Conservative refinements of Russian bylines and the associated publication notes."""

import copy
import unittest
from pathlib import Path
from unittest.mock import patch

from layoutx.ru import byline_recheck
from layoutx.ru.source import Article


def line(text, y, x=30, right=215, size=13):
    return [x, y, right, y + size, size, 0, int(y), text]


def sample(profile, lines, name, marks=None, raised=None):
    pg = {"w": 595, "h": 842, "lines": lines}
    if raised:
        pg["superscripts"] = {"0": (raised, name)}
    a = Article({"sha256": "test", "pages": [pg]}, Path(__file__).parent)
    a.profile = profile
    a.byline_rows = [a.rows(1)[0]]
    a.flags["imprint_pages"] = "保持原有页码冲突"
    u = {
        "name": name,
        "markers": marks or [],
        "affiliation": None,
        "evidence": {"parser": "ru_byline", "line": lines[0][-1]},
    }
    return a, {"authors": [u], "affiliations": []}


class BylineRecheck(unittest.TestCase):
    def test_missing_initial_requires_matching_full_name_and_superscript(self):
        a, m = sample(
            "society",
            [line("Петров В.А72.", 150), line("72 Петров Виктор Алексеевич – независимый эксперт", 715)],
            "Петров В.",
            raised="72",
        )
        a.flags["author_affiliation"] = "待核对。Петров В."
        byline_recheck.apply(a, m)
        self.assertEqual(m["authors"][0]["name"], "Петров В.А.")
        self.assertEqual(m["authors"][0]["markers"], ["72"])
        self.assertEqual(a.flags["author_affiliation"], "待核对。Петров В.А.")
        self.assertEqual(a.flags["imprint_pages"], "保持原有页码冲突")
        before = copy.deepcopy(m)
        byline_recheck.apply(a, m)
        self.assertEqual(before, m)

    def test_ambiguous_note_and_manual_author_are_left_alone(self):
        for mark, surname, parser in [
            ("52", "Иванов", "ru_byline"),
            ("53", "Петров", "ru_byline"),
            ("52", "Петров", "manual"),
        ]:
            a, m = sample(
                "society",
                [line("Петров В.А52.", 150), line("52 " + surname + " Виктор Алексеевич", 715)],
                "Петров В.",
                raised=mark,
            )
            m["authors"][0]["evidence"]["parser"] = parser
            before = copy.deepcopy(m)
            byline_recheck.apply(a, m)
            self.assertEqual(m, before)

    def test_compound_initial_requires_parallel_signature(self):
        a, m = sample(
            "informatics",
            [line("Т.-П. Майер", 140), line("Цитирование: Майер Т.-П. Научная статья", 750)],
            "П. Майер",
        )
        byline_recheck.apply(a, m)
        self.assertEqual(m["authors"][0]["name"], "Т.-П. Майер")
        a, m = sample(
            "hse",
            [line("Майрова Н.-А.В.", 140), line("Майрова Нина-Анна Викторовна – сотрудник", 750)],
            "Майрова Н.",
        )
        byline_recheck.apply(a, m)
        self.assertEqual(m["authors"][0]["name"], "Майрова Н.-А.В.")

    def test_eponym_keeps_initials_and_excludes_the_address(self):
        unit = "Экономический университет им"
        a, m = sample(
            "hse",
            [line("Алексеев И.С.", 100), line(unit + ". Г.И. Федорова, г. Уфа, ул. Азина, 3", 715)],
            "Алексеев И.С.",
        )
        m["authors"][0]["affiliation"] = unit
        m["affiliations"] = [unit]
        with patch.object(byline_recheck.affiliations, "extract", return_value=[(unit, a.rows(1)[1:])]):
            byline_recheck.apply(a, m)
        self.assertEqual(m["affiliations"], [unit + ". Г.И. Федорова"])
        self.assertEqual(m["authors"][0]["affiliation"], m["affiliations"][0])
        self.assertEqual(byline_recheck._complete("Другой институт им", a.rows(1)[1:]), "Другой институт им")

    def test_multiple_markers_follow_original_order_and_reject_duplicates(self):
        for repeated in [False, True]:
            a, m = sample(
                "informatics",
                [
                    line("В.В. Иванов", 160),
                    line("b, а", 159, x=216, right=229, size=7),
                    line("a Первый университет", 230),
                    line("b Второй институт", 255),
                ],
                "В.В. Иванов",
                ["b", "a"],
            )
            m["affiliations"] = ["Первый университет", "Второй институт"]
            m["authors"][0]["affiliation"] = m["affiliations"][0]
            rows = [(s, [a.rows(1)[i + 2]]) for i, s in enumerate(m["affiliations"])]
            if repeated:
                rows.append(rows[0])
            with patch.object(byline_recheck.affiliations, "extract", return_value=rows):
                byline_recheck.apply(a, m)
            u = m["authors"][0]
            if repeated:
                self.assertNotIn("affiliations", u["evidence"])
            else:
                self.assertEqual(u["affiliation"], "Второй институт")
                self.assertEqual([r["marker"] for r in u["evidence"]["affiliations"]], ["b", "a"])

    def test_study_year_is_not_an_institution(self):
        a, m = sample(
            "hse",
            [
                line("Степанов С.С.", 125),
                line("Степанов Сергей Семенович – аспирант 2 года; Технический университет", 700),
            ],
            "Степанов С.С.",
        )
        value = "2 года; Технический университет"
        self.assertEqual(byline_recheck._complete(value, a.rows(1)[1:]), "Технический университет")
        self.assertEqual(byline_recheck._complete(value, a.rows(1)[:1]), value)
