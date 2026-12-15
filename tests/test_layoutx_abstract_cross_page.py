# -*- coding: utf-8 -*-
"""LX-ABS-01: 韩文摘要跨页续接的边界测试。"""

import json
import os
import shutil
import sys
import tempfile
import unittest

PIPE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PIPE not in sys.path:
    sys.path.insert(0, PIPE)

from layoutx import abstracts
from metapy.abs import _collect_abstract
from metapy.common import read_unified


def _unit(uid, kind, text, y, x=100.0, width=1050.0):
    return {"uid": uid, "type": kind, "box": [x, float(y), x + width, float(y) + 40],
            "main_text": text, "review": False, "confidence": {"level": "high"},
            "cross_page": {}, "page": 1}


def _pages(page0, page1=None):
    pdata = {0: {"w": 1240, "h": 1653, "page": 0, "unified": page0}}
    pages = [0]
    if page1 is not None:
        pdata[1] = {"w": 1240, "h": 1653, "page": 1, "unified": page1}
        pages.append(1)
    return pages, pdata


HEAD = _unit("u0_3", "Section-header", "■ 국문초록", 100)
FIRST = "본 연구는 홍콩 기독교의 현지화 과정을 고찰하였다.홍콩의 영토가 확대되고 인구가 증가하면서, 홍콩은"
CONT = "더 많은 선교단체가 진출한 선교지가 되었다. 이 변화는 현지화의 속도를 높였다."


def _cross(pdata, pages, text, uids):
    return abstracts._korean_abstract_cross_page(pdata, pages, HEAD, text, uids)


class KoreanCrossPageTest(unittest.TestCase):
    def test_real_13564000_stops_before_keywords_and_drops_footer(self):
        src = os.path.join(PIPE, "out", "13564000")
        if not os.path.isdir(os.path.join(src, "unified")):
            self.skipTest("missing real sample 13564000")
        with tempfile.TemporaryDirectory(prefix="lxabs01_real_", dir=PIPE) as tmp:
            dst = os.path.join(tmp, "13564000")
            os.makedirs(dst)
            shutil.copytree(os.path.join(src, "unified"), os.path.join(dst, "unified"))
            shutil.copy2(os.path.join(src, "metadata.json"), os.path.join(dst, "metadata.json"))
            with open(os.path.join(src, "metadata.json"), encoding="utf-8") as fh:
                before = json.load(fh)
            got = abstracts.extract_abstracts("13564000", tmp)
            with open(os.path.join(dst, "metadata.json"), encoding="utf-8") as fh:
                after = json.load(fh)
        abstract = got["abstract"]
        value = abstract.get("value") or ""
        self.assertIn("더 많은 선교단체가 진출한 선교지가 되었다.", value)
        self.assertIn("아래로부터의 개방적인 ‘현지화’ 선교 전통을 이어나가고 있다.", value)
        self.assertNotIn("www.kci", value)
        self.assertNotIn("주제어", value)
        self.assertEqual(["u0_4", "u0_5", "u1_1", "u1_2"],
                         abstract["confidence"]["body_uids"])
        self.assertEqual("layoutx_header", abstract["confidence"]["source"])
        # abstract_en 由后续 source_boundaries 层从印刷 PDF 补全（13564000 为第 3 页），
        # 这里只校验提取层不破坏其它字段；最终值另由边界测试覆盖。
        self.assertEqual({"value", "from_tail", "confidence"}, set(after["abstract_en"]))
        for key in set(before) | set(after):
            if key not in ("abstract", "abstract_en"):
                self.assertEqual(before.get(key), after.get(key), key)

    def test_complete_first_page_is_unchanged_even_with_footer(self):
        original = "본 연구는 현지화 과정을 고찰하였다.\nwww.kci.go.kr"
        pages, pdata = _pages(
            [HEAD, _unit("u0_4", "Text", original.split("\nwww.kci.go.kr")[0], 200),
             _unit("u0_7", "Text", "www.kci.go.kr", 400)],
            [_unit("u1_1", "Text", CONT, 200), _unit("u1_2", "Text", "주제어: 홍콩", 400)])
        text, uids, cont = _cross(pdata, pages, original, ["u0_4", "u0_7"])
        self.assertFalse(cont)
        self.assertEqual(original, text)
        self.assertEqual(["u0_4", "u0_7"], uids)

    def test_unfinished_without_keyword_anchor_is_not_extended(self):
        pages, pdata = _pages(
            [HEAD, _unit("u0_4", "Text", FIRST, 200), _unit("u0_7", "Text", "www.kci.go.kr", 400)],
            [_unit("u1_1", "Text", CONT, 200),
             _unit("u1_2", "Text", "이 장에서는 다음 절에서 논의한다.", 400)])
        original = FIRST + "\nwww.kci.go.kr"
        text, uids, cont = _cross(pdata, pages, original, ["u0_4", "u0_7"])
        self.assertFalse(cont)
        self.assertEqual(original, text)
        self.assertEqual(["u0_4", "u0_7"], uids)

    def test_keyword_stops_continuation_and_footer_is_stripped(self):
        for keyword in ("주제어: 홍콩", "Key words: Hong Kong"):
            with self.subTest(keyword=keyword):
                pages, pdata = _pages(
                    [HEAD, _unit("u0_4", "Text", FIRST, 200),
                     _unit("u0_7", "Text", "https://www.kci.go.kr/", 400)],
                    [_unit("u1_1", "Text", CONT, 200),
                     _unit("u1_2", "Text", keyword + "\nwww.kci.go.kr", 400)])
                text, uids, cont = _cross(pdata, pages, FIRST + "\nhttps://www.kci.go.kr/",
                                          ["u0_4", "u0_7"])
                self.assertTrue(cont)
                self.assertEqual(FIRST + "\n" + CONT, text)
                self.assertEqual(["u0_4", "u1_1"], uids)

    def test_other_column_blocks_are_not_collected(self):
        p0 = [HEAD, _unit("u0_4", "Text", FIRST, 200, 100, 200),
              _unit("u0_5", "Text", "참고 문헌", 300, 700, 200),
              _unit("u0_6", "Text", "A study on policy and church history in Hong Kong", 400, 700, 200)]
        p1 = [_unit("u1_9", "Text", CONT, 200, 700, 200),
              _unit("u1_1", "Text", CONT, 300, 100, 200),
              _unit("u1_2", "Text", "주제어: 홍콩", 400, 100, 200)]
        pages, pdata = _pages(p0, p1)
        text, uids, cont = _cross(pdata, pages, FIRST, ["u0_4"])
        self.assertTrue(cont)
        self.assertEqual(FIRST + "\n" + CONT, text)
        self.assertEqual(["u0_4", "u1_1"], uids)

    def test_english_path_symbols_are_untouched(self):
        udir = os.path.join(PIPE, "out", "13564024", "unified")
        if not os.path.isdir(udir):
            self.skipTest("missing real sample 13564024")
        pages, pdata = read_unified(udir)
        result = abstracts._english_without_header(pdata, pages)
        self.assertIsNotNone(result)
        self.assertEqual("u24_2", result["confidence"]["uid_head"])
        self.assertTrue(result["value"].startswith("There has been continuous interest"))

    def test_collector_first_page_value_unchanged(self):
        pages, pdata = _pages([HEAD, _unit("u0_4", "Text", FIRST, 200)])
        text, uids = _collect_abstract(pdata, [0], HEAD, max_pages=1)
        self.assertEqual(FIRST, text)
        self.assertNotIn("u1_1", uids)


if __name__ == "__main__":
    unittest.main()
