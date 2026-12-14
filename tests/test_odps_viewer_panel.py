from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from odps.viewer_panel import MARKUP_CRLF, MARKUP_LF, comparison_data, update_viewer


class ViewerPanelMarkupTests(unittest.TestCase):
    def test_reference_rows_use_entry_numbers_without_splitting_wrapped_text(self):
        schema = {"fields": {"references": {"label": "参考文献"}},
                  "states": {"diff": "双方值不同"}, "shapes": {}}
        raw = "A book\nwith a wrapped title"
        record = ["main", "123", "ART123", "", "matched", "", [["diff", "", [], raw, "Other", None,
                  {"entries": [{"side": "本地", "no": 1, "raw": raw},
                               {"side": "ODPS", "no": 1, "raw": "Other"}]}]], []]

        data = comparison_data(schema, record)["fields"][0]

        self.assertEqual(data["ordered"], {"local": [[1, raw]], "odps": [[1, "Other"]]})
        self.assertEqual(data["local"], raw)

    def test_refresh_and_remove_preserve_both_viewer_line_endings(self):
        with TemporaryDirectory() as directory:
            viewer = Path(directory) / "viewer_compare.html"
            for newline, markup in ((b"\n", MARKUP_LF), (b"\r\n", MARKUP_CRLF)):
                with self.subTest(newline=newline):
                    body = b"<html><body>original" + newline
                    closing = b"</body></html>"
                    viewer.write_bytes(body + closing)
                    self.assertTrue(update_viewer(viewer, enabled=True))
                    self.assertEqual(viewer.read_bytes(), body + markup + closing)
                    self.assertFalse(update_viewer(viewer, enabled=True))
                    self.assertTrue(update_viewer(viewer, enabled=False))
                    self.assertEqual(viewer.read_bytes(), body + closing)

    def test_refresh_replaces_duplicate_markers_with_one(self):
        with TemporaryDirectory() as directory:
            viewer = Path(directory) / "viewer_compare.html"
            body = b"<html><body>original\r\n"
            closing = b"</body></html>"
            viewer.write_bytes(body + MARKUP_LF + MARKUP_CRLF + closing)
            self.assertTrue(update_viewer(viewer, enabled=True))
            self.assertEqual(viewer.read_bytes(), body + MARKUP_CRLF + closing)


if __name__ == "__main__":
    unittest.main()
