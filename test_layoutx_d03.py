# -*- coding: utf-8 -*-
"""D03: 弱补捞不得整体替换已由同一署名块证实的多作者。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DOC = "13563528"
EXTRACT = os.path.join(HERE, "layoutx", "extract.py")


def _replay(doc):
    with tempfile.TemporaryDirectory(prefix="kci_d03_") as out:
        p = subprocess.run([sys.executable, "-B", "-X", "utf8", EXTRACT,
                            "--root", os.path.join(HERE, "out"), "--out", out,
                            "--docs", doc], cwd=HERE, capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        assert p.returncode == 0, p.stderr
        with open(os.path.join(out, doc, "metadata.json"), encoding="utf-8") as fh:
            return json.load(fh)


class WeakRescueAuthorTest(unittest.TestCase):
    def test_two_authors_preserved(self):
        meta = _replay(DOC)
        names = [a["name"] for a in meta.get("authors", [])]
        self.assertIn("김요셉", names)
        self.assertIn("김현주", names)
        self.assertEqual(len(names), 2)

    def test_no_spurious_third_author(self):
        meta = _replay(DOC)
        names = [a["name"] for a in meta.get("authors", [])]
        self.assertNotIn("김요셀", names)


if __name__ == "__main__":
    unittest.main()
