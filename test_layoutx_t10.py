# -*- coding: utf-8 -*-
"""T10 回归：首个书目页按栏 + 阅读顺序区分正文与书目。

临时输入一律写到项目外的 kci_t10 目录；不碰 out/ 原始产物。
运行：python -B -X utf8 test_layoutx_t10.py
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

from layoutx import citations, references
from metapy.common import read_unified

TMP_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Temp", "kci_t10")


def _write_json(path, obj):
    with io.open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)


def _copy_doc(root, doc, src):
    dst = os.path.join(root, doc)
    os.makedirs(dst)
    shutil.copytree(os.path.join(src, "unified"), os.path.join(dst, "unified"))
    for meta in (os.path.join(PIPE, "out_layout", doc, "metadata.json"),
                 os.path.join(PIPE, "out_layout_kci11_v13", doc, "metadata.json"),
                 os.path.join("E:/KCI11_17", "out_layout", doc, "metadata.json")):
        if os.path.isfile(meta):
            shutil.copy2(meta, os.path.join(dst, "metadata.json"))
            break
    return dst


def _block(uid, btype, box, text):
    return {"uid": uid, "type": btype, "box": box, "main_text": text,
            "cross_page": {}, "review": False, "confidence": {"level": "high"}}


class T10RealDocTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(TMP_ROOT, exist_ok=True)
        cls.tmp = tempfile.mkdtemp(prefix="real_", dir=TMP_ROOT)
        cls.root = os.path.join(cls.tmp, "root")
        os.makedirs(cls.root)
        _copy_doc(cls.root, "13564495", os.path.join(PIPE, "out", "13564495"))
        _copy_doc(cls.root, "13579096", "E:/KCI11_17/out/13579096")
        _copy_doc(cls.root, "13569383", os.path.join(PIPE, "out", "13569383"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_13564495_single_column_body_before_header(self):
        pages, pdata = read_unified(os.path.join(self.root, "13564495", "unified"))
        ref_pages, head = references.reference_region(pdata, pages)
        self.assertEqual(head[1], "u13_7")
        body = references.first_page_body_uids(pdata, ref_pages, head)
        self.assertIn(head[0], body)
        self.assertIn("u13_6", body[head[0]])
        self.assertNotIn("u13_8", body[head[0]])
        blocks = references._reference_blocks(pdata, ref_pages, head)
        self.assertNotIn("u13_6", {b["uid"] for b in blocks})
        self.assertIn("u13_8", {b["uid"] for b in blocks})
        refs, _ = references.extract_references("13564495", self.root)
        self.assertFalse(any(r["uid"] == "u13_6" for r in refs))

    def test_13564495_three_citations_each_once_with_backlink(self):
        spans, _ = citations.extract_citations("13564495", self.root)
        for text in ("Hirvela(1997)", "Brandt(1990)", "White(1983)"):
            hits = [s for s in spans if s["citation_text"] == text and s["page"] == 14]
            self.assertEqual(len(hits), 1, text)
            self.assertEqual(hits[0]["uid"], "u13_6", text)
            self.assertTrue(hits[0]["linked_refs"], text)

    def test_13579096_two_column_header_order_anomaly(self):
        pages, pdata = read_unified(os.path.join(self.root, "13579096", "unified"))
        ref_pages, head = references.reference_region(pdata, pages)
        self.assertEqual(head[1], "u9_6")
        # unified 数组里 u9_6(节头) 排在 u9_8(左栏正文) 之前，但归属只看几何位置。
        uids = [u["uid"] for u in pdata[head[0]]["unified"]]
        self.assertLess(uids.index("u9_6"), uids.index("u9_8"))
        body = references.first_page_body_uids(pdata, ref_pages, head)
        self.assertIn("u9_8", body[head[0]])
        self.assertNotIn("u9_7", body[head[0]])
        refs, _ = references.extract_references("13579096", self.root)
        self.assertFalse(any(r["uid"] == "u9_8" for r in refs))
        self.assertTrue(any(r["uid"] == "u9_7" for r in refs))
        spans, _ = citations.extract_citations("13579096", self.root)
        hits = [s for s in spans if s["uid"] == "u9_8" and s["page"] == 10]
        self.assertTrue(hits)
        self.assertTrue({s["citation_text"] for s in hits} >=
                        {"McGranahan, 2010", "Hui, 2021"})

    def test_13569383_upstream_candidate_and_dedup(self):
        pages, pdata = read_unified(os.path.join(self.root, "13569383", "unified"))
        ref_pages, head = references.reference_region(pdata, pages)
        blocks = references._reference_blocks(pdata, ref_pages, head)
        self.assertIn("u8_2", {b["uid"] for b in blocks})
        refs, _ = references.extract_references("13569383", self.root)
        self.assertEqual(len(refs), 11)
        # T17 把第 1 条跨栏拼回后，头部锚点取自 u8_5，其余 10 条仍为 u8_2；
        # 这里核对头文在 u8_5 且两条读法各归其位，而不是旧的全部 u8_2 断言。
        self.assertEqual(1, sum(1 for r in refs if r["uid"] == "u8_5"))
        self.assertEqual(10, sum(1 for r in refs if r["uid"] == "u8_2"))
        self.assertTrue(any(r.get("num") == 1 and r["uid"] == "u8_5" for r in refs))
        spans, val = citations.extract_citations("13569383", self.root)
        self.assertEqual(val["duplicates_removed"], 0)
        keys = [citations._dedup_key(s["page"], s["sentence"], s["citation_text"],
                                     (s.get("linked_refs") or [{}])[0]) for s in spans]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertTrue(any(s["linked_refs"] for s in spans))


class T10SyntheticTest(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="syn_", dir=TMP_ROOT)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _mk_pdata(self, page0_blocks, page1_text=None):
        hdr = _block("h", "Section-header", [400, 400, 600, 430], "참고문헌")
        return {0: {"doc": "syn", "page": "1", "w": 1000, "h": 1000, "in_ref": True,
                    "unified": page0_blocks},
                1: {"doc": "syn", "page": "2", "w": 1000, "h": 1000, "in_ref": True,
                    "unified": [_block("p1_0", "Text", [50, 50, 950, 700],
                                       page1_text or "Kim, S. (2021). Title. Journal.\n"
                                       "Lee, Y. (2020). Title. Journal.\n"
                                       "Park, J. (2019). Title. Journal.\n"
                                       "Choi, B. (2018). Title. Journal.")]}}

    def test_single_column_body_before_header(self):
        body = _block("b", "Text", [50, 100, 950, 300],
                      "Kim (2020) argued. Lee (2021) replied.")
        biblio = _block("r", "Text", [50, 450, 950, 700],
                        "Kim, S. (2020). Title. Journal.\n"
                        "Lee, Y. (2021). Title. Journal.\n"
                        "Park, J. (2019). Title. Journal.\n"
                        "Choi, B. (2018). Title. Journal.")
        pdata = self._mk_pdata([body, _block("h", "Section-header", [400, 400, 600, 430], "참고문헌"), biblio])
        head = (0, "h", 400, 430)
        self.assertEqual(references.first_page_body_uids(pdata, {0, 1}, head), {0: {"b"}})
        blocks = references._reference_blocks(pdata, {0, 1}, head)
        self.assertNotIn("b", {x["uid"] for x in blocks})
        self.assertIn("r", {x["uid"] for x in blocks})

    def test_two_column_identical_shape_by_header_column(self):
        left_body = _block("lb", "Text", [50, 100, 450, 300], "Kim (2020) argued.")
        right_body = _block("rb", "Text", [550, 100, 950, 300], "Lee (2021) replied.")
        left_tail = _block("lt", "Text", [50, 320, 450, 650], "Park (2019) added.")
        right_biblio = _block("rbib", "Text", [550, 400, 950, 700],
                              "Kim, S. (2020). Title. Journal.\n"
                              "Lee, Y. (2021). Title. Journal.\n"
                              "Park, J. (2019). Title. Journal.\n"
                              "Choi, B. (2018). Title. Journal.")
        hdr = _block("h", "Section-header", [550, 350, 750, 380], "참고문헌")
        pdata = self._mk_pdata([left_body, right_body, left_tail, hdr, right_biblio])
        head = (0, "h", 350, 380)
        body = references.first_page_body_uids(pdata, {0, 1}, head)[0]
        self.assertEqual(body, {"lb", "rb", "lt"})

    def test_header_array_order_does_not_change_attribution(self):
        left_body = _block("lb", "Text", [50, 100, 450, 300], "Kim (2020) argued.")
        right_biblio = _block("rbib", "Text", [550, 400, 950, 700],
                              "Kim, S. (2020). Title. Journal.\n"
                              "Lee, Y. (2021). Title. Journal.\n"
                              "Park, J. (2019). Title. Journal.\n"
                              "Choi, B. (2018). Title. Journal.")
        hdr = _block("h", "Section-header", [550, 350, 750, 380], "참고문헌")
        pdata = self._mk_pdata([hdr, right_biblio, left_body])  # 节头排在最前
        head = (0, "h", 350, 380)
        self.assertEqual(references.first_page_body_uids(pdata, {0, 1}, head), {0: {"lb"}})

    def test_pure_bibliography_page_yields_no_body_citations(self):
        biblio = _block("r", "Text", [50, 100, 950, 700],
                        "Kim, S. (2020). Title. Journal.\n"
                        "Lee, Y. (2021). Title. Journal.\n"
                        "Park, J. (2019). Title. Journal.\n"
                        "Choi, B. (2018). Title. Journal.")
        hdr = _block("h", "Section-header", [400, 50, 600, 80], "참고문헌")
        pdata = self._mk_pdata([hdr, biblio])
        head = (0, "h", 50, 80)
        self.assertEqual(references.first_page_body_uids(pdata, {0, 1}, head), {})
        blocks, _n, _f = citations.body_blocks(pdata, [0, 1], {0, 1},
                                               references.first_page_body_uids(pdata, {0, 1}, head))
        self.assertFalse(any(u["uid"] in ("h", "r") for _p, u, _t in blocks))


if __name__ == "__main__":
    unittest.main(verbosity=2)
