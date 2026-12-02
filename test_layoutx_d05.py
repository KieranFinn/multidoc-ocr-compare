# -*- coding: utf-8 -*-
"""D05: 混合块内 Abstract 标记在末行时，从标记后的独立块起读正文。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
EXTRACT = os.path.join(HERE, "layoutx", "extract.py")


def _replay(doc):
    with tempfile.TemporaryDirectory(prefix="kci_d05_") as out:
        p = subprocess.run([sys.executable, "-B", "-X", "utf8", EXTRACT,
                            "--root", os.path.join(HERE, "out"), "--out", out,
                            "--docs", doc], cwd=HERE, capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        assert p.returncode == 0, p.stderr
        with open(os.path.join(out, doc, "metadata.json"), encoding="utf-8") as fh:
            return json.load(fh)


class MixedAbstractHeadTest(unittest.TestCase):
    def test_byline_before_marker_excluded(self):
        meta = _replay("13569375")
        value = meta["abstract_en"]["value"]
        self.assertTrue(value.startswith("This study examines the process"), value[:120])
        self.assertNotIn("Namheon Kim", value)
        self.assertNotIn("ChungnamNational University", value)

    def test_existing_mixed_head_regression(self):
        meta = _replay("13625974")
        self.assertTrue(meta["abstract_en"]["value"].startswith("In this study, we compared"))


if __name__ == "__main__":
    unittest.main()
