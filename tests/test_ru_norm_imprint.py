"""Source-only checks for mastheads and bibliography layout boundaries."""

import unittest

from layoutx.ru import imprint
from layoutx.ru.source import Article


def line(text, y, x=50, height=11):
    return [x, y, x + 185, y + height, 10, 0, 0, text]


def read(code, *pages):
    a = Article({"sha256": "", "pages": [{"w": 600, "h": 800, "lines": p} for p in pages]}, ".")
    a._ocr = {n: {} for n in range(1, a.count + 1)}
    a.profile = code
    m = {"journal_en": {"value": "unverified"}}
    imprint._english_journal(a, m)
    return m["journal_en"].get("value"), a.evidence.get("journal_en", {})


class OriginalMastheadTests(unittest.TestCase):
    def test_even_page_alternate_imprint_just_above_footer(self):
        value, ev = read("media", [], [line("Communications. Media. Design, Vol. 1, №1, 2016", 690)])
        self.assertEqual(value, "Communications. Media. Design")
        self.assertEqual(ev["page"], 2)

    def test_late_reference_cannot_supply_english_masthead(self):
        for code, cited in (
            ("demography", "A. // Demograficheskoe obozrenie [Demographic Review]. Vol. 1. №3:"),
            ("informatics", "2. Author. Another article // Business Informatics. 2017. No. 3."),
            ("media", "Communications. Media. Design, Volume 2, No 1, 2017, URL:https://example.org"),
        ):
            with self.subTest(code=code):
                self.assertEqual(read(code, [line(cited, 730)]), (None, {}))

    def test_labelled_running_head_wins_over_previous_bibliography(self):
        value, ev = read(
            "informatics",
            [line("3. Citation // Business Informatics. 2016. No. 3.", 720)],
            [line("BUSINESS INFORMATICS No. 3(41) – 2017", 728)],
        )
        self.assertEqual(value, "BUSINESS INFORMATICS")
        self.assertEqual(ev["page"], 2)

    def test_preserve_the_full_printed_abbreviation_and_script(self):
        for section in ("ДИСКУССИИ", "О Б З О Р Ы"):
            with self.subTest(section=section):
                title = "J. of сorporate finance research"
                value, ev = read("corporate", [line(title + " " + section, 150, 17, 530)])
                self.assertEqual(value, title)
                self.assertIn(title, ev["quote"])

    def test_rotated_title_does_not_match_short_body_text(self):
        text = "J. of corporate finance research О Б З О Р Ы"
        self.assertEqual(read("corporate", [line(text, 250, 16)]), (None, {}))
        self.assertEqual(read("corporate", [line(text, 250, 108, 440)]), (None, {}))

    def test_plain_body_mention_is_not_an_imprint(self):
        self.assertEqual(
            read("media", [line("Communications. Media. Design, Vol. 1, №1, 2016", 300)]), (None, {})
        )
