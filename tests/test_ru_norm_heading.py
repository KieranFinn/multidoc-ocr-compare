"""Source-only title regressions. No catalogue, file IDs or network required."""

import unittest

from layoutx.ru import headings
from layoutx.ru.source import Article


def line(text, y, size=12, flags=0, block=1, x=36, end=525):
    return [x, y, end, y + size, size, flags, block, text]


def article(profile, *pages):
    data = {"sha256": "", "pages": [{"w": 600, "h": 800, "lines": rows} for rows in pages]}
    a = Article(data, ".")
    a._ocr = {p: {} for p in range(1, a.count + 1)}
    a.profile = profile
    return a


def sociology(ru_sub, *extra, main="Markets and Prices"):
    a = article(
        "sociology",
        [line("Рынки и цены", 110, 23, 16), line(ru_sub, 145, 13.3, 16)],
        [line(main, 110, 23, 16), *extra],
    )
    meta = {}
    headings.apply(a, meta)
    return meta["title_en"]["value"]


def ocr_review(second, embedded, another=None):
    main = "ВОЗВРАЩЕНИЕ К ОБЩЕНИЮ"
    en = "RETHINKING COMMUNICATION"
    a = article(
        "media",
        [line(main.replace(" ", "") + embedded.replace(" ", ""), 142)],
        [line(en.replace(" ", "") + "REVIEWFORTHEBOOK:NEWIDEAS,2018", 142)],
    )
    for p, title, first, other in [
        (1, main, second, another or second),
        (2, en, "REVIEW FOR THE BOOK: NEW IDEAS, 2018", "REVIEW FOR THE BOOK: NEW IDEAS, 2018"),
    ]:
        tail = "\nIvanov I.\nCity University"
        a._ocr[p] = {
            "w": 600,
            "h": 800,
            "unified": [
                {"box": [90, 170, 515, 205], "main_text": title},
                {
                    "box": [90, 225, 515, 332],
                    "main_text": "© Журнал " + first + tail,
                    "members": {"a": [{"text": first + tail}], "b": [{"text": other + tail}]},
                },
            ],
        }
    meta = {}
    headings.apply(a, meta)
    return a, meta


