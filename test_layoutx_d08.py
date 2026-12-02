# -*- coding: utf-8 -*-
"""D08: 无独立 Page-number 时，从连续运行页眉恢复印刷页码。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
EXTRACT = os.path.join(HERE, "layoutx", "extract.py")


def _replay(doc):
    with tempfile.TemporaryDirectory(prefix="kci_d08_") as out:
        p = subprocess.run([sys.executable, "-B", "-X", "utf8", EXTRACT,
                            "--root", os.path.join(HERE, "out"), "--out", out,
                            "--docs", doc], cwd=HERE, capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        assert p.returncode == 0, p.stderr
        with open(os.path.join(out, doc, "metadata.json"), encoding="utf-8") as fh:
            return json.load(fh)


class RunningHeaderPageTest(unittest.TestCase):
    def test_running_header_pages_recovered(self):
        self.assertEqual(_replay("13569718")["pages"]["value"], "38-53")

    def test_independent_page_number_regression(self):
        self.assertEqual(_replay("13563525")["pages"]["value"], "31-40")

    def test_d07_cases_still_pass(self):
        self.assertEqual(_replay("13563535")["volume"]["value"], 20)
        self.assertEqual(_replay("13563584")["pages"]["value"], "129-144")


if __name__ == "__main__":
    unittest.main()
