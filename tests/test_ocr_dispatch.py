"""Exercise the real desktop queues and SQLite tickets with offline OCR providers."""
import asyncio
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
import os
import threading
import time
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

import crossproc
import gui
import ocr_capacity as slots
from desktop import ocr_http
import stages
import workbench_jobs as jobs

CHANNELS = slots.CHANNELS


class Dispatch(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch.object(crossproc, "LOCK_ROOT", str(self.root / "locks")))
        stack.enter_context(patch.dict(os.environ, {"KCI_MINERU_PARALLEL": "1",
                                                   "KCI_DOTS_PARALLEL": "3", "KCI_PADDLE_PARALLEL": "3"}))
        stack.enter_context(patch.object(stages, "run_one_child", new=self.child))
        self.release = threading.Event()
        self.runs = []
        self.results = []
        self.logs = []
        self.sent = []
        self.prepared = []
        self.resumed = []
        self.channels = CHANNELS
        self.fail_channel = ""
        self.reject_once = False
        self.block_upload = True
        self.pause_before_start = False
        self.begin = set()
        self.remote = set()
        self.processing = set()
        self.block_merge = False
        self.threads = set()
        dispatch = self

        class FakeProvider(ocr_http.Provider):
            receipt = None

            def __init__(self, job, out_root, log):
                self.channel = job["ocr_provider"]
                self.doc = job["doc"]
                self.retry_timeout = 120
                if dispatch.pause_before_start and self.channel != "dots":
                    self.routes = (self.channel, self.channel + ":B")

            async def block(self):
                deadline = time.monotonic() + 50
                while not dispatch.release.is_set() and time.monotonic() < deadline:
                    await asyncio.sleep(.01)

            async def submit(self):
                dispatch.threads.add(threading.get_ident())
                dispatch.sent.append((self.doc, self.channel))
                if self.channel == "paddle" and dispatch.reject_once:
                    dispatch.reject_once = False
                    raise ocr_http.ServiceError("Too many requests", 429, 1)
                if self.channel == "mineru" and dispatch.block_upload:
                    await self.block()
                if self.channel == dispatch.fail_channel:
                    raise ocr_http.ServiceError("deliberate failure", 503)

            async def wait(self):
                if dispatch.pause_before_start:
                    key = self.doc, self.channel
                    await self.tracker.update("pending")
                    dispatch.remote.add(key)
                    while key not in dispatch.begin and not dispatch.release.is_set():
                        await asyncio.sleep(.01)
                    await self.tracker.update("running")
                    dispatch.processing.add(key)
                    await self.block()
                if self.channel == "mineru" and not dispatch.block_upload:
                    await self.tracker.update("running")
                    await self.block()
                return "result"

            def recheck(self):
                return None

            async def download(self, url):
                pass

            def record(self, status):
                pass

        stack.enter_context(patch.object(ocr_http, "prepare", FakeProvider))
        self.addCleanup(self.drain)

    def runner(self, name):
        out = self.root / name
        out.mkdir()
        runner = gui.Runner(self.logs.append, out_root=str(out), history_fp=str(out / "history"))
        runner.on_result = lambda doc, pdf, rec: self.results.append(rec)
        self.runs.append(runner)
        return runner

    def wait_for(self, check, seconds=12):
        deadline = time.monotonic() + seconds
        while not check() and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertTrue(check(), (self.sent[-5:], self.logs[-5:]))

    def drain(self):
        self.release.set()
        for runner in self.runs:
            runner.stop_after_current()
            self.wait_for(lambda: not runner.is_busy())
            self.assertFalse(runner.q.unfinished_tasks)
            self.assertFalse(runner._lanes.jobs)
            self.assertFalse(runner._lanes.claiming)
            self.assertFalse(runner._local)
            self.assertFalse(runner._finishing)
            runner.close()
            self.wait_for(lambda: not runner.q.unfinished_tasks and runner._io_loop is None)

    def child(self, job, log, out_root):
        doc = job["doc"]
        if job.get("ocr_scheduling") != "independent":
            raise RuntimeError("unexpected scheduler")
        if job.get("ocr_provider"):
            raise AssertionError("should never spawn an OCR subprocess")
        if "ocr_resume" in job:
            self.resumed.append(job)
            if self.block_merge:
                self.release.wait(30)
            sources = job["ocr_resume"]["sources"]
            return dict(doc=doc, ok=True, results={"acquire": dict(ok=True, log_details=dict(ocr_sources=sources))},
                        incomplete=[] if len(sources) == 3 else ["acquire"])
        self.prepared.append(doc)
        cached = {ch: "API缓存" for ch in CHANNELS if ch not in self.channels}
        return dict(doc=doc, ok=True, results={"render": dict(ok=True)}, resumed=["reuse"],
                    ocr_pending=dict(channels=self.channels, sources=cached, remaining=["acquire"], n_pages=3,
                                     pdf_stamp="original", started=time.time()))

    def test_two_workspaces_pass_32_while_mineru_blocks(self):
        names = [f"{lang}_{i}" for lang in ("FR", "PT") for i in range(48)]
        for lang in ("FR", "PT"):
            runner = self.runner(lang)
            runner.submit_many((doc, doc + ".pdf", ["render", "acquire"]) for doc in names if doc.startswith(lang))
        self.wait_for(lambda: sum(ch != "mineru" for _, ch in self.sent) == len(names)*2)
        self.wait_for(lambda: sum(len(r.running) for r in self.runs) == 1)
        self.assertFalse(self.results)
        self.assertFalse(self.resumed)
        self.assertEqual(Counter(self.prepared), Counter(names))
        self.assertEqual(sum(r.ocr_waits()["mineru"][0] for r in self.runs), 95)
        self.assertEqual(Counter(ch for _, ch in self.sent), {"mineru": 1, "paddle": 96, "dots": 96})
        self.assertFalse(self.runs[0].submit("FR_0", "FR_0.pdf", ["acquire"]))
        db = slots._connect()
        try:
            self.assertLessEqual(db.execute("SELECT count(*) FROM queue WHERE channel='mineru'").fetchone()[0], 3)
        finally:
            db.close()
        self.release.set()
        self.wait_for(lambda: not any(r.is_busy() for r in self.runs), 20)
        self.assertEqual(Counter(self.sent), Counter((doc, ch) for doc in names for ch in CHANNELS))
        self.assertEqual(Counter(rec["doc"] for rec in self.results), Counter(names))
        self.assertTrue(all(rec["ok"] and rec["resumed"] == ["reuse"] and
                            rec["stages"] == {"render": "ok", "acquire": "ok"} for rec in self.results))

    def test_slow_merges_do_not_stop_preparation_or_uploads(self):
        self.channels = ("paddle",)
        self.block_merge = True
        runner = self.runner("FR")
        runner.submit_many((str(i), "doc.pdf", ["acquire", "merge"]) for i in range(runner.parallel))
        self.wait_for(lambda: len(self.resumed) == runner.parallel)
        runner.submit("later", "doc.pdf", ["acquire", "merge"])
        self.wait_for(lambda: ("later", "paddle") in self.sent)
        self.assertFalse(self.results)
        self.release.set()
        self.wait_for(lambda: not runner.is_busy())
        self.assertEqual(len(self.results), runner.parallel + 1)

    def test_prior_receipts_bypass_blocked_new_upload_and_stop_cleanly(self):
        from desktop.ocr_dispatch import Lanes, Pending
        lanes = Lanes()
        def park(doc, saved):
            plan = dict(channels=["mineru"], sources={}, receipts={"mineru": 123} if saved else {})
            item = Pending((doc,), time.time(), {"ocr_pending": plan})
            lanes.park(item)
            return item
        new = park("new", False)
        self.assertEqual(list(lanes.claims()), [("mineru",new)])
        old = park("old", True)
        self.assertEqual(list(lanes.claims()), [("mineru",old)])
        self.assertTrue(lanes.start("mineru",old))
        self.assertIs(lanes.claiming["mineru"],new)
        old.phases["mineru"]="cloud_queue"
        self.assertEqual(old.progress()["mineru"], "云端排队")
        self.assertEqual(lanes.stats()["mineru"].cloud, 1)
        self.assertEqual(lanes.stats()["mineru"].waiting, 1)
        self.assertEqual(list(lanes.cancel_waiting()), [(new, False)])
        self.assertFalse(lanes.start("mineru",new))
        self.assertTrue(lanes.finish("mineru",new,None))
        self.assertFalse(lanes.finish("mineru",old,"API新获取"))
        self.assertFalse(lanes.claiming)
        self.assertFalse(lanes.resuming)
        self.assertIs(lanes.ready.popleft(),old)

    def test_one_upload_slot_does_not_limit_remote_processing_jobs(self):
        self.channels = ("mineru",)
        self.block_upload = False
        runner = self.runner("PT")
        runner.submit_many((str(i), "doc.pdf", ["acquire"]) for i in range(64))
        self.wait_for(lambda: runner.ocr_waits()["mineru"].cloud == 64, 25)
        self.assertEqual(len(self.sent), 64)
        self.assertEqual(len(self.threads), 1)
        self.assertFalse(self.resumed)
        self.assertIn("mineru 0/1", slots.summary())
        self.assertFalse(runner.ocr_waits()["mineru"].waiting)
        self.release.set()
        self.wait_for(lambda: not runner.is_busy())
        self.assertEqual(len(self.results), 64)
        self.assertEqual(len(self.resumed), 64)

    def test_two_workspaces_share_24_prestarts_and_refill_one_at_a_time(self):
        self.block_upload = False
        self.pause_before_start = True
        for ch in CHANNELS:
            os.environ["KCI_" + ch.upper() + "_PARALLEL"] = "12"
        for name in ("FR", "PT"):
            self.runner(name).submit_many((f"{name}{i}", "doc.pdf", ["acquire"]) for i in range(18))
        # Local preparation pauses when all three providers already have a backlog.
        self.wait_for(lambda: len(self.remote) >= 24)
        time.sleep(.3)
        self.assertEqual(Counter(ch for _, ch in self.sent), dict.fromkeys(CHANNELS, 8))
        self.assertEqual({doc[:2] for doc, _ in self.sent}, {"FR", "PT"})
        for ch in ("paddle", "mineru"):
            self.assertEqual(slots.cloud_state(ch), (0, 4, 0))
            self.assertEqual(slots.cloud_state(ch + ":B"), (0, 4, 0))
        self.assertEqual(slots.cloud_state("dots"), (0, 8, 0))
        self.begin.add(next(job for job in self.remote if job[1] == "paddle"))
        self.wait_for(lambda: len(self.remote) >= 25)
        time.sleep(.3)
        self.assertEqual(Counter(ch for _, ch in self.sent), {"mineru":8, "dots":8, "paddle":9})
        for _ in range(2):
            active = len(self.remote)
            self.begin.update(self.remote)
            self.wait_for(lambda: len(self.remote) >= active + 24)
            time.sleep(.15)
            self.assertEqual(len(self.sent), active + 24)
            self.assertEqual(len(self.processing), active)
        self.assertGreater(len(self.processing), 24)
        self.assertFalse(self.results)
        self.release.set()
        self.wait_for(lambda: not any(r.is_busy() for r in self.runs), 25)
        self.assertEqual(len(self.results), 36)
        self.assertEqual(len(self.prepared), 36)
        self.assertEqual(len(set(self.sent)), 108)
        self.assertEqual(len(self.sent), 108)
        self.assertEqual(slots.cloud_snapshot(), {})

    def test_stop_withdraws_claimed_and_local_waiters_and_allows_new_batch(self):
        self.channels = ("mineru",)
        runner = self.runner("FR")
        runner.submit_many((str(i), "doc.pdf", ["render", "acquire"]) for i in range(40))
        self.wait_for(lambda: runner.ocr_waits()["mineru"][0] == 39 and len(self.sent) == 1)
        self.assertEqual(runner.stop_after_current(), (1, 39))
        self.assertFalse(runner.submit("new", "new.pdf", ["acquire"]))
        self.release.set()
        self.wait_for(lambda: not runner.is_stopping() and not runner.is_busy())
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(len(self.results), 1)
        self.assertTrue(runner.submit("new", "new.pdf", ["acquire"]))
        self.wait_for(lambda: not runner.is_busy())
        self.assertEqual(self.sent[-1], ("new", "mineru"))
        self.assertEqual(runner._batch_finished, 1)
        self.assertEqual(len(self.results), 2)

    def test_thousand_documents_stay_local_when_cloud_queues_are_full(self):
        self.pause_before_start = True
        self.block_upload = False
        runner = self.runner("bulk")
        self.assertEqual(runner.submit_many(
            (str(i), "doc.pdf", ["acquire"]) for i in range(1000)), 1000)
        self.wait_for(lambda: len(self.remote) >= 24, 20)
        time.sleep(.3)
        self.assertEqual(Counter(ch for _, ch in self.sent), dict.fromkeys(CHANNELS, 8))
        self.assertEqual(len(runner.queued), 1000)
        self.assertFalse(self.processing)
        runner.stop_after_current()
        self.release.set()
        self.wait_for(lambda: not runner.is_busy())
        self.assertEqual(len(self.sent), 24)
        self.assertEqual(slots.cloud_snapshot(), {})
        self.assertFalse(runner._lookups_waiting)

    def test_invalid_receipt_redirects_without_blocking_the_next_lookup(self):
        from desktop.ocr_dispatch import Lanes, Pending
        lanes = Lanes()
        def item(name):
            plan = dict(channels=["paddle"], sources={}, receipts={"paddle": 123}, n_pages=1, pdf_stamp="a")
            val = Pending((name, "doc.pdf"), time.time(), {"ocr_pending": plan})
            lanes.park(val)
            return val
        expired, valid = item("expired"), item("valid")
        self.assertEqual(list(lanes.claims()), [("paddle", expired)])
        self.assertTrue(expired.request("paddle")["lookup_only"])
        self.assertTrue(lanes.redirect_lookup("paddle", expired))
        self.assertFalse(expired.request("paddle")["lookup_only"])
        self.assertEqual(list(lanes.claims()), [("paddle", valid), ("paddle", expired)])
        self.assertTrue(lanes.start("paddle", valid))
        self.assertIs(lanes.claiming["paddle"], expired)
        self.assertEqual(list(lanes.cancel_waiting()), [(expired, False)])
        self.assertFalse(lanes.redirect_lookup("paddle", expired))
        self.assertTrue(lanes.finish("paddle", expired, None))

    def test_single_missing_channel_failure_finalizes_once_without_reupload(self):
        self.channels = ("paddle",)
        self.fail_channel = "paddle"
        runner = self.runner("PT")
        runner.submit("paper", "paper.pdf", ["render", "acquire"], clear=("paddle",))
        self.wait_for(lambda: not runner.is_busy())
        self.assertEqual(self.sent, [("paper", "paddle")])
        self.assertEqual(len(self.results), 1)
        self.assertEqual(self.results[0]["incomplete"], ["acquire"])
        self.assertFalse(self.results[0]["ok"])
        self.assertTrue(self.resumed[0]["force"])
        self.assertEqual(self.resumed[0]["ids"], ["acquire"])
        self.assertEqual(self.resumed[0]["ocr_resume"]["sources"], {"mineru": "API缓存", "dots": "API缓存"})
        self.assertIn("paddle 0/2", slots.summary())

    def test_refusal_requeues_only_the_unaccepted_provider_and_finishes_once(self):
        self.release.set()
        self.reject_once = True
        runner = self.runner("PT")
        runner.submit("paper", "paper.pdf", ["render", "acquire"])
        self.wait_for(lambda: slots.delay("paddle") and runner.ocr_waits()["paddle"].waiting == 1)
        self.assertFalse(self.resumed)
        self.assertFalse(runner.submit("paper", "paper.pdf", ["render", "acquire"]))
        self.wait_for(lambda: not runner.is_busy())
        self.assertEqual(self.prepared, ["paper"])
        self.assertEqual(Counter(ch for _, ch in self.sent), {"mineru": 1, "paddle": 2, "dots": 1})
        self.assertEqual(len(self.results), 1)
        self.assertTrue(self.results[0]["ok"])

    def test_stop_during_rate_limit_wait_does_not_submit_again(self):
        self.channels = ("paddle",)
        self.reject_once = True
        runner = self.runner("FR")
        runner.submit("paper", "paper.pdf", ["acquire"])
        self.wait_for(lambda: slots.delay("paddle") and runner.ocr_waits()["paddle"].waiting == 1)
        self.assertEqual(runner.stop_after_current(), (0, 1))
        self.wait_for(lambda: not runner.is_busy())
        self.assertFalse(self.resumed)
        self.assertEqual(self.sent, [("paper", "paddle")])
