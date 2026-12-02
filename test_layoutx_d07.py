# -*- coding: utf-8 -*-
"""D07: 页底普通脚注不得作为本刊刊源，覆盖卷号/页码。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
EXTRACT = os.path.join(HERE, "layoutx", "extract.py")


def _replay(doc):
    with tempfile.TemporaryDirectory(prefix="kci_d07_") as out:
        p = subprocess.run([sys.executable, "-B", "-X", "utf8", EXTRACT,
                            "--root", os.path.join(HERE, "out"), "--out", out,
                            "--docs", doc], cwd=HERE, capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        assert p.returncode == 0, p.stderr
        with open(os.path.join(out, doc, "metadata.json"), encoding="utf-8") as fh:
            return json.load(fh)


class FootnoteMastheadTest(unittest.TestCase):
    def test_cited_volume_not_used_as_current(self):
        self.assertEqual(_replay("13563535")["volume"]["value"], 20)

    def test_cited_pages_not_used_as_current(self):
        self.assertEqual(_replay("13563584")["pages"]["value"], "129-144")


if __name__ == "__main__":
    unittest.main()
