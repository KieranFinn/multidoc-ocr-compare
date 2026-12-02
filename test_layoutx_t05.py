# -*- coding: utf-8 -*-
"""T05 回归：刊源渠道回退只认实在的页顶/页底边界。

临时输入一律写到项目外的 kci_t05 目录；不碰 out/ 原始产物。
运行：python -B -X utf8 test_layoutx_t05.py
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

from layoutx import masthead

TMP_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Temp", "kci_t05")
OUT = os.path.join(PIPE, "out")
OUT_LAYOUT = os.path.join(PIPE, "out_layout")


def _write_json(path, obj):
    with io.open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)


def _read_meta(path):
    with io.open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _base_meta(doc):
    empty = {"value": None, "confidence": {"level": "low", "source": "regex"}}
    return {"doc": doc, "title": {"value": None}, "title_en": {"value": None},
            "authors": [], "journal": dict(empty), "journal_en": dict(empty),
            "volume": dict(empty), "issue": dict(empty), "pages": dict(empty)}


def _mk_doc(root, doc, channel_by_page):
    """最小输入：unified 只有正文（不泄漏期号），期号证据只在 merged.json 渠道块。"""
    d = os.path.join(root, doc)
    os.makedirs(os.path.join(d, "unified"), exist_ok=True)
    w, h = 800.0, 1000.0
    unified = [{"uid": "u0_0", "page": "1", "box": [0, 0, w, h],
                "type": "Text", "main_text": "본문 텍스트 입니다"}]
    _write_json(os.path.join(d, "unified", "page_0.json"),
                {"doc": doc, "page": "1", "w": w, "h": h, "in_ref": False, "unified": unified})
    pages = []
    for pnum, blocks in sorted(channel_by_page.items()):
        pages.append({"page": pnum, "w": w, "h": h,
                      "channels": {"mineru": blocks, "dots": [], "paddle": []}})
    _write_json(os.path.join(d, "merged.json"), {"doc": doc, "page_data": pages})
    _write_json(os.path.join(d, "metadata.json"), _base_meta(doc))
    return d


def _copy_doc(root, doc, with_base=False):
    """复制只读输入到临时目录（显式补入 merged.json），不修改 out/。"""
    src = os.path.join(OUT, doc)
    dst = os.path.join(root, doc)
    os.makedirs(dst)
    shutil.copytree(os.path.join(src, "unified"), os.path.join(dst, "unified"))
    shutil.copy2(os.path.join(src, "merged.json"), os.path.join(dst, "merged.json"))
    if with_base and os.path.isfile(os.path.join(OUT_LAYOUT, doc, "metadata.json")):
        shutil.copy2(os.path.join(OUT_LAYOUT, doc, "metadata.json"),
                     os.path.join(dst, "metadata.json"))
    else:
        _write_json(os.path.join(dst, "metadata.json"), _base_meta(doc))
    return dst


class T05ChannelMarginTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(TMP_ROOT, exist_ok=True)
        cls.tmp = tempfile.mkdtemp(prefix="repro_", dir=TMP_ROOT)
        cls.root = os.path.join(cls.tmp, "root")
        os.makedirs(cls.root)
        _copy_doc(cls.root, "13569943", with_base=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_13569943_cited_issue_66_not_used(self):
        res, _audit = masthead.extract_masthead("13569943", self.root)
        self.assertNotEqual(res["issue"]["value"], 66)
        self.assertIsNone(res["issue"]["value"])
        self.assertEqual(res["pages"]["value"], "31-55")
        # 首页页脚印英文刊名，次页页码块印韩文主刊名（32 중국사회과학논총）。
        self.assertEqual(res["journal"]["value"], "중국사회과학논총")
        self.assertEqual(res["journal"]["confidence"]["source"], "doi_registry")
        self.assertEqual(res["journal_en"]["value"], "The Korea Journal of Chinese Social Science")

    def test_channel_regions_drops_footnote_block(self):
        rows = masthead._channel_regions(os.path.join(self.root, "13569943"))
        self.assertTrue(rows)
        self.assertFalse(any(u"제66호" in line for _p, _uid, line in rows))
        self.assertTrue(any(u"중국사회과학논총" in line for _p, _uid, line in rows))


class T05SyntheticBoundaryTest(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="syn_", dir=TMP_ROOT)
        self.root = os.path.join(self.tmp, "root")
        os.makedirs(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, name, blocks):
        _mk_doc(self.root, name, {1: blocks})
        return masthead.extract_masthead(name, self.root)[0]

    def test_page_margin_masthead_fills_empty_issue(self):
        res = self._run("margin", [
            {"cat": "Page-footer", "box": [50, 900, 750, 930],
             "text": "테스트저널 | 제5권 제3호"}])
        self.assertEqual(res["issue"]["value"], 3)
        self.assertEqual(res["volume"]["value"], 5)
        self.assertEqual(res["issue"]["confidence"]["source"], "layoutx_channel_margin")

    def test_footnote_even_at_margin_cannot_fill(self):
        res = self._run("footnote", [
            {"cat": "Footnote", "box": [50, 920, 750, 950],
             "text": "2 저자, \"인용\" 시험저널 제66호 (2013)"}])
        self.assertIsNone(res["issue"]["value"])

    def test_body_issue_cannot_fill(self):
        res = self._run("body", [
            {"cat": "Text", "box": [50, 300, 750, 500],
             "text": "본문에서 시험저널 제66호 를 인용했다"}])
        self.assertIsNone(res["issue"]["value"])

    def test_no_coord_structural_block_kept(self):
        res = self._run("nocoord", [
            {"cat": "Page-footer", "box": [], "text": "테스트저널 | 제5권 제3호"}])
        self.assertEqual(res["issue"]["value"], 3)

    def test_empty_channel_no_fill_no_crash(self):
        res = self._run("empty", [])
        self.assertIsNone(res["issue"]["value"])
        self.assertEqual(masthead._channel_regions(os.path.join(self.root, "empty")), [])


class T05ControlDocTest(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="ctrl_", dir=TMP_ROOT)
        self.root = os.path.join(self.tmp, "root")
        os.makedirs(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_reliable_volume_issue_preserved(self):
        # D07: 13563526 的 issue=11 原为脚注参考文献编号误提，已排除
        expected = {"13568641": (14, 3), "13564000": (6, 2), "13563526": (20, None)}
        for doc, (vol, iss) in expected.items():
            _copy_doc(self.root, doc, with_base=True)
            res, _audit = masthead.extract_masthead(doc, self.root)
            self.assertEqual(res["volume"]["value"], vol, doc)
            self.assertEqual(res["issue"]["value"], iss, doc)


if __name__ == "__main__":
    unittest.main(verbosity=2)
