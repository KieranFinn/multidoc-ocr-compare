# -*- coding: utf-8 -*-
"""T15 回归：跨页 head 中拉丁与 CJK 条目同时保留。

临时输入一律写到 LOCALAPPDATA\\Temp\\kci_t15，不碰项目 out/ 原始产物。
运行：python -B -X utf8 test_layoutx_t15.py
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
                        "Temp", "kci_t15")
LATIN_1 = "Zhu, L. (2022). An improved feature pyramid network. Neurocomputing, 483, 127-139."
LATIN_2 = "Lee, F. (2021). Another reference entry. Journal, 10, 1-10."
CJK_1 = "张三. 2020. “东亚城市研究中的空间逻辑”, 《城市规划学刊》, 12, 1-10."
CJK_ONLY = (
    "张三. 2020. “东亚城市研究中的空间逻辑（初刊于1998年）”, 《城市规划学刊》, 12, 1-10.\n"
    "李四. 2018. “区域治理的制度基础”, 《社会学研究》, 6, 45-60."
)
MIXED = "\n".join((LATIN_1, LATIN_2, CJK_1))


def _unit(text, uid="u_head", role="head", page="1"):
    return {"uid": uid, "page": page, "box": [0, 100, 900, 130],
            "type": "Text", "main_text": text,
            "cross_page": {"role": role} if role else {},
            "review": False, "confidence": {"level": "high"},
            "readings": [], "members": {}}


def _pdata(text, in_ref=True):
    return {0: {"doc": "t15", "page": "1", "w": 1000, "h": 1000,
                "in_ref": in_ref, "unified": [_unit(text)]}}


def _write_json(path, obj):
    with io.open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)


def _make_doc(root, doc, specs):
    """specs: [(text, role, uid), ...]，逐项写成一页 unified。"""
    d = os.path.join(root, doc)
    os.makedirs(os.path.join(d, "unified"), exist_ok=True)
    for p, (text, role, uid) in enumerate(specs):
        page = {"doc": doc, "page": str(p + 1), "w": 1000, "h": 1000,
                "in_ref": True,
                "unified": [_unit(text, uid=uid, role=role, page=str(p + 1))]}
        _write_json(os.path.join(d, "unified", "page_%d.json" % p), page)
    _write_json(os.path.join(d, "metadata.json"), {"doc": doc})
    return d


def _raws(refs):
    return [r["raw"] for r in refs]


class CrossPageReferenceHeadT15(unittest.TestCase):
    def _tmp_case(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        root = tempfile.mkdtemp(prefix="case_", dir=TMP_ROOT)
        self.addCleanup(shutil.rmtree, root, True)
        return root

    def test_same_block_mixed_parsers_see_all_entries(self):
        pdata = _pdata(MIXED)
        blocks = references._cross_page_reference_heads(pdata, {0})
        self.assertEqual(1, len(blocks))
        latin = [e["text"] for e in references._latin_entries(blocks, {0})]
        cjk = [e["text"] for e in references._cjk_entries(blocks, {0})]
        self.assertEqual([LATIN_1, LATIN_2], latin)
        self.assertEqual([CJK_1], cjk)

    def test_mixed_head_keeps_latin_and_cjk_entries(self):
        root = self._tmp_case()
        _make_doc(root, "t15-mixed", [(MIXED, "head", "u_head")])
        refs, validation = references.extract_references("t15-mixed", root)
        self.assertEqual([LATIN_1, LATIN_2, CJK_1], _raws(refs))
        self.assertEqual(3, validation["entry_count"])

    def test_single_language_heads_are_unchanged(self):
        for text, expected in ((LATIN_1 + "\n" + LATIN_2, [LATIN_1, LATIN_2]),
                               (CJK_ONLY, CJK_ONLY.splitlines())):
            with self.subTest(text=text):
                root = self._tmp_case()
                _make_doc(root, "t15-single", [(text, "head", "u_head")])
                refs, validation = references.extract_references("t15-single", root)
                self.assertEqual(expected, _raws(refs))
                self.assertEqual(len(expected), validation["entry_count"])

    def test_overlap_with_main_path_not_duplicated(self):
        root = self._tmp_case()
        _make_doc(root, "t15-overlap",
                  [(LATIN_1 + "\n" + LATIN_2, None, "u_tail"),
                   (MIXED, "head", "u_head")])
        refs, validation = references.extract_references("t15-overlap", root)
        self.assertEqual([LATIN_1, LATIN_2, CJK_1], _raws(refs))
        self.assertEqual(3, validation["entry_count"])

    def test_real_latin_bibliography_13569383_nums_2_to_11_preserved(self):
        source = os.path.join(PIPE, "out", "13569383")
        baseline = os.path.join(PIPE, "out_layout", "13569383", "metadata.json")
        if not (os.path.isdir(os.path.join(source, "unified"))
                and os.path.isfile(os.path.join(source, "merged.json"))
                and os.path.isfile(baseline)):
            self.skipTest("13569383 原始输入或基线元数据不可用")
        with io.open(baseline, encoding="utf-8") as fh:
            expected = [r["raw"] for r in json.load(fh)["references"]
                        if r.get("num") in range(2, 12)]
        root = self._tmp_case()
        dst = os.path.join(root, "13569383")
        os.makedirs(dst)
        shutil.copytree(os.path.join(source, "unified"), os.path.join(dst, "unified"))
        shutil.copy2(os.path.join(source, "merged.json"), os.path.join(dst, "merged.json"))
        shutil.copy2(baseline, os.path.join(dst, "metadata.json"))
        refs, _ = references.extract_references("13569383", root)
        actual = [r for r in refs if r.get("num") in range(2, 12)]
        self.assertEqual(list(range(2, 12)), [r["num"] for r in actual])
        self.assertEqual(expected, _raws(actual))


if __name__ == "__main__":
    unittest.main(verbosity=2)
