# -*- coding: utf-8 -*-
r"""ODPS a_keywords 中独立 \N 空标记过滤的回归测试（使用合成行，不读工作簿）。"""

import os
import sys
import unittest

PIPE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PIPE)

from odps.build_report import list_key, odps_fields  # noqa: E402


def list_status(local, odps):
    """keywords_en 列表判定（与 compare 的列表集合规则一致，仅用于状态回归）。"""
    left = {list_key(x, "keywords_en") for x in local}
    right = {list_key(x, "keywords_en") for x in odps}
    if not left and not right:
        return "empty"
    if not left:
        return "odps"
    if not right:
        return "layout"
    return "format" if left == right else "diff"


def make_row(keywords, **overrides):
    row = {
        "a_title": "제목", "a_title_en": "Title",
        "a_abstract": "요약", "a_abstract_en": "Abstract",
        "j_title": "저널", "authors_raw": "[]", "a_keywords": keywords,
        "a_year": "2020", "a_volume": "1", "a_issue": "2",
        "a_page_range": "1-10", "a_first_page": "1", "a_last_page": "10",
        "a_page_count": "10", "references_raw": "[]",
    }
    row.update(overrides)
    return row


class OdpsKeywordNullTest(unittest.TestCase):
    def test_whole_field_placeholder_is_removed(self):
        data = odps_fields(make_row("\\N"))
        self.assertEqual(data["keywords"], [])
        self.assertEqual(data["keywords_en"], [])
        self.assertEqual(list_status([], data["keywords_en"]), "empty")

    def test_json_list_and_whitespace_variants(self):
        for raw in ("\\N", " \\N ", "\\ N", "\t\\N ", '["\\\\N", "English"]'):
            with self.subTest(raw=raw):
                data = odps_fields(make_row(raw))
                self.assertEqual(data["keywords"], [])
                self.assertEqual(data["keywords_en"], [] if raw != '["\\\\N", "English"]' else ["English"])

    def test_placeholder_inside_mixed_list_keeps_valid_items(self):
        data = odps_fields(make_row("한국어, \\N, English;생물학"))
        self.assertEqual(data["keywords"], ["한국어", "생물학"])
        self.assertEqual(data["keywords_en"], ["English"])

    def test_placeholder_like_keywords_are_preserved(self):
        values = ["\\n", "／N", "＼N", "Foo\\NBar", "\\N-tag", "N", "\\alpha"]
        data = odps_fields(make_row(values))
        self.assertEqual(data["keywords"], [])
        self.assertEqual(data["keywords_en"], values)

    def test_compare_status_transitions(self):
        before_empty = list_status([], ["\\N"])
        before_filled = list_status(["social anxiety"], ["\\N"])
        self.assertEqual((before_empty, before_filled), ("odps", "diff"))
        empty = odps_fields(make_row("\\N"))["keywords_en"]
        filled = odps_fields(make_row("\\N"))["keywords_en"]
        self.assertEqual(list_status([], empty), "empty")
        self.assertEqual(list_status(["social anxiety"], filled), "layout")
        self.assertEqual(list_status(["English"], ["English", "\\N"]), "diff")
        kept = odps_fields(make_row("English, \\N"))["keywords_en"]
        self.assertEqual(list_status(["English"], kept), "format")

    def test_non_keyword_fields_untouched(self):
        authors = '[{"author_name": "홍길동", "author_name_en": "Hong G", "affiliations": ["기관"]}]'
        row = make_row("\\N", authors_raw=authors)
        data = odps_fields(row)
        self.assertEqual(data["title"], "제목")
        self.assertEqual(data["title_en"], "Title")
        self.assertEqual(data["abstract"], "요약")
        self.assertEqual(data["abstract_en"], "Abstract")
        self.assertEqual(data["journal"], "저널")
        self.assertEqual(data["journal_en"], "")
        self.assertEqual(data["authors"], ["홍길동"])
        self.assertEqual(data["authors_en"], ["Hong G"])
        self.assertEqual(data["affiliations"], ["기관"])
        self.assertEqual(data["pages"], "1-10")
        self.assertEqual(data["page_count"], "10")
        self.assertEqual(data["references"], [])


if __name__ == "__main__":
    unittest.main()
