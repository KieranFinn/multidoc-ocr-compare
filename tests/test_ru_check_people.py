"""Russian byline and institutional evidence. Synthetic page geometry only."""

from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from layoutx.ru import byline_recheck as parser
from layoutx.ru.source import Article


def entry(text, y, block=1, bold=False, x=44):
    return [x, y, 207, y + 11, 11, 16 if bold else 0, block, text]


def article(profile, *pages):
    a = Article(
        {"sha256": "example", "pages": [dict(w=595, h=842, lines=p) for p in pages]}, Path(__file__).parent
    )
    a.profile = profile
    a.byline_rows = [a.rows(1)[0]]
    a.flags["imprint_pages"] = "既有标注"
    return a


def name(person, unit=None):
    return {"name": person, "markers": [], "affiliation": unit, "evidence": {"parser": "ru_byline"}}


def example(a, value):
    return {"authors": [name(a.byline_rows[0].text, value)], "affiliations": [value] if value else []}


class EvidenceTests(unittest.TestCase):
    def test_patronymic_requires_adjacent_bold_line_in_same_block(self):
        for text, block, bold, x, valid in [
            ("Алексеевна —", 1, True, 44, True),
            ("Алексеевна —", 2, True, 44, False),
            ("Алексеевна —", 1, False, 44, False),
            ("Алексеевна —", 1, True, 93, False),
            ("Алексеева —", 1, True, 44, False),
            ("(Irina Petrova) —", 1, True, 44, False),
        ]:
            a = article(
                "sociology", [entry("ПЕТРОВА Ирина", 214, bold=True), entry(text, 228, block, bold, x)]
            )
            m = example(a, None)
            parser.apply(a, m)
            self.assertEqual(m["authors"][0]["name"], "ПЕТРОВА Ирина" + (" Алексеевна" if valid else ""))
            self.assertEqual(a.flags, {"imprint_pages": "既有标注"})

    def test_compound_requires_same_printed_role(self):
        initial = "исследователь кафедры истории"
        for prefix, valid in [("Профессор-", True), ("Доцент-", True), ("Доцент, ", False), ("", False)]:
            a = article("media", [entry("Иванов А.", 221), entry(prefix + initial, 255, 2)])
            m = example(a, initial)
            with patch.object(parser.affiliations, "extract", return_value=[(initial, a.rows(1)[1:])]):
                parser.apply(a, m)
            wanted = (prefix if valid else "") + initial
            self.assertEqual(m["authors"][0]["affiliation"], wanted)
            self.assertEqual(m["affiliations"], [wanted])

    def test_separate_role_keeps_original_and_link(self):
        value = "магистратуры, факультет права Университета"
        a = article("hse", [entry("Иванов А.", 235), entry("студент " + value, 630, 2)])
        m = example(a, value)
        with patch.object(parser.affiliations, "extract", return_value=[(value, a.rows(1)[1:])]):
            parser.apply(a, m)
        self.assertEqual(m["affiliations"], ["факультет права Университета"])
        proof = m["authors"][0]["evidence"]["institution_details"][0]
        self.assertEqual(proof["position"], "студент магистратуры")
        self.assertEqual(proof["quote"], "студент " + value)

    def test_address_heading_keeps_both_author_links_and_two_audit_rows(self):
        unit = "Московского университета"
        first, second = unit + ". Aдрес: Россия", unit + ". Aдрес"
        a = article(
            "sociology",
            [entry("А. Степанов", 154), entry("В. Котов", 176), entry(first + ", Москва", 292)],
            [entry(second + ": Москва, Россия", 140)],
        )
        a.byline_rows = a.rows(1)[:2]
        m = {
            "authors": [name("А. Степанов", first), name("В. Котов", second)],
            "affiliations": [first, second],
        }
        rows = [(first, a.rows(1)[2:]), (second, a.rows(2))]
        with patch.object(parser.affiliations, "extract", return_value=rows):
            parser.apply(a, m)
        self.assertEqual(m["affiliations"], [unit])
        self.assertEqual([p["affiliation"] for p in m["authors"]], [unit, unit])
        proofs = a.evidence["affiliations"]["refinements"]
        self.assertEqual([(p["page"], p["names"]) for p in proofs], [(1, ["А. Степанов"]), (2, ["В. Котов"])])
        self.assertTrue(all("Aдрес:" in p["quote"] for p in proofs))

    def test_no_guessed_label_or_degree_removal(self):
        for value in [
            "Университет. Адрес",
            "Д-р эконом. наук, Университет, г. Самара",
            "Университет, Россия, Самара",
        ]:
            a = article("media", [entry("Котов Д.", 160), entry(value, 270)])
            m = example(a, value)
            with patch.object(parser.affiliations, "extract", return_value=[(value, a.rows(1)[1:])]):
                parser.apply(a, m)
            self.assertEqual(m["affiliations"], [value])

    def test_bilingual_role_needs_name_punctuation_and_single_parallel_block(self):
        value = "в области экономики Школы бизнеса университета"
        full = "БЛЕЙК Джон (John Blake) — доцент " + value
        good = "BLAKE, John — Assistant Professor of Economics, King's School of Business."
        plain = good.replace("King's", "North")
        for english, valid in [
            ([entry(plain, 220)], True),
            ([entry(plain.replace("John", "Paul"), 220)], False),
            ([entry(plain.replace("Economics,", "Economics"), 220)], False),
            ([entry(plain, 220), entry(plain, 345, 3)], False),
            ([entry(plain, 220, x=290)], False),
        ]:
            a = article("sociology", [entry("Д. Блейк", 150), entry(full, 220)], english)
            m = example(a, value)
            with patch.object(parser.affiliations, "extract", return_value=[(value, a.rows(1)[1:])]):
                parser.apply(a, m)
            self.assertEqual(m["affiliations"], ["Школы бизнеса университета" if valid else value])
            if valid:
                data = m["authors"][0]["evidence"]["institution_details"][0]
                self.assertEqual(data["position"], "доцент в области экономики")
                self.assertEqual(data["confirmation"]["page"], 2)

    def test_second_post_only_if_linked_to_one_author(self):
        primary = "Финансовый университет"
        other = "доцент кафедры статистики НИУ"
        raw = primary + ", 123456, Москва; " + other
        for owner_count in (0, 1, 2):
            a = article("corporate", [entry("Иванов И.", 114), entry(raw, 681, 3)])
            m = example(a, primary)
            matches = [m["authors"][0]] * owner_count
            with patch.object(parser.affiliations, "_match_authors", return_value=matches):
                parser._extra_posts(a, m, [(primary, a.rows(1)[1:])])
            self.assertEqual(m["affiliations"], [primary, other] if owner_count == 1 else [primary])
            self.assertEqual(m["authors"][0]["affiliation"], primary)
            if owner_count == 1:
                self.assertEqual(
                    [z["value"] for z in matches[0]["evidence"]["affiliations"]], [primary, other]
                )

    def test_key_needs_matching_star_in_signed_post(self):
        key = "ФЭ — Факультет экономики Университета"
        first = "ИИ — Институт истории"
        job = "доцент ФЭ"
        for marks, valid in [("**", True), ("", False), ("*", False)]:
            a = article(
                "foresight",
                [
                    entry("Петров П.", 100),
                    entry(job + marks, 230),
                    entry("* " + first + ". Адрес: Москва", 410),
                    entry("** " + key + ". Адрес: Самара", 424),
                ],
            )
            m = example(a, job)
            m["affiliations"].append(first)
            notes = [(job, a.rows(1)[1:2]), (first, a.rows(1)[2:])]
            parser._printed_key(a, m, notes)
            self.assertEqual(key in m["affiliations"], valid)
            self.assertEqual(m["authors"][0]["affiliation"], job)

    def test_manual_author_is_untouched(self):
        a = article("sociology", [entry("КОТОВА Анна", 120, bold=True), entry("Ивановна —", 133, bold=True)])
        m = example(a, None)
        m["authors"][0]["evidence"]["parser"] = "manual"
        original = deepcopy(m)
        parser.apply(a, m)
        self.assertEqual(m, original)
        self.assertFalse(a.changes)
