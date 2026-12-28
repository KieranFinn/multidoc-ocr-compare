"""A source omission can affect applicability, never the document's pass label."""

import tempfile
import unittest
from pathlib import Path

from unittest.mock import patch


import qc
from layoutx.ru import check, status


def _article(lang):
    doc = lang.upper() + "_000001"
    m = {k: {"value": "verde"} for k, _ in qc.QC_REQUIRED}
    m.update(
        doc=doc,
        keywords=["art"],
        authors=[{"name": "Ana Alves"}],
        affiliations=["Université de Nantes"],
        references=[{"raw": "A. Alves (1999). Recherches. Paris."}],
        citation_spans=[{"sentence": "Selon Alves (1999), …"}],
        footnote_refs=[],
    )
    m["latin_extraction"] = {
        "version": status.VERSION,
        "doc": doc,
        "profile": lang,
        "sha256": "a" * 64,
        "page_count": 4,
        "first_page": 1,
        "last_page": 4,
        "flags": {},
        "absent": {},
    }
    return m


_CASES_TEST_MARKED_DOCUMENT_IS_NEVER_PASSED = ["fr", "pt"]

_CASES_TEST_CROSS_PROFILE_AND_MISSING_PAGE_DO_NOT_EXEMPT_A_FIELD = ["fr", "pt"]

_CASES_TEST_UNVERIFIED_LAYOUT_CANNOT_SUBSTITUTE_RAW_LINES_OR_ENTITIES_FOR_FIELDS = ["ru", "pt", "fr"]


class LatinSourceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_path = Path(tmp.name)

    def test_marked_document_is_never_passed(self):
        for _case_index, lang in enumerate(_CASES_TEST_MARKED_DOCUMENT_IS_NEVER_PASSED):
            with self.subTest(lang=lang):
                tmp_path = self.tmp_path / ("case" + str(_case_index))
                tmp_path.mkdir()
                m = _article(lang)
                with (
                    patch.object(qc, "_body_stats", return_value=(True, "未知")),
                    patch.object(qc, "_special_type", return_value=""),
                ):
                    work = tmp_path / "out"
                    work.mkdir()
                    q = qc.qc_of(m["doc"], str(work), meta=m)
                    assert q["label"] == "✔"
                    assert qc.with_manual_note(q, "请核实作者名单")["level"] == "bad"
                    m["latin_extraction"]["flags"]["author_affiliation"] = "无法核实作者所属单位。"
                    q = qc.qc_of(m["doc"], str(work), meta=m)
                    assert q["level"] == "bad" and q["issues"] == ["有标注待核对"]
                    assert all(v == "extracted" for v in q["field_status"].values())
                    assert qc.with_manual_note(q, "")["level"] == "bad"
                    assert "所属单位" in qc.source_details(q)

    def test_cross_profile_and_missing_page_do_not_exempt_a_field(self):
        for _case_index, lang in enumerate(_CASES_TEST_CROSS_PROFILE_AND_MISSING_PAGE_DO_NOT_EXEMPT_A_FIELD):
            with self.subTest(lang=lang):
                tmp_path = self.tmp_path / ("case" + str(_case_index))
                tmp_path.mkdir()
                m = _article(lang)
                m["volume"] = None
                detail = m["latin_extraction"]
                note = {"pages": [1], "rule": "ru_no_volume", "reason": "未列卷号。"}
                detail["absent"]["volume"] = note
                assert not qc.source_status(m)["source_absent"]
                note.update(rule=lang + "_no_volume", pages=[5])
                assert qc.source_status(m)["field_status"]["volume"] == "missing"
                note.update(pages=[2])
                with patch.object(qc, "_body_stats", return_value=(True, "未知")):
                    q = qc.qc_of(m["doc"], str(tmp_path), meta=m)
                    assert q["source_absent"] == {"卷": "未列卷号。"}
                    assert q["level"] == "bad"
                    assert q["field_status"]["volume"] == "not_printed"
                    detail["flags"]["volume"] = "存在不明卷号"
                    q = qc.qc_of(m["doc"], str(tmp_path), meta=m)
                    assert not q["source_absent"]
                    assert q["field_status"]["volume"] == "review"

    def test_total_denominator_keeps_uncertainty_and_discards_only_verified_absence(self):
        m = _article("fr")
        m["volume"] = None
        meta = m["latin_extraction"]
        meta["absent"]["volume"] = {"rule": "fr_no_volume", "pages": [1], "reason": "只刊期号。"}
        meta["flags"]["pages"] = "起页未核实。"
        row = qc.source_status(m)
        result = check.summarize(
            [
                {
                    "doc": m["doc"],
                    "status": row["field_status"],
                    "problems": [],
                    "annotations": row["source_warnings"],
                }
            ]
        )
        assert result["coverage"] == 10 / 11 and result["passed"] == 0
        assert result["extracted"] == 10 and result["unresolved"] == 1 and result["not_printed"] == 1

    def test_mixed_or_stale_records_cannot_certify_absences(self):
        m = _article("pt")
        m["ru_extraction"] = m["latin_extraction"].copy()
        assert not status.record(m)
        del m["ru_extraction"]
        m["latin_extraction"]["doc"] = "OTHER"
        assert not status.record(m)

    def test_gap_without_evidence_is_noted_but_never_exempted(self):
        m = _article("fr")
        m["keywords"] = []
        m["latin_extraction"]["flags"]["year"] = "页眉和存档日期不一致"
        q = qc.source_status(m)
        assert q["field_status"]["keywords"] == "missing"
        assert q["field_status"]["year"] == "review"
        assert "待核对关键词、出版年" in q["source_note"]
        assert not q["source_absent"]
        assert "请复核原文" in qc.source_details(q)

    def test_unrecognized_layout_never_claims_an_original_omission(self):
        tmp_path = self.tmp_path
        m = _article("pt")
        del m["latin_extraction"]
        m["authors"] = []
        with patch.object(qc, "_body_stats", return_value=(True, "葡萄牙语")):
            record = qc.qc_of(m["doc"], str(tmp_path), meta=m)
        assert record["level"] == "bad"
        assert "待核对作者" in record["source_note"]
        assert "原文未列" not in record["source_note"]
        assert not record.get("source_absent")

    def test_unverified_layout_cannot_substitute_raw_lines_or_entities_for_fields(self):
        for _case_index, lang in enumerate(_CASES_TEST_UNVERIFIED_LAYOUT_CANNOT_SUBSTITUTE_RAW_LINES_OR_ENTITIES_FOR_FIELDS):
            with self.subTest(lang=lang):
                tmp_path = self.tmp_path / ("case" + str(_case_index))
                tmp_path.mkdir()
                m = _article(lang)
                del m["latin_extraction"]
                m["keywords"] = []
                m["keywords_lines"] = ["sample terms"]
                m["affiliations"] = []
                m["authors"][0]["affiliation"] = "Example institute"
                m["issue"] = {"value": None, "confidence": {"source": "volume_only"}}
                m["citation_spans"] = [{"sentence": "  "}]
                with patch.object(qc, "_body_stats", return_value=(True, "未知")):
                    result = qc.qc_of(m["doc"], str(tmp_path), meta=m)
                assert result["level"] == "bad"
                assert result["issues"] == ["关键词", "机构", "期", "引文句/脚注"]
                assert "待核对关键词、机构、期、引文句/脚注" in result["source_note"]
                assert not result.get("source_absent")
                assert list(result["field_status"].values()).count("missing") == 4

    def test_partial_copy_keeps_unverifiable_fields_in_denominator(self):
        tmp_path = self.tmp_path
        from types import SimpleNamespace

        from layoutx.latin.evidence import review_incomplete_source

        m = _article("fr")
        m["issue"] = {"value": 9}
        detail = m["latin_extraction"]
        for k in ("volume", "references", "affiliations", "citations_or_footnotes"):
            detail["absent"][k] = {"pages": [2], "rule": "fr_test", "reason": "未见此项"}
        m.update(volume=None, references=[], affiliations=[], citation_spans=[])
        article = SimpleNamespace(
            language="fr",
            absences=detail["absent"],
            flags=detail["flags"],
            evidence={"issue": {"rule": "fr_hal_serial", "quote": "Revue, 2020, 9, pp.1-20."}},
            changes={},
        )
        review_incomplete_source(article, m)
        assert len(article.absences) == 4
        article.incomplete_source = "第 2 页只有图表"
        review_incomplete_source(article, m)
        with patch.object(qc, "_body_stats", return_value=(True, "法语")):
            result = qc.qc_of(m["doc"], str(tmp_path), meta=m)
        assert not result["source_absent"]
        assert result["source_body_review"] and "正文待核对" in result["issues"]
        assert "原件不完整" in result["source_note"] and result["level"] == "bad"
        assert list(result["field_status"].values()).count("review") == 5
