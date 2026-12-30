"""Printed abstract boundaries and mixed delimiters. No corpus or network required."""

import unittest

from layoutx.ru import summaries, terms
from layoutx.ru.source import Article


def row(y, text, size=12, x=50, width=440, bold=False, block=1):
    return [x, y, x + width, y + size, size, 16 if bold else 0, block, text]


def make(profile, rows, ocr=()):
    rows = list(rows)
    rows.extend(row(n, str(n), size=6) for n in range(8 - len(rows)))
    data = {"sha256": "", "pages": [{"w": 600, "h": 820, "lines": rows}]}
    a = Article(data, ".")
    a.profile = profile
    a._ocr[1] = {
        "w": 600,
        "h": 820,
        "unified": [{"box": [65, y, 530, y + 25], "main_text": text} for y, text in ocr],
    }
    return a


def lists(ru, en):
    rows = [row(210, "Ключевые слова: " + ru)]
    if en:
        rows.append(row(380, "Keywords: " + en, block=2))
    m = {}
    terms.apply(make("informatics", rows), m)
    return m


class TestPrintedKeywordLists(unittest.TestCase):
    def test_comparative_phrase_is_one_keyword_and_retains_printed_comma(self):
        for phrase in ("страхование иное, чем страхование жизни", "темы иные, чем экономика"):
            value = "премия, " + phrase + ", оценивание"
            with self.subTest(phrase=phrase):
                m = lists(value, "premium, non-life insurance, estimation")
                self.assertEqual(m["keywords"], ["премия", phrase, "оценивание"])
                self.assertEqual(m["keywords_lines"][0], "Ключевые слова: " + value)

    def test_parallel_count_does_not_override_a_comparative_clause(self):
        ru = "премия; страхование иное, чем страхование жизни; выборка"
        m = lists(ru, "premium; insurance; sample; estimates")
        self.assertEqual(m["keywords"], ru.split("; "))

    def test_printed_semicolon_and_matching_adjectival_lists_are_not_joined(self):
        for ru, en, sep in (
            (
                "кредит; инвестиционные; утилитарные и гибридные токены",
                "credit; investment; utility and hybrid tokens",
                "; ",
            ),
            ("история, культурная, общественная деятельность", "history, cultural, public activities", ", "),
        ):
            m = lists(ru, en)
            self.assertEqual(m["keywords"], ru.split(sep))
            self.assertEqual(m["keywords_en"], en.split(sep))

    def test_mixed_list_uses_its_own_words_and_retains_source_row(self):
        ru = "рынок; макроэкономика; развитие, прогноз, планирование"
        m = lists(ru, "market; macroeconomics; development; forecast; planning")
        self.assertEqual(m["keywords"], ["рынок", "макроэкономика", "развитие", "прогноз", "планирование"])
        self.assertEqual(m["keywords_lines"][0], "Ключевые слова: " + ru)

    def test_two_english_commas_and_parallel_semicolons(self):
        m = lists("обмен; печать; опыт; рост; практика", "exchange, printing; experience; growth, practice")
        self.assertEqual(m["keywords_en"], ["exchange", "printing", "experience", "growth", "practice"])

    def test_ambiguous_lists_keep_the_original_grouping(self):
        for ru, en in (
            ("торговля; спрос, предложение", None),
            ("торговля; спрос, предложение", "trade; demand; supply; business"),
            ("торговля; спрос, предложение", "trade, demand, supply"),
            ("торговля; спрос, предложение", "trade; demand, supply"),
            ("торговля; «спрос, предложение»", "trade; demand; supply"),
            ("торговля; модель (спрос, предложение)", "trade; demand; supply"),
            ("выбор; право, которое действует", "choice; right; law"),
            ("размер; микро-, малые предприятия", "size; micro; small"),
            ("ресурсы; знания, навыки и умения", "resources; knowledge; skills"),
            ("рынок; цена 3,14", "market; value; cost"),
        ):
            with self.subTest(ru=ru, en=en):
                self.assertEqual(lists(ru, en)["keywords"], ru.split("; "))

    def test_stray_delimiter_does_not_create_or_infer_an_item(self):
        m = lists("торговля;, прогноз; рынок", "trade; development; forecast; market")
        self.assertEqual(m["keywords"], ["торговля", "прогноз", "рынок"])


