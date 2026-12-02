# -*- coding: utf-8 -*-
"""D04: 英文摘要收集须隔离与摘要头不相交的对栏书目。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
EXTRACT = os.path.join(HERE, "layoutx", "extract.py")


def _replay(doc):
    with tempfile.TemporaryDirectory(prefix="kci_d04_") as out:
        p = subprocess.run([sys.executable, "-B", "-X", "utf8", EXTRACT,
                            "--root", os.path.join(HERE, "out"), "--out", out,
                            "--docs", doc], cwd=HERE, capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        assert p.returncode == 0, p.stderr
        with open(os.path.join(out, doc, "metadata.json"), encoding="utf-8") as fh:
            return json.load(fh)


class EnglishAbstractColumnTest(unittest.TestCase):
    def test_opposite_column_bibliography_excluded(self):
        meta = _replay("13563543")
        value = meta["abstract_en"]["value"]
        self.assertTrue(value.startswith("The global phenomenon"), value[:100])
        self.assertNotIn("오징어 게임2", value)
        self.assertNotIn("Thomas Piketty", value)

    def test_fixed_english_abstract_regression(self):
        meta = _replay("13563562")
        self.assertTrue(meta["abstract_en"]["value"].startswith("This article explores"))


if __name__ == "__main__":
    unittest.main()
