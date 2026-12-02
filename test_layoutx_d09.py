# -*- coding: utf-8 -*-
"""D09: 强英文刊头已证实主刊名时，复用同一证据补空 journal_en。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
EXTRACT = os.path.join(HERE, "layoutx", "extract.py")


def _replay(doc):
    with tempfile.TemporaryDirectory(prefix="kci_d09_") as out:
        p = subprocess.run([sys.executable, "-B", "-X", "utf8", EXTRACT,
                            "--root", os.path.join(HERE, "out"), "--out", out,
                            "--docs", doc], cwd=HERE, capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        assert p.returncode == 0, p.stderr
        with open(os.path.join(out, doc, "metadata.json"), encoding="utf-8") as fh:
            return json.load(fh)


class EnglishMastheadTest(unittest.TestCase):
    def test_strong_english_masthead_fills_journal_en(self):
        meta = _replay("13564479")
        self.assertEqual(meta["journal"]["value"], "ESP Review")
        self.assertEqual(meta["journal_en"]["value"], "ESP Review")
        self.assertEqual(meta["journal_en"]["confidence"]["source"], "layoutx_en_masthead")

    def test_existing_translation_not_overwritten(self):
        meta = _replay("13563535")
        self.assertEqual(meta["journal_en"]["value"],
                         "International Journal of Global Language and Literary Studies")

    def test_korean_masthead_no_english_copy(self):
        meta = _replay("13569381")
        self.assertIsNone(meta["journal_en"]["value"])


if __name__ == "__main__":
    unittest.main()
