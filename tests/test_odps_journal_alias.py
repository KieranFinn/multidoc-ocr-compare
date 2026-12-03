# -*- coding: utf-8 -*-
r"""JX-03: 同刊异名状态回归测试(合成行, 不读工作簿/out)。"""

import os
import sys
import unittest

PIPE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PIPE)

from metapy.journals import JOURNAL_ALIASES, journal_alias  # noqa: E402
from odps.build_report import compare, journal_repeat_is_format  # noqa: E402


def journal_state(local, odps, year="2024"):
    return compare("journal", local, odps, {"year": year})[0]


def journal_detail(local, odps, year="2024"):
    cell = compare("journal", local, odps, {"year": year})
    return cell[6] if len(cell) > 6 else None


class JournalAliasTest(unittest.TestCase):
    def test_real_alias_positive(self):
        """真实注册别名: 한국과 국제사회 (코발소)。"""
        samples = [
            ("한국과 국제사회", "한국과 국제사회 (코발소)", "2021"),
            ("한국과 국제사회", "한국과 국제사회 (코발소)", "2025"),
            ("한국과 세계", "한국과 세계 (코아셈스)", "2023"),
            ("사물인터넷융복합논문지", "사물인터넷융복합논문지 (JKIOTS)", "2024"),
            ("생명, 윤리와 정책", "생명, 윤리와 정책 (Bio, Ethics and Policy )", "2022"),
            ("국방품질연구논집", "국방품질연구논집(JDQS)", "2025"),
        ]
        for local, odps, year in samples:
            with self.subTest(odps=odps, year=year):
                cell = compare("journal", local, odps, {"year": year})
                self.assertEqual(cell[0], "alias")
                self.assertEqual(cell[1], "text")
                self.assertEqual(cell[3], local)
                self.assertEqual(cell[4], odps)
                self.assertEqual(cell[5], None)
                self.assertEqual(cell[6]["kind"], "alias")
                self.assertTrue(cell[6]["kci"])
                self.assertTrue(cell[6]["evidence"])

    def test_alias_reverse_direction(self):
        self.assertEqual(journal_state("한국과 국제사회 (코발소)", "한국과 국제사회"), "alias")

    def test_13563542_counterexample_stays_diff(self):
        """指定反例: 原文 한국연구 vs ODPS 重复同名括注, 不得改判。"""
        local, odps = "한국연구", "글로컬 어문학 문화 연구 (글로컬 어문학 문화 연구)"
        self.assertTrue(journal_repeat_is_format("글로컬 어문학 문화 연구", odps))
        self.assertEqual(journal_state(local, odps), "diff")
        self.assertIsNone(journal_alias(local, odps, "2023"))

    def test_distinct_parenthetical_not_merged(self):
        """同一主名+未注册的不同括名, 不可合并。"""
        for odps in ["한국과 국제사회 (다른 이름)", "한국과 세계 (KOREAN)",
                     "사물인터넷융복합논문지 (JKIOTS2)"]:
            with self.subTest(odps=odps):
                main = odps.split(" (")[0]
                self.assertEqual(journal_state(main, odps), "diff")
                self.assertIsNone(journal_alias(main, odps, "2024"))

    def test_unregistered_abbreviation_not_merged(self):
        """缩写/曾用名无证据不可合并。"""
        for local, odps in [
            ("한국어문학연구", "한국어문학연구 (한문연)"),
            ("새 저널", "새 저널 (옛 저널)"),
            ("저널", "저널 (제3권 2호)"),
            ("중국사회과학논총", "중국사회과학논총 (KJCSS) (别称)"),
        ]:
            with self.subTest(odps=odps):
                cell = compare("journal", local, odps, {"year": "2024"})
                self.assertIn(cell[0], ("diff", "format"))
                self.assertNotEqual(cell[0], "alias")
                self.assertIsNone(journal_alias(local, odps, "2024"))

    def test_od02_repeat_not_reclassified(self):
        """OD-02 已处理的重复同名括注保持 format, 不重复改判为 alias。"""
        for local, odps in [
            ("무형유산", "무형유산 (무형유산)"),
            ("한마음연구", "한마음연구 (한마음연구)"),
            ("글 로컬", "글　로컬 （글 로컬）"),
        ]:
            with self.subTest(odps=odps):
                self.assertEqual(journal_state(local, odps), "format")
                self.assertIsNone(journal_alias(local, odps, "2024"))

    def test_year_out_of_range_stays_diff(self):
        """年份不适用时不改判。"""
        local, odps = "한국과 국제사회", "한국과 국제사회 (코발소)"
        self.assertEqual(journal_state(local, odps, "2019"), "diff")
        self.assertEqual(journal_state(local, odps, "2026"), "diff")
        self.assertEqual(journal_state(local, odps, ""), "diff")
        self.assertIsNone(journal_alias(local, odps, "2019"))
        # 有年份时正例仍成立
        self.assertEqual(journal_state(local, odps, "2022"), "alias")

    def test_pending_candidate_stays_diff(self):
        """证据不足(单篇且无交叉印证)的候选不入注册表。"""
        self.assertIsNone(journal_alias("현대유럽철학연구", "현대유럽철학연구 (RCEP)", "2023"))
        self.assertEqual(journal_state("현대유럽철학연구", "현대유럽철학연구 (RCEP)", "2023"), "diff")

    def test_registry_evidence_completeness(self):
        for row in JOURNAL_ALIASES:
            with self.subTest(main=row["main"], tail=row["tail"]):
                self.assertTrue(row["kci"])
                self.assertTrue(row["years"])
                self.assertTrue(row["evidence"])
                self.assertLessEqual(row["years"][0], row["years"][1])

    def test_other_fields_unchanged(self):
        """journal_en / title 与其他字段不受影响。"""
        self.assertEqual(
            compare("journal_en", "Journal of Tests", "Journal of Tests (Journal of Tests)", {})[0],
            "diff",
        )
        self.assertEqual(compare("title", "저널", "저널 (저널)", {})[0], "diff")
        self.assertEqual(
            compare("title", "한국과 국제사회", "한국과 국제사회 (코발소)", {"year": "2024"})[0],
            "diff",
        )


if __name__ == "__main__":
    unittest.main()
