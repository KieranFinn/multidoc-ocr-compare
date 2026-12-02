# -*- coding: utf-8 -*-
"""T19 回归：真实英题证据约束尾页摘要 skip_fold（原始 out/ 只读，副本写项目外）。"""
import json
import pathlib
import shutil
import tempfile
import unittest

from metapy.abs import ABS_HEAD_EN, _collect_abstract
from metapy.common import read_unified

from layoutx.abstracts import _head, _tail_skip_fold, extract_abstracts

PIPE = pathlib.Path(__file__).resolve().parent
TMP_ROOT = pathlib.Path(r"C:\Users\Administrator\AppData\Local\Temp\kci_t19")


class TailTitleSkipTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        TMP_ROOT.mkdir(parents=True, exist_ok=True)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="t19_", dir=str(TMP_ROOT))
        self.root = pathlib.Path(self.tmp.name)
        self.out_root = self.root / "out"
        self.out_root.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _extract(self, doc):
        shutil.copytree(PIPE / "out" / doc, self.out_root / doc)
        return extract_abstracts(doc, str(self.out_root))["abstract_en"]

    def test_opposite_column_subsection_is_not_title(self):
        doc = "13563562"
        en = self._extract(doc)
        value = en["value"] or ""
        uids = en["confidence"]["body_uids"]
        self.assertTrue(value.startswith("This article explores how transition dementia care labor"))
        self.assertEqual("u7_9", uids[0])
        self.assertNotIn("『孟子』", value)
        self.assertNotIn("Exploring the Transition", value)
        self.assertNotIn("u7_5", uids)
        self.assertNotIn("u7_6", uids)
        self.assertNotIn("u7_24", uids)
        pages, pdata = read_unified(str(self.out_root / doc / "unified"))
        meta = json.loads((self.out_root / doc / "metadata.json").read_text(encoding="utf-8"))
        head = _head(pdata, [0], ABS_HEAD_EN) or _head(pdata, list(reversed(pages[1:])), ABS_HEAD_EN)
        self.assertTrue(_tail_skip_fold(pdata, head, meta).startswith(
            "ExploringtheTransitionfromFamily-BasedCare"))

    def test_body_immediately_after_head_is_not_title(self):
        en = self._extract("13564364")
        value = en["value"] or ""
        uids = en["confidence"]["body_uids"]
        self.assertTrue(value.startswith("In this paper, we propose a new lattice-based"))
        self.assertEqual("u22_4", uids[0])
        self.assertNotIn("new Cryptographic Algorithm", value)
        self.assertNotIn("(A new Cryptographic", value)

    def test_real_title_rewrite_below_head_still_skipped(self):
        en = self._extract("13563529")
        value = en["value"] or ""
        self.assertTrue(value.startswith("This study analyzes the archetypal structure"))
        self.assertNotIn("A Case Study on the Original Model", value)
        self.assertNotIn("Focusing on the Film <Johnwick> Series", value)
        self.assertEqual("u9_3", en["confidence"]["uid_head"])

    def test_first_page_mixed_block_is_unchanged(self):
        en = self._extract("13625974")
        value = en["value"] or ""
        uids = en["confidence"]["body_uids"]
        self.assertTrue(value.startswith("In this study, we compared and analyzed"))
        self.assertEqual("u0_8", en["confidence"]["uid_head"])
        self.assertEqual("u0_8", uids[0])
        self.assertNotIn("Improvement Plan for Making", value)

    def test_same_column_title_header_without_meta_is_skipped(self):
        title = "A Real Title About Layout Evidence"
        head = {"uid": "h", "page": 2, "type": "Section-header",
                "box": [700, 100, 900, 130], "main_text": "Abstract", "cross_page": {}}
        rewrite = {"uid": "t", "page": 2, "type": "Section-header",
                   "box": [700, 150, 1100, 190], "main_text": title, "cross_page": {}}
        body = {"uid": "b", "page": 2, "type": "Text",
                "box": [700, 210, 1100, 300],
                "main_text": "Evidence from the layout shows that the title block must be skipped.",
                "cross_page": {}}
        keyword = {"uid": "k", "page": 2, "type": "Text",
                   "box": [700, 320, 1100, 350], "main_text": "Keywords: evidence, layout",
                   "cross_page": {}}
        pdata = {1: {"w": 1200, "h": 1000, "unified": [head, rewrite, body, keyword]}}
        fold = _tail_skip_fold(pdata, head, {})
        self.assertEqual(title.replace(" ", ""), fold)
        text, uids = _collect_abstract(pdata, [0, 1], head, skip_fold=fold)
        self.assertTrue(text.startswith("Evidence from the layout"))
        self.assertNotIn(title, text)
        self.assertEqual(["b", "k"], uids)


if __name__ == "__main__":
    unittest.main()

