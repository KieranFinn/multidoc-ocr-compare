# -*- coding: utf-8 -*-
"""T21 回归：主刊名缺失时只从可信英文页眉的 Vol./No. 刊头补 journal。

原始 out/ 只读；重放副本与合成输入都写到项目外 kci_t21。
运行：python -B -X utf8 test_layoutx_t21.py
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
                        "Temp", "kci_t21")
OUT = os.path.join(PIPE, "out")
DOC = "13564479"
HEADER = "ESP Review Vol. 7, No. 1 Spring 2025 https://doi.org/10.23191/espkor.2025.7.1.99"


def _write_json(path, obj):
    with io.open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)


def _read_json(path):
    with io.open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _empty_field():
    return {"value": None, "uid": None, "confidence": {"level": "low", "source": "regex"}}


def _blank_meta(meta):
    for key in ("journal", "journal_en", "volume", "issue", "pages"):
        meta[key] = _empty_field()
    return meta


def _copy_real_doc(root):
    """复制原始输入到临时根并把六字段置空，模拟 layoutx 主刊名缺失。"""
    src, dst = os.path.join(OUT, DOC), os.path.join(root, DOC)
    os.makedirs(dst)
    shutil.copytree(os.path.join(src, "unified"), os.path.join(dst, "unified"))
    shutil.copy2(os.path.join(src, "merged.json"), os.path.join(dst, "merged.json"))
    _write_json(os.path.join(dst, "metadata.json"),
                _blank_meta(_read_json(os.path.join(src, "metadata.json"))))
    return dst


def _mk_doc(root, doc, blocks_by_page):
    """合成最小输入：blocks_by_page 为每页 unified 块列表。"""
    d = os.path.join(root, doc)
    os.makedirs(os.path.join(d, "unified"), exist_ok=True)
    for p, blocks in enumerate(blocks_by_page):
        _write_json(os.path.join(d, "unified", "page_%d.json" % p),
                    {"doc": doc, "page": str(p + 1), "w": 1000.0, "h": 1000.0,
                     "in_ref": False, "unified": blocks})
    meta = {"doc": doc, "title": {"value": None}, "title_en": {"value": None},
            "authors": [], "year": _empty_field()}
    meta = _blank_meta(meta)
    _write_json(os.path.join(d, "metadata.json"), meta)
    return d


def _body(text="Body text written in plain English for the extraction test."):
    return {"uid": "body", "page": "1", "type": "Text", "box": [100, 300, 900, 400],
            "main_text": text}


def _header(uid, text, page):
    return {"uid": uid, "page": str(page + 1), "type": "Page-header",
            "box": [100, 30, 800, 80], "main_text": text}


class T21RealDocTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(TMP_ROOT, exist_ok=True)
        cls.tmp = tempfile.mkdtemp(prefix="real_", dir=TMP_ROOT)
        cls.root = os.path.join(cls.tmp, "root")
        os.makedirs(cls.root)
        _copy_real_doc(cls.root)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_journal_restored_from_volume_issue_masthead(self):
        res, _audit = masthead.extract_masthead(DOC, self.root)
        self.assertEqual(res["journal"]["value"], "ESP Review")
        self.assertEqual(res["journal"]["uid"], "u0_0")
        self.assertEqual(res["journal"]["confidence"]["source"], "layoutx_en_masthead")
        self.assertEqual(res["volume"]["value"], 7)
        self.assertEqual(res["issue"]["value"], 1)
        # D09: 强英文刊头已核实，同一证据补 journal_en；卷 / 期 / 页码口径不变
        self.assertEqual(res["journal_en"]["value"], "ESP Review")
        self.assertEqual(res["pages"]["value"], "99-118")

    def test_trace_to_header_line(self):
        doc_dir = os.path.join(self.root, DOC)
        pages, pdata = masthead.read_unified(os.path.join(doc_dir, "unified"))
        source, _pv, _lb = masthead._source_regions(pdata, pages)
        self.assertIn((0, "u0_0", HEADER), source)
        lang = langid.classify_page(pdata[0])
        self.assertEqual(lang, "en")
        meta = _read_json(os.path.join(doc_dir, "metadata.json"))
        strong = masthead._strong_en_masthead(source, pdata, pages,
                                              masthead._excluded(meta), lang)
        self.assertEqual(strong, ("ESP Review", "u0_0", "high"))


class T21SyntheticTest(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="syn_", dir=TMP_ROOT)
        self.root = os.path.join(self.tmp, "root")
        os.makedirs(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, name, blocks_by_page):
        _mk_doc(self.root, name, blocks_by_page)
        return masthead.extract_masthead(name, self.root)[0]

    def test_multipage_repeated_header(self):
        name = "en_multi"
        res = self._run(name, [
            [_header("h0", "Alpha Review Vol. 3, No. 4 Spring 2025", 0), _body()],
            [_header("h1", "Alpha Review Vol. 3, No. 4 Spring 2025", 1), _body()],
        ])
        self.assertEqual(res["journal"]["value"], "Alpha Review")
        self.assertEqual(res["journal"]["uid"], "h0")
        self.assertEqual(res["journal"]["confidence"]["level"], "high")
        self.assertEqual(res["volume"]["value"], 3)
        self.assertEqual(res["issue"]["value"], 4)
        # D09: 多页重复英文刊头同样是强证据，同一证据补 journal_en。
        self.assertEqual(res["journal_en"]["value"], "Alpha Review")

    def test_first_page_header_with_doi(self):
        res = self._run("en_doi", [[
            _header("d0", "Gamma Studies Vol. 9, No. 2 Spring 2025 "
                          "https://doi.org/10.1234/gs.2025.9.2.1", 0), _body()]])
        self.assertEqual(res["journal"]["value"], "Gamma Studies")
        self.assertEqual(res["journal"]["uid"], "d0")
        self.assertEqual(res["journal"]["confidence"]["level"], "mid")
        self.assertEqual(res["volume"]["value"], 9)
        self.assertEqual(res["issue"]["value"], 2)

    def test_body_self_citation_is_not_masthead(self):
        res = self._run("body_cite", [[
            _body("A self citation reads: Alpha Review Vol. 3, No. 4 Spring 2025 "
                  "in the reference list.")]])
        self.assertIsNone(res["journal"]["value"])

    def test_bibliography_line_is_not_masthead(self):
        note = {"uid": "fn", "page": "1", "type": "Footnote",
                "box": [100, 700, 900, 800],
                "main_text": "Beta Review Vol. 2, No. 5 2024. Cited in the bibliography."}
        res = self._run("biblio", [[_body(), note]])
        self.assertIsNone(res["journal"]["value"])

    def test_non_en_lang_branch_unchanged(self):
        ko_body = {"uid": "kb", "page": "1", "type": "Text", "box": [100, 300, 900, 400],
                   "main_text": "본문 텍스트 입니다.本研究のテキスト。"}
        res = self._run("ko_doc", [[
            _header("kh", "테스트저널 Vol. 3, No. 4", 0), ko_body]])
        self.assertEqual(res["journal"]["value"], "테스트저널")
        self.assertNotIn("journal_en_masthead",
                         res["journal"]["confidence"]["source"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
