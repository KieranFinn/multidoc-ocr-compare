# -*- coding: utf-8 -*-
"""题名区 LaTeX 星标脚注、摘要头下正文、尾页署名行的合成回归测试。"""
import os
import sys
import unittest

PIPE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAYOUTX = os.path.join(PIPE, "layoutx")
sys.path.insert(0, PIPE)
sys.path.insert(0, LAYOUTX)

import extract                  # noqa: E402
import fingerprint              # noqa: E402
from abstracts import _english_without_header, _head_marked_korean  # noqa: E402


def _block(uid, typ, y1, y2, text):
    return {"uid": uid, "type": typ, "box": [100, y1, 700, y2],
            "main_text": text, "readings": []}


class TitleLatexBylineTest(unittest.TestCase):

    def test_latex_star_footnote_is_not_part_of_title(self):
        self.assertEqual(
            "Asian Federalism and Path Dependence",
            extract.strip_title("Asian Federalism and Path Dependence $ ^{*} $"))

    def test_abstract_body_under_section_head_is_not_title(self):
        body = "위 논문은 아시아에서 연방주의가 정착된 과정을 비교하고, " * 6
        page = {
            "page": 1, "w": 900, "h": 1300,
            "unified": [
                _block("u1", "Section-header", 170, 215,
                       "Asian Federalism and Path Dependence $ ^{*} $"),
                _block("u2", "Section-header", 410, 450, "논문요약"),
                _block("u3", "Text", 480, 850, body),
            ],
        }
        chosen = fingerprint.title_candidate(page)
        self.assertEqual("u1", chosen["uid"])

    def test_tail_author_lines_are_not_english_abstract_body(self):
        body = ("The research examines how federal system has historically been adopted "
                "and institutionalized in Asia. After tracing the trajectories back of four "
                "formal Asian federations, we found that designing of federalism is determined "
                "by the internal dynamics of multiethnic coalition. " * 2)
        unit = [
            _block("h", "Section-header", 240, 280, "Asian Federalism and Path Dependence"),
            _block("a1", "Text", 340, 370, "Jongho Park"),
            _block("a1b", "Text", 371, 400, "(Binghamton University)"),
            _block("a2", "Text", 405, 435, "Sora Lim"),
            _block("a2b", "Text", 436, 465,
                   "(Hankuk University of Foreign Studies)"),
            _block("b", "Text", 530, 930, body),
        ]
        pages = [{"page": 1, "w": 900, "h": 1200, "unified": unit},
                 {"page": 2, "w": 900, "h": 1200, "unified": []}]
        pdata = {0: pages[0], 1: pages[1]}
        got = _english_without_header(pdata, pages)
        self.assertTrue(got)
        self.assertTrue(got["value"].startswith("The research examines"))
        self.assertNotIn("Hankuk University", got["value"])

    def test_paper_summary_head_is_korean_abstract_head(self):
        pdata = {0: {"page": 1, "w": 900, "h": 1200, "unified": [
            _block("h", "Section-header", 410, 450, "논문요약"),
            _block("b", "Text", 480, 850, "위 논문은 아시아에서 연방주의가 정착된 과정을 비교하고 있다."),
        ]}}
        self.assertEqual("h", _head_marked_korean(pdata)["uid"])

    def test_all_author_affiliations_are_kept(self):
        affs = ["빙햄턴대학교"]
        authors = [{"affiliation": "빙햄턴대학교"},
                   {"affiliation": "한국외국어대학교"}]
        self.assertEqual(["빙햄턴대학교", "한국외국어대학교"],
                         extract.merge_author_affiliations(affs, authors))


if __name__ == "__main__":
    unittest.main()
