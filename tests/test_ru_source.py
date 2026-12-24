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
