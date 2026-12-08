import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pipeline
import pipeline_io
import stages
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
    def test_render_and_acquire_share_one_pdf_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp, "paper.pdf")
            pdf.write_bytes(b"pdf")
            seen = []

            def runner(ctx):
                seen.append(ctx["source_sha256"])
                return "ok"

            with mock.patch.object(pipeline, "sha256_file", wraps=pipeline.sha256_file) as digest, \
                    mock.patch.dict(stages.RUNNERS, {"render": runner, "acquire": runner}, clear=True), \
                    mock.patch.object(stages, "_check_registry"), \
                    mock.patch.object(stages, "_sizes", return_value=[]):
                result = stages.run("paper", ["render", "acquire"], pdf=str(pdf),
                                    out_root=str(Path(tmp, "out")), log=lambda _line: None)
            self.assertTrue(result["ok"])
            digest.assert_called_once_with(str(pdf))
            self.assertEqual(len(seen), 2)
            self.assertEqual(seen[0], seen[1])
            self.assertTrue(seen[0])

    def test_source_hash_mismatch_invalidates_cache_without_legacy_refetch(self):
        with tempfile.TemporaryDirectory() as tmp:
            cached = Path(tmp, "raw", "dots_api")
            cached.mkdir(parents=True)
            (cached / "page_0.json").write_text("[]", encoding="utf-8")
            self.assertEqual(pipeline._cached_channel_dir(tmp, "dots", 1, "hash-a"), str(cached))
            self.assertEqual((cached / ".source_sha256").read_text(encoding="ascii"), "hash-a")
            self.assertTrue(pipeline._channel_cache_ready(str(cached), "dots", 1, "hash-a"))
            self.assertFalse(pipeline._channel_cache_ready(str(cached), "dots", 1, "hash-b"))
            self.assertIsNone(pipeline._cached_channel_dir(tmp, "dots", 1, "hash-b"))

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
