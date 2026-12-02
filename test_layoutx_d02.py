# -*- coding: utf-8 -*-
"""D02: 全篇英题回退不得选中独立署名/职称机构块。"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "layoutx"))

import extract as E
from fingerprint import load


class GlobalEnglishTitleTest(unittest.TestCase):
    def test_professional_title_block_rejected(self):
        ps = [load(os.path.join(HERE, "out", "13569381", "unified", "page_%d.json" % i))
              for i in (0, 1)]
        text, u = E.global_english_title(ps, None, None, "13569381")
        self.assertEqual(text, "A Study on the Characteristics of Butyl Rubber "
                                "with Natural Aging using Correlation Analysis")
        self.assertNotIn("Principal Researcher", text)

    def test_d01_front_title_still_wins(self):
        ps = [load(os.path.join(HERE, "out", "13569375", "unified", "page_0.json"))]
        p0 = ps[0]
        en, u = E.latin_title(p0, E.title_candidate(p0), [])
        text, _ = E.global_english_title(ps, en, u, "13569375")
        self.assertTrue(text.startswith("A Study on the Introduction"))
        self.assertNotIn("In conclusion", text)

    def test_valid_title_with_research_word(self):
        unit = {"main_text": "Research on the Effect of Aging on Natural Rubber Properties"}
        self.assertIsNotNone(E.leading_english_title({
            "main_text": unit["main_text"] + "\nAuthor Name, National University"
        }))


if __name__ == "__main__":
    unittest.main()
