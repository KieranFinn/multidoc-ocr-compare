"""No network calls, production locks or workspace data."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import urllib.error

import crossproc
import ocr_capacity as slots
import pipeline
import workbench_jobs as jobs


class Scheduling(unittest.TestCase):
    def _enter(self, manager):
        """兼容 3.10：TestCase.enterContext 自 3.11 才有，CI 同时跑 3.10。"""
        value = manager.__enter__()
        self.addCleanup(manager.__exit__, None, None, None)
        return value

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self._enter(patch.object(crossproc, "LOCK_ROOT", str(self.root / "locks")))
        self._enter(patch.dict(os.environ, {"KCI_API_PARALLEL": "3"}))
        for name in slots.CHANNELS:
            os.environ.pop("KCI_" + name.upper() + "_PARALLEL", None)

    def test_quick_recovery_and_cooldown(self):
        state = slots.State(3)
        state.observe(3, 1, 2, "limit", 100)
        self.assertEqual(state.limit, 1)
        for ts in (105, 115):
            state.observe(3, 10, 5, "ok", ts)
        self.assertEqual(state.limit, 1)
        state.observe(3, 10, 5, "ok", 132)
        self.assertEqual(state.limit, 2)
        state.observe(3, 10, 5, "ok", 235)
        self.assertEqual(state.limit, 3)

    def test_page_normalization(self):
        state = slots.State(3)
        state.observe(3, 20, 5, "ok", 1)
        for ts in (50, 100, 150):
            state.observe(3, 200, 95, "ok", ts)
        self.assertEqual(state.limit, 3)
        for ts in (200, 250, 300):
            state.observe(3, 200, 5, "ok", ts)
        self.assertEqual(state.limit, 2)

    def test_auto_scales_only_with_backlog(self):
        os.environ.pop("KCI_API_PARALLEL")
        self.assertEqual(slots.ceiling("dots"), 32)
        s = slots.State(3)
        for t in range(20):
            s.observe(32, 15, 2, "ok", t)
        self.assertEqual(s.limit, 3)
        t = 30
        for expected in slots.STEPS[3:]:
            for _ in range(s.limit):
                t += 16
                s.observe(32, 15, 2, "ok", t, waiting=True)
            self.assertEqual(s.limit, expected)
        s.observe(32, 1, 2, "limit", t + 40)
        self.assertEqual(s.limit, 16)

    def test_document_count_tracks_active_channels(self):
        os.environ.pop("KCI_API_PARALLEL")
        self.assertEqual(slots.document_limit(), 5)
        with slots.slot("dots", 10, lambda _: None):
            db = slots._connect()
            self.addCleanup(db.close)
            with db:
                slots._save(db, "dots", slots.State(12, updated=time.time()))
            self.assertEqual(slots.document_limit(), 14)
            with db:
                slots._save(db, "dots", slots.State(32, updated=time.time()))
            self.assertEqual(slots.document_limit(), 32)
        self.assertEqual(slots.document_limit(), 5)

    def test_provider_isolation_and_fifo(self):
        def fail():
            raise urllib.error.HTTPError("https://example.invalid", 429, "limit", {}, None)
        with self.assertRaises(urllib.error.HTTPError):
            slots.run("paddle", 2, lambda _: None, fail)
        self.assertEqual(slots.summary(), "mineru 0/3 · dots 0/3 · paddle 0/1")
        db = slots._connect()
        self.addCleanup(db.close)
        first, second = (slots._enqueue(db, "paddle") for _ in range(2))
        self.assertFalse(slots._claim(db, "paddle", second))
        self.assertTrue(slots._claim(db, "paddle", first))
        self.assertFalse(slots._claim(db, "paddle", second))
        for channel in ("dots", "mineru"):
            ids = [slots._enqueue(db, channel) for _ in range(4)]
            self.assertEqual([slots._claim(db, channel, i) for i in ids], [True, True, True, False])
        self.assertEqual(slots.summary(), "mineru 3/3 · dots 3/3 · paddle 1/1")
        # A crashed worker's lease is not permanent.
        with db:
            db.execute("UPDATE queue SET pulse=? WHERE id=?", (time.time() - 130, first))
        self.assertTrue(slots._claim(db, "paddle", second))

    def test_empty_and_custom_ceiling(self):
        os.environ["KCI_DOTS_PARALLEL"] = "6"
        self.assertEqual(slots.ceiling("dots"), 6)
        self.assertIn("dots 0/3", slots.summary())
        self.assertFalse(slots._path().exists())
        self.assertIsNone(slots.run("dots", 20, lambda _: None, lambda: None))
        self.assertIn("dots 0/3", slots.summary())

    def test_gui_keeps_document_limit_on_busy(self):
        import gui
        messages = []

        def child(job, log, out_root):
            log("[OCR 并发] paddle 服务繁忙 3 → 2")
            return dict(ok=False, results={}, feedback=[("acquire/paddle/", 2, "busy")])

        with (patch.object(gui.threading.Thread, "start"),
              patch.object(gui.stages, "run_one_child", side_effect=child) as run,
              patch.object(gui, "append_history")):
            runner = gui.Runner(messages.append, parallel=32, out_root=str(self.root))
            runner._run_one("paper", "paper.pdf", ["acquire"], (), "test")
            self.assertEqual(run.call_args.args[0]["ocr_scheduling"], "per_channel")
            self.assertEqual(runner.parallel, 32)
            self.assertTrue(any("paddle 服务繁忙" in msg for msg in messages))
            runner.submit("paper", "paper.pdf", ("acquire",))
            self.assertIn("自动调度 32 篇", runner.status())

    def test_workbench_dispatch(self):
        out = self.root / "out"
        pdf = self.root / "sample.pdf"
        pdf.write_bytes(b"test")
        job = dict(doc="sample", pdf=str(pdf), workbench=True, ocr_scheduling="per_channel")
        with jobs.scope(out, job) as session:
            session.stage = "acquire"
            with (patch.object(pipeline, "scan_inbox", return_value={}),
                  patch.object(pipeline, "try_auto", return_value={}),
                  patch.object(pipeline, "CFG", {"mineru_api": {"enabled": True}}),
                  patch.object(pipeline, "fetch_mineru_api", return_value="a"),
                  patch.object(pipeline, "fetch_dots_api", return_value="b"),
                  patch.object(pipeline, "fetch_paddle_api", side_effect=TimeoutError) as paddle,
                  patch.object(crossproc, "Slots", side_effect=AssertionError("legacy slot"))):
                got, _ = pipeline.fetch_channels("sample", str(pdf), str(out), {}, echo=lambda _: None, n_pages=6)
            self.assertEqual(got, {"mineru": "a", "dots": "b"})
            self.assertEqual(paddle.call_count, 1)
            self.assertEqual(len(session.feedback), 3)
            self.assertEqual(slots.summary(), "mineru 0/3 · dots 0/3 · paddle 0/2")
