# -*- coding: utf-8 -*-
"""국문초록(无冒号、与正文同块)必须作为摘要头, 不得把正文首段当摘要。"""

import os
import sys
import unittest

PIPE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PIPE not in sys.path:
    sys.path.insert(0, PIPE)

from layoutx import abstracts

ABSTRACT = (
    "이 논문은 군사문화 도시의 평화적 전환을 위해 유가 철학의 윤리적 가치를 "
    "어떻게 적용할 수 있는지에 대해 탐구한다. 군사적 질서와 유가적 조화의 접점을 "
    "상호 보완적 관계로 이해하고, 군사문화 도시에서 유가 철학의 평화관은 군사적 "
    "통제와 위계질서의 강압적 특성을 완화하고, 다양한 사회 구성원이 존중받고 "
    "협력할 수 있는 구조로 전환하는 데 중요한 윤리적 기초를 제공한다."
)
PARA2 = (
    "유가 철학의 적용을 통해 군사적 유산의 재해석, 대동사회(大同社會)의 이념에 "
    "기반한 공공 공간의 조성, 윤리 교육을 통한 공동체의식의 재생을 논의하였다."
)
INTRO = (
    "이 논문은 유가 철학의 평화의 관점에서 도시 군사문화의 윤리를 재구성하고 "
    "평화적 공존 가능성을 모색하는 것을 그 목적으로 한다. 한국전쟁 이후 군사시설을 "
    "중심으로 발전해온 도시들은 군사문화를 기반으로 특정 정체성을 형성했으나, "
    "최근에는 문화적 재생과 함께 평화적 전환을 시도하고 있다."
)


def _unit(uid, kind, text, y, height=40):
    return {"uid": uid, "type": kind, "box": [100.0, float(y), 1165.0, float(y + height)],
            "main_text": text, "review": False, "confidence": {"level": "high"},
            "cross_page": {}}


def _pdata(blocks):
    return {0: {"w": 1241, "h": 1668, "page": 0, "unified": blocks}}


class InlineKoreanHeadTest(unittest.TestCase):
    def test_every_korean_head_variant_beats_intro_paragraph(self):
        # 头词表不在本分支另写一份: _ABS_ANY 认识的全部韩文头都应生效,
        # 含装饰符、冒号与无冒号的同块写法。
        for head in ("국문초록", "국문요약", "한글요약", "요약", "요약:", "초록",
                     "■ 국문초록", "● 국문요약", "[초록]"):
            with self.subTest(head=head):
                pdata = _pdata([
                    _unit("u0_7", "Text", head + " " + ABSTRACT + "\n" + PARA2, 100, 260),
                    _unit("u0_8", "Text", "핵심어 군사문화 도시 전환, 유가 철학", 400),
                    _unit("u0_12", "Text", INTRO, 600, 180),
                ])
                got = abstracts._inline_korean(pdata)
                self.assertIsNotNone(got)
                self.assertIn("군사문화 도시의 평화적 전환", got["value"])
                self.assertIn(PARA2, got["value"])
                self.assertNotIn("평화의 관점에서", got["value"])
                self.assertEqual("u0_7", got["confidence"]["uid_head"])

    def test_unmarked_fallback_is_the_wrong_intro(self):
        # 记录根因: 没有显式头识别时, _unmarked_korean 会抓正文首段。
        pdata = _pdata([_unit("u0_12", "Text", INTRO, 600, 180)])
        got = abstracts._unmarked_korean(pdata)
        self.assertIn("평화의 관점에서", got["value"])

    def test_short_korean_head_without_body_is_not_abstract(self):
        pdata = _pdata([_unit("u0_3", "Text", "국문초록 참고문헌", 100)])
        self.assertIsNone(abstracts._inline_korean(pdata))

    def test_english_abstract_is_not_mistaken_for_korean_head(self):
        pdata = _pdata([_unit("u0_3", "Text",
                              "Abstract This study examines the relation between two "
                              "variables and reports robust findings across samples.", 100)])
        self.assertIsNone(abstracts._inline_korean(pdata))


if __name__ == "__main__":
    unittest.main()
