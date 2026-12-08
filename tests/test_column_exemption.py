# -*- coding: utf-8 -*-
"""第二轮收敛(2026-12-07)新增规则的针对性测试。

覆盖三处改动:
  1. layoutx/column_labels.py —— 印出栏目标签的体例判据(T1~T4 + 误报边界);
  2. qc.py —— 命中体例时只豁免「摘要」「关键词」, 其余缺项继续报红;
  3. layoutx/extract.py —— bracket_keywords 结果必须过 clean_keyword_values,
     prior_supported_value 不得让过不了清洗器的脏关键词借"渠道支持"自锁继承。
"""
import io
import json
import os
import sys
import tempfile
import unittest

PIPE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.join(PIPE, "layoutx")
sys.path.insert(0, PIPE)
sys.path.insert(0, HERE)

import compare                      # noqa: F401  触发 layoutx.extract 的直接脚本导入
import column_labels
import extract
import qc


def page(unified, h=1000):
    return {"page": 1, "w": 800, "h": h, "unified": unified}


def block(text, type_="Text", y=10, uid="u0_0"):
    return {"uid": uid, "type": type_, "box": [10, y, 700, y + 40],
            "main_text": text}


class ColumnLabelDetection(unittest.TestCase):
    """T1/T2: 只认首页顶部区或 Page-header 里的独立成行/方括号栏目词。"""

    def test_bracket_label_in_page_header(self):
        p = page([block("인문예술학회 논문집 [칼럼]\n『인문과 예술』 제18호 2025. 6.",
                        type_="Page-header")])
        hits = column_labels.front_column_labels([p])
        self.assertTrue(any(l[0] == "칼럼" and l[2] == "bracket" for l in hits))

    def test_standalone_label_line(self):
        p = page([block("특별기고", type_="Page-header")])
        hits = column_labels.front_column_labels([p])
        self.assertTrue(any(l[0] == "특별기고" for l in hits))

    def test_spaced_label_still_matches(self):
        p = page([block("서 평", type_="Text", y=20)])
        hits = column_labels.front_column_labels([p])
        self.assertTrue(any(l[0] == "서평" for l in hits))

    def test_markdown_heading_shell_unwrapped(self):
        p = page([block("## 목 차", type_="Section-header", y=20)])
        self.assertTrue(column_labels.has_toc_block([p]))

    def test_latex_shell_unwrapped(self):
        self.assertEqual(column_labels.unwrapped(r"$ \underline{\text{ABSTRACT}} $"),
                         "ABSTRACT")

    def test_prose_mention_does_not_trigger(self):
        """误报边界: 正文里"서평을 쓴다"这类叙述不是印出栏目标签。"""
        p = page([block("필자는 이 책에 대한 서평을 쓴다.", type_="Text", y=20)])
        self.assertEqual(column_labels.front_column_labels([p]), [])

    def test_body_far_down_does_not_trigger(self):
        """误报边界: 页面下部(>35%)的栏目词不算首页栏目。"""
        p = page([block("칼럼", type_="Text", y=900)])
        self.assertEqual(column_labels.front_column_labels([p]), [])

    def test_reference_mention_does_not_trigger(self):
        p = page([block("1) 김응교, 「서평」, 2023, 52쪽.", type_="Footnote", y=20)])
        self.assertEqual(column_labels.front_column_labels([p]), [])


