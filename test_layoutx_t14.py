# -*- coding: utf-8 -*-
"""T14 回归：混排书目块中的运行页眉不进条目，页码续行仍归上一条书目。

临时输入一律写到 LOCALAPPDATA\\Temp\\kci_t14，不碰项目 out/ 原始产物。
运行：python -B -X utf8 test_layoutx_t14.py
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
from metapy import refs as grammar
from metapy.common import read_unified

TMP_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                        "Temp", "kci_t14")
DOC = "13567062"  # doc ID 仅作回归证据，不进生产规则
HEAD = "1070 한국과 세계 제7권 5호 (2025)"
CHOE = "조재곤. 2014. “동양평화론의 논의 기저와 역사상.” 『역사와 현실』 94, 489-523."
REAL = ("조한범·홍관희·황병덕·허문영·박형중·이우영. 2004. 『동북아 평화문화 비교 연구』. 통일연구원.\n"
        "현광호. 2010. “안중근의 한중일 인식-동양평화론의 배경.” 『한국학논총』 33, 371-396.\n"
        "Barak, O. 2005. “The Failure of the Peace Process.” *Journal of Peace Research* 42(6), 719-736.")
JOURNAL_KEEP = "김철수. 2020. “테스트 제목.” 한국과 세계 제7권 5호 (2025), 489-523."


def _unit(uid, text, box, members=None, btype="Text"):
    return {"uid": uid, "page": uid.split("_")[0].replace("u", ""), "box": box,
            "type": btype, "main_text": text, "cross_page": {},
            "members": members or {}, "readings": [], "review": False,
            "confidence": {"level": "high"}}


def _page(units, h=1000):
    return {"doc": "t14", "page": "1", "w": 1000, "h": h, "in_ref": True,
            "unified": units}


def _header_members():
    return {
        "dots": [{"cat": "Page-header", "text": HEAD, "box": [100, 80, 500, 110]},
                 {"cat": "Text", "text": "489-523.", "box": [100, 140, 250, 170]}],
        "paddle": [{"cat": "Page-number", "text": "1070", "box": [100, 85, 150, 110]},
                   {"cat": "Page-header", "text": "한국과 세계 제7권 5호 (2025)",
                    "box": [180, 85, 500, 110]}],
    }


class T14RealDocTest(unittest.TestCase):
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
            cls.original_meta = json.load(fh)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_running_header_removed_from_blocks_and_entries(self):
        pages, pdata = read_unified(os.path.join(self.root, DOC, "unified"))
        ref_pages, head = R.reference_region(pdata, pages)
        blocks = R._reference_blocks(pdata, ref_pages, head)
        by_uid = {b["uid"]: b for b in blocks}
        self.assertIn("u20_16", by_uid)
        self.assertIn("u21_0", by_uid)
        self.assertTrue(by_uid["u20_16"]["t"].endswith("489-523."))
        self.assertNotIn("1070", by_uid["u20_16"]["t"])
        self.assertTrue(by_uid["u21_0"]["t"].startswith("조한범·"))
        self.assertNotIn("한국과 세계 제7권", by_uid["u21_0"]["t"])
        entries = grammar._blocks_to_entries(blocks)
        self.assertFalse(any(HEAD in e["text"] or "한국과 세계 제7권 5호" in e["text"]
                             for e in entries))
        choe = [e for e in entries if e["uid"] == "u20_16"]
        self.assertEqual(len(choe), 1)
        self.assertEqual(choe[0]["text"], CHOE)
        self.assertGreaterEqual(sum(1 for e in entries if e["uid"] == "u21_0"), 20)

    def test_extract_keeps_boundaries_and_only_metas_references_change(self):
        refs, validation = R.extract_references(DOC, self.root)
        raws = [r["raw"] for r in refs]
        self.assertFalse(any(HEAD in raw or "한국과 세계 제7권 5호" in raw for raw in raws))
        self.assertIn(CHOE, raws)
        self.assertEqual(refs[0]["uid"], self.original_meta["references"][0]["uid"])
        self.assertEqual(refs[0]["raw"], self.original_meta["references"][0]["raw"])
        self.assertEqual(refs[-1]["uid"], self.original_meta["references"][-1]["uid"])
        self.assertEqual(refs[-1]["raw"], self.original_meta["references"][-1]["raw"])
        with io.open(os.path.join(self.root, DOC, "metadata.json"), encoding="utf-8") as fh:
            meta = json.load(fh)
        for key in ("doc", "title", "abstract", "journal", "volume", "issue", "pages"):
            self.assertEqual(meta.get(key), self.original_meta.get(key), key)
        self.assertEqual(validation["region_pages"], [21, 22, 23, 24, 25, 26])


class T14SyntheticTest(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="syn_", dir=TMP_ROOT)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _blocks(self, first_line, extra=""):
        text = first_line + "\n" + REAL + ("\n" + extra if extra else "")
        pdata = {
            0: _page([_unit("p0", "조재곤. 2014. “동양평화론의 논의 기저와 역사상.” 『역사와 현실』 94,",
                            [100, 500, 900, 560])]),
            1: _page([_unit("p1", text, [100, 80, 900, 700], _header_members())]),
        }
        return R._reference_blocks(pdata, {0, 1}, None)

    def test_glued_header_prefix_keeps_page_tail(self):
        blocks = self._blocks(HEAD + "489-523.")
        by_uid = {b["uid"]: b for b in blocks}
        self.assertTrue(by_uid["p0"]["t"].endswith("489-523."))
        self.assertNotIn("1070", by_uid["p0"]["t"])
        self.assertTrue(by_uid["p1"]["t"].startswith("조한범·"))
        self.assertNotIn("한국과 세계 제7권", by_uid["p1"]["t"])
        entries = grammar._blocks_to_entries(blocks)
        self.assertEqual([e["text"] for e in entries if e["uid"] == "p0"], [CHOE])
        self.assertFalse(any(HEAD in e["text"] for e in entries))
        self.assertEqual(sum(1 for e in entries if e["uid"] == "p1"), 3)

    def test_split_header_lines_same_cleanup(self):
        blocks = self._blocks("1070\n한국과 세계 제7권 5호 (2025)\n489-523.")
        by_uid = {b["uid"]: b for b in blocks}
        self.assertTrue(by_uid["p0"]["t"].endswith("489-523."))
        self.assertTrue(by_uid["p1"]["t"].startswith("조한범·"))
        entries = grammar._blocks_to_entries(blocks)
        self.assertFalse(any(HEAD in e["text"] or "한국과 세계 제7권 5호" in e["text"]
                             for e in entries))

    def test_real_journal_volume_issue_pages_not_batch_deleted(self):
        blocks = self._blocks(HEAD + "489-523.", JOURNAL_KEEP)
        entries = grammar._blocks_to_entries(blocks)
        texts = [e["text"] for e in entries if e["uid"] == "p1"]
        self.assertEqual(len(texts), 4)
        self.assertIn(JOURNAL_KEEP, texts)
        self.assertTrue(any("42(6), 719-736" in t for t in texts))

    def test_no_page_header_member_leaves_text_untouched(self):
        text = HEAD + "489-523.\n" + REAL
        pdata = {0: _page([_unit("p0", text, [100, 80, 900, 700])])}
        blocks = R._reference_blocks(pdata, {0}, None)
        self.assertEqual(blocks[0]["t"], text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
