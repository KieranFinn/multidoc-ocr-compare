import json
import tempfile
import unittest
from pathlib import Path

import unify
from metapy.common import read_unified


class UnifyStalePageTests(unittest.TestCase):
    def test_rerun_with_fewer_pages_drops_stale_unified_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "out")
            doc = out / "doc"
            merged = doc / "merged"
            udir = doc / "unified"
            merged.mkdir(parents=True)
            udir.mkdir()
            (merged / "page_0.json").write_text(
                json.dumps({"doc": "doc", "page": 1, "w": 100, "h": 100, "merged": []}),
                encoding="utf-8")
            (udir / "page_0.json").write_text('{"unified": []}', encoding="utf-8")
            (udir / "page_1.json").write_text('{"unified": []}', encoding="utf-8")

            summary = unify.unify_doc("doc", str(out))

            self.assertEqual(summary["pages"], 1)
            self.assertFalse((udir / "page_1.json").exists())
            pages, pdata = read_unified(str(udir))
            self.assertEqual(pages, [0])
            self.assertEqual(list(pdata), [0])


if __name__ == "__main__":
    unittest.main()
