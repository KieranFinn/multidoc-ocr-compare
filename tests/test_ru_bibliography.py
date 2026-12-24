"""Regression tests for Russian printed references and their body citations."""

import unittest

from layoutx.ru import bibliography
from layoutx.ru.source import Article


def line(text, y, size=12, x=65, block=1):
    return [x, y, x + min(300, max(5, len(text) * 4)), y + size, size, 0, block, text]


def article(profile, *pages):
    a = Article({"sha256": "", "pages": [{"w": 600, "h": 840, "lines": p} for p in pages]}, ".")
    a.profile = profile
    a._ocr = {p: {} for p in range(1, a.count + 1)}
    return a


def merged_span(sentence, marker, kind="numeric"):
    start = sentence.index(marker)
    return dict(
        page=1,
        uid="tail",
        sentence=sentence,
        raw=sentence,
        kind=kind,
        citation_text=marker,
        offset=[start, start + len(marker)],
        linked_refs=[],
        confidence="unlinked",
        n_candidates=0,
    )


def continued_article(first, second, *remaining):
    # Both pages need enough printed text to be used independently of OCR.
    a = article(
        "society",
        [
            line("Для оценки результатов исследования использованы данные государственных органов.", 490),
            line(first, 580),
        ],
        [
            line(second, 130),
            line("Средние значения показателей рассчитаны за весь период наблюдения по каждой группе.", 180),
            *remaining,
        ],
    )
    for page, text, y, cross in (
        (1, first + " " + second, 580, dict(role="tail", spans=True)),
        (2, second, 130, dict(role="head", merged_into="tail")),
    ):
        block = dict(
            uid=cross["role"], main_text=text, type="Text", box=[65, y, 365, y + 12], cross_page=cross
        )
        a._ocr[page] = dict(w=600, h=840, unified=[block])
    return a


