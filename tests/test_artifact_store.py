import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import artifact_store
import stages
import unify


class ArtifactTransactionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name, "out")
        self.doc = self.out / "doc"
        self.doc.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _commit(self, layer, text="old", merged_generation=None, blocks=False):
        staged = artifact_store.StagedArtifact(str(self.doc), layer,
                                               merged_generation=merged_generation)
        if layer == "merged":
            page = {"doc": "doc", "page": 1, "w": 100, "h": 100,
                    "merged": ([{"ch": "mineru", "cat": "Text", "box": [0, 0, 50, 20],
                                  "text": text}] if blocks else [])}
            aggregate = {"page_data": []}
        else:
            page = {"doc": "doc", "page": 1, "w": 100, "h": 100,
                    "unified": [{"uid": "u0_0", "type": "Text", "main_text": text}]}
            aggregate = {"doc": "doc", "pages": 1}
        Path(staged.path, "page_0.json").write_text(json.dumps(page), encoding="utf-8")
        name = "merged.json" if layer == "merged" else "_unified_summary.json"
        Path(staged.path, name).write_text(json.dumps(aggregate), encoding="utf-8")
        staged.commit([0])
        return staged.generation

    def test_unify_failure_preserves_previous_official_pages(self):
        self._commit("merged", blocks=True)
        self._commit("unified", "old",
                     merged_generation=artifact_store.generation(str(self.doc), "merged"))
        page = self.doc / "unified" / "page_0.json"
        summary = self.doc / "unified" / "_unified_summary.json"
        before = page.read_bytes(), summary.read_bytes()
        with mock.patch.object(unify, "cross_align", side_effect=RuntimeError("interrupted")):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                unify.unify_doc("doc", str(self.out))
        self.assertEqual(page.read_bytes(), before[0])
        self.assertEqual(summary.read_bytes(), before[1])
        self.assertIn("old", page.read_text(encoding="utf-8"))

    def test_failed_directory_swap_rolls_back(self):
        self._commit("unified", "old")
        official = self.doc / "unified"
        staged = artifact_store.StagedArtifact(str(self.doc), "unified").seed(str(official))
        page = Path(staged.path, "page_0.json")
        page.write_text(page.read_text(encoding="utf-8").replace("old", "new"), encoding="utf-8")
        original = os.rename
        calls = []

        def flaky(src, dst):
            calls.append((src, dst))
            if len(calls) == 2:
                raise OSError("simulated swap crash")
            return original(src, dst)

        with mock.patch.object(artifact_store.os, "rename", side_effect=flaky):
            with self.assertRaisesRegex(OSError, "simulated"):
                staged.commit([0])
        staged.abort()
        self.assertIn("old", (official / "page_0.json").read_text(encoding="utf-8"))
        self.assertNotIn("new", (official / "page_0.json").read_text(encoding="utf-8"))

    def test_interrupted_swap_recovers_previous_backup(self):
        generation = self._commit("unified", "old")
        official = self.doc / "unified"
        backup = self.doc / ".staging" / "unified.crash.bak"
        os.rename(official, backup)
        self.assertTrue(artifact_store.ready(str(self.doc), "unified"))
        self.assertEqual(artifact_store.generation(str(self.doc), "unified"), generation)
        self.assertIn("old", (official / "page_0.json").read_text(encoding="utf-8"))

    def test_downstream_rejects_unified_from_older_merged_generation(self):
        merged = self._commit("merged")
        self._commit("unified", merged_generation=merged)
        self._commit("merged", text="new merged")
        result = stages.run("doc", ["m3"], out_root=str(self.out), log=lambda _line: None)
        self.assertFalse(result["ok"])
        self.assertIn("代次不一致", result["error"])
        self.assertFalse(result["results"]["m3"]["ok"])


if __name__ == "__main__":
    unittest.main()
