# -*- coding: utf-8 -*-
"""T11 回归：参考文献区的英文摘要尾边界（跨栏/跨页）不进书目候选。

临时输入一律写到项目外的 kci_t11 目录；不碰 out/ 原始产物。
运行：python -B -X utf8 test_layoutx_t11.py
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

from layoutx import references as R
from metapy.common import read_unified

TMP_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Temp", "kci_t11")
SOURCES = {
    # doc ID 仅作回归证据，不进生产规则
    "13563541": (os.path.join(PIPE, "out"),
                 os.path.join(PIPE, "out_layout", "13563541", "metadata.json")),
    "13570881": ("E:/KCI11_17/out", "E:/KCI11_17/out/13570881/metadata.json"),
}
META_ABSTRACT_KEYS = ("abstract", "abstract_en", "keywords", "keywords_en", "keywords_lines")
BIBLIO = ("Kim, S. (2020). Title one. Journal of Tests, 1(1), 1-10.\n"
          "Lee, Y. (2021). Title two. Journal of Tests, 2(2), 11-20.\n"
          "Park, J. (2019). Title three. Journal of Tests, 3(3), 21-30.\n"
          "Choi, B. (2018). Title four. Journal of Tests, 4(4), 31-40.")


def _copy_doc(root, doc, src, meta_src):
    dst = os.path.join(root, doc)
    os.makedirs(dst)
    shutil.copytree(os.path.join(src, doc, "unified"), os.path.join(dst, "unified"))
    shutil.copy2(os.path.join(src, doc, "merged.json"), os.path.join(dst, "merged.json"))
    shutil.copy2(meta_src, os.path.join(dst, "metadata.json"))
    return dst


def _unit(uid, text, box, btype="Text"):
    return {"uid": uid, "type": btype, "box": box, "main_text": text,
            "cross_page": {}, "readings": [], "review": False,
            "confidence": {"level": "high"}}


def _page(units, page_no="1", w=1000, h=1000):
    return {"doc": "syn", "page": page_no, "w": w, "h": h, "in_ref": True,
            "unified": units}


def _abstract_page(prefix):
    return [
        _unit(prefix + "_head", "Abstract", [50, 100, 250, 130]),
        _unit(prefix + "_title", "A Study on the Cultural Heritage of a Historical Flag in Seoul",
              [50, 150, 950, 190], "Section-header"),
        _unit(prefix + "_body", "This paper examines the historical context and cultural value "
              "of the object with reference to previously discussed evidence.", [50, 210, 950, 500]),
        _unit(prefix + "_kw", "Keywords heritage, context, value, collection, recognition",
              [50, 520, 950, 580]),
    ]


class T11RealDocTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(TMP_ROOT, exist_ok=True)
        cls.tmp = tempfile.mkdtemp(prefix="real_", dir=TMP_ROOT)
        cls.root = os.path.join(cls.tmp, "root")
        os.makedirs(cls.root)
        cls.original_meta = {}
        for doc, (src, meta_src) in SOURCES.items():
            _copy_doc(cls.root, doc, src, meta_src)
            with io.open(meta_src, encoding="utf-8") as fh:
                cls.original_meta[doc] = json.load(fh)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _replay(self, doc):
        pages, pdata = read_unified(os.path.join(self.root, doc, "unified"))
        ref_pages, head = R.reference_region(pdata, pages)
        blocks = R._reference_blocks(pdata, ref_pages, head)
        refs, validation = R.extract_references(doc, self.root)
        with io.open(os.path.join(self.root, doc, "metadata.json"), encoding="utf-8") as fh:
            meta = json.load(fh)
        return ref_pages, head, blocks, refs, validation, meta

    def test_13563541_abstract_column_excluded_left_entries_kept(self):
        ref_pages, head, blocks, refs, validation, meta = self._replay("13563541")
        self.assertEqual(head[1], "u15_2")
        block_uids = {b["uid"] for b in blocks}
        self.assertNotIn("u15_7", block_uids)
        self.assertIn("u15_6", block_uids)
        self.assertFalse(any(r["uid"] == "u15_7" for r in refs))
        self.assertTrue(any(r["uid"] == "u15_6" for r in refs))
        self.assertEqual(validation["region_pages"], [16])
        for key in META_ABSTRACT_KEYS:
            self.assertEqual(meta.get(key), self.original_meta["13563541"].get(key), key)

    def test_13570881_standalone_abstract_page_and_continuation_excluded(self):
        ref_pages, head, blocks, refs, validation, meta = self._replay("13570881")
        block_uids = {b["uid"] for b in blocks}
        abstract_uids = {"u43_4", "u43_5", "u43_6", "u43_7", "u44_1", "u44_2"}
        self.assertFalse(block_uids & abstract_uids)
        self.assertFalse(any(r["uid"] in abstract_uids for r in refs))
        self.assertIn("u42_5", block_uids)
        self.assertTrue(any(r["uid"] == "u42_5" for r in refs))
        for key in META_ABSTRACT_KEYS:
            self.assertEqual(meta.get(key), self.original_meta["13570881"].get(key), key)


class T11SyntheticTest(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="syn_", dir=TMP_ROOT)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_same_page_opposite_columns_only_abstract_column_blocked(self):
        units = [
            _unit("left_body", "Kim (2020) argued.", [50, 100, 450, 250]),
            _unit("h", "참고문헌", [50, 280, 250, 310], "Section-header"),
            _unit("left_ref", BIBLIO, [50, 330, 450, 700]),
            _unit("abs_head", "Abstract", [550, 100, 750, 130]),
            _unit("abs_title", "A Cultural Heritage Study of the Historical Flag",
                  [550, 150, 950, 190], "Section-header"),
            _unit("abs_body", "This paper examines the historical and cultural significance "
                  "of the material with supporting evidence.", [550, 210, 950, 500]),
            _unit("abs_kw", "Keywords heritage, context, value, collection, recognition",
                  [550, 520, 950, 580]),
        ]
        pdata = {0: _page(units)}
        head = (0, "h", 280, 310)
        blocks = R._reference_blocks(pdata, {0}, head)
        uids = {b["uid"] for b in blocks}
        self.assertIn("left_ref", uids)
        self.assertNotIn("left_body", uids)  # T10 首页正文归属不变
        self.assertNotIn("abs_body", uids)
        self.assertNotIn("abs_kw", uids)

    def test_next_page_abstract_and_continuation_blocked(self):
        pdata = {
            0: _page([_unit("h", "참고문헌", [50, 50, 250, 80], "Section-header"),
                      _unit("r0", BIBLIO, [50, 100, 950, 700])]),
            1: _page(_abstract_page("p1"), "2"),
            2: _page([_unit("p2_body", "In traditional teachings, the object is described as a "
                    "dynamic realm without formatted citation entries.", [50, 100, 950, 400]),
                      _unit("p2_kw", "Keywords realm, object, teaching", [50, 420, 950, 480])], "3"),
        }
        head = (0, "h", 50, 80)
        col_excluded, page_excluded = R._en_abstract_tail(pdata, {0, 1, 2})
        self.assertEqual(page_excluded, {1, 2})
        uids = {b["uid"] for b in R._reference_blocks(pdata, {0, 1, 2}, head)}
        self.assertEqual(uids, {"r0"})
        self.assertTrue(col_excluded >= {(1, 0)})

    def test_later_reference_header_resumes_admission(self):
        pdata = {
            0: _page([_unit("h", "참고문헌", [50, 50, 250, 80], "Section-header"),
                      _unit("r0", BIBLIO, [50, 100, 950, 700])]),
            1: _page(_abstract_page("p1"), "2"),
            2: _page([_unit("h2", "References", [50, 50, 250, 80], "Section-header"),
                      _unit("r2", BIBLIO.replace("2020", "2017"), [50, 100, 950, 700])], "3"),
        }
        uids = {b["uid"] for b in R._reference_blocks(pdata, {0, 1, 2}, (0, "h", 50, 80))}
        self.assertNotIn("p1_body", uids)
        self.assertIn("r2", uids)

    def test_reference_title_containing_abstract_is_not_a_boundary(self):
        title = "Kim, S. (2020). Abstract reasoning in papers. Journal of Tests, 1(1), 1-10."
        pdata = {0: _page([_unit("h", "참고문헌", [50, 50, 250, 80], "Section-header"),
                           _unit("r0", title + "\n" + BIBLIO, [50, 100, 950, 700])])}
        col_excluded, page_excluded = R._en_abstract_tail(pdata, {0})
        self.assertEqual(col_excluded, set())
        self.assertEqual(page_excluded, set())
        self.assertIn("r0", {b["uid"] for b in R._reference_blocks(pdata, {0}, (0, "h", 50, 80))})


if __name__ == "__main__":
    unittest.main(verbosity=2)
