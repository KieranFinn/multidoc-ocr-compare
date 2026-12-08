# -*- coding: utf-8 -*-
"""1124 第三轮 · 刊源真伪与假绿纠正的合成回归测试。

规则边界全部用构造文本表达，不绑定 doc-id、人名或论文题目。
"""
import os
import sys
import unittest

PIPE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PIPE)

from metapy import issue as grammar  # noqa: E402


def _field(value=None, uid=None, source="regex"):
    return {"value": value, "uid": uid,
            "confidence": {"level": "mid", "source": source}}


class JournalSourceRound3Test(unittest.TestCase):

    def test_reference_heading_is_not_journal(self):
        line = "<참고문헌>"
        source = [(p, None, line) for p in range(3)]
        trusted = {(p, grammar._fold(line)) for p in range(3)}
        res = {"journal": _field()}
        grammar._apply_running_journal(res, source, set(), trusted_lines=trusted)
        self.assertIsNone(res["journal"]["value"])

    def test_reference_author_string_is_not_journal(self):
        line = ('Dustman, C., F. Casanova & J. D. R. Wright(2003), '
                '\u201cThe impact of collaboration\u201d, Research Policy, 32(4).')
        source = [(0, "u0", line)]
        res = grammar.extract(source, 1, set())
        self.assertIsNone(res["journal"]["value"])
        self.assertIsNone(res["journal_en"]["value"])

    def test_article_running_title_is_not_journal(self):
        title = "교양과 예술에 대한 인류의 자기 교육: 유희와 평등의 방법"
        running = "교양과 예술에 대한 미적 교육론"
        main = title.split(":", 1)[0].strip()
        excluded = {grammar._fold(main)}
        source = [(p, "u%d" % p, running) for p in range(4)]
        trusted = {"u%d" % p for p in range(4)}
        res = {"journal": _field()}
        grammar._apply_running_journal(res, source, excluded, trusted_uids=trusted)
        self.assertIsNone(res["journal"]["value"])

    def test_real_looking_name_only_in_reference_is_not_journal(self):
        line = ('박지훈·이정우(2022), 「중소기업의 혁신」, '
                '『지식경영연구』, 제24권 제3호, pp. 1-30.')
        source = [(20, "u20", line)]
        res = grammar.extract(source, 21, set(), in_ref_pages={20})
        self.assertIsNone(res["journal"]["value"])
        self.assertIsNone(res["journal_en"]["value"])

    def test_strong_editorial_note_year_is_preserved(self):
        pdata = {
            9: {"h": 1200, "in_ref": False, "unified": [
                {"uid": "u9", "type": "Footnote", "box": [0, 0, 0, 0],
                 "main_text": "접수일: 2024년 1월 2일, 게재확정일: 2024년 11월 28일"}]},
        }
        res = {"year": _field()}
        grammar._editorial_year_priority(res, pdata, [])
        self.assertEqual(2024, res["year"]["value"])
        self.assertEqual("pub_date_fn", res["year"]["confidence"]["source"])

    def test_reference_year_does_not_beat_printed_acceptance_date(self):
        ref_line = ('Alvarez, S. A., Barney, J. B., and Anderson, P. (2013), '
                    '\u201cForming and exploiting opportunities\u201d.')
        pdata = {
            0: {"h": 1500, "in_ref": False, "unified": [
                {"uid": "u0", "type": "Footnote", "box": [0, 0, 0, 0],
                 "main_text": "접수일: 2023년 7월 10일, 심사의뢰일: 2023년 7월 10일, "
                              "게재확정일: 2023년 12월 28일"}]},
            33: {"h": 1500, "in_ref": True, "unified": [
                {"uid": "u33", "type": "Text", "box": [0, 0, 0, 0],
                 "main_text": ref_line}]},
        }
        res = {"year": _field(2013, "u33", "regex")}
        grammar._editorial_year_priority(res, pdata, [(33, "u33", ref_line)])
        self.assertEqual(2023, res["year"]["value"])
        self.assertEqual("pub_date_fn", res["year"]["confidence"]["source"])


if __name__ == "__main__":
    unittest.main()
