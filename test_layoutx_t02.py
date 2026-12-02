# -*- coding: utf-8 -*-
"""T02: layoutx 扩展失败时不得发布半成品 metadata。"""
import io
import json
import os
import tempfile
import unittest
from unittest import mock

import stages
import layoutx.adaptation_signals
import layoutx.compare
import layoutx.extract
import layoutx.extended
import layoutx.fingerprint

DOC = "paper"
ROOT = os.path.join(tempfile.gettempdir(), "kci_t02")
LAYOUT = {
    "doc": DOC,
    "layout": {"cluster_id": "C00"},
    "title": {"value": "题名", "page": 0},
    "title_en": {"value": None, "page": None},
    "authors": [{"name": "作者"}],
    "affiliations": [{"name": "机构"}],
    "keywords": ["关键词"],
    "keywords_en": [],
}
FULL = dict(LAYOUT)
FULL.update({
    "abstract": {"value": "摘要", "page": 0},
    "journal": {"value": "期刊", "page": 0},
    "references": ["文献"],
    "generated": "2026-01-01 00:00",
})


class LayoutXPublishAfterSuccessTest(unittest.TestCase):
    def setUp(self):
        os.makedirs(ROOT, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.out = os.path.join(self.tmp.name, "out")
        self.doc_dir = os.path.join(self.out, DOC)
        self.unified = os.path.join(self.doc_dir, "unified")
        os.makedirs(self.unified)
        with io.open(os.path.join(self.unified, "page_0.json"), "w", encoding="utf-8") as fh:
            fh.write("{}")
        self.merged = os.path.join(self.doc_dir, "merged")
        os.makedirs(self.merged)
        with io.open(os.path.join(self.merged, "page_0.json"), "w", encoding="utf-8") as fh:
            fh.write("{}")
        self.target = os.path.join(self.tmp.name, "out_layout", DOC, "metadata.json")

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, complete):
        patches = (
            mock.patch.object(stages, "_check_registry"),
            mock.patch("layoutx.extract.extract", return_value=dict(LAYOUT)),
            mock.patch("layoutx.fingerprint.fingerprint",
                       return_value={"doc": DOC, "cluster_key": ["x"] * 8}),
            mock.patch("layoutx.extended.complete_metadata", complete),
        )
        with patches[0], patches[1], patches[2], patches[3]:
            return stages.run(DOC, ["layoutx"], out_root=self.out, log=lambda _: None)

    def test_first_failure_leaves_no_target_metadata(self):
        def fail(*args):
            raise RuntimeError("扩展失败哨兵")

        result = self._run(fail)
        self.assertFalse(result["ok"])
        self.assertIn("扩展失败哨兵", result["results"]["layoutx"]["msg"])
        self.assertFalse(os.path.exists(self.target))

    def test_rerun_failure_preserves_existing_bytes(self):
        old_bytes = json.dumps(FULL, ensure_ascii=False, indent=1).encode("utf-8")
        os.makedirs(os.path.dirname(self.target))
        with io.open(self.target, "wb") as fh:
            fh.write(old_bytes)

        def fail(*args):
            raise RuntimeError("重跑失败哨兵")

        result = self._run(fail)
        self.assertFalse(result["ok"])
        self.assertIn("重跑失败哨兵", result["results"]["layoutx"]["msg"])
        with io.open(self.target, "rb") as fh:
            self.assertEqual(fh.read(), old_bytes)

    def test_success_publishes_contract_and_compares_returned_metadata(self):
        def succeed(doc, out_root, meta, source_root):
            path = os.path.join(out_root, doc, "metadata.json")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with io.open(path, "w", encoding="utf-8") as fh:
                json.dump(FULL, fh, ensure_ascii=False, indent=1)
            return FULL

        seen = {}

        def verdict(doc, old, meta):
            seen["verdict"] = meta
            return {"category": "一致", "fields": {}}

        def build_record(doc, fp, old, meta, result, root):
            seen["signal"] = meta
            return {}

        with mock.patch("layoutx.compare.verdict", verdict), \
                mock.patch("layoutx.adaptation_signals.build_record", build_record), \
                mock.patch("layoutx.adaptation_signals.sync",
                           return_value={"action": "noop", "summary": {}}):
            result = self._run(succeed)

        self.assertTrue(result["ok"], result)
        with io.open(self.target, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), FULL)
        self.assertEqual(seen["verdict"], FULL)
        self.assertEqual(seen["signal"], FULL)
        self.assertIn("对比=一致", result["results"]["layoutx"]["msg"])


if __name__ == "__main__":
    unittest.main()
