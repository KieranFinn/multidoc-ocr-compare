# -*- coding: utf-8 -*-
r"""Journal 末尾括注重复主刊名时的格式差回归测试（合成行，不读工作簿）。"""

import os
import sys
import unittest

PIPE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PIPE)

from odps.build_report import compare, journal_repeat_is_format, odps_fields  # noqa: E402


def journal(local, odps):
    return compare("journal", local, odps, {})[:2]


class JournalRepeatFormatTest(unittest.TestCase):
    def test_real_samples(self):
        samples = [
            ("글로컬 어문학 문화 연구", "글로컬 어문학 문화 연구 (글로컬 어문학 문화 연구)"),
            ("무형유산", "무형유산 (무형유산)"),
            ("한마음연구", "한마음연구 (한마음연구)"),
        ]
        for local, odps in samples:
            with self.subTest(odps=odps):
                self.assertEqual(journal(local, odps), ["format", ""])
                self.assertTrue(journal_repeat_is_format(local, odps))

    def test_displayed_values_are_not_rewritten(self):
        local = "무형유산"
        odps = "무형유산 (무형유산)"
        cell = compare("journal", local, odps, {})
        self.assertEqual(cell[0], "format")
        self.assertEqual(cell[3], local)
        self.assertEqual(cell[4], odps)

    def test_distinct_parenthetical_stays_diff(self):
        for local, odps in [
            ("중국사회과학논총", "중국사회과학논총 (KJCSS)"),  # 真实边界反例
            ("한국어문학연구", "한국어문학연구 (다른 연구)"),
        ]:
            with self.subTest(odps=odps):
                self.assertEqual(journal(local, odps), ["diff", "text"])

    def test_abbreviation_and_former_name_stay_diff(self):
        for local, odps in [
            ("한국어문학연구", "한국어문학연구 (한문연)"),
            ("새 저널", "새 저널 (옛 저널)"),
        ]:
            with self.subTest(odps=odps):
                self.assertEqual(journal(local, odps), ["diff", "text"])

    def test_volume_issue_and_leading_parenthetical_stay_diff(self):
        for local, odps in [
            ("저널", "저널 (제3권 2호)"),
            ("저널", "(저널) 저널"),
        ]:
            with self.subTest(odps=odps):
                self.assertEqual(journal(local, odps), ["diff", "text"])

    def test_nested_parenthetical_stays_diff(self):
        self.assertEqual(journal("저널", "저널 (저널 (부제))"), ["diff", "text"])

    def test_fullwidth_parens_and_typographic_whitespace(self):
        self.assertEqual(journal("글 로컬", "글　로컬 （글 로컬）"), ["format", ""])
        self.assertEqual(journal("저널", "저 　널 （저널）"), ["format", ""])

    def test_whitespace_only_difference_keeps_generic_format(self):
        self.assertEqual(journal("저널", "저 　널"), ["format", ""])

    def test_hangul_middle_dot_is_journal_format_only(self):
        self.assertEqual(journal("행동분석·지원연구", "행동분석ㆍ지원연구"), ["format", ""])
        self.assertEqual(journal("행동분석·지원연구", "행동ㆍ분석지원연구"), ["diff", "text"])
        self.assertEqual(compare("title", "행동분석·지원연구", "행동분석ㆍ지원연구", {})[0], "diff")

    def test_registered_variants_preserve_titles_and_require_the_registered_year(self):
        local, odps = "Journal of Real Estate Analysis", "부동산분석"
        cell = compare("journal", local, odps, {}, odps_year="2020")
        self.assertEqual(cell[:2], ["alias", "text"])
        self.assertEqual(cell[3:5], [local, odps])
        self.assertEqual(cell[-1]["kci"], "SER000004874")
        for year in (None, "2019", "2023a"):
            self.assertEqual(compare("journal", local, odps, {}, odps_year=year)[0], "diff")
        self.assertEqual(compare("journal", local + " Quarterly", odps, {}, odps_year="2020")[0], "diff")
        self.assertEqual(compare("journal", "산업연구", "산업연구(JIET) (산업연구)", {}, odps_year="2024")[0], "diff")

    def test_registered_rename_preserves_the_historical_title(self):
        local = "한국연구"
        odps = "글로컬 어문학 문화 연구 (글로컬 어문학 문화 연구)"
        self.assertEqual(compare("journal", local, odps, {}, odps_year="2025")[0], "diff")
        self.assertEqual(compare("journal", local, odps, {"volume": "20"}, odps_year="2025")[0], "diff")
        cell = compare("journal", local, odps, {"volume": "19"}, odps_year="2025")
        self.assertEqual(cell[:2], ["alias", "text"])
        self.assertEqual(cell[3:5], [local, odps])
        self.assertIn("2025-08-07", cell[-1]["evidence"])

    def test_shared_korean_title_requires_the_registered_local_volume(self):
        local, odps = "산업연구", "산업연구(JIET) (산업연구 )"
        for volume, status in (("8", "alias"), ("48", "diff"), (None, "diff")):
            with self.subTest(volume=volume):
                cell = compare("journal", local, odps, {"volume": {"value": volume}}, odps_year="2024")
                self.assertEqual(cell[0], status)

    def test_journal_en_and_other_fields_unchanged(self):
        self.assertEqual(
            compare("journal_en", "Journal of Tests", "Journal of Tests (Journal of Tests)", {})[:2],
            ["diff", "text"],
        )
        self.assertEqual(compare("title", "저널", "저널 (저널)", {})[:2], ["diff", "text"])
        row = {
            "j_title": "무형유산 (무형유산)", "authors_raw": "[]", "a_keywords": "[]",
            "references_raw": "[]", "a_title": "t", "a_title_en": "T", "a_abstract": "a",
            "a_abstract_en": "A", "a_year": "2020", "a_volume": "1", "a_issue": "1",
            "a_page_range": "1-2", "a_first_page": "1", "a_last_page": "2", "a_page_count": "2",
        }
        data = odps_fields(row)
        self.assertEqual(data["journal"], "무형유산 (무형유산)")
        self.assertEqual(data["journal_en"], "")


if __name__ == "__main__":
    unittest.main()
