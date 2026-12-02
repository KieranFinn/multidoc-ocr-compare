# -*- coding: utf-8 -*-
"""T18 回归：首页装饰性 ■ 국문초록 显式头走原摘要收集口径。

临时输入/产物一律写到项目外的 kci_t18 目录，不碰 out/ 与 out_layout/。
运行：python -B -X utf8 test_layoutx_t18.py
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

PIPE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PIPE)

from layoutx import abstracts
from metapy.common import ABS_HEAD_KO

TMP_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                        "Temp", "kci_t18")
OUT = os.path.join(PIPE, "out")


def _write_json(path, obj):
    with io.open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)


def _read_json(path):
    with io.open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _mk_doc(root, doc, blocks):
    d = os.path.join(root, doc)
    os.makedirs(os.path.join(d, "unified"), exist_ok=True)
    _write_json(os.path.join(d, "unified", "page_0.json"),
                {"doc": doc, "page": 1, "w": 1000.0, "h": 1000.0,
                 "in_ref": False, "unified": blocks})
    # 无 merged.json：渠道兜底不可用，显式头必须自身成功
    _write_json(os.path.join(d, "metadata.json"), {"doc": doc, "title_en": {"value": None}})
    return d


def _blk(uid, kind, y0, y1, text, typ="Text", role=None):
    return {"uid": uid, "page": 1, "type": typ, "box": [10.0, y0, 900.0, y1],
            "main_text": text, "cross_page": {"role": role} if role else {}}


def _copy_doc(root, doc):
    """只复制只读输入 unified/，刻意不带 merged.json/根级聚合文件。"""
    src, dst = os.path.join(OUT, doc), os.path.join(root, doc)
    os.makedirs(dst)
    shutil.copytree(os.path.join(src, "unified"), os.path.join(dst, "unified"))
    _write_json(os.path.join(dst, "metadata.json"), {"doc": doc, "title_en": {"value": None}})
    return dst


class T18HeadDetectionTest(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="t18_", dir=TMP_ROOT)
        self.root = os.path.join(self.tmp, "root")
        os.makedirs(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _pdata(self, head_text, typ="Section-header", role=None, extra=None):
        blocks = [_blk("h", "head", 10.0, 20.0, head_text, typ, role)]
        blocks.extend(extra or [])
        return {0: {"w": 1000.0, "h": 1000.0, "unified": blocks}}  # pdata 用 0 基页号，块内 page 用 1 基

    def test_decorated_head_hit(self):
        pdata = self._pdata(u"■ 국문초록")
        self.assertIsNone(ABS_HEAD_KO.match(u"■ 국문초록"))  # 旧表达式确实不命中
        self.assertEqual(abstracts._head_marked_korean(pdata)["uid"], "h")
        pdata = self._pdata(u"◆ 국문 요약")
        self.assertEqual(abstracts._head_marked_korean(pdata)["uid"], "h")

    def test_undecorated_and_body_mention_not_head(self):
        self.assertIsNone(abstracts._head_marked_korean(self._pdata(u"국문초록")))
        self.assertIsNone(abstracts._head_marked_korean(self._pdata(u"요약")))
        self.assertIsNone(abstracts._head_marked_korean(self._pdata(u"■ 국문초록", typ="Text", role="head")))
        # 正文里引用"국문초록"字样（块首是正文/次行才是装饰头）都不算头
        self.assertIsNone(abstracts._head_marked_korean(
            self._pdata(u"본 연구에서는 국문초록을 참고했다", typ="Text")))
        self.assertIsNone(abstracts._head_marked_korean(self._pdata(
            u"서론", typ="Section-header",
            extra=[_blk("b", "body", 30.0, 60.0, u"본문이 시작된다\n■ 국문초록", "Text")])))

    def test_keyword_stops_collection(self):
        body = u"본 연구는 홍콩 기독교의 현지화 과정을 고찰하였다. " * 6
        trailing = u"이 뒤의 문장은 키워드 다음에 오는 본문이다." * 4
        blocks = [_blk("h", "head", 10.0, 20.0, u"■ 국문초록", "Section-header"),
                  _blk("b", "body", 30.0, 240.0, body),
                  _blk("k", "kw", 250.0, 270.0, u"주제어: 홍콩, 선교"),
                  _blk("z", "after", 280.0, 500.0, trailing)]
        _mk_doc(self.root, "syn", blocks)
        res = abstracts.extract_abstracts("syn", self.root)
        a = res["abstract"]
        self.assertEqual(a["confidence"]["uid_head"], "h")
        self.assertEqual(a["confidence"]["source"], "layoutx_header")
        self.assertIn(u"본 연구는 홍콩", a["value"])
        self.assertNotIn(u"주제어", a["value"])
        self.assertNotIn(u"이 뒤의 문장", a["value"])


class T18RealDocTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(TMP_ROOT, exist_ok=True)
        cls.tmp = tempfile.mkdtemp(prefix="real_", dir=TMP_ROOT)
        cls.fixed = os.path.join(cls.tmp, "fixed")
        cls.before = os.path.join(cls.tmp, "before")
        os.makedirs(cls.fixed)
        os.makedirs(cls.before)
        for doc in ("13564000", "13563529"):
            _copy_doc(cls.fixed, doc)
            _copy_doc(cls.before, doc)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _run(self, root, doc, disabled=False):
        if disabled:
            with mock.patch.object(abstracts, "_head_marked_korean", return_value=None):
                return abstracts.extract_abstracts(doc, root)
        return abstracts.extract_abstracts(doc, root)

    def test_13564000_decorated_head_without_channel_fallback(self):
        doc = "13564000"
        self.assertFalse(os.path.exists(os.path.join(self.fixed, doc, "merged.json")))
        old = self._run(self.before, doc, disabled=True)
        new = self._run(self.fixed, doc)
        self.assertIsNone(old["abstract"]["value"])
        self.assertTrue(new["abstract"]["value"])
        self.assertEqual(new["abstract"]["page"], 1)
        self.assertEqual(new["abstract"]["confidence"]["uid_head"], "u0_3")
        self.assertEqual(new["abstract"]["confidence"]["source"], "layoutx_header")
        self.assertIn(u"홍콩 개항후 다양한 기독교 교파의 조기 정착", new["abstract"]["value"])
        # 英摘选择未被改变
        self.assertEqual(new["abstract_en"]["value"], old["abstract_en"]["value"])
        self.assertEqual(new["abstract_en"].get("from_tail"), old["abstract_en"].get("from_tail"))

    def test_13563529_normal_head_and_english_unchanged(self):
        doc = "13563529"
        old = self._run(self.before, doc, disabled=True)
        new = self._run(self.fixed, doc)
        self.assertEqual(new["abstract"]["value"], old["abstract"]["value"])
        self.assertEqual(new["abstract"]["confidence"]["uid_head"], "u0_6")
        self.assertEqual(new["abstract"]["confidence"]["source"], "layoutx_header")
        self.assertEqual(new["abstract_en"]["value"], old["abstract_en"]["value"])
        self.assertTrue(new["abstract_en"]["from_tail"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