class ColumnExemptionDecision(unittest.TestCase):
    """T3/T4: 特别寄稿需목차佐证; 原文印了摘要头/关键词头则一律不豁免。"""

    def test_whitelisted_label_exempts(self):
        front = [page([block("인문예술학회 논문집 [시론]", type_="Page-header")])]
        got = column_labels.column_exemption(front, front)
        self.assertIsNotNone(got)
        self.assertEqual(got["special_type"], "时论")
        self.assertEqual(got["exempt_fields"], ["摘要", "关键词"])

    def test_special_contribution_needs_toc(self):
        """『인문과 예술』[특별기고] 实印摘要 —— 只看标签不得豁免。"""
        front = [page([block("인문예술학회 논문집 [특별기고]", type_="Page-header")])]
        self.assertIsNone(column_labels.column_exemption(front, front))

    def test_special_contribution_with_toc_exempts(self):
        front = [page([block("특별기고", type_="Page-header"),
                       block("목 차", type_="Section-header", y=200, uid="u0_1")])]
        got = column_labels.column_exemption(front, front)
        self.assertIsNotNone(got)
        self.assertEqual(got["special_type"], "特稿")

    def test_abstract_head_blocks_exemption(self):
        """T4 反证: 原文印了摘要头 = 真抽取缺口, 照常报红。"""
        front = [page([block("인문예술학회 논문집 [칼럼]", type_="Page-header")])]
        allp = front + [page([block("국문초록", type_="Section-header", y=50)])]
        self.assertIsNone(column_labels.column_exemption(front, allp))

    def test_keyword_head_blocks_exemption(self):
        front = [page([block("인문예술학회 논문집 [서평]", type_="Page-header")])]
        allp = front + [page([block("주제어: 갑상선, 수술", type_="Text", y=50)])]
        self.assertIsNone(column_labels.column_exemption(front, allp))

    def test_abstract_head_on_later_page_blocks_exemption(self):
        front = [page([block("특별기고", type_="Page-header"),
                       block("목 차", type_="Section-header", y=200, uid="u0_1")])]
        allp = front + [page([block("[ABSTRACT]", type_="Page-header")])]
        self.assertIsNone(column_labels.column_exemption(front, allp))

    def test_erratum_exempts(self):
        front = [page([block("정오표", type_="Section-header", y=20)])]
        got = column_labels.column_exemption(front, front)
        self.assertIsNotNone(got)
        self.assertEqual(got["special_type"], "勘误")


class QcExemptionIntegration(unittest.TestCase):
    """qc_of 端到端: 只移除摘要/关键词, 其余缺项继续报红。"""

    def _doc(self, root, front_blocks, extra_pages=()):
        dd = os.path.join(root, "D1")
        os.makedirs(os.path.join(dd, "unified"), exist_ok=True)
        pages = [page(front_blocks)] + list(extra_pages)
        for i, p in enumerate(pages):
            with io.open(os.path.join(dd, "unified", "page_%d.json" % i), "w",
                         encoding="utf-8") as fh:
                json.dump(p, fh, ensure_ascii=False)
        meta = {"title": {"value": "T"}, "keywords": [], "abstract": {"value": None},
                "authors": [{"name": "김"}], "affiliations": ["성균관대학교"],
                "journal": {"value": "J"}, "year": {"value": 2024},
                "volume": {"value": 1}, "issue": {"value": 1},
                "pages": {"value": "1-10"}, "references": [{"raw": "r"}],
                "footnote_refs": [{"num": "1"}]}
        with io.open(os.path.join(dd, "metadata.json"), "w", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False)
        return dd

    def test_only_abstract_and_keywords_removed(self):
        with tempfile.TemporaryDirectory() as root:
            dd = self._doc(root, [block("인문예술학회 논문집 [칼럼]", type_="Page-header")])
            r = qc.qc_of("D1", out_dir=root, ner_root=os.path.join(root, "_ner"))
            self.assertNotIn("摘要", r["issues"])
            self.assertNotIn("关键词", r["issues"])
            self.assertIn("正文", r["issues"])       # 无 unified 正文块 → 仍报红
            self.assertEqual(r["special_type"], "专栏")
            self.assertIn("印出栏目标签", r["exempt"])

    def test_no_label_keeps_both_missing(self):
        with tempfile.TemporaryDirectory() as root:
            dd = self._doc(root, [block("https://doi.org/10.22820/jcl.11.1.202502.241",
                                        type_="Page-header")])
            r = qc.qc_of("D1", out_dir=root, ner_root=os.path.join(root, "_ner"))
            self.assertIn("摘要", r["issues"])
            self.assertIn("关键词", r["issues"])
            self.assertIsNone(r.get("exempt"))

    def test_printed_abstract_head_keeps_missing(self):
        with tempfile.TemporaryDirectory() as root:
            dd = self._doc(root,
                           [block("인문예술학회 논문집 [칼럼]", type_="Page-header")],
                           extra_pages=[page([block("국문초록", type_="Section-header")])])
            r = qc.qc_of("D1", out_dir=root, ner_root=os.path.join(root, "_ner"))
            self.assertIn("摘要", r["issues"])


