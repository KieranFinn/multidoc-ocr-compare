# -*- coding: utf-8 -*-
"""T25：把 v13 历史快照检查与当前代码执行检查分开。

历史检查单独留在 layoutx/test_layoutx.py::
test_v13_holdout_summaries_are_frozen_snapshots（只读冻结的 v13 文件）。
本文件不读取任何 v13 产物，而是从当前页面形态运行当前 fingerprint/extract 与
extended.complete_metadata，断言有合成真值的字段和扩展输出契约。
所有临时输出写到项目外 C:\\Users\\Administrator\\AppData\\Local\\Temp\\kci_t25。
运行：python -B -X utf8 test_layoutx_t25.py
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
import layoutx.compare  # noqa: F401  先把 layoutx/ 目录放进 sys.path
import layoutx.extract as EXTRACT
import layoutx.fingerprint as FP
import layoutx.extended as EXT

TMP_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                        "Temp", "kci_t25")
DOC = "t25-synthetic"          # 合成 doc，不进入生产规则
TITLE = "합성 연구 제목입니다"          # 合成真值，写进当前页面
TITLE_CHANGED = "현재 페이지로 바뀐 제목"  # 改写当前页后的合成真值


def _write_json(path, obj):
    with io.open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)


def _page(title):
    return {
        "doc": DOC, "page": "1", "w": 1000.0, "h": 1000.0, "in_ref": False,
        "unified": [
            {"uid": "u0_0", "page": "1", "box": [100, 100, 900, 160],
             "type": "Section-header", "main_text": title},
            {"uid": "u0_1", "page": "1", "box": [100, 200, 900, 230],
             "type": "Text", "main_text": "본문 텍스트 입니다"},
        ],
    }


def _mk_source(root, title=TITLE):
    doc_dir = os.path.join(root, DOC)
    os.makedirs(os.path.join(doc_dir, "unified"))
    os.makedirs(os.path.join(doc_dir, "merged"))
    _write_json(os.path.join(doc_dir, "unified", "page_0.json"), _page(title))
    _write_json(os.path.join(doc_dir, "merged", "page_0.json"), {"page": 1})
    return doc_dir


class CurrentExtractionTest(unittest.TestCase):
    """从当前页面形态跑当前解析；不读 v13 快照也不调独立 CLI。"""

    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="extract_", dir=TMP_ROOT)
        self.src = os.path.join(self.tmp, "src")
        self.out = os.path.join(self.tmp, "out_layout")
        _mk_source(self.src)
        self._old = (FP.ROOT, EXTRACT.ROOT, EXTRACT.NEW)
        FP.configure(self.src)
        EXTRACT.configure(self.src, self.out)

    def tearDown(self):
        FP.ROOT, EXTRACT.ROOT, EXTRACT.NEW = self._old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self):
        with io.open(os.path.join(PIPE, "layoutx", "clusters.json"), encoding="utf-8") as fh:
            clusters = json.load(fh)["cluster_list"]
        return EXTRACT.extract(FP.fingerprint(DOC), clusters)

    def test_current_page_yields_verified_title(self):
        meta = self._run()
        title = meta.get("title") or {}
        self.assertEqual(TITLE, title.get("value"))
        self.assertEqual("u0_0", title.get("uid"))
        self.assertEqual([100, 100, 900, 160], title.get("box"))

    def test_rewritten_current_page_changes_result(self):
        first = self._run()
        self.assertEqual(TITLE, (first.get("title") or {}).get("value"))
        # 改写当前页后重新解析：结果必须跟当前页走，而不是任何冻结快照。
        _write_json(os.path.join(self.src, DOC, "unified", "page_0.json"),
                    _page(TITLE_CHANGED))
        second = self._run()
        self.assertEqual(TITLE_CHANGED, (second.get("title") or {}).get("value"))
        self.assertNotEqual((first.get("title") or {}).get("value"),
                            (second.get("title") or {}).get("value"))


class CurrentExtendedTest(unittest.TestCase):
    """当前扩展 API 的输出契约与缺输入路径行为。"""

    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="extended_", dir=TMP_ROOT)
        self.src = os.path.join(self.tmp, "src")
        self.out = os.path.join(self.tmp, "out_layout")
        _mk_source(self.src)
        self.layout_meta = {
            "doc": DOC, "layout": {"cluster_id": "C00"},
            "title": {"value": TITLE, "page": 1, "box": [100, 100, 900, 160]},
            "title_en": {"value": None, "page": None},
            "authors": [{"name": "합성저자"}], "affiliations": ["합성대학교"],
            "keywords": ["합성키워드"], "keywords_en": [], "abstain": False,
        }

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_complete_metadata_writes_contract_and_keeps_six_fields(self):
        result = EXT.complete_metadata(DOC, self.out, self.layout_meta, self.src)
        path = os.path.join(self.out, DOC, "metadata.json")
        self.assertTrue(os.path.isfile(path), path)
        with io.open(path, encoding="utf-8") as fh:
            meta = json.load(fh)
        self.assertEqual(meta, result)
        for field in EXT.LAYOUT_FIELDS:
            self.assertEqual(self.layout_meta.get(field), meta.get(field), field)
        for field in EXT.SCALAR_FIELDS:
            self.assertIn(field, meta, field)
        self.assertIsInstance(meta.get("abstract"), dict)
        for field in EXT.LIST_FIELDS + ("footnote_ref_validation",):
            self.assertIn(field, meta, field)
            self.assertIsInstance(meta[field], (list, dict))
        self.assertIn("generated", meta)
        self.assertEqual(DOC, meta.get("doc"))

    def test_missing_source_path_raises_without_output(self):
        missing = os.path.join(self.tmp, "no_such_source")
        with self.assertRaises(FileNotFoundError):
            EXT.complete_metadata(DOC, self.out, self.layout_meta, missing)
        self.assertFalse(os.path.exists(os.path.join(self.out, DOC)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
