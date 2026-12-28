"""Synthetic, source-only regression cases for Russian print layouts."""

import unittest

from layoutx.ru import extract, headings, imprint
from layoutx.ru.source import Article


def line(text, y, size=10, x=50, bold=False, height=None):
    return [x, y, x + 190, y + (height or size), size, 16 if bold else 0, 0, text]


def article(*pages):
    data = {"sha256": "", "pages": [{"w": 600, "h": 800, "lines": rows} for rows in pages]}
    a = Article(data, ".")
    a._ocr = {p: {} for p in range(1, a.count + 1)}
    return a


class RussianHeadingTests(unittest.TestCase):
    def test_media_english_subtitle_must_be_display_text_not_a_byline(self):
        for subtitle, size, extra in (
            ("THE DEVELOPMENT OF ELECTRICAL ENGINEERING", 20, True),
            ("(BASED ON A MOSCOW SURVEY)", 15, True),
            ("Round Table Materials", 14, True),
            ("By Ivan Petrov", 14, False),
            ("IVAN PETROV", 14, False),
            ("(AN INCOMPLETE SUBTITLE", 14, False),
        ):
            with self.subTest(subtitle=subtitle):
                a = article(
                    [],
                    [
                        line("DEPICTING ELECTRICITY.", 140, 30, bold=True),
                        line(subtitle, 172, size),
                        line("Ivan Petrov", 215, 12),
                    ],
                )
                a.profile = "media"
                title, rows = headings._english_title(a)
                self.assertEqual(title, "DEPICTING ELECTRICITY." + (" " + subtitle if extra else ""))
                self.assertEqual(len(rows), 2 if extra else 1)

    def test_demography_rejects_reviewed_title_above_a_reference(self):
        a = article(
            [],
            [
                line("WHO BENEFITS FROM ECONOMIC GROWTH?", 64, 14, bold=True),
                line("[Kelley J., A. Haller (2015). Who benefits from growth?", 88, 12),
            ],
            [line("DEMOGRAPHIC DIGEST", 64, 14, bold=True), line("ILYA KASHNITSKY", 88, 11)],
        )
        a.profile = "demography"
        title, rows = headings._english_title(a)
        self.assertEqual(title, "DEMOGRAPHIC DIGEST")
        self.assertEqual(rows[0].page, 3)

    def test_society_retains_a_plural_acronym_in_a_split_title_line(self):
        a = article(
            [],
            [
                line("NON-TAX PAYMENTS FOR", 80, 16),
                line("SMEs:", 80, 16, x=260),
                line("FROM INFLUENCE TO REGULATION", 99, 16),
                line("Andrey Anisimov - student", 143, 16),
            ],
        )
        a.profile = "society"
        title, _ = headings._english_title(a)
        self.assertEqual(title, "NON-TAX PAYMENTS FOR SMEs: FROM INFLUENCE TO REGULATION")

    def test_society_reports_conflicting_printed_folios_without_replacing_the_range(self):
        pages = [
            [
                line("ЖУРНАЛ «БИЗНЕС. ОБЩЕСТВО. ВЛАСТЬ». Май 2024. №1-2 (51-52)", 30),
                line(str(number), 754, x=535),
            ]
            for number in (41, 42, 43, 99, 45, 46, 47)
        ]
        a = article(*pages)
        meta, audit = {"doc": "test"}, {}
        self.assertTrue(extract(a, meta, audit))
        self.assertEqual(meta["pages"]["value"], "41-47")
        flag = meta["ru_extraction"]["flags"]["imprint_pages"]
        self.assertIn("PDF 第 4 页印为 99，按页序推算为 44", flag)
        self.assertEqual(audit["ru_extraction"]["flags"]["imprint_pages"], flag)
        # Respect a manually curated page range, even when printed numbering jumps.
        manual = {"doc": "test", "pages": {"value": "41-47"}}
        self.assertTrue(extract(article(*pages), manual, {}, protected={"pages"}))
        self.assertNotIn("imprint_pages", manual["ru_extraction"]["flags"])

    def test_society_folio_check_excludes_previous_article_and_unrelated_numbers(self):
        a = article(
            [line("70", 754, x=535)],
            [line("55", 754, x=535)],
            [line("88", 754), line("22", 490, x=535), line("2024", 754, x=535)],
            [line("57", 754, x=535)],
        )
        a.profile, a.start = "society", 2
        meta = {}
        a.set(meta, "pages", "55-57", a.rows(2)[0], "ru_article_folios")
        imprint.check_folios(a, meta)
        self.assertNotIn("imprint_pages", a.flags)

    def test_hse_combined_issue_in_running_head_and_recommended_citation(self):
        for printed, citation, expected in (
            ("3–4", "", "3-4"),
            ("3 — 4", "Экономический журнал ВШЭ. 2017. Т. 21. № 3–4. С. 529–532.", "3-4"),
            ("3-4", "HSE Economic Journal, 2017; 21(3–4)", "3-4"),
            ("4", "Экономический журнал ВШЭ. 2017. Т. 21. № 4. С. 529–532.", 4),
        ):
            with self.subTest(printed=printed):
                first = [line("2017 ЭКОНОМИЧЕСКИЙ ЖУРНАЛ ВШЭ 529", 40)]
                if citation:
                    first.append(line(citation, 170))
                a = article(first, [line(f"530 ЭКОНОМИЧЕСКИЙ ЖУРНАЛ ВШЭ № {printed}", 40)])
                meta = {}
                self.assertTrue(imprint.apply(a, meta))
                self.assertEqual(meta["issue"]["value"], expected)
                self.assertIn(printed, a.evidence["issue"]["quote"])
                self.assertNotIn("imprint_issue", a.flags)
                if citation:
                    self.assertEqual(meta["volume"]["value"], 21)

    def test_school_explicit_issue_and_no_false_volume(self):
        a = article(
            [
                line("Экономика в школе", 25),
                line("История образования", 130, 24, bold=True),
                line("Школа № 13 в 1997 году", 180),
                line("2006.", 744),
                line("45", 776),
            ],
            [
                line("Экономика в школе", 25),
                line("№ 3, 2012", 40),
                line("46", 776),
            ],
        )
        meta = {}
        self.assertTrue(imprint.apply(a, meta))
        self.assertEqual(meta["year"]["value"], 2012)
        self.assertEqual(meta["issue"]["value"], 3)
        self.assertEqual(meta["pages"]["value"], "45-46")
        self.assertEqual(set(a.absences), {"volume"})

    def test_school_parent_title_and_no_issue_from_body(self):
        a = article(
            [
                line("Финансовое приложение", 25),
                line("Деньги и сбережения", 130, 24, bold=True),
                line("Совместный проект журнала «Экономика", 240),
                line("в школе» и образовательного центра.", 252),
                line("См. предыдущий выпуск № 4, 2009.", 350),
                line("2006.", 735),
            ]
        )
        meta = {"year": {"value": 2009}}
        imprint.apply(a, meta)
        self.assertEqual(meta["journal"]["value"], "Экономика в школе")
        for field in ("volume", "year", "issue"):
            self.assertIsNone(meta[field]["value"])
            self.assertIn(field, a.absences)
        # No OCR and no trustworthy folio. This stays unresolved.
        self.assertNotIn("pages", a.absences)

    def test_vertical_imprints_on_all_pages(self):
        pages = []
        for p in range(9):
            issue, year = (4, 2015) if p < 3 else (1, 2016)
            pages.append(
                [
                    line(
                        f"выпуск №{issue}(36), {year} © корпоративные финансы, {year}", 130, 11.8, height=270
                    ),
                    line(str(20 + p), 770),
                ]
            )
        a = article(*pages)
        meta = {}
        self.assertTrue(imprint.apply(a, meta))
        self.assertEqual(meta["year"]["value"], 2016)
        self.assertEqual(meta["issue"]["value"], 1)
        self.assertIn("volume", a.absences)
        self.assertIn("imprint_year", a.flags)

    def test_russian_title_after_preceding_article(self):
        a = article(
            [line("Конец предыдущей статьи.", 130)],
            [
                line("БИЗНЕС И ВЛАСТЬ", 65, 24, bold=True),
                line("РАЗВИТИЕ ТОРГОВЛИ", 190, 18),
                line("55", 760),
            ],
            [line("56", 760)],
        )
        a.profile = "society"
        meta = {}
        headings.apply(a, meta)
        self.assertEqual(a.start, 2)
        self.assertEqual(meta["title"]["value"], "РАЗВИТИЕ ТОРГОВЛИ")
        self.assertEqual(meta["title"]["page"], 2)
        self.assertEqual(meta["pages"]["value"], "55-56")

    def test_ocr_title_skips_overlaid_note(self):
        a = article([line("Краткая аннотация", 310)])
        a.profile = "foresight"
        a._ocr[1] = {
            "w": 600,
            "h": 800,
            "unified": [
                {"box": [10, 37, 580, 530], "main_text": "* Решением министерства"},
                {"box": [20, 38, 580, 98], "main_text": "Вклад компаний в развитие науки"},
            ],
        }
        meta = {}
        headings.apply(a, meta)
        self.assertEqual(meta["title"]["value"], "Вклад компаний в развитие науки")
        self.assertEqual(meta["title"]["evidence"]["source"], "unified")

    def test_conference_strapline_and_main_title(self):
        a = article(
            [
                line("СОЦИОЛОГИЯ МЕДИА", 50),
                line("Всероссийская конференция", 95, 16, bold=True),
                line("СОЦИОЛОГИЯ МЕДИА", 170, 16, bold=True),
                line("Материалы круглого стола", 187, 14, bold=True),
                *[line("Строка текста", y) for y in range(240, 325, 15)],
            ]
        )
        a.profile = "media"
        meta = {}
        headings.apply(a, meta)
        self.assertEqual(meta["title"]["value"], "СОЦИОЛОГИЯ МЕДИА Материалы круглого стола")

    def test_english_citation_keeps_its_column(self):
        a = article(
            [
                line("Управление исследованиями", 65, 22),
                line("Ключевые слова", 580),
                line("Цитирование: Poe A. (2020) Science", 580, x=300),
                line("Управление, исследования", 592),
                line("and Innovation. Foresight and STI", 592, x=300),
                line("Governance, 14(1), 5–13.", 604, x=300),
                line("Форсайт Т. 14 № 1 2020", 755),
            ]
        )
        meta = {"title_en": {"value": "Управление исследованиями"}}
        imprint.apply(a, meta)
        headings.apply(a, meta)
        self.assertEqual(meta["title_en"]["value"], "Science and Innovation")
        self.assertEqual(meta["journal_en"]["value"], "Foresight and STI Governance")

    def test_no_english_title_from_references(self):
        a = article(
            [line("Анализ данных", 190, 14)],
            [
                line("References", 86, 14, bold=True),
                line("Poe A. (2020) An article. E-journal Corporate Finance.", 105, 11),
            ],
        )
        a.profile = "corporate"
        meta = {"title_en": {"value": "References"}, "journal_en": {"value": "Poe A."}}
        imprint._english_journal(a, meta)
        headings.apply(a, meta)
        self.assertIsNone(meta["title_en"]["value"])
        self.assertIsNone(meta["journal_en"]["value"])

    def test_translation_begins_on_same_line_as_label(self):
        a = article(
            [
                line("Перевод статьи: Levin A.B., Petrov K.N. An algorithm", 24),
                line("for models of transportation //", 36),
                line("Business Informatics. 2020. No. 2 (50). P. 3–12.", 48),
                line("Алгоритм моделирования перевозок", 84, 18),
            ]
        )
        a.profile = "informatics"
        meta = {}
        headings.apply(a, meta)
        self.assertEqual(meta["title_en"]["value"], "An algorithm for models of transportation")