class RussianTitleNormalizationTests(unittest.TestCase):
    def test_media_book_credit_only_if_both_label_and_source_citation_match(self):
        main, credit = "THE FUTURE OF BROADCASTING", "By Example A., Author B."
        for source, genre, aligned, accept in [
            ("Example A., Author B.", "(book review)", True, True),
            ("Different A.", "(book review)", True, False),
            ("Example A., Author B.", "(introduction)", True, False),
            ("Example A., Author B.", "(book review)", False, False),
        ]:
            with self.subTest(source=source, genre=genre, aligned=aligned):
                a = article(
                    "media",
                    [line(f"Рецензия на: {source} The Future of Broadcasting, 2018", 380)],
                    [
                        line(main, 160, 16, 16),
                        line(credit, 177, 14, 16),
                        line(genre, 192, 12),
                        line("Reviewer D.", 230, 12, 16, 3, x=243 if aligned else 36),
                    ],
                )
                value, _ = headings._english_title(a)
                self.assertEqual(value, main + (" " + credit + " " + genre if accept else ""))

    def test_event_line_requires_bilingual_heading_and_confirmed_endnote(self):
        main = "COMMUNITY AND POPULATION"
        event = "Round table of the journal Population (1982)"
        for year, raised, note, expected in [
            (1982, True, "15", True),
            (1983, True, "15", False),
            (1982, False, "15", False),
            (1982, True, "17", False),
        ]:
            with self.subTest(year=year, raised=raised, note=note):
                a = article(
                    "demography",
                    [
                        line("ОБЩЕСТВО И НАСЕЛЕНИЕ", 64, 14, 16),
                        line(f"Круглый стол журнала ({year})", 88, 14, 16),
                    ],
                    [
                        line(main, 64, 14, 16),
                        line(event + "15", 88, 11, 16),
                        line(note + " «Materials».", 724, 10),
                    ],
                )
                if raised:
                    a.pages[1]["note_markers"] = {"1": ["15", event]}
                meta = {}
                headings.apply(a, meta)
                self.assertEqual(meta["title_en"]["value"], main + (" " + event if expected else ""))

    def test_bilingual_review_keeps_original_script_and_ends_before_columns(self):
        got = sociology(
            "Рецензия на книгу: Автор. 2017.",
            line("Book Review: Т. Author (2017) New", 150, 12, 6, 3),
            line("Ideas, London.", 163, 12, 4, 3),
            line("AUTHOR, Ivan", 187, 11.4, 16, 4),
            line("Abstract", 187, 13.3, 16, 5, x=202),
        )
        self.assertEqual(got, "Markets and Prices Book Review: Т. Author (2017) New Ideas, London.")

    def test_no_unpaired_or_remote_book_review(self):
        ru = "Рецензия на книгу: Автор. 2017."
        for label, year, x, y in [
            (ru, 2002, 36, 150),
            ("Современные цены, 2017", 2017, 36, 150),
            (ru, 2017, 183, 150),
            (ru, 2017, 36, 186),
        ]:
            with self.subTest(label=label, year=year, x=x, y=y):
                got = sociology(label, line(f"Book Review: Author ({year}) Text", y, x=x))
                self.assertEqual(got, "Markets and Prices")

    def test_conference_uses_the_english_date_and_city_exactly_as_printed(self):
        got = sociology(
            "Конференция, Москва, 2018 г.",
            line("International Conference", 146, 13.3, 16, 2),
            line("19–22 April 2018, Moscow", 161, 14, 16, 2),
            line("Abstract", 186, 13.3, 16, 3, x=202),
        )
        self.assertEqual(got, "Markets and Prices International Conference 19–22 April 2018, Moscow")
        self.assertEqual(
            sociology("Конференция, 2018 г.", line("Editors and Contributors, 2018", 146, 13.3, 16)),
            "Markets and Prices",
        )

    def test_lifespan_requires_the_same_dates_in_both_languages(self):
        ru = "25 апреля 1932 — 2 июля 2016"
        for y in (2016, 2015):
            date = f"25 April 1932 — 2 July {y}"
            got = sociology(ru, line(date, 146, 13.3, 16, 3, 200, 361), main="Ivan Petrovich Petrov")
            self.assertEqual(got, "Ivan Petrovich Petrov" + (" " + date if y == 2016 else ""))

    def test_merged_ocr_review_preserves_byline_boundary_and_skips_previous_footer(self):
        review = "РЕЦЕНЗИЯ НА: НОВЫЕ ИДЕИ, 2018."
        a, meta = ocr_review(review + " ^{1}", review)
        self.assertEqual(meta["title"]["value"], "ВОЗВРАЩЕНИЕ К ОБЩЕНИЮ " + review)
        self.assertEqual(
            meta["title_en"]["value"], "RETHINKING COMMUNICATION REVIEW FOR THE BOOK: NEW IDEAS, 2018"
        )
        self.assertEqual(meta["title_en"]["page"], 2)
        self.assertEqual(a.title_rows[-1].bottom, 205)

    def test_merged_ocr_review_needs_two_channels_and_pdf_agreement(self):
        review = "РЕЦЕНЗИЯ НА: НОВЫЕ ИДЕИ, 2018."
        wrong = review.replace("2018", "2017")
        for embedded, other in [(review, wrong), (wrong, review)]:
            a, meta = ocr_review(review, embedded, other)
            self.assertEqual(meta["title"]["value"], "ВОЗВРАЩЕНИЕ К ОБЩЕНИЮ")

    def test_section_adds_only_an_attached_centered_date(self):
        for x, y, append in [(222, 147, True), (36, 147, False), (222, 179, False)]:
            a = article(
                "foresight",
                [
                    line("Международная конференция", 50, 14, 16),
                    line("СЕКЦИЯ", 89, 15),
                    line("Наука и экономика", 114, 23, 16),
                    line("1–2 мая 2018 г.", y, 11.6, x=x, end=x + 156),
                ],
            )
            self.assertEqual(headings.band(a)[-1].text, "1–2 мая 2018 г." if append else "Наука и экономика")