class RussianBibliographyTests(unittest.TestCase):
    def test_ocr_tail_duplicates_only_the_marker_on_the_following_page(self):
        for first, expected in (("Исходные данные", [2]), ("Исходные данные [1]", [1, 2])):
            with self.subTest(first=first):
                second = "представлены в исследовании [1]."
                a = continued_article(
                    first,
                    second,
                    line("Список литературы", 300),
                    line("1. Петров В. Новые данные // Журнал науки. 2020. С. 12–20.", 330),
                )
                m = dict(citation_spans=[merged_span(first + " " + second, "[1]")])
                bibliography.apply(a, m)
                spans = m["citation_spans"]
                self.assertEqual([s["page"] for s in spans], expected)
                self.assertEqual(spans[-1]["uid"], "head")
                for s in spans:
                    self.assertEqual(s["linked_refs"][0]["index"], 0)
                    self.assertEqual(s["sentence"][slice(*s["offset"])], "[1]")

    def test_ocr_only_match_moves_to_printed_page_with_original_offset(self):
        first = "Метод исследования был"
        second = "описан ранее (Smith, 2013)."
        a = continued_article(first, second)
        original = merged_span(first + " " + second, "(Smith, 2013)", "parenthetical")
        m = dict(citation_spans=[original.copy()])
        bibliography.apply(a, m)
        self.assertEqual(m["citation_spans"], [dict(original, page=2, uid="head")])

    def test_recommended_citation_after_keywords_is_not_a_body_citation(self):
        keywords = "Keywords: science"
        citation = "Citation: Petrov A. (2023) A study of science."
        a = article(
            "society",
            [line(keywords, 170), line(citation, 190), line("Данные исследования [1].", 240)],
            [line("Список литературы", 300), line("1. Петров В. Наука // Журнал науки. 2019.", 330)],
        )
        m = dict(citation_spans=[merged_span(keywords + "\n" + citation, "A. (2023)", "narrative")])
        bibliography.apply(a, m)
        self.assertEqual([s["citation_text"] for s in m["citation_spans"]], ["[1]"])

    def test_note_fragments_and_folios_do_not_displace_real_short_notes(self):
        a = article("media", [line("Основные результаты экономического исследования.", 150)])
        full = "В формуле коэффициент равен половине исходного значения."
        blocks = []
        notes = []
        for uid, kind, box, num, raw, source in (
            ("full", "Footnote", [55, 620, 460, 660], "18", full, "<sup>18</sup> " + full),
            ("math", "Footnote", [180, 640, 230, 654], "0", "M f = 0,5", "<sub>0</sub> M f = 0,5"),
            ("ibid", "Footnote", [55, 670, 180, 686], "19", "Там же.", "<sup>19</sup> Там же."),
            (
                "link",
                "Footnote",
                [55, 700, 460, 744],
                "25",
                "См.",
                "<sup>25</sup> См.\nhttps://example.org/a",
            ),
            ("folio", "Page-number", [490, 770, 520, 790], "12", "5", "125"),
            ("footer", "Page-footer", [60, 770, 90, 790], "63", "", "63"),
        ):
            blocks.append(dict(uid=uid, type=kind, box=box, main_text=source))
            notes.append(dict(page=1, uid=uid, box=box, num=num, raw=raw))
        a._ocr[1] = dict(w=600, h=840, unified=blocks)
        m = dict(footnote_refs=notes)
        bibliography.apply(a, m)
        self.assertEqual(
            [(n["num"], n["raw"]) for n in m["footnote_refs"]],
            [("18", full), ("19", "Там же."), ("25", "См. https://example.org/a")],
        )
        self.assertEqual(m["footnote_ref_validation"]["entry_count"], 3)
        self.assertEqual(m["footnote_ref_validation"]["per_page"], {"1": 3})

    def test_split_heading_and_note_are_different_fields(self):
        a = article(
            "society",
            [
                line("Текст статьи со ссылкой [1, с. 52].", 110),
                line("Список", 210),
                line("использованных", 210, x=116),
                line("источников", 210, x=202),
                line("и литературы", 227),
                line("1.", 246),
                line("Петров А. Б. Новая модель // Журнал науки. 2020. № 2. С. 44–55.", 246, x=94),
                line("12 Иванов Борис Иванович – профессор кафедры экономики.", 730, 10),
                line("A NEW MODEL OF EDUCATION", 775, 18),
            ],
        )
        m = {"references": [dict(style="footnote", num="12", raw="Иванов Борис Иванович", page=1)]}
        bibliography.apply(a, m)
        self.assertEqual(len(m["references"]), 1)
        r = m["references"][0]
        self.assertEqual(r["authors"], ["Петров А. Б."])
        self.assertEqual((r["year"], r["title"], r["source"]), ("2020", "Новая модель", "Журнал науки"))
        self.assertEqual((r["issue"], r["pages"]), ("2", "44-55"))
        self.assertNotIn("Иванов", r["raw"])
        self.assertEqual(m["footnote_refs"][0]["num"], "12")
        self.assertEqual(m["citation_spans"][0]["linked_refs"][0]["index"], 0)

    def test_primary_language_and_hanging_indent(self):
        a = article(
            "hse",
            [
                line("Согласно исследованию [Лебедева, 2019], показатель вырос.", 150, 10),
                line("СПИСОК ЛИТЕРАТУРЫ", 240, 11),
                line("Лебедева В.В. Исследование", 270, 9, x=105),
                line("инфляции // Рынки. 2019. № 3. С. 15–32.", 281, 9, x=77),
                line("THE STUDY OF INFLATION", 376, 14),
                line("References", 480, 11),
                line("Lebedeva V.V. (2019). Study of inflation. Markets.", 510, 9, x=105),
            ],
        )
        m = {
            "references": [dict(page=1, style="authoryear", raw="Lebedeva V.V. (2019). Study of inflation.")]
        }
        bibliography.apply(a, m)
        self.assertEqual(len(m["references"]), 1)
        self.assertEqual(m["references"][0]["title"], "Исследование инфляции")
        s = m["citation_spans"][0]
        self.assertEqual(s["confidence"], "exact")
        self.assertEqual(s["sentence"][slice(*s["offset"])], "[Лебедева, 2019]")

    def test_previous_article_and_numbered_bibliography_are_not_notes(self):
        a = article(
            "corporate",
            [
                line("51. Baker M. (2017) A publication.", 50),
                line("52. Green B. (2014) Another publication.", 75),
                line("Название следующей статьи", 360, 14),
                line("Содержание [1].", 427),
                line("Список литературы", 482, 14),
                line("1. Green C. Price formation // Economics. 2018. Vol. 1.", 511),
            ],
        )
        m = {
            "footnote_refs": [
                dict(page=1, num="51", raw="Baker M. (2017) A publication.", box=[65, 50, 400, 62]),
                dict(page=1, num="1", raw="Green C. Price formation // Economics.", box=[65, 511, 400, 523]),
            ]
        }
        bibliography.apply(a, m)
        self.assertEqual([r["num"] for r in m["references"]], [1])
        self.assertEqual(m["footnote_refs"], [])
        self.assertEqual(m["footnote_ref_validation"]["entry_count"], 0)
        self.assertEqual(m["citation_spans"][0]["citation_text"], "[1]")

    def test_suppressed_previous_pages_and_translation_without_list(self):
        a = article(
            "informatics",
            [
                line("Литература", 200, 10),
                line("1. Roman A. Previous paper. 2007.", 260, 8),
            ],
            [
                line("Перевод статьи:", 40, 9),
                line("Аргумент [1] основан на данных [2].", 154, 10),
            ],
        )
        a.start = 2
        m = {"references": [dict(page=1, num=1, raw="Previous paper. 2007.")]}
        bibliography.apply(a, m)
        self.assertEqual(m["references"], [])
        self.assertEqual(a.absences["references"]["pages"], [2, 2])
        self.assertEqual([c["citation_text"] for c in m["citation_spans"]], ["[1]", "[2]"])
        self.assertTrue(all(c["linked_refs"] == [] for c in m["citation_spans"]))

    def test_bibliography_continues_past_footer_and_stops_before_byline(self):
        a = article(
            "informatics",
            [
                line("Анализ данных [1–2] показывает структуру системы.", 91, 10),
                line("Литература", 630, 10),
                line("1. Ivanov A.V. Information systems. M.: Press, 2021.", 680, 8),
                line("БИЗНЕС-ИНФОРМАТИКА №1", 766, 10),
            ],
            [
                line("2", 94, 8, x=60),
                line("Smith T. Statistical methods. Oxford: Press, 2022.", 94, 8, x=76),
                line("Об авторах", 144, 10),
                line("Петрова Мария Ивановна", 170, 10),
            ],
        )
        m = {}
        bibliography.apply(a, m)
        self.assertEqual([r["num"] for r in m["references"]], [1, 2])
        self.assertEqual(len(m["citation_spans"][0]["linked_refs"]), 2)
        self.assertNotIn("Петрова", m["references"][1]["raw"])

    def test_reference_groups_keep_all_unambiguous_targets(self):
        a = article(
            "informatics",
            [
                line("Результаты [1, 3–4] и [1, с. 3] согласуются.", 110, 10),
                line("Литература", 230, 10),
                *[line(f"{i}. Опыт применения метода. 2024. С. 1–6.", 240 + i * 15, 8) for i in range(1, 5)],
            ],
        )
        m = {}
        bibliography.apply(a, m)
        self.assertEqual(
            [[l["num"] for l in s["linked_refs"]] for s in m["citation_spans"]], [[1, 3, 4], [1]]
        )
        a = article(
            "hse",
            [
                line("Сопоставление оценок [Орлов, 2015; Петров, 2019] выявило различия.", 143, 10),
                line("Список литературы", 200, 11),
                line("Орлов В. Исследование труда // Экономика. 2015.", 225, 9, x=105),
                line("Петров К. Оценка труда // Экономика. 2019.", 240, 9, x=105),
            ],
        )
        m = {}
        bibliography.apply(a, m)
        self.assertEqual([v["index"] for v in m["citation_spans"][0]["linked_refs"]], [0, 1])

    def test_blank_native_layer_uses_ocr_note(self):
        a = article("media", [])
        a._ocr[1] = {
            "w": 600,
            "h": 840,
            "unified": [
                dict(
                    uid="body",
                    type="Text",
                    box=[60, 160, 400, 220],
                    main_text="Краткое сообщение о конференции в университете.",
                ),
                dict(
                    uid="note",
                    type="Footnote",
                    box=[60, 682, 400, 700],
                    main_text="$ ^{1} $Исследование выполнено при поддержке проекта.",
                ),
            ],
        }
        m = {}
        bibliography.apply(a, m)
        self.assertEqual(m["footnote_refs"][0]["uid"], "note")
        self.assertEqual(m["footnote_refs"][0]["num"], "1")
        self.assertIn("references", a.absences)
        self.assertNotIn("citations_or_footnotes", a.absences)

    def test_true_negative_and_unknown_have_separate_states(self):
        m = {}
        a = article("society", [line("Интервью с директором предприятия о современном образовании.", 140)])
        bibliography.apply(a, m)
        self.assertEqual(set(a.absences), {"references", "citations_or_footnotes"})
        self.assertIn("访谈", a.absences["references"]["reason"])
        a = article(
            "society", [line("Список литературы", 140), line("Нечитаемая строка с повреждением", 180)]
        )
        bibliography.apply(a, {})
        self.assertIn("references", a.flags)
        self.assertNotIn("references", a.absences)
        a = article("school", [])
        bibliography.apply(a, {})
        self.assertFalse(a.absences)
        self.assertEqual(set(a.flags), {"references", "citations_or_footnotes"})

    def test_reading_list_with_statutes_is_not_a_set_of_footnotes(self):
        a = article(
            "school",
            [
                line("Материал для урока права", 100, 10, x=128),
                line("Нормативные акты, рекомендуемые к прочтению", 220, 10),
                line("1. Конституция РФ.", 245, 10, x=128),
                line("2. Федеральный закон № 11 от 3 мая 2007 года.", 272, 10, x=128),
            ],
        )
        m = {}
        bibliography.apply(a, m)
        self.assertEqual([x["num"] for x in m["references"]], [1, 2])
        self.assertEqual(m["footnote_refs"], [])
        self.assertIn("citations_or_footnotes", a.absences)


if __name__ == "__main__":
    unittest.main()
