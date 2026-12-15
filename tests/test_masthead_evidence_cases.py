# -*- coding: utf-8 -*-
"""刊名版面证据用例: 双语刊头拆分、卷期边界、页眉噪声、跨页补抽。

全部用真实形态的合成样本, 不绑文档 ID/刊名常量表, 不依赖正式产物。
"""
import io
import json
import os
import shutil
import tempfile
import unittest

from metapy import issue as grammar
from layoutx import masthead


def _res():
    return {key: {"value": None, "uid": None,
                  "confidence": {"level": "low", "source": "regex"}}
            for key in ("journal", "journal_en", "year", "volume", "issue", "pages")}


class MastheadEvidenceTests(unittest.TestCase):

    def test_bilingual_two_line_masthead(self):
        src = [(0, "u0", "한국심리학회지 : 임상심리 연구와 실제"),
               (0, "u0", "Clinical Psychology in Korea: Research and Practice"),
               (0, "u0", "2025, Vol. 11, No. 3, 381-399"),
               (1, "u1", "한국심리학회지 : 임상심리 연구와 실제")]
        res = grammar.extract(src, 2, set(), lang="ko")
        self.assertEqual(res["journal"]["value"], "한국심리학회지 : 임상심리 연구와 실제")
        self.assertEqual(res["journal_en"]["value"],
                         "Clinical Psychology in Korea: Research and Practice")

    def test_bilingual_colon_line_with_volume(self):
        src = [(0, "u0", "한국심리학회지: 코칭 Korean Journal of Coaching Psychology "
                        "2024. Vol. 8, No. 2, 1-33 https://doi.org/10.51457/kjcp.2024.08.8.2.1")]
        res = grammar.extract(src, 1, set(), lang="ko")
        self.assertEqual(res["journal"]["value"], "한국심리학회지: 코칭")
        self.assertEqual(res["journal_en"]["value"], "Korean Journal of Coaching Psychology")

    def test_tongkwan_and_bare_ho_boundaries(self):
        self.assertEqual(grammar._jname_from_line("범죄수사학연구 통권 제23호 pp. 5~26"),
                         ("범죄수사학연구", None))
        self.assertEqual(grammar._jname_from_line("106 기록과 정보·문화 연구 20호"),
                         ("기록과 정보·문화 연구", None))

    def test_season_issue_is_a_printed_journal_boundary(self):
        self.assertEqual(masthead._primary_journal_cue("범죄수사학연구 통권 제23호"),
                         ("범죄수사학연구", "citation"))
        self.assertEqual(masthead._primary_journal_cue("188 • 중소기업정책연구(2025년 여름호)"),
                         ("188 • 중소기업정책연구", "citation"))
        self.assertEqual(masthead._primary_journal_cue("중소기업정책연구(2025년 여름호)"),
                         ("중소기업정책연구", "citation"))
        self.assertEqual(masthead._primary_journal_cue("중소기업정책연구(2025년 통권호)"),
                         ("중소기업정책연구(2025년 통권호)", None))

    def test_running_band_uses_relative_page_edges(self):
        self.assertTrue(masthead._running_band(3, [100, 1620, 500, 1650], 1754))
        self.assertTrue(masthead._running_band(3, [100, 20, 500, 60], 1754))
        self.assertFalse(masthead._running_band(3, [100, 800, 500, 850], 1754))
        self.assertFalse(masthead._running_band(0, [100, 1620, 500, 1650], 1754))

    def test_running_noise_never_becomes_journal(self):
        res = _res()
        src = [(p, "u%d" % p, "OPEN ACCESS") for p in range(3)]
        src += [(p, "v%d" % p, "© Some Publisher") for p in range(3)]
        src += [(p, "w%d" % p, "Fig. 3") for p in range(3)]
        src += [(p, "x%d" % p, "Table 2") for p in range(3)]
        self.assertFalse(grammar._apply_running_journal(res, src, set()))
        self.assertIsNone(res["journal"]["value"])

    def test_english_only_positive_not_split_or_cleared(self):
        src = [(0, "u0", "Clinical Psychology in Korea: Research and Practice"),
               (1, "u1", "Clinical Psychology in Korea: Research and Practice")]
        res = grammar.extract(src, 2, set(), lang="ko")
        self.assertEqual(res["journal"]["value"],
                         "Clinical Psychology in Korea: Research and Practice")
        self.assertEqual(res["journal_en"]["value"], res["journal"]["value"])
        self.assertNotRegex(res["journal"]["value"], r"[가-힣]")

    def test_header_prefix_long_line(self):
        self.assertEqual(
            grammar._header_journal_prefix(
                "The Korean Journal of Archival, Information and Cultural Studies "
                "vol.20, June. 2025. 105~129."),
            (None, "The Korean Journal of Archival, Information and Cultural Studies"))

    def test_cross_page_masthead_with_volume_evidence(self):
        src = [(0, "u0", "ACADEMY OF ASIAN BUSINESS REVIEW Vol. 11, No. 1. JUNE 2025"),
               (1, "u1", "ACADEMY OF ASIAN BUSINESS REVIEW, JUNE 2025")]
        res = _res()
        self.assertEqual(grammar._apply_cross_page_masthead(res, src, set()),
                         "ACADEMY OF ASIAN BUSINESS REVIEW")
        self.assertEqual(res["journal"]["value"], "ACADEMY OF ASIAN BUSINESS REVIEW")
        self.assertEqual(res["journal_en"]["value"], "ACADEMY OF ASIAN BUSINESS REVIEW")
        self.assertEqual(res["journal"]["uid"], "u0")

    def test_cross_page_without_evidence_stays_empty(self):
        for src in (
            [(0, "u0", "ACADEMY OF ASIAN BUSINESS REVIEW Vol. 11, No. 1. JUNE 2025")],
            [(0, "u0", "ACADEMY OF ASIAN BUSINESS REVIEW"),
             (1, "u1", "ACADEMY OF ASIAN BUSINESS REVIEW")],
        ):
            res = _res()
            self.assertIsNone(grammar._apply_cross_page_masthead(res, src, set()))
            self.assertIsNone(res["journal"]["value"])
            self.assertIsNone(res["journal_en"]["value"])

    def test_existing_values_are_not_overwritten(self):
        res = _res()
        res["journal"] = {"value": "기존刊名", "uid": "keep",
                          "confidence": {"level": "high", "source": "doi_registry"}}
        res["journal_en"] = {"value": "Existing Journal", "uid": "keep",
                             "confidence": {"level": "high", "source": "doi_registry"}}
        src = [(0, "u0", "ACADEMY OF ASIAN BUSINESS REVIEW Vol. 11, No. 1. JUNE 2025"),
               (1, "u1", "ACADEMY OF ASIAN BUSINESS REVIEW, JUNE 2025")]
        grammar._apply_cross_page_masthead(res, src, set())
        grammar._apply_running_journal(res, src, set())
        self.assertEqual(res["journal"]["value"], "기존刊名")
        self.assertEqual(res["journal_en"]["value"], "Existing Journal")

    def test_channel_header_corrects_one_character_ocr_error(self):
        res = _res()
        res["journal"] = {"value": "한국비데이터학회지", "uid": "u0",
                          "confidence": {"level": "mid", "source": "regex"}}
        rows = [("mineru", "Page-header", "한국빅데이터학회지 <sup>부수</sup>제10권 제1호, 2025"),
                ("dots", "Page-header", "한국비데이터학회지\n제10권 제1호, 2025"),
                ("paddle", "Page-header", "한국빅데이터학회지\n제10권 제1호, 2025")]
        audit = masthead._correct_channel_ocr_typo(res, rows)
        self.assertEqual(res["journal"]["value"], "한국빅데이터학회지")
        self.assertEqual(res["journal"]["confidence"]["level"], "high")
        self.assertEqual(set(audit["channels"]), {"mineru", "paddle"})

    def test_channel_header_removes_one_glued_character(self):
        res = _res()
        res["journal"] = {"value": "한국빅데이터학회지디", "uid": "u0",
                          "confidence": {"level": "mid", "source": "regex"}}
        rows = [("dots", "Page-header", "한국비데이터학회지\n제8권 제1호, 2023"),
                ("paddle", "Page-header", "한국빅데이터학회지\n제8권 제1호, 2023")]
        audit = masthead._correct_channel_ocr_typo(res, rows)
        self.assertEqual(res["journal"]["value"], "한국빅데이터학회지")
        self.assertEqual(res["journal"]["confidence"]["level"], "mid")
        self.assertEqual(set(audit["channels"]), {"paddle"})

    def test_channel_ocr_repair_rejects_unanchored_or_real_name_changes(self):
        for old, kind, line in [
                ("한국비데이터학회지", "Text", "한국빅데이터학회지 제8권 제1호, 2023"),
                ("한국비데이터학회지", "Page-header", "한국빅데이터학회지"),
                ("한국비데이터학회지", "Page-header", "한국빅데이터논문지 제8권 제1호, 2023")]:
            res = _res()
            res["journal"] = {"value": old, "uid": "u0",
                              "confidence": {"level": "mid", "source": "regex"}}
            self.assertIsNone(masthead._correct_channel_ocr_typo(res, [("paddle", kind, line)]))
            self.assertEqual(res["journal"]["value"], old)

    def test_end_to_end_masthead_from_synthetic_unified(self):
        root = tempfile.mkdtemp(prefix="masthead_evidence_")
        try:
            doc = "synthetic"
            d = os.path.join(root, doc)
            udir = os.path.join(d, "unified")
            os.makedirs(udir)

            def block(uid, page, typ, text, box):
                return {"uid": uid, "page": page, "box": box, "type": typ,
                        "cross_page": None, "members": [], "readings": [],
                        "main_text": text, "divergence": None, "confidence": {},
                        "review": None}

            pages = {
                0: {"doc": doc, "page": 0, "w": 1200, "h": 1754, "in_ref": False,
                    "unified": [
                        block("u0_0", 0, "Page-header",
                              "ACADEMY OF ASIAN BUSINESS REVIEW Vol. 11, No. 1. JUNE 2025\n"
                              "www.kci.go.kr", [100, 20, 900, 60]),
                        block("u0_1", 0, "Page-header", "OPEN ACCESS",
                              [900, 20, 1100, 45])]},
                1: {"doc": doc, "page": 1, "w": 1200, "h": 1754, "in_ref": False,
                    "unified": [
                        block("u1_0", 1, "Page-header",
                              "ACADEMY OF ASIAN BUSINESS REVIEW, JUNE 2025",
                              [100, 20, 700, 50]),
                        block("u1_1", 1, "Page-header", "OPEN ACCESS",
                              [900, 20, 1100, 45])]},
            }
            for p, data in pages.items():
                with io.open(os.path.join(udir, "page_%d.json" % p), "w",
                             encoding="utf-8") as fh:
                    json.dump(data, fh, ensure_ascii=False)
            with io.open(os.path.join(d, "metadata.json"), "w", encoding="utf-8") as fh:
                json.dump({"doc": doc, "title": {"value": "Funding Success"},
                           "authors": []}, fh, ensure_ascii=False)
            result, audit = masthead.extract_masthead(doc, root)
            self.assertEqual(result["journal"]["value"], "ACADEMY OF ASIAN BUSINESS REVIEW")
            self.assertEqual(result["journal_en"]["value"], "ACADEMY OF ASIAN BUSINESS REVIEW")
            self.assertIsNotNone(audit["layout_candidate_count"])
        finally:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
