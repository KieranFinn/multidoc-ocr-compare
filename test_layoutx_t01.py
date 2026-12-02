# -*- coding: utf-8 -*-
"""T01: 独立抽取 CLI 的单篇 doc 绑定与完整 metadata 回归。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
EXTRACT = os.path.join(HERE, "layoutx", "extract.py")
SELECTED = "13563525"
UNSELECTED = "13563526"
NO_MATCH = "0000000000000000"


def _run_cli(out_dir, docs):
    cmd = [sys.executable, "-B", "-X", "utf8", EXTRACT,
           "--root", os.path.join(HERE, "out"), "--out", out_dir,
           "--docs"] + list(docs)
    return subprocess.run(cmd, cwd=HERE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True,
                          encoding="utf-8", errors="replace")


def _summary(proc):
    return json.loads(proc.stdout.strip().splitlines()[-1])


class ExtractCliDocBindingTest(unittest.TestCase):
    def test_selected_doc_writes_full_metadata(self):
        with tempfile.TemporaryDirectory(prefix="kci_t01_selected_") as out:
            proc = _run_cli(out, [SELECTED])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(_summary(proc)["written"], 1)
            path = os.path.join(out, SELECTED, "metadata.json")
            self.assertTrue(os.path.isfile(path), path)
            with open(path, encoding="utf-8") as fh:
                meta = json.load(fh)
            self.assertEqual(meta["doc"], SELECTED)
            self.assertIsInstance(meta["abstract"], dict)
            self.assertIsInstance(meta["journal"], dict)
            for field in ("references", "footnote_refs", "citation_spans"):
                self.assertIn(field, meta)
                self.assertIsInstance(meta[field], list)
            self.assertTrue(meta["references"])
            self.assertTrue(meta["footnote_refs"])
            for field in ("title", "title_en", "authors", "affiliations",
                          "keywords", "keywords_en"):
                self.assertIn(field, meta)
            self.assertEqual(set(os.listdir(out)), {SELECTED})

    def test_unselected_doc_is_not_written(self):
        with tempfile.TemporaryDirectory(prefix="kci_t01_unselected_") as out:
            proc = _run_cli(out, [SELECTED])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(_summary(proc)["written"], 1)
            self.assertFalse(os.path.exists(os.path.join(out, UNSELECTED)))

    def test_no_matching_doc_writes_nothing(self):
        with tempfile.TemporaryDirectory(prefix="kci_t01_nomatch_") as out:
            proc = _run_cli(out, [NO_MATCH])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(_summary(proc)["written"], 0)
            self.assertEqual(os.listdir(out), [])


if __name__ == "__main__":
    unittest.main()
