import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pipeline
import pipeline_io
import webapp


class MultipartStreamingTests(unittest.TestCase):
    def test_multipart_body_is_complete_and_rewindable(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp, "sample.pdf")
            pdf.write_bytes(b"%PDF-1.4\n" + b"x" * 100000)
            boundary, body, length = pipeline_io._multipart_file(
                str(pdf), [("model", "m")], file_field="files", boundary="----test")
            try:
                raw = body.read()
                self.assertEqual(length, len(raw))
                self.assertIn(b'name="files"; filename="sample.pdf"', raw)
                self.assertIn(b"x" * 100000, raw)
                self.assertIn(b'name="model"\r\n\r\nm\r\n', raw)
                self.assertTrue(raw.endswith(b"----test--\r\n"))
                body.seek(0)
                self.assertEqual(body.read(), raw)
            finally:
                body.close()


class ChannelCacheCompletenessTests(unittest.TestCase):
    def test_page_zero_alone_is_not_a_complete_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            cached = Path(tmp, "raw", "dots_api")
            cached.mkdir(parents=True)
            (cached / "page_0.json").write_text("[]", encoding="utf-8")
            self.assertFalse(pipeline._channel_cache_ready(str(cached), "dots", 3))
            self.assertIsNone(pipeline._cached_channel_dir(tmp, "dots", 3))
            (cached / "page_1.json").write_text("[]", encoding="utf-8")
            (cached / "page_2.json").write_text("[]", encoding="utf-8")
            self.assertTrue(pipeline._channel_cache_ready(str(cached), "dots", 3))
            self.assertEqual(pipeline._cached_channel_dir(tmp, "dots", 3), str(cached))


class RescueEligibilityTests(unittest.TestCase):
    def _workspace(self, tmp):
        out, up = Path(tmp, "out"), Path(tmp, "uploads")
        (out / "doc").mkdir(parents=True)
        (out / "doc" / "metadata.json").write_text("{}", encoding="utf-8")
        up.mkdir()
        (up / "doc.pdf").write_bytes(b"pdf")
        return out, up

    def test_disabled_channels_are_not_rescued(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, up = self._workspace(tmp)
            cfg = {"mineru_api": {"enabled": False},
                   "dots_api": {"enabled": False},
                   "paddle_api": {"enabled": False, "token": "t"}}
            with mock.patch.object(webapp, "OUT", str(out)), \
                    mock.patch.object(webapp, "UP", str(up)), \
                    mock.patch("pipeline_io.load_cfg", return_value=cfg), \
                    mock.patch.object(webapp, "_create_job_if_absent", return_value=False) as create:
                webapp.rescue_scan()
            create.assert_not_called()

    def test_enabled_channel_with_token_is_rescued(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, up = self._workspace(tmp)
            cfg = {"mineru_api": {"enabled": True, "token": "t"},
                   "dots_api": {"enabled": False}, "paddle_api": {"enabled": False}}
            with mock.patch.object(webapp, "OUT", str(out)), \
                    mock.patch.object(webapp, "UP", str(up)), \
                    mock.patch("pipeline_io.load_cfg", return_value=cfg), \
                    mock.patch.object(webapp, "_create_job_if_absent", return_value=True) as create, \
                    mock.patch.object(webapp.threading, "Thread"):
                webapp.rescue_scan()
            create.assert_called_once()
            self.assertEqual(create.call_args.kwargs["rescue"], "mineru")


if __name__ == "__main__":
    unittest.main()
