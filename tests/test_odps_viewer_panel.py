from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from odps.viewer_panel import MARKUP_CRLF, MARKUP_LF, update_viewer


class ViewerPanelMarkupTests(unittest.TestCase):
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