class TestPrintedAbstracts(unittest.TestCase):
    def test_possessive_apostrophe_at_a_line_break_is_preserved(self):
        a = make(
            "sociology",
            [row(135, "One of the reforms’"), row(149, "targets was the wage of police officers.")],
        )
        self.assertEqual(
            summaries.assemble(a.rows(1)[:2], article=a),
            "One of the reforms’ targets was the wage of police officers.",
        )

    def test_corporate_cross_page_english_column_keeps_both_margins(self):
        head = "The first part presents a detailed analysis of the entire sample."
        a = make(
            "corporate",
            [
                row(650, "Abstract", size=14, x=460, width=80, bold=True),
                row(728, head, x=84),
                row(777, "This includes payments", x=84),
                row(787, "1 Author affiliation", size=10, x=84),
                row(805, "31", x=36),
            ],
        )
        b = make(
            "corporate",
            [
                row(8, "Folio and title", size=12.6),
                row(33, "and profits in crisis years.", x=84),
                row(48, "The article then discusses several policy implications.", x=84),
                row(83, "Key words: profit; crisis", size=10, x=94),
            ],
        )
        a.pages.append(b.pages[0])
        a.count = 2
        a._ocr[2] = {}
        m = {}
        terms.apply(a, m)
        summaries.apply(a, m)
        self.assertEqual(
            m["abstract_en"]["value"],
            head
            + " This includes payments and profits in crisis years. The article then discusses several policy implications.",
        )
        self.assertEqual(a.evidence["abstract_en"]["page_end"], 2)

    def test_corporate_cross_page_russian_lead_does_not_take_the_author_note(self):
        a = make(
            "corporate",
            [
                row(730, "Исследование посвящено экономике регионов и их развитию.", x=84),
                row(758, "Для этого автор изучил", x=84),
                row(782, "1 Преподаватель факультета", size=10, x=84),
            ],
        )
        b = make(
            "corporate",
            [
                row(34, "отчеты за последние три года.", x=84),
                row(74, "Ключевые слова: экономика; регион", x=94, size=10),
            ],
        )
        a.pages.append(b.pages[0])
        a.count = 2
        a._ocr[2] = {}
        m = {}
        terms.apply(a, m)
        summaries.apply(a, m)
        self.assertIn("Для этого автор изучил отчеты", m["abstract"]["value"])
        self.assertNotIn("Преподаватель", m["abstract"]["value"])

    def test_english_two_column_conference_lead_requires_printed_title(self):
        a = make("foresight", [row(95, "Русская часть материала о конференции.")])
        b = make(
            "foresight",
            [
                row(255, "Здесь завершена основная русская часть публикации."),
                row(420, "International Conference", size=17, bold=True),
                row(455, "C", size=42, width=27),
                *[
                    row(456 + j * 13, text, x=60, size=10, width=215)
                    for j, text in enumerate(
                        ("ommunities", "from different countries", "discussed", "new policies", "related to")
                    )
                ],
                *[
                    row(456 + j * 13, text, x=318, size=10, width=215)
                    for j, text in enumerate(
                        (
                            "education and",
                            "research.",
                            "The final session",
                            "considered",
                            "further cooperation.",
                        )
                    )
                ],
                row(790, "Форсайт", size=9),
            ],
        )
        a.pages.append(b.pages[0])
        a.count = 2
        a._ocr[2] = {}
        self.assertFalse(summaries.find(a, True))
        a.evidence["title_en"] = {"page": 2, "quote": "International Conference"}
        m = {}
        summaries.apply(a, m)
        self.assertEqual(
            m["abstract_en"]["value"],
            "Communities from different countries discussed new policies related to education and research. "
            "The final session considered further cooperation.",
        )
        self.assertEqual(a.evidence["abstract_en"]["rule"], "ru_translated_lead")
        a.pages[1]["lines"].pop(-2)
        self.assertFalse(summaries.find(a, True))

    def test_ocr_word_edit_requires_exact_remaining_text(self):
        start = "The presentation describes the main findings of this study. " * 6
        end = "The results are examined in the following sections. " * 6
        for scanned, printed, expected in (
            ("than", "that", "that"),
            ("the roots", "roots", "roots"),
            ("some roots", "roots", "some roots"),
            ("them", "then.", "them"),
            ("than", "then", "then"),
            ("than", "thin.", "than"),
            ("that", "this", "that"),
        ):
            native = "Abstract: " + "".join((start + printed + end).split()) + "Keywords: findings"
            a = make("media", [row(310, native)], [(320, start + scanned + end)])
            line = a.ocr_lines(1)[0]
            self.assertEqual(summaries._media_spelling(a, line).text, (start + expected + end).strip())

    def test_short_acknowledgements_header_precedes_the_word_list(self):
        body = "This article describes how communities and local organizations work together."
        for label in ("Acknowledgements", "Acknowledgments"):
            a = make(
                "sociology",
                [
                    row(210, "Abstract", x=190, width=180, bold=True),
                    row(234, body),
                    row(270, label, size=13.3, width=100, bold=True, block=2),
                    row(295, "This study received a grant.", block=3),
                    row(330, "Keywords: communities; participation", block=4),
                ],
            )
            m = {}
            terms.apply(a, m)
            summaries.apply(a, m)
            self.assertEqual(m["abstract_en"]["value"], body)

    def test_running_text_about_acknowledgements_is_kept(self):
        body = "Acknowledgements can help researchers track the impact of social networks."
        a = make(
            "sociology",
            [row(210, "Abstract"), row(235, body), row(290, "Keywords: social networks; research")],
        )
        m = {}
        terms.apply(a, m)
        summaries.apply(a, m)
        self.assertEqual(m["abstract_en"]["value"], body)

    def test_misplaced_ocr_heading_must_match_whole_native_body(self):
        first = "The article explores different approaches to technology in education."
        last = "Students' experiences help explain the results."
        ocr = first + " Abstract: " + last
        native = (first + last).replace(" ", "").replace("'", "’")
        for printed, expected in [
            ("Abstract: " + native + "Keywords: education", first + " " + last.replace("'", "’")),
            ("Abstract: " + native, first),
            ("Abstract: " + native.replace("Students", "Teachers") + "Keywords: education", first),
            ("Abstract: " + native.replace("’", "") + "Keywords: education", first),
        ]:
            a = make("media", [row(100, printed)], [(110, ocr)])
            self.assertEqual(summaries._media_body(a, a.ocr_lines(1)[0], ocr), expected)

    def test_control_glyph_needs_both_matching_context_and_a_separate_note(self):
        text = "Авторы изучили историю публикаций журнала\x04. В результате получена новая информация."
        restored = text.replace("\x04", "2")
        for ocr, expected in [
            ([(120, restored), (590, "2 См.: другой выпуск.")], restored),
            ([(120, restored)], text),
            ([(120, restored), (590, "1 См.: другой выпуск.")], text),
            ([(120, restored.replace("журнала", "книги")), (590, "2 См.: другой выпуск.")], text),
        ]:
            self.assertEqual(summaries._school_marker(make("school", [], ocr), text), expected)


if __name__ == "__main__":
    unittest.main()
