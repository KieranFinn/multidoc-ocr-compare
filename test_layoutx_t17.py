# -*- coding: utf-8 -*-
"""T17 回归：同页跨栏第 1 条书目拼回（头段 + 对栏未完续段）。

原始 out/ 只读；重放一律复制到项目外 C:\\Users\\Administrator\\AppData\\Local\\Temp\\kci_t17。
运行：python -B -X utf8 test_layoutx_t17.py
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

from layoutx import citations as C
from layoutx import references as R
from metapy.common import read_unified

TMP_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                        "Temp", "kci_t17")
DOC = "13569383"  # doc ID 仅作回归证据，不进生产规则
HEAD_TEXT = "ITU-R WP 5D, Future technology trends of terrestrial International Mobile Telecommunications systems"
TAIL_TEXT = "towards 2030 and beyond (ITU-R Report M.2516-0), 2022."


def _unit(uid, text, box, readings=None, btype="Text"):
    return {"uid": uid, "page": "1", "box": box, "type": btype,
            "main_text": text, "cross_page": {}, "members": {},
            "readings": readings or [], "review": False,
            "confidence": {"level": "high"}}


def _page(units, w=1000.0, h=1000.0):
    return {"doc": "t17", "page": "1", "w": w, "h": h, "in_ref": True,
            "unified": units}


def _block(u, col=0):
    return {"p": 0, "col": col, "y": u["box"][1], "uid": u["uid"],
            "u": u, "t": u["main_text"]}


class T17RealDocTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(TMP_ROOT, exist_ok=True)
        cls.tmp = tempfile.mkdtemp(prefix="real_", dir=TMP_ROOT)
        cls.root = os.path.join(cls.tmp, "root")
        os.makedirs(cls.root)
        d = os.path.join(cls.root, DOC)
        os.makedirs(d)
        shutil.copytree(os.path.join(PIPE, "out", DOC, "unified"), os.path.join(d, "unified"))
        shutil.copy2(os.path.join(PIPE, "out", DOC, "merged.json"), os.path.join(d, "merged.json"))
        shutil.copy2(os.path.join(PIPE, "out_layout", DOC, "metadata.json"),
                     os.path.join(d, "metadata.json"))
        with io.open(os.path.join(PIPE, "out_layout", DOC, "metadata.json"), encoding="utf-8") as fh:
            cls.baseline_spans = json.load(fh).get("citation_spans") or []

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_first_entry_reassembled_with_head_anchor(self):
        refs, validation = R.extract_references(DOC, self.root)
        ones = [r for r in refs if r["num"] == 1]
        self.assertEqual(1, len(ones), [r["num"] for r in refs])
        raw = ones[0]["raw"]
        self.assertIn(HEAD_TEXT, raw)
        self.assertIn(TAIL_TEXT, raw)
        self.assertIn("2022", raw)
        self.assertEqual("u8_5", ones[0]["uid"])  # 头段作锚点
        self.assertEqual(9, ones[0]["page"])
        self.assertEqual(11, validation["entry_count"])

    def test_orphan_tail_and_duplicates_gone(self):
        refs, _ = R.extract_references(DOC, self.root)
        raws = [r["raw"] for r in refs]
        self.assertFalse(any(r.strip().startswith("towards 2030 and beyond") for r in raws))
        nums = [r["num"] for r in refs]
        for num in range(2, 12):
            self.assertEqual(1, nums.count(num), (num, nums))
        self.assertEqual(sorted(nums), list(range(1, 12)))

    def test_body_citation_boundary_not_degraded(self):
        R.extract_references(DOC, self.root)
        spans, val = C.extract_citations(DOC, self.root)
        self.assertEqual(0, val["duplicates_removed"])
        self.assertEqual(len(self.baseline_spans), len(spans))
        one = [s for s in spans if s["citation_text"] == "[1]"]
        self.assertEqual(1, len(one))
        self.assertEqual(1, one[0]["linked_refs"][0]["num"])
        # 正文页/栏归属未退化：正文引文句仍在 u1_7，未落入参考页
        self.assertEqual(2, one[0]["page"])
        self.assertEqual("u1_7", one[0]["uid"])

    def test_u8_2_and_body_uids_unchanged(self):
        pages, pdata = read_unified(os.path.join(self.root, DOC, "unified"))
        ref_pages, head = R.reference_region(pdata, pages)
        blocks = R._reference_blocks(pdata, ref_pages, head)
        by_uid = {b["uid"]: b for b in blocks}
        self.assertIn("u8_2", by_uid)
        self.assertIn("u8_5", by_uid)
        self.assertTrue(by_uid["u8_2"]["t"].startswith("towards 2030 and beyond"))
        self.assertTrue(by_uid["u8_5"]["t"].startswith("■ ITU-R WP 5D"))
        body = R.first_page_body_uids(pdata, ref_pages, head)
        self.assertIn("u8_3", body[8])
        self.assertNotIn("u8_5", body[8])
        self.assertNotIn("u8_2", body[8])


class T17SyntheticTest(unittest.TestCase):
    def _pdata(self, head_text, tail_text, head_reading=None, next_line="2. Next, A. (2019). Title. J, 1, 1-2."):
        h = _unit("u0_0", "참고문헌", [100, 100, 200, 130], btype="Section-header")
        hu = _unit("u0_1", "■ " + head_text, [120, 800, 500, 850],
                   readings=[{"ch": "dots", "text": "1. " + head_text}] if head_reading is None
                   else head_reading)
        tu = _unit("u0_2", tail_text + "\n" + next_line, [600, 150, 1000, 200])
        pdata = {0: _page([h, hu, tu])}
        head = (0, "u0_0", 100, 130)
        return pdata, head, [_block(hu, 0), _block(tu, 1)]

    def test_valid_continuation_merges(self):
        pdata, head, blocks = self._pdata(HEAD_TEXT, TAIL_TEXT)
        got = R._cross_column_first_entry(pdata, {0}, head, blocks)
        self.assertIsNotNone(got)
        self.assertEqual(1, got["num"])
        self.assertIn(HEAD_TEXT, got["text"])
        self.assertIn(TAIL_TEXT, got["text"])
        self.assertEqual("u0_1", got["uid"])
        self.assertEqual([120, 800, 500, 850], got["box"])
        self.assertEqual(TAIL_TEXT, got.pop("tail"))

    def test_two_columns_each_start_new_entry_no_merge(self):
        pdata, head, blocks = self._pdata(
            HEAD_TEXT, "1. Gamma Delta (2020). A complete entry. J, 2, 3-4.",
            next_line="2. Epsilon, F. (2021). Another entry. K, 3, 5-6.")
        self.assertIsNone(R._cross_column_first_entry(pdata, {0}, head, blocks))

    def test_missing_number_on_head_no_merge(self):
        pdata, head, blocks = self._pdata(HEAD_TEXT, TAIL_TEXT, head_reading=[])
        self.assertIsNone(R._cross_column_first_entry(pdata, {0}, head, blocks))

    def test_head_with_year_no_merge(self):
        pdata, head, blocks = self._pdata(
            "Alpha Beta (2019). Complete first entry. J, 1, 1-2.", TAIL_TEXT)
        self.assertIsNone(R._cross_column_first_entry(pdata, {0}, head, blocks))

    def test_tail_without_next_number_no_merge(self):
        pdata, head, blocks = self._pdata(HEAD_TEXT, TAIL_TEXT, next_line="Continuing prose with no number.")
        self.assertIsNone(R._cross_column_first_entry(pdata, {0}, head, blocks))

    def test_tail_not_continuation_no_merge(self):
        pdata, head, blocks = self._pdata(HEAD_TEXT, "Towards 2030 and beyond (2022).")
        self.assertIsNone(R._cross_column_first_entry(pdata, {0}, head, blocks))

    def test_same_column_not_merged(self):
        pdata, head, blocks = self._pdata(HEAD_TEXT, TAIL_TEXT)
        tu = _unit("u0_2", TAIL_TEXT + "\n2. Next, A. (2019). Title. J, 1, 1-2.",
                   [120, 150, 500, 200])
        blocks[1] = _block(tu, 0)
        self.assertIsNone(R._cross_column_first_entry(pdata, {0}, head, blocks))


if __name__ == "__main__":
    unittest.main(verbosity=2)
