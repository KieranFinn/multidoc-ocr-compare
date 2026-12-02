# -*- coding: utf-8 -*-
"""T20 回归：无独立头英文摘要只跳过正文前的星标署名行。

临时输入/产物一律写到项目外的 kci_t20 目录，不碰 out/ 与 out_layout/。
运行：python -B -X utf8 test_layoutx_t20.py
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

PIPE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PIPE)

from layoutx import abstracts

TMP_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                        "Temp", "kci_t20")
SRC_78196 = r"E:\KCI11_17\out\13578196"
SRC_OUT = os.path.join(PIPE, "out")

TITLE = "A Study of Safety Managers and Accident Prevention"
BODY = (
    "The long-term decline in industrial accidents has recently reversed after changes in reporting rules. "
    "This study examines how dedicated safety managers affect outcomes across industries. "
    "The results show that appointments reduce serious incidents and additional hires offer diminishing returns."
)


def _blk(uid, y0, y1, text, typ="Text"):
    return {"uid": uid, "page": 1, "type": typ, "box": [10.0, y0, 900.0, y1],
            "main_text": text, "cross_page": {}}


def _pdata(*blocks):
    head = _blk("h", 10.0, 20.0, TITLE, "Section-header")
    return {0: {"w": 1000.0, "h": 1000.0, "unified": [head] + list(blocks)}}


class T20BylineCandidateTest(unittest.TestCase):
    def _extract(self, *blocks):
        return abstracts._english_without_header(_pdata(*blocks), [0])

    def test_tex_starred_multiauthor_byline_is_skipped(self):
        byline = u"Alpha Beta $ ^{*} $ · Gamma Delta $ ^{**} $"
        a = self._extract(_blk("by", 30.0, 50.0, byline), _blk("b", 60.0, 300.0, BODY))
        self.assertIsNotNone(a)
        self.assertTrue(a["value"].startswith("The long-term decline"))
        self.assertNotIn(byline, a["value"])
        self.assertNotIn("Alpha Beta", a["value"])
        self.assertNotIn("Gamma Delta", a["value"])

    def test_escaped_star_comma_byline_is_skipped(self):
        byline = r"Alpha-Beta \* , Gamma Delta \*\*"
        a = self._extract(_blk("by", 30.0, 50.0, byline), _blk("b", 60.0, 300.0, BODY))
        self.assertTrue(a["value"].startswith("The long-term decline"))
        self.assertNotIn(byline, a["value"])

    def test_wrapped_byline_continuation_is_skipped(self):
        first = u"Alpha Beta $ ^{*} $, Gamma Delta $ ^{**} $,"
        second = u"Epsilon Zeta(corresponding author) $ ^{***} $"
        a = self._extract(_blk("by1", 30.0, 50.0, first),
                          _blk("by2", 55.0, 75.0, second),
                          _blk("b", 80.0, 300.0, BODY))
        self.assertTrue(a["value"].startswith("The long-term decline"))
        self.assertNotIn(first, a["value"])
        self.assertNotIn(second, a["value"])

    def test_plain_no_header_first_sentence_kept(self):
        body = ("This article examines whether reporting rules explain the recent reversal in accident rates. "
                "The evidence indicates that reporting changes matter more than staffing levels.")
        a = self._extract(_blk("b", 30.0, 300.0, body))
        self.assertTrue(a["value"].startswith("This article examines"))

    def test_body_with_personal_names_kept(self):
        body = ("Alpha Beta and Gamma Delta examine whether reporting rules explain the recent reversal "
                "in accident rates. The evidence indicates that reporting changes matter more than staffing.")
        a = self._extract(_blk("b", 30.0, 300.0, body))
        self.assertTrue(a["value"].startswith("Alpha Beta and Gamma Delta examine"))

    def test_signature_after_start_is_not_removed(self):
        byline = u"Alpha Beta $ ^{*} $ · Gamma Delta $ ^{**} $"
        a = self._extract(_blk("b1", 30.0, 200.0, BODY),
                          _blk("by", 210.0, 230.0, byline),
                          _blk("b2", 240.0, 400.0, BODY))
        self.assertTrue(a["value"].startswith("The long-term decline"))
        self.assertIn(byline, a["value"])


class T20RealDocTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(TMP_ROOT, exist_ok=True)
        cls.tmp = tempfile.mkdtemp(prefix="t20_real_", dir=TMP_ROOT)
        cls.root = os.path.join(cls.tmp, "out")
        os.makedirs(cls.root)
        sources = (
            ("13578196", SRC_78196),
            ("13564024", os.path.join(SRC_OUT, "13564024")),
            ("13563529", os.path.join(SRC_OUT, "13563529")),
        )
        for doc, src in sources:
            shutil.copytree(src, os.path.join(cls.root, doc))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_13578196_starts_with_body_not_authors(self):
        a = abstracts.extract_abstracts("13578196", self.root)["abstract_en"]
        self.assertEqual(a["confidence"]["source"], "layoutx_tail_english_without_header")
        value = a["value"] or ""
        self.assertTrue(value.startswith("The long-term decline in industrial accidents in South Korea"))
        self.assertNotIn("Gil Eunsun", value)
        self.assertNotIn("Kim Donggeun", value)
        self.assertIn("The results show that in manufacturing", value)
        self.assertIn("These results suggest", value)

    def test_13564024_no_header_unchanged(self):
        with io.open(os.path.join(PIPE, "out_layout", "13564024", "metadata.json"), encoding="utf-8") as fh:
            original = json.load(fh)["abstract_en"]["value"]
        a = abstracts.extract_abstracts("13564024", self.root)["abstract_en"]
        self.assertEqual(a["confidence"]["source"], "layoutx_tail_english_without_header")
        self.assertTrue((a["value"] or "").startswith("There has been continuous interest"))
        self.assertEqual(a["value"], original)

    def test_explicit_english_header_path_unchanged(self):
        a = abstracts.extract_abstracts("13563529", self.root)["abstract_en"]
        self.assertEqual(a["confidence"]["source"], "layoutx_header")
        self.assertEqual(a["confidence"]["uid_head"], "u9_3")
        self.assertTrue((a["value"] or "").startswith("This study analyzes the archetypal structure"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
