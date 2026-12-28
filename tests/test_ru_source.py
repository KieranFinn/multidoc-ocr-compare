"""Russian metadata regressions with synthetic layouts, no corpus or network required."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import qc
import viewer
from layoutx import ru
from layoutx.ru import check, summaries, terms
from layoutx.ru.source import Article, Line, join


def row(y, s, size=12, x=71, *, bold=False, italic=False, block=1):
    return [x, y, x + 230, y + size, size, 16 * bold + 2 * italic, block, s]


def article(profile, *pages):
    pages = [list(p) for p in pages]
    for page in pages:
        page.extend(row(12 + i, str(i), 6) for i in range(8 - len(page)))
    a = Article({"pages": [{"w": 600, "h": 830, "lines": p} for p in pages], "sha256": "a" * 64}, ".")
    a._ocr = {p: {} for p in range(1, len(pages) + 1)}
    a.profile = profile
    return a


class TestRussianContent(unittest.TestCase):
    def test_evidence_ends_at_furthest_folio_and_keeps_primary_location(self):
        a = article("foresight", [row(120, "Author")], [row(220, "2/3")], [row(360, "3/3")])
        proof = [a.rows(p)[0] for p in (2, 3, 1)]
        m = {}
        a.set(m, "pages", "1–3", proof, "cross_checked")
        self.assertEqual(m["pages"]["page"], 2)
        self.assertEqual(a.evidence["pages"]["page_end"], 3)
        self.assertEqual(a.evidence["pages"]["source_pages"], [1, 2, 3])

    def test_front_matter_uses_intact_words_in_same_pdf(self):
        a = article("hse", [row(330, "Денежно-кредитной политики. Научного проекта. MIDAS models.")])
        for left, right, result in (
            ("денежно-", "кредитной", "денежно-кредитной"),
            ("научно-", "го", "научного"),
            ("MI-", "DAS models", "MIDAS models"),
            ("ФИНАНСОВО-", "КРЕДИТНОЙ", "ФИНАНСОВО-КРЕДИТНОЙ"),
            ("PR-", "практики", "PR-практики"),
            ("Каплана-", "Мейера", "Каплана-Мейера"),
            ("1930-", "е годы", "1930-е годы"),
            ("2000-", "2005 гг.", "2000-2005 гг."),
            ("мо-", "ниторинг", "мониторинг"),
            ("кино-", "и медиа", "кино- и медиа"),
            ("ИТ-", "и бизнес", "ИТ- и бизнес"),
            ("small-", "and medium-sized", "small- and medium-sized"),
            ("XIX-", "НАЧАЛЕ XX", "XIX- НАЧАЛЕ XX"),
            ("XIX-", "XX", "XIX-XX"),
        ):
            with self.subTest(left=left, right=right):
                self.assertEqual(join([left, right], article=a), result)
        self.assertEqual(join(["ESG- ТРАНСФОРМАЦИИ"], article=a), "ESG-ТРАНСФОРМАЦИИ")
        self.assertEqual(join(["В КОНЦЕ XIX- НАЧАЛЕ XX"], article=a), "В КОНЦЕ XIX- НАЧАЛЕ XX")
        # A different PDF and other parsers have no such evidence.
        self.assertEqual(join(["денежно-", "кредитной"], article=article("hse", [])), "денежнокредитной")
        self.assertEqual(join(["денежно-", "кредитной"]), "денежнокредитной")

    def test_keywords_keep_raw_evidence_and_do_not_eat_ocr_bibliography(self):
        a = article(
            "society",
            [row(210, "Ключевые слова: Каплана-"), row(225, "Мейера, GR-"), row(240, "практики.")],
        )
        m = {}
        terms.apply(a, m)
        self.assertEqual(m["keywords"], ["Каплана-Мейера", "GR-практики"])
        self.assertEqual(m["keywords_lines"], ["Ключевые слова: Каплана-Мейера, GR-практики."])
        self.assertIn("Каплана- Мейера", a.evidence["keywords"]["quote"])
        rows = [
            Line(2, *row(135, "Keywords: television, digital TV, TV channel audience share", block=-1)),
            Line(2, *row(147, "Petrov (2022). " * 55, block=-2)),
        ]
        _, values, proof = terms._candidate(rows, 0, a)
        self.assertEqual(values[-1], "TV channel audience share")
        self.assertEqual(proof, rows[:1])

    def test_hse_first_page_header_limit_does_not_clip_continuation(self):
        a = article(
            "hse",
            [row(103, "Посторонняя строка", 10), row(500, "В статье изучается влияние следова-", 10)],
            [
                row(65, "ЭКОНОМИЧЕСКИЙ ЖУРНАЛ", 10),
                row(89, "ния простой стратегии на результат.", 10),
                row(103, "Важный вывод.", 10),
                row(125, "Приведены рекомендации.", 10),
                row(160, "Ключевые слова: метод, оценка", 10),
            ],
        )
        m = {}
        terms.apply(a, m)
        summaries.apply(a, m)
        self.assertEqual(
            m["abstract"]["value"],
            "В статье изучается влияние следования простой стратегии на результат. "
            "Важный вывод. Приведены рекомендации.",
        )
        self.assertEqual(a.evidence["abstract"]["page_end"], 2)

    def test_sociology_uses_the_whole_abstract_block_beside_a_short_sidebar(self):
        a = article(
            "sociology",
            [
                row(200, "Abstract", 12, 215, block=2),
                row(225, "The study explains how the data was col-", 12, 215, block=3),
                row(240, "lected from participant observations.", 12, 36, block=3),
                row(255, "More data followed.", 12, 36, block=3),
                row(225, "Translated into Russian by", 12, 36, block=10),
                row(410, "Higher School of Economics", 12, 36, block=11),
                row(430, "Keywords: data, research", 12, 36, block=4),
            ],
        )
        m = {}
        terms.apply(a, m)
        summaries.apply(a, m)
        self.assertEqual(
            m["abstract_en"]["value"],
            "The study explains how the data was collected from participant observations. More data followed.",
        )

    def test_media_footnote_and_publication_notice_are_outside_the_abstract(self):
        a = article(
            "media",
            [
                row(570, "Аннотация:", 11),
                row(595, "В статье исследуется вклад выдающихся авторов", 11),
                row(693, "1 См. Иванов (2016) История развития.", 10),
            ],
            [
                row(140, "в развитие науки и образования.", 11),
                row(158, "Оригинал статьи опубликован в другом издании.", 11),
                row(205, "Ключевые слова: авторы, исследование", 12),
            ],
        )
        m = {}
        terms.apply(a, m)
        summaries.apply(a, m)
        self.assertEqual(
            m["abstract"]["value"], "В статье исследуется вклад выдающихся авторов в развитие науки и образования."
        )

    def test_conference_summary_without_keywords_stops_at_agenda_heading(self):
        first = "The international symposium was held in Moscow in November."
        second = "It brought together researchers from several institutions."
        a = article(
            "media",
            [
                row(220, "Abstract:", 11, bold=True),
                row(246, first, 11),
                row(272, second, 11),
                row(298, "Creative industries: theory and practice", 11, bold=True),
                row(311, "Moderator: the editor", 11),
            ],
        )
        self.assertEqual(summaries.assemble(summaries.find(a, True)), first + " " + second)

    def test_original_publication_notice_is_not_a_second_abstract_paragraph(self):
        first = "The paper discusses the history of social research and communication."
        a = article(
            "media",
            [
                row(210, "Abstract:", 11),
                row(240, first, 11),
                row(266, "The original article was published in another journal.", 11),
                row(290, "Keywords: communication, research", 12),
            ],
        )
        m = {}
        terms.apply(a, m)
        summaries.apply(a, m)
        self.assertEqual(m["abstract_en"]["value"], first)

    def test_demography_short_reply_requires_signed_lead_and_numbered_note(self):
        body = "Response to a review of a book on the evolution of population growth."
        for note, present in (("1 DAVIS CENTER FOR STUDIES.", True), ("References", False)):
            a = article(
                "demography",
                [],
                [
                    row(65, "A REPLY TO A REVIEW", 14, bold=True),
                    row(88, "IVAN IVANOV 1", 11),
                    row(115, body, 10, italic=True),
                    row(157, note, 7),
                ],
            )
            a.evidence["title_en"] = {"page": 2}
            m = {}
            summaries.apply(a, m)
            self.assertEqual(m["abstract_en"]["value"], body if present else None)
            if present:
                self.assertEqual(a.evidence["abstract_en"]["rule"], "ru_translated_lead")

    def test_media_paired_editorial_introduction_has_a_distinct_source(self):
        body = "In the following interview, our guest discusses the history of Russian television."
        a = article(
            "media",
            [row(120, "ОТ РЕДАКЦИИ:")],
            [row(135, "FROM THE EDITORIAL:"), row(158, body), row(200, "Keywords: interview, TV")],
        )
        m = {}
        terms.apply(a, m)
        summaries.apply(a, m)
        self.assertEqual(m["abstract_en"]["value"], body)
        self.assertEqual(a.evidence["abstract_en"]["rule"], "ru_editorial_lead_en")
        self.assertFalse(m["abstract"]["value"])

    def test_media_ocr_header_must_not_swallow_a_translated_continuation(self):
        header = "[Научные статьи] Авторы статьи о телевидении и цифровом вещании"
        first = "The article discusses changes to the audience of TV channels"
        last = "(including regional media) in two different markets."
        label = "Keywords: digital TV, media"
        footer = "© Коммуникации. Медиа. Дизайн, Том 5, №1, 2020"

        def ocr(*blocks):
            return {
                "w": 600, "h": 830,
                "unified": [
                    {"uid": str(y), "box": [80, y, 510, y + 12], "main_text": text} for y, text in blocks
                ],
            }

        pages = [
            {"w": 600, "h": 830, "lines": [row(35, "Текст статьи")]},
            {"w": 600, "h": 830, "lines": [row(320, "Abstract:" + first.replace(" ", ""))]},
            {"w": 600, "h": 830, "lines": [row(118, last.replace(" ", "") + label)]},
        ]
        a = Article({"pages": pages, "sha256": "a" * 64}, ".")
        a.profile = "media"
        a._ocr = {
            1: {},
            2: ocr((40, header), (260, "Abstract:"), (320, first + " " + footer)),
            3: ocr((52, header + " " + last), (180, label)),
        }
        m = {}
        terms.apply(a, m)
        summaries.apply(a, m)
        self.assertEqual(m["abstract_en"]["value"], first + " " + last)
        self.assertEqual(a.evidence["abstract_en"]["page"], 2)
        self.assertEqual(a.evidence["abstract_en"]["page_end"], 3)
        self.assertEqual(m["abstract_en"]["evidence"]["source"], "unified")
        # An OCR-only guess without matching characters in the embedded layer
        # must not be accepted by this recovery rule.
        a._ocr[3] = ocr((52, header + " " + last.replace("two", "nine")), (180, label))
        self.assertEqual(summaries.find(a, True), [])
        a._ocr[2] = ocr((260, "Abstract:"), (320, footer + " " + first + "."))
        a._ocr[2]["unified"].append({"box": [80, 490, 510, 510], "main_text": label})
        a.terms = {"keywords_en": (["TV", "media"], [a.ocr_lines(2)[-1]])}
        self.assertEqual(summaries.assemble(summaries.find(a, True)), first + ".")

    def test_preserves_language_and_combines_wrap(self):
        a = article(
            "society",
            [
                row(185, "Ключевые слова:", 14),
                row(206, "развитие, проектное", 14, italic=True, block=2),
                row(226, "финансирование, модель,", 14, italic=True, block=3),
                row(246, "рост.", 14, italic=True, block=4),
                row(410, "Keywords: growth, models", 14),
            ],
        )
        m = {"keywords": ["growth", "models"]}
        terms.apply(a, m)
        self.assertEqual(m["keywords"], ["развитие", "проектное финансирование", "модель", "рост"])
        self.assertEqual(m["keywords_en"], ["growth", "models"])
        self.assertEqual(a.evidence["keywords"]["page"], 1)

    def test_english_is_never_substituted(self):
        a = article(
            "media",
            [
                row(
                    120, "Обзор первого международного симпозиума по истории исследований сферы коммуникации."
                ),
                row(325, "Abstract: This is a paper on economic growth and the history of research."),
                row(410, "Keywords: economy, growth"),
            ],
        )
        m = {"keywords": ["economy", "growth"], "abstract": {"value": "English text only."}}
        terms.apply(a, m)
        summaries.apply(a, m)
        self.assertFalse(m["keywords"])
        self.assertFalse(m["abstract"]["value"])
        self.assertEqual(set(a.absences), {"keywords", "abstract"})
        self.assertTrue(m["abstract_en"]["value"])
        self.assertNotIn("keywords_en", a.absences)

    def test_lost_marker_requires_review(self):
        a = article(
            "media",
            [
                row(
                    100, "По итогам общественных обсуждений доклада предложены отдельные направления работы."
                ),
                row(190, "Аннотация: текст."),
                row(301, "Ключевые слова:"),
                row(387, "Введение"),
            ],
        )
        m = {}
        terms.apply(a, m)
        summaries.apply(a, m)
        self.assertFalse(a.absences)
        self.assertIn("abstract", a.flags)
        self.assertIn("keywords", a.flags)

    def test_unreadable_pages_cannot_be_exempt(self):
        a = article("media", [])
        m = {}
        terms.apply(a, m)
        summaries.apply(a, m)
        self.assertFalse(a.absences)
        self.assertTrue(a.flags)

    def test_wrapped_term_is_not_a_label(self):
        a = article("foresight", [row(700, "Ключевые слова: технология; анализ; патентное цитирование")])
        m = {}
        terms.apply(a, m)
        self.assertEqual(m["keywords"][-1], "патентное цитирование")

    def test_mixed_alphabet_keeps_printed_form_in_audit(self):
        a = article("foresight", [row(210, "Keywords: сompetitive intelligence, governance")])
        m = {}
        terms.apply(a, m)
        self.assertEqual(m["keywords_en"][0], "competitive intelligence")
        self.assertIn("сompetitive", a.evidence["keywords_en"]["quote"])

    def test_cross_page_and_italic_lines(self):
        a = article(
            "corporate",
            [
                row(395, "Исследование показывает, как получить оценку вероятности бан-"),
                row(776, "1 Доктор экономических наук", 10),
            ],
            [
                row(49, "кротства. Корпоративное управление влияет на развитие предприятия.", italic=True),
                row(85, "Ключевые слова: риск, развитие.", size=10),
            ],
        )
        m = {}
        terms.apply(a, m)
        summaries.apply(a, m)
        self.assertIn("банкротства.", m["abstract"]["value"])
        self.assertNotIn("Доктор", m["abstract"]["value"])
        self.assertEqual(a.evidence["abstract"]["page_end"], 2)

    def test_drop_cap_and_hyphenation(self):
        lines = [Line(1, *row(230, "В", 40)), Line(1, *row(231, "эпоху быстрых изменений"))]
        self.assertEqual(summaries.assemble(lines), "В эпоху быстрых изменений")
        self.assertEqual(
            join(["Мо-", "ниторинг социально-", "экономической се\x8a", "рии"]),
            "Мониторинг социально-экономической серии",
        )

    def test_graphic_boundary_uses_page_geometry(self):
        a = article(
            "informatics",
            [
                row(451, "Графическая аннотация", 10),
                row(489, "Графическое содержание статьи.", 10),
                row(240, "Аннотация", 10),
                row(
                    258,
                    "Рассмотрены вопросы анализа экономической информации и методы обработки данных.",
                    9.8,
                ),
                row(710, "Ключевые слова: анализ, информация.", 9),
            ],
        )
        m = {}
        terms.apply(a, m)
        summaries.apply(a, m)
        self.assertEqual(
            m["abstract"]["value"],
            "Рассмотрены вопросы анализа экономической информации и методы обработки данных.",
        )

    def test_unknown_journal_falls_back_to_original_metadata(self):
        a = article(None, [row(105, "Обзор средств информационного анализа")])
        m = {"doc": "Example", "title": {"value": "Test"}}
        audit = {}
        self.assertFalse(ru.extract(a, m, audit))
        self.assertNotIn("ru_extraction", m)
        self.assertEqual(m["title"]["value"], "Test")
        self.assertEqual(audit, {})


def published():
    m = {k: {"value": "данные"} for k, _ in qc.QC_REQUIRED}
    m.update(
        doc="Example",
        volume={"value": None},
        authors=[{"name": "А. А. Петров"}],
        keywords=["развитие"],
        affiliations=["Институт"],
        references=[{"raw": "Книга"}],
        footnote_refs=[{"raw": "Примечание"}],
    )
    m["ru_extraction"] = {
        "doc": "Example",
        "profile": "society",
        "version": 1,
        "sha256": hashlib.sha256(b"printed").hexdigest(),
        "page_count": 2,
        "absent": {"volume": {"pages": [1, 2], "rule": "ru_numbered_only", "reason": "本篇只标期号。"}},
    }
    return m


class TestRussianQC(unittest.TestCase):
    def test_metrics_keep_unresolved_values_in_denominator(self):
        statuses = {k: "extracted" for k, _ in qc.QC_GROUPS}
        rows = [
            {"doc": "A", "status": dict(statuses, volume="not_printed"), "problems": []},
            {"doc": "B", "status": dict(statuses, volume="review"), "problems": []},
        ]
        result = check.summarize(rows)
        self.assertEqual(result["total"], 24)
        self.assertEqual(result["coverage"], 22 / 23)
        self.assertEqual(result["raw_rate"], 22 / 24)
        self.assertEqual(result["fields"]["volume"]["coverage"], 0)
        self.assertEqual(result["pass_rate"], 0)
        self.assertEqual(result["with_absences"], 1)
        self.assertEqual(result["other_failures"], 1)
        self.assertEqual(result["pending"]["A"]["not_printed"], ["卷"])

    def test_annotations_fail_even_with_full_coverage(self):
        statuses = {k: "extracted" for k, _ in qc.QC_GROUPS}
        rows = [
            {"doc": "A", "status": statuses, "problems": [], "annotations": ["刊载冲突"]},
            {"doc": "B", "status": statuses, "problems": []},
            {
                "doc": "C",
                "status": dict(statuses, volume="not_printed"),
                "problems": [],
                "annotations": ["有人工备注"],
            },
        ]
        result = check.summarize(rows)
        self.assertEqual(result["coverage"], 1)
        self.assertEqual(result["fully_populated"], 2)
        self.assertEqual(result["passed"], 1)
        self.assertEqual(result["not_passed"], 2)
        self.assertEqual(result["annotated_only"], 1)
        self.assertEqual(result["with_absences"], 1)
        self.assertEqual(set(result["pending"]), {"A", "C"})

    def test_absent_flag_or_special_annotation_blocks_pass_even_if_body_ok(self):
        m = published()
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(qc, "_body_stats", return_value=(True, "俄语")),
        ):
            qr = qc.qc_of("Example", tmp, meta=m)
            self.assertEqual(qr["issues"], ["卷"])
            self.assertEqual(qr["level"], "bad")
            self.assertNotEqual(qr["label"], "✔")
            m["volume"] = {"value": 3}
            m["ru_extraction"]["flags"] = {"imprint_pages": "核对页码"}
            flagged = qc.qc_of("Example", tmp, meta=m)
            self.assertEqual(flagged["issues"], ["有标注待核对"])
            self.assertIn("核对页码", qc.source_details(flagged))
            self.assertEqual(qc.with_manual_note(flagged, "")["level"], "bad")
            m["ru_extraction"]["flags"] = {}
            with mock.patch.object(qc, "_special_type", return_value="书评"):
                self.assertEqual(qc.qc_of("Example", tmp, meta=m)["level"], "bad")
            self.assertEqual(qc.qc_of("Example", tmp, meta=m)["label"], "✔")

    def test_workspace_annotations_invalidate_cache_without_editing_metadata(self):
        m = published()
        m.update(volume={"value": 1}, year={"value": "2020"}, title={"value": "Рынок"})
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(qc, "_body_stats", return_value=(True, "俄语")),
        ):
            root = Path(tmp)
            folder = root / "out" / "Example"
            folder.mkdir(parents=True)
            file = folder / "metadata.json"
            file.write_text(json.dumps(m), encoding="utf-8")
            notes = root / "gui_notes.json"
            catalog = root / "manifest.csv"

            def check_result():
                return qc.qc_cached("Example", str(folder.parent))

            good = check_result()
            self.assertEqual(good["label"], "✔")
            notes.write_text('{"Example":"人工核对"}', encoding="utf-8")
            marked = check_result()
            self.assertTrue(marked["has_manual_note"])
            self.assertEqual(marked["level"], "bad")
            self.assertEqual(qc.with_manual_note(marked, "")["label"], "✔")
            self.assertFalse(good["issues"])
            self.assertTrue(marked["issues"])
            notes.write_text('{"Example":"   "}', encoding="utf-8")
            self.assertEqual(check_result()["label"], "✔")
            catalog.write_text("文件名,标题,年份\nExample.pdf,Дети,2019\n", encoding="utf-8-sig")
            discrepant = check_result()
            self.assertEqual(discrepant["level"], "bad")
            self.assertEqual(len(discrepant["source_warnings"]), 2)
            self.assertEqual(discrepant["field_status"]["year"], "extracted")
            self.assertIn("质检未通过", viewer._meta_overview(m, body_chars=1000, out_dir=folder.parent))
            catalog.write_text("文件名,标题,年份\nExample.pdf,Рынок,2020\n", encoding="utf-8-sig")
            self.assertEqual(check_result()["label"], "✔")
            self.assertEqual(json.loads(file.read_text(encoding="utf-8")), m)

    def test_missing_entire_document_is_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            uploads = Path(tmp) / "uploads"
            uploads.mkdir()
            (uploads / "NoOutput.pdf").write_bytes(b"file")
            result = check.run(tmp)
            self.assertEqual(result["documents"], 1)
            self.assertEqual(result["unresolved"], 12)
            self.assertEqual(result["coverage"], 0)

    def test_documented_absence_is_listed_and_does_not_mask_later_edits(self):
        m = published()
        self.assertEqual(qc.source_status(m)["source_absent"], {"卷": "本篇只标期号。"})
        m["volume"] = {"value": 12}
        self.assertFalse(qc.source_status(m)["source_absent"])
        self.assertEqual(qc.source_status(m)["field_status"]["volume"], "extracted")

    def test_invalid_absence_evidence_and_english_copy_fail(self):
        m = published()
        m["ru_extraction"]["absent"]["volume"]["pages"] = [3]
        m["keywords"] = m["keywords_en"] = ["Growth"]
        m["keywords_lines"] = ["Ключевые слова: развитие"]
        m["references"] = [{"raw": " "}]
        q = qc.source_status(m)
        self.assertEqual(q["field_status"]["volume"], "missing")
        self.assertEqual(q["field_status"]["keywords"], "review")
        self.assertEqual(q["field_status"]["references"], "review")
        m["keywords"] = []
        self.assertEqual(qc.source_status(m)["field_status"]["keywords"], "missing")

    def test_no_raw_ner_or_manual_note_shortcut(self):
        m = published()
        m["affiliations"] = []
        m["authors"][0]["affiliation"] = "Оборванное название"
        m["entities"] = [{"kind": "org", "value": "Организация"}]
        self.assertEqual(qc.source_status(m)["field_status"]["affiliations"], "missing")
        m["ru_extraction"]["flags"] = {"volume": "Сверить"}
        self.assertEqual(qc.source_status(m)["field_status"]["volume"], "review")

    def test_footnote_or_citation_group(self):
        m = published()
        m["footnote_refs"] = []
        self.assertEqual(qc.source_status(m)["field_status"]["citations_or_footnotes"], "missing")
        m["citation_spans"] = [{"sentence": "См. [1]."}]
        self.assertEqual(qc.source_status(m)["field_status"]["citations_or_footnotes"], "extracted")

    def test_changed_original_reopens_record_and_body_requirement_stays_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "uploads").mkdir()
            path = root / "uploads" / "Example.pdf"
            path.write_bytes(b"printed")
            article_dir = root / "out" / "Example"
            (article_dir / "unified").mkdir(parents=True)
            m = published()
            (article_dir / "metadata.json").write_text(json.dumps(m), encoding="utf-8")
            with mock.patch.object(qc, "_body_stats", return_value=(False, "俄语")):
                qr = qc.qc_cached("Example", str(root / "out"))
                self.assertEqual(qr["issues"], ["卷", "正文"])
                self.assertIn("卷", qr["source_note"])
                path.write_bytes(b"different PDF")
                stale = qc.qc_cached("Example", str(root / "out"))
                self.assertIn("卷", stale["issues"])
                self.assertFalse(stale["source_absent"])

    def test_viewer_explains_original_absence_and_escapes_text(self):
        m = published()
        m["ru_extraction"]["absent"]["volume"]["reason"] = "仅标期号 <test>"
        markup = viewer._meta_overview(m, body_chars=1000)
        self.assertIn("原文未列卷", markup)
        self.assertIn("仅标期号 &lt;test&gt;", markup)
        self.assertIn("✗ 卷", markup)
        self.assertIn("质检未通过", markup)

    def test_non_russian_metadata_unaffected(self):
        m = published()
        m.pop("ru_extraction")
        self.assertEqual(qc.source_status(m), {})
