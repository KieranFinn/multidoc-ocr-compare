# -*- coding: utf-8 -*-
"""D01: 首页英题候选必须从题名+署名混排块的首行取真题名。"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "layoutx"))

import extract as E
from fingerprint import load


class LatinTitleMixedBlockTest(unittest.TestCase):
    def test_conclusion_sentence_does_not_beat_real_title(self):
        p0 = load(os.path.join(HERE, "out", "13569375", "unified", "page_0.json"))
        title = E.title_candidate(p0)
        text, u = E.latin_title(p0, title, [])
        self.assertEqual(text, "A Study on the Introduction of the Functional Safety "
                              "Electronic Control Unit in Military Weapon Systems based on ISO 26262")
        self.assertEqual(u["uid"], "u0_4")
        self.assertNotIn("In conclusion", text)

    def test_plain_bilingual_title_regression(self):
        p0 = load(os.path.join(HERE, "out", "13563530", "unified", "page_0.json"))
        title = E.title_candidate(p0)
        text, u = E.latin_title(p0, title, [])
        self.assertIn("K-pop Demon Hunters", text)
        self.assertEqual(u["uid"], "u0_4")

    def test_reject_conclusion_and_prose(self):
        base = {"main_text": "In conclusion, the results show a significant effect of the study on systems.\n"
                             "Author Name, University Department"}
        self.assertIsNone(E.leading_english_title(base))
        base2 = {"main_text": "This study examines the process of weapon system introduction and suggests an approach.\n"
                              "President, Research Institute"}
        self.assertIsNone(E.leading_english_title(base2))

    def test_accept_mixed_title_block(self):
        unit = {"main_text": "A Study on the Introduction of the Functional Safety ECU based on ISO 26262\n"
                             "김남헌, Namheon Kim 충남대학교 산업대학원\n"
                             "Department of Industrial Engineering, Chungnam National University"}
        got = E.leading_english_title(unit)
        self.assertTrue(got.startswith("A Study on the Introduction"))
        self.assertNotIn("김남헌", got)


if __name__ == "__main__":
    unittest.main()
