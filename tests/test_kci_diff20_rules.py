# -*- coding: utf-8 -*-
"""韩文论文差异前 20 篇的可泛化规则测试（典型 + 反例）。"""
import json
import os
import sys
import tempfile
import unittest

PIPE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (PIPE, os.path.join(PIPE, "layoutx")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import layoutx.extract as extract  # noqa: E402
import layoutx.abstracts as abstracts  # noqa: E402
from metapy.abs import _english_lead_line  # noqa: E402


def _block(uid, text, box, kind="Text"):
    return {"uid": uid, "type": kind, "main_text": text, "box": box, "readings": []}


class PairedDashSubtitle(unittest.TestCase):
    def test_paired_dash_subtitle_is_title(self):
        p0 = {"h": 1000, "unified": [
            _block("a", "기본 제목", [100, 100, 600, 150], "Section-header"),
            _block("b", "- 돕스 대 잭슨 판결과 헌재 결정의 비교를 중심으로 -", [100, 155, 600, 185]),
        ]}
        got = extract.extend_title_with_subtitle(p0, p0["unified"][0], "기본 제목")
        self.assertIn("돕스 대 잭슨", got)
        self.assertIn("-", got)

    def test_single_leading_dash_bullet_is_not_subtitle(self):
        p0 = {"h": 1000, "unified": [
            _block("a", "기본 제목", [100, 100, 600, 150], "Section-header"),
            _block("b", "- 목차 항목 하나", [100, 155, 600, 185]),
        ]}
        self.assertEqual(extract.extend_title_with_subtitle(
            p0, p0["unified"][0], "기본 제목"), "기본 제목")


class BareSubtitle(unittest.TestCase):
    def test_bare_subtitle_with_same_block_byline(self):
        p0 = {"h": 1300, "unified": [
            _block("a", "양조(洋鳥)와 야조(野鳥)", [264, 263, 677, 311], "Section-header"),
            _block("b", "새 기르기 실천을 통해 본 인간-야생조류 관계 변천사,1956-2001*\n성 한 아**",
                   [211, 332, 749, 446]),
        ]}
        got = extract.extend_title_with_subtitle(p0, p0["unified"][0], "양조(洋鳥)와 야조(野鳥)")
        self.assertEqual(got, "양조(洋鳥)와 야조(野鳥): 새 기르기 실천을 통해 본 인간-야생조류 관계 변천사,1956-2001")

    def test_single_lead_dash_without_space_not_merged(self):
        p0 = {"h": 1300, "unified": [
            _block("a", "기독사학 교원 행정소송 사례에서 본 소청심사제도 개선책",
                   [100, 100, 700, 150], "Section-header"),
            _block("b", "-서울고등법원 2020누57709 판결 교원소청심사위원회결정취소-",
                   [100, 155, 700, 190]),
        ]}
        self.assertEqual(extract.extend_title_with_subtitle(
            p0, p0["unified"][0], "기독사학 교원 행정소송 사례에서 본 소청심사제도 개선책"),
            "기독사학 교원 행정소송 사례에서 본 소청심사제도 개선책")

    def test_long_body_paragraph_not_merged_as_subtitle(self):
        body = ("본 연구는 비인간 동물을 역사 서술에 포함하기 위해 한국에 등장한 인간-야생조류 관계의 "
                "복수성과 그 사이의 긴장을 드러내는 것을 목적으로 한다. 이를 위해 야생동물이라는 범주를 "
                "역사적 산물로 바라보는 입장에 서서 새 기르기라는 실천을 통해 감수성을 포착하고자 했다.")
        p0 = {"h": 1300, "unified": [
            _block("a", "양조(洋鳥)와 야조(野鳥)", [264, 263, 677, 311], "Section-header"),
            _block("b", body, [211, 332, 749, 446]),
        ]}
        self.assertEqual(extract.extend_title_with_subtitle(
            p0, p0["unified"][0], "양조(洋鳥)와 야조(野鳥)"), "양조(洋鳥)와 야조(野鳥)")


class EnglishTitleRules(unittest.TestCase):
    def test_footnote_legal_citation_is_not_english_title(self):
        ps = [{"page": 1, "h": 1000, "unified": [
            _block("f", "1) Roe v Wade, 410 U.S. 113 (1973). 2) Dobbs v Jackson, 142 S.Ct",
                   [100, 800, 700, 900], "Footnote")]}]
        self.assertIsNone(extract.citation_english_title(ps)[0])

    def test_real_citation_still_yields_title(self):
        ps = [{"page": 1, "h": 1000, "unified": [
            _block("t", "Doe. (2020). A Real English Title of a Paper. Journal, 1(2), 3-4.",
                   [100, 100, 700, 160], "Section-header")]}]
        self.assertEqual(extract.citation_english_title(ps)[0], "A Real English Title of a Paper")

    def test_byline_stripped_without_eating_title_words(self):
        text = ("The Comparative Legal Implication of the U.S. Supreme Court’s Judgment "
                "Overruling the Abortion-Legalizing Precedents: Focusing on a Comparison "
                "of the Korean Constitutional Court Yunseong Chun60)")
        got = extract.strip_english_byline(text)
        self.assertTrue(got.endswith("Constitutional Court"))
        self.assertNotIn("Yunseong", got)

    def test_short_title_like_text_untouched(self):
        text = "Kim Yunseong 2024)"
        self.assertEqual(extract.strip_english_byline(text), text)

    def test_bracket_abstract_head_detected(self):
        ps = [{"page": 20, "h": 1000, "unified": [
            _block("h", "【ABSTRACT】", [100, 100, 300, 130], "Page-header")]},
            {"page": 21, "h": 1000, "unified": [
                _block("x", "Regular running header", [100, 100, 300, 130], "Page-header")]}]
        heads = extract.english_abstract_head_positions(ps)
        self.assertEqual([h[0] for h in heads], [20])

    def test_lead_byline_with_footnote_number(self):
        self.assertTrue(_english_lead_line("Yunseong Chun60)*"))
        self.assertFalse(_english_lead_line("This study aims to include non-human animals."))


class AffiliationRules(unittest.TestCase):
    def test_role_suffix_stripped_from_footnote_affiliation(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        doc = "t"
        os.makedirs(os.path.join(tmp.name, doc, "merged"))
        with open(os.path.join(tmp.name, doc, "merged", "page_0.json"), "w", encoding="utf-8") as fh:
            json.dump({"channels": {}}, fh)
        old_root = extract.ROOT
        extract.configure(root=tmp.name)
        self.addCleanup(lambda: extract.configure(root=old_root))
        p0 = {"h": 1000, "unified": [
            _block("t", "제목", [0, 100, 500, 150], "Section-header"),
            _block("f", "** 카이스트 인류세연구센터 연구교수. E-mail: a@b.com",
                   [0, 500, 500, 560], "Footnote")]}
        got = extract.extract_affiliations(p0, p0["unified"][0], [], doc)
        self.assertEqual(got, ["인류세연구센터"])

    def test_institution_name_ending_with_research_center_kept(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        doc = "t"
        os.makedirs(os.path.join(tmp.name, doc, "merged"))
        with open(os.path.join(tmp.name, doc, "merged", "page_0.json"), "w", encoding="utf-8") as fh:
            json.dump({"channels": {}}, fh)
        old_root = extract.ROOT
        extract.configure(root=tmp.name)
        self.addCleanup(lambda: extract.configure(root=old_root))
        p0 = {"h": 1000, "unified": [
            _block("t", "제목", [0, 100, 500, 150], "Section-header"),
            _block("f", "한국연구재단 연구", [0, 500, 500, 560], "Footnote")]}
        got = extract.extract_affiliations(p0, p0["unified"][0], [], doc)
        self.assertEqual(got, ["한국연구재단"])


class TailBylineRules(unittest.TestCase):
    def test_byline_in_same_block_as_english_title(self):
        title = "The Exotic and the Wild: The Transformation of Human-Wild Bird Relationships, 1956–2001"
        ps = [{"page": 41, "h": 1000, "w": 1000, "unified": [
            _block("t", title + "\nSung, Hanah*", [100, 100, 900, 180], "Section-header")]}]
        ev = extract.tail_byline_evidence(ps, {"value": title})
        self.assertIsNotNone(ev)
        self.assertEqual(ev["names"], ["Sung, Hanah"])


class FootnoteOcrRules(unittest.TestCase):
    def test_layout_footnote_digit_run_falls_back(self):
        from layoutx.references import _mixed_footnote_text
        u = {"main_text": "39 환경부, 1999, 1" + "0" * 200,
             "readings": [{"text": "39 환경부, 1999, 『야생조수보호 및 수렵업무 편람』, 환경부, 4-5쪽"}],
             "members": {}}
        got = _mixed_footnote_text(u)
        self.assertNotIn("000000", got)
        self.assertIn("야생조수보호", got)



class AbstractRules(unittest.TestCase):
    def _doc(self, lines):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = os.path.join(tmp.name, "doc")
        os.makedirs(root)
        payload = {"page_data": [{"page": 20, "channels": {"mineru": [
            {"text": ln, "box": [0, 0, 100, 100]} for ln in lines]}}]}
        with open(os.path.join(root, "merged.json"), "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
        return root

    def test_english_channel_not_taken_as_korean_abstract(self):
        root = self._doc(["【ABSTRACT】",
                          "The Comparative Legal Implication of the U.S. Supreme Court’s "
                          "Judgment Overruling the Abortion-Legalizing Precedents is discussed "
                          "in this paper with reference to several decisions."])
        self.assertIsNone(abstracts._channel_korean(root))

    def test_korean_channel_abstract_still_taken(self):
        root = self._doc(["국문초록",
                          "본 연구는 비인간 동물을 역사 서술에 포함하기 위해 한국에 등장한 "
                          "인간과 야생조류 관계의 복수성과 그 사이의 긴장을 드러내는 것을 목적으로 한다."])
        got = abstracts._channel_korean(root)
        self.assertIsNotNone(got)
        self.assertIn("본 연구는", got["value"])


if __name__ == "__main__":
    unittest.main()
