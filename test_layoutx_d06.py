# -*- coding: utf-8 -*-
"""D06: 无独立 Abstract 头时，跳过'多人姓名+括号机构'署名行。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
EXTRACT = os.path.join(HERE, "layoutx", "extract.py")


def _replay(doc):
    with tempfile.TemporaryDirectory(prefix="kci_d06_") as out:
        p = subprocess.run([sys.executable, "-B", "-X", "utf8", EXTRACT,
                            "--root", os.path.join(HERE, "out"), "--out", out,
                            "--docs", doc], cwd=HERE, capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        assert p.returncode == 0, p.stderr
        with open(os.path.join(out, doc, "metadata.json"), encoding="utf-8") as fh:
            return json.load(fh)


class UnheadAbstractBylineTest(unittest.TestCase):
    def test_parenthesized_byline_excluded(self):
        meta = _replay("13564044")
        value = meta["abstract_en"]["value"]
        self.assertTrue(value.startswith("South Korea emphasizes"), value[:120])
        self.assertNotIn("Joo, Ik Hyun", value)
        self.assertNotIn("Soongsil University", value)

    def test_d05_regression(self):
        meta = _replay("13569375")
        self.assertTrue(meta["abstract_en"]["value"].startswith("This study examines"))


if __name__ == "__main__":
    unittest.main()
