# -*- coding: utf-8 -*-
"""T22 回归：同一真实英文刊头已锚定主刊名时，补空 journal_en。

原始 out/ 与 E:\\KCI11_17 只读；重放副本与合成输入写到项目外 kci_t22。
运行：python -B -X utf8 test_layoutx_t22.py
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
from metapy import langid

TMP_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                        "Temp", "kci_t22")
SRC_ROOT = os.environ.get("KCI_SOURCE_OUT", r"E:\KCI11_17\out")
OUT = os.path.join(PIPE, "out")
DOC = "13582930"
HEADER = ("Analyses & Alternatives 2025 9(3): 075-108 "
          "DOI: 10.22931/aanda.2025.9.3.004")


def _write_json(path, obj):
    with io.open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)


def _read_json(path):
    with io.open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _empty_field():
    return {"value": None, "uid": None, "confidence": {"level": "low", "source": "regex"}}


def _blank_meta(meta):
    for key in ("journal", "journal_en", "volume", "issue", "pages", "year"):
        meta[key] = _empty_field()
    return meta


def _copy_real_doc(root, doc, source_root):
    src, dst = os.path.join(source_root, doc), os.path.join(root, doc)
    os.makedirs(dst)
    shutil.copytree(os.path.join(src, "unified"), os.path.join(dst, "unified"))
    shutil.copy2(os.path.join(src, "merged.json"), os.path.join(dst, "merged.json"))
    _write_json(os.path.join(dst, "metadata.json"),
                _blank_meta(_read_json(os.path.join(src, "metadata.json"))))
    return dst


def _mk_doc(root, name, header, body):
    d = os.path.join(root, name)
    os.makedirs(os.path.join(d, "unified"), exist_ok=True)
    blocks = [
        {"uid": "u0_0", "page": "1", "type": "Page-header",
         "box": [10, 10, 900, 90], "main_text": header},
        {"uid": "u0_1", "page": "1", "type": "Text",
         "box": [10, 200, 900, 400], "main_text": body},
    ]
    _write_json(os.path.join(d, "unified", "page_0.json"),
                {"doc": name, "page": "1", "w": 1000.0, "h": 1000.0,
                 "in_ref": False, "unified": blocks})
    meta = {"doc": name, "title": {"value": None}, "title_en": {"value": None},
            "authors": []}
    _write_json(os.path.join(d, "metadata.json"), _blank_meta(meta))
    return d


class T22RealDocTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(TMP_ROOT, exist_ok=True)
        cls.tmp = tempfile.mkdtemp(prefix="real_", dir=TMP_ROOT)
        cls.root = os.path.join(cls.tmp, "root")
        os.makedirs(cls.root)
        cls.doc_dir = _copy_real_doc(cls.root, DOC, SRC_ROOT)
        cls.before = _read_json(os.path.join(cls.doc_dir, "metadata.json"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_source_line_is_anchored_before_extract(self):
        self.assertIsNone(self.before["journal"]["value"])
        self.assertIsNone(self.before["journal_en"]["value"])
        pages, pdata = masthead.read_unified(os.path.join(self.doc_dir, "unified"))
        source, _pv, _lb = masthead._source_regions(pdata, pages)
        self.assertIn((0, "u0_0", HEADER), source)
        self.assertEqual(langid.classify_page(pdata[0]), "en")

    def test_journal_en_filled_from_same_anchored_masthead(self):
        res, _audit = masthead.extract_masthead(DOC, self.root)
        self.assertEqual(res["journal"]["value"], "Analyses & Alternatives")
        self.assertEqual(res["journal"]["uid"], "u0_0")
        self.assertEqual(res["journal"]["confidence"]["source"], "regex")
        self.assertEqual(res["journal_en"]["value"], "Analyses & Alternatives")
        self.assertEqual(res["journal_en"]["uid"], "u0_0")
        self.assertEqual(res["journal_en"]["confidence"]["source"],
                         "layoutx_en_masthead")
        self.assertEqual(res["volume"]["value"], 9)
        self.assertEqual(res["issue"]["value"], 3)
        self.assertEqual(res["pages"]["value"], "75-108")


class T22SyntheticTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(TMP_ROOT, exist_ok=True)
        cls.tmp = tempfile.mkdtemp(prefix="syn_", dir=TMP_ROOT)
        cls.root = os.path.join(cls.tmp, "root")
        os.makedirs(cls.root)
        en_body = "Body text written in plain English for the extraction test."
        ko_body = u"본문 텍스트 입니다. 연구 내용을 설명합니다."
        cls.en = _mk_doc(cls.root, "en_only",
                         "English Journal 2025 9(3): 075-108 "
                         "DOI: 10.12345/test.2025.9.3.001", en_body)
        cls.bi = _mk_doc(
            cls.root, "bilingual",
            u"한국어저널 | Other Journal 2025 9(3): 075-108 "
            u"DOI: 10.12345/test.2025.9.3.001", ko_body)
        cls.ko = _mk_doc(cls.root, "ko_only",
                         u"한국어저널 제9권 3호 2025", ko_body)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_pure_english_masthead_copies_name(self):
        res, _audit = masthead.extract_masthead("en_only", self.root)
        self.assertEqual(res["journal"]["value"], "English Journal")
        self.assertEqual(res["journal_en"]["value"], "English Journal")
        self.assertEqual(res["journal_en"]["uid"], "u0_0")
        self.assertEqual(res["journal_en"]["confidence"]["source"],
                         "layoutx_en_masthead")
        self.assertEqual(res["volume"]["value"], 9)
        self.assertEqual(res["issue"]["value"], 3)

    def test_bilingual_masthead_keeps_existing_distinct_journal_en(self):
        res, _audit = masthead.extract_masthead("bilingual", self.root)
        self.assertEqual(res["journal"]["value"], u"한국어저널")
        self.assertEqual(res["journal_en"]["value"], "Other Journal")
        self.assertEqual(res["journal_en"]["confidence"]["source"], "regex")

    def test_korean_only_masthead_never_becomes_journal_en(self):
        res, _audit = masthead.extract_masthead("ko_only", self.root)
        self.assertEqual(res["journal"]["value"], u"한국어저널")
        self.assertIsNone(res["journal_en"]["value"])


class T21BaselineTest(unittest.TestCase):
    """T21 的强英文兜底仍只补 journal，不动 journal_en。"""

    @classmethod
    def setUpClass(cls):
        os.makedirs(TMP_ROOT, exist_ok=True)
        cls.tmp = tempfile.mkdtemp(prefix="t21_", dir=TMP_ROOT)
        cls.root = os.path.join(cls.tmp, "root")
        os.makedirs(cls.root)
        _copy_real_doc(cls.root, "13564479", OUT)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_strong_en_fallback_fills_journal_en(self):
        res, _audit = masthead.extract_masthead("13564479", self.root)
        self.assertEqual(res["journal"]["value"], "ESP Review")
        self.assertEqual(res["journal"]["uid"], "u0_0")
        self.assertEqual(res["journal"]["confidence"]["source"],
                         "layoutx_en_masthead")
        self.assertEqual(res["journal_en"]["value"], "ESP Review")
        self.assertEqual(res["volume"]["value"], 7)
        self.assertEqual(res["issue"]["value"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