class KeywordGarbageGuards(unittest.TestCase):
    """表格/网址残片不得当关键词, 也不得借"渠道支持"自锁继承。"""

    def test_cleaner_rejects_table_fragments(self):
        vals = ["tr><tr><td>수정 전(Error)<", "td><td>수정 후(Correction)<",
                '<table><tr><td colspan="2">도시재생<']
        self.assertEqual(extract.clean_keyword_values(vals), [])

    def test_bracket_keywords_rejects_html_table(self):
        html = ('<table><tr><td colspan="2">도시재생, 2023. Vol.9, No.3</td></tr>'
                '<tr><td>수정 전(Error)</td><td>수정 후(Correction)</td></tr>'
                '<tr><td>(절제목)1. 청년 1인 가구의 주거 문제</td>'
                '<td>(절제목)1. 코로나19 팬데믹의 도시적 맥락</td></tr></table>')
        p = page([block(html, type_="Table")])
        self.assertEqual(extract.bracket_keywords([p]), ([], []))

    def test_bracket_keywords_keeps_clean_bilingual_line(self):
        """清洗器闸门: 同一行里混入网址项, 网址必须被剔掉, 干净项保留。"""
        line = "[Thyroid/Surgery/www.example.com/갑상선/수술]"
        p = page([block(line, type_="Text", y=20)])
        ko, en = extract.bracket_keywords([p])
        self.assertEqual(ko, ["갑상선", "수술"])
        self.assertEqual(en, ["Thyroid", "Surgery"])

    def test_bracket_keywords_gate_blocks_all_dirty(self):
        """整行都是表格/网址残片时必须整体落空(不能像旧实现那样切出残片)。"""
        line = "[tr><tr><td>수정 전(Error)< /td><td>수정 후(Correction)< /갑상선/수술]"
        p = page([block(line, type_="Text", y=20)])
        self.assertEqual(extract.bracket_keywords([p]), ([], []))

    def test_prior_supported_rejects_url_fragment(self):
        with mock.patch.object(extract, "text_channel_support", return_value=3):
            self.assertFalse(extract.prior_supported_value(
                "D", "keywords", ["To=3", "(2024.04.26.방문)."]))

    def test_prior_supported_rejects_table_fragment(self):
        with mock.patch.object(extract, "text_channel_support", return_value=3):
            self.assertFalse(extract.prior_supported_value(
                "D", "keywords", ["tr><tr><td>수정 전(Error)<"]))

    def test_prior_supported_keeps_clean_keywords(self):
        with mock.patch.object(extract, "text_channel_support", return_value=3):
            self.assertTrue(extract.prior_supported_value(
                "D", "keywords", ["갑상선암", "수술적 치료"]))

    def test_url_fragment_pattern_is_tight(self):
        """误报边界: 正常关键词(含连字符/数字/括号)不得被当成 URL 残片。"""
        for v in ("COVID-19", "SARS-CoV-2", "기계학습(machine learning)", "제16호"):
            self.assertIsNone(extract._KW_URL_FRAGMENT.match(v), v)
            self.assertIsNone(extract._KW_ACCESS_DATE.match(v), v)


from unittest import mock   # noqa: E402  (放最后, 上面已用到)


if __name__ == "__main__":
    unittest.main(verbosity=2)
