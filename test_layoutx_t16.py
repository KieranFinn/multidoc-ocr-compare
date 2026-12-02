# -*- coding: utf-8 -*-
"""T16 回归：跨页 head 中单条完整书目可达且只输出一次。

临时输入一律写到 LOCALAPPDATA\\Temp\\kci_t16，不碰项目 out/ 原始产物。
运行：python -B -X utf8 test_layoutx_t16.py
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

from layoutx import references

TMP_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                        "Temp", "kci_t16")
ENTRY = "Lee, F. (2021). A separate complete article. Journal, 10, 1–10."
TWO_ENTRIES = (
    "Zhu, L. (2022). An improved feature pyramid network. Neurocomputing, 483, 127-139.\n"
    "Lee, F. (2021). Another reference entry. Journal, 10, 1-10."
)


def _unit(text, uid="u_head", role="head", page="1"):
    return {"uid": uid, "page": page, "box": [0, 100, 900, 130],
            "type": "Text", "main_text": text,
            "cross_page": {"role": role} if role else {},
            "review": False, "confidence": {"level": "high"},
            "readings": [], "members": {}}


def _pdata(text, in_ref=True):
    return {0: {"doc": "t16", "page": "1", "w": 1000, "h": 1000,
                "in_ref": in_ref, "unified": [_unit(text)]}}


def _write_json(path, obj):
    with io.open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)


def _make_doc(root, doc, specs, in_ref=True):
    """specs: [(text, role, uid), ...]，逐项写成一页 unified。"""
    d = os.path.join(root, doc)
    os.makedirs(os.path.join(d, "unified"), exist_ok=True)
    for p, (text, role, uid) in enumerate(specs):
        page = {"doc": doc, "page": str(p + 1), "w": 1000, "h": 1000,
                "in_ref": in_ref,
                "unified": [_unit(text, uid=uid, role=role, page=str(p + 1))]}
        _write_json(os.path.join(d, "unified", "page_%d.json" % p), page)
    _write_json(os.path.join(d, "metadata.json"), {"doc": doc})
    return d


class CrossPageReferenceHeadT16(unittest.TestCase):
    def test_single_complete_head_is_candidate(self):
        pdata = _pdata(ENTRY)
        blocks = references._cross_page_reference_heads(pdata, {0})
        self.assertEqual(1, len(blocks))
        self.assertEqual([ENTRY], [e["text"] for e in
                                   references._latin_entries(blocks, {0})])

    def test_two_complete_heads_still_candidate(self):
        pdata = _pdata(TWO_ENTRIES)
        blocks = references._cross_page_reference_heads(pdata, {0})
        self.assertEqual(1, len(blocks))
        self.assertEqual(2, len(references._latin_entries(blocks, {0})))

    def test_body_year_sentences_are_not_candidates(self):
        texts = ("Lee (2021). This claim is discussed in the body text.",
                 "Lee, F. (2021). This result is discussed in the body text.")
        for text in texts:
            with self.subTest(text=text):
                pdata = _pdata(text)
                self.assertEqual([],
                                 references._cross_page_reference_heads(pdata, {0}))

    def test_fragments_are_not_candidates(self):
        texts = ("Lee, F. (2021).",
                 "Lee, F. (2021). A separate complete article.")
        for text in texts:
            with self.subTest(text=text):
                pdata = _pdata(text)
                self.assertEqual([],
                                 references._cross_page_reference_heads(pdata, {0}))

    def test_non_reference_page_is_not_candidate(self):
        pdata = _pdata(ENTRY, in_ref=False)
        ref_pages, _ = references.reference_region(pdata, [0])
        self.assertEqual(set(), ref_pages)
        self.assertEqual([], references._cross_page_reference_heads(pdata, ref_pages))

    def test_head_only_entry_is_extracted_once(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        root = tempfile.mkdtemp(prefix="case_", dir=TMP_ROOT)
        self.addCleanup(shutil.rmtree, root, True)
        _make_doc(root, "t16-head-only", [(ENTRY, "head", "u_head")])
        refs, validation = references.extract_references("t16-head-only", root)
        self.assertEqual([ENTRY], [r["raw"] for r in refs])
        self.assertEqual(1, validation["entry_count"])

    def test_head_and_tail_same_entry_deduplicated(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        root = tempfile.mkdtemp(prefix="case_", dir=TMP_ROOT)
        self.addCleanup(shutil.rmtree, root, True)
        _make_doc(root, "t16-head-tail",
                  [(ENTRY, "tail", "u_tail"), (ENTRY, "head", "u_head")])
        refs, validation = references.extract_references("t16-head-tail", root)
        self.assertEqual([ENTRY], [r["raw"] for r in refs])
        self.assertEqual(1, validation["entry_count"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
