"""Exercise async HTTP protocols and persistence without remote requests or credentials."""
import asyncio
from collections import Counter
from contextlib import ExitStack
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

import httpx
from PIL import Image

import crossproc
from desktop import ocr_http as remote
import dots_gradio as dots
import ocr_capacity as slots
import ocr_credentials
import pipeline
import pipeline_io
import stages
import workbench_jobs as jobs


def archive(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


class Requests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.stack = stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.out = self.root / "out"
        self.pdf = self.root / "test.pdf"
        self.pdf.write_bytes(b"%PDF-1.4 offline")
        self.job = dict(doc="test", pdf=str(self.pdf), pdf_stamp=jobs.signature(self.pdf), workbench=True,
                        ocr_scheduling="independent", n_pages=1, language=("latin", "test"))
        self.book = jobs.Book(self.out)
        self.cfg = {ch + "_api": dict(base="https://example.invalid", token="placeholder", timeout=10)
                    for ch in slots.CHANNELS}
        self.phases, self.logs, self.calls = [], [], Counter()
        stack.enter_context(patch.object(crossproc, "LOCK_ROOT", str(self.root / "locks")))
        stack.enter_context(patch.object(pipeline_io, "load_cfg", return_value=self.cfg))
        stack.enter_context(patch.object(pipeline, "CFG", self.cfg))
        stack.enter_context(patch.object(remote.Paddle, "interval", .01))
        stack.enter_context(patch.object(remote.MinerU, "interval", .01))
        stack.enter_context(patch.dict(os.environ, {"KCI_MINERU_PARALLEL": "1", "KCI_PADDLE_PARALLEL": "1",
                                                   "KCI_DOTS_PARALLEL": "3"}))
        client = httpx.AsyncClient

        async def handler(request):
            self.calls[request.method, request.url.path] += 1
            return await self.reply(request)

        def offline(**kwargs):
            return client(transport=httpx.MockTransport(handler), trust_env=False, **kwargs)

        stack.enter_context(patch.object(httpx, "AsyncClient", offline))

    def fetch(self, channel, doc="test"):
        return remote.fetch(dict(self.job, doc=doc, ocr_provider=channel), str(self.out), self.logs.append,
                            cancelled=lambda: False, start=lambda: True, phase=self.phases.append,
                            backlog=lambda: False)

    def records(self):
        with self.book.connect() as db:
            return list(db.execute("SELECT channel,status,pages FROM requests ORDER BY rowid"))

    async def test_mineru_signed_upload_poll_and_cached_reuse(self):
        async def reply(req):
            if req.method == "POST":
                self.assertEqual(json.loads(req.content)["language"], "latin")
                return httpx.Response(200, json={"code": 0, "data": {"batch_id": "a123",
                    "file_urls": ["https://oss.invalid/f%2Fpath?x=a%2Bb"]}})
            if req.method == "PUT":
                self.assertEqual(req.url.raw_path, b"/f%2Fpath?x=a%2Bb")
                self.assertEqual(set(req.headers), {"content-length", "host"})
                self.assertEqual(req.content, self.pdf.read_bytes())
                return httpx.Response(200)
            self.assertIn("mineru 0/1", slots.summary())
            if req.url.host == "result.invalid":
                self.assertNotIn("authorization", req.headers)
                return httpx.Response(200, content=archive({"raw/test_content_list_v2.json": "[]"}))
            self.assertTrue(req.url.path.endswith("/batch/a123"))
            state = "running" if self.calls["GET", req.url.path] == 1 else "done"
            return httpx.Response(200, json={"data": {"extract_result": [
                {"state": state, "full_zip_url": "https://result.invalid/doc.zip"}]}})

        self.reply = reply
        self.assertEqual(await self.fetch("mineru"), "API新获取")
        self.assertEqual(self.phases, ["cloud", "processing", "download"])
        self.assertEqual(await self.fetch("mineru"), "API缓存")
        self.assertEqual(sum(self.calls.values()), 5)
        self.assertEqual(self.records(), [("mineru", "ok", 1)])
        self.assertNotIn("placeholder", str(self.logs))

    async def test_mineru_conversion_and_download_never_reserve_a_waiting_place(self):
        states = iter(("waiting-file", "pending", "converting", "running", "done"))
        samples = []

        async def reply(req):
            if req.method == "POST":
                self.assertEqual(slots.cloud_snapshot()["mineru"], {"upload": 1})
                return httpx.Response(200, json={"data": {"batch_id": "a",
                    "file_urls": ["https://oss.invalid/file"]}})
            if req.method == "PUT":
                self.assertEqual(slots.cloud_snapshot()["mineru"], {"upload": 1})
                return httpx.Response(200)
            if req.url.host == "result.invalid":
                self.assertEqual(slots.cloud_snapshot(), {})
                return httpx.Response(200, content=archive({"doc_content_list_v2.json": "[]"}))
            samples.append(slots.cloud_state("mineru"))
            return httpx.Response(200, json={"data": {"extract_result": [
                {"state": next(states), "full_zip_url": "https://result.invalid/doc.zip"}]}})
        self.reply = reply
        self.assertEqual(await self.fetch("mineru"), "API新获取")
        self.assertEqual(samples, [(1,0,0), (0,1,0), (0,1,0), (0,0,1), (0,0,1)])
        self.assertEqual(self.phases, ["cloud", "cloud_queue", "processing", "download"])
        self.assertEqual(slots.cloud_snapshot(), {})

    async def test_cloud_acceptance_still_counts_on_failed_local_receipt_write(self):
        async def reply(req):
            self.assertEqual(req.method, "POST")
            return httpx.Response(200, json={"data": {"jobId": "accepted"}})
        self.reply = reply
        with (patch.object(jobs.Book, "remember_remote", side_effect=OSError("local failure")),
              self.assertRaisesRegex(remote.ServiceError, "OSError")):
            await self.fetch("paddle")
        self.assertEqual(slots.cloud_snapshot(), {"paddle": {"unconfirmed": 1}})
        self.assertEqual(sum(self.calls.values()), 1)

    async def test_committed_download_survives_busy_staging_directory(self):
        cleanup = tempfile.TemporaryDirectory.cleanup
        def busy(staging):
            cleanup(staging)
            if Path(staging.name).parent.name == "raw":
                raise PermissionError("locked after commit")

        async def reply(req):
            if req.method == "POST":
                return httpx.Response(200, json={"data": {"jobId": "accepted"}})
            if req.url.host == "result.invalid":
                return httpx.Response(200, json={"result": {"layoutParsingResults": [{"prunedResult": {}}]}})
            return httpx.Response(200, json={"data": {"state": "done",
                "resultUrl": {"jsonUrl": "https://result.invalid/pages"}}})

        self.reply = reply
        with patch.object(tempfile.TemporaryDirectory, "cleanup", busy):
            self.assertEqual(await self.fetch("paddle"), "API新获取")
        self.assertTrue(any("临时目录未清理" in msg for msg in self.logs))
        self.assertFalse(self.book.receipt_times())
        self.assertEqual(slots.cloud_snapshot(), {})
        self.assertEqual(await self.fetch("paddle"), "API缓存")
        self.assertEqual(self.calls["POST", "/api/v2/ocr/jobs"], 1)

    async def test_paddle_resume_persisted_job_after_interrupted_poll(self):
        waiting = asyncio.Event()
        interrupted = True

        async def reply(req):
            if req.method == "POST":
                self.assertIn(self.pdf.read_bytes(), req.content)
                self.assertIn(b'name="model"\r\n\r\nPaddleOCR-VL-1.8\r\n', req.content)
                self.assertEqual(int(req.headers["Content-Length"]), len(req.content))
                return httpx.Response(200, json={"code": 0, "data": {"jobId": "saved-job"}})
            self.assertIn("paddle 0/1", slots.summary())
            if req.url.path.endswith("/saved-job"):
                if interrupted:
                    waiting.set()
                    await asyncio.Future()
                return httpx.Response(200, json={"data": {"state": "done",
                    "resultUrl": {"jsonUrl": "https://result.invalid/pages"}}})
            self.assertNotIn("authorization", req.headers)
            return httpx.Response(200, json={"result": {"layoutParsingResults": [{"prunedResult": {}}]}})

        self.reply = reply
        task = asyncio.create_task(self.fetch("paddle"))
        try:
            await asyncio.wait_for(waiting.wait(), 5)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        with self.book.connect() as db:
            saved = list(db.execute("SELECT * FROM remote_ocr"))
            self.assertEqual(saved[0][3], "saved-job")
            self.assertNotIn("placeholder", str(saved))
            self.assertNotIn("https://", str(saved))
        interrupted = False
        self.assertEqual(slots.cloud_state("paddle"), (1, 0, 0))
        remote.recover_prefetch([self.out])
        self.assertEqual(slots.cloud_state("paddle"), (1, 0, 0))
        self.assertEqual(await self.fetch("paddle"), "API新获取")
        self.assertEqual(slots.cloud_snapshot(), {})
        self.assertEqual(self.calls["POST", "/api/v2/ocr/jobs"], 1)
        self.assertEqual(self.records(), [("paddle", "ok", 1)])
        self.book.rates({("paddle", ""): (.5, None)})
        self.assertEqual(self.book.costs()[0][2], "PaddleOCR-VL-1.8")
        self.assertEqual(self.book.costs()[0][8], .5)
        self.book.rates({("paddle", "PaddleOCR-VL-1.8"): (.25, None)})
        self.assertEqual(self.book.costs()[0][8], .25)
        with self.book.connect() as db:
            self.assertFalse(list(db.execute("SELECT * FROM remote_ocr")))

    async def test_four_live_uploads_per_provider_before_any_returns(self):
        # Hold all eight initial POSTs. A failover-only design deadlocks here.
        docs = ("fr", "pt", "ru", "ko")
        lanes = ("alpha", "beta", "gamma", "delta")
        for ch in ("mineru", "paddle"):
            os.environ["KCI_" + ch.upper() + "_PARALLEL"] = "4"
            self.cfg[ch + "_api"].update({ocr_credentials.token_key(i): ch + "-" + lane
                                          for i, lane in enumerate(lanes, 1)})
        joined, release = asyncio.Event(), asyncio.Event()
        posts, polls = Counter(), Counter()

        async def reply(req):
            if req.url.host == "files.invalid":
                self.assertNotIn("authorization", req.headers)
                if req.method == "PUT":
                    return httpx.Response(200)
                if req.url.path.endswith("zip"):
                    return httpx.Response(200, content=archive({"doc_content_list_v2.json": "[]"}))
                return httpx.Response(200, json={"result": {"layoutParsingResults": [{"prunedResult": {}}]}})
            provider = "paddle" if "/ocr/jobs" in req.url.path else "mineru"
            auth = req.headers["authorization"]
            self.assertTrue(auth.startswith("Bearer " + provider + "-"))
            key = str(lanes.index(auth.rsplit("-", 1)[-1]) + 1)
            if req.method == "POST":
                posts[auth] += 1
                if sum(posts.values()) == 8:
                    joined.set()
                await release.wait()
                if provider == "paddle":
                    self.assertIn(b"PaddleOCR-VL-1.8", req.content)
                    return httpx.Response(200, json={"data": {"jobId": key}})
                return httpx.Response(200, json={"data": {"batch_id": key,
                    "file_urls": ["https://files.invalid/upload"]}})
            polls[auth] += 1
            self.assertTrue(req.url.path.endswith("/" + key))
            if provider == "paddle":
                return httpx.Response(200, json={"data": {"state": "done",
                    "resultUrl": {"jsonUrl": "https://files.invalid/pages"}}})
            return httpx.Response(200, json={"data": {"extract_result": [
                {"state": "done", "full_zip_url": "https://files.invalid/content.zip"}]}})

        self.reply = reply
        tasks = [asyncio.create_task(self.fetch(ch, doc))
                 for ch in ("paddle", "mineru") for doc in docs]
        try:
            await asyncio.wait_for(joined.wait(), 6)
            summary = slots.summary(ocr_credentials.route_names(self.cfg), detail=True)
            for ch in ("mineru", "paddle"):
                self.assertIn(ch + " 4/4", summary)
                for letter in "ABCD":
                    self.assertIn(ch + "_" + letter + " 1/", summary)
        finally:
            release.set()
            answers = await asyncio.gather(*tasks, return_exceptions=True)
        self.assertEqual(answers, ["API新获取"] * 8)
        self.assertEqual(sorted(posts.values()), [1] * 8)
        self.assertEqual(polls, posts)
        for doc in docs:
            self.assertEqual(await self.fetch("paddle", doc), "API缓存")
            self.assertEqual(await self.fetch("mineru", doc), "API缓存")
            folder = self.out / doc / "raw" / "paddle_api"
            self.assertEqual(pipeline_io.paddle_result_title(folder), "PaddleOCR-VL-1.8（在线）")
        self.assertEqual(len(self.records()), 8)
        for lane in lanes:
            self.assertNotIn(lane, str(self.logs))

    async def test_waiting_upload_sees_new_token_but_in_flight_poll_keeps_it_after_removal(self):
        slots.defer("paddle", 60)
        registered = asyncio.Event()
        loop = asyncio.get_running_loop()
        register = slots._register
        meta = self.cfg["paddle_api"]

        def record(channel):
            ticket = register(channel)
            loop.call_soon_threadsafe(registered.set)
            return ticket

        async def reply(req):
            if req.url.host == "result.invalid":
                self.assertNotIn("authorization", req.headers)
                return httpx.Response(200, json={"result": {"layoutParsingResults": [{"prunedResult": {}}]}})
            self.assertEqual(req.headers["authorization"], "Bearer third")
            if req.method == "POST":
                del meta["token_3"]
                ocr_credentials.changed("paddle")
                return httpx.Response(200, json={"data": {"jobId": "accepted"}})
            return httpx.Response(200, json={"data": {"state": "done",
                "resultUrl": {"jsonUrl": "https://result.invalid/pages"}}})

        self.reply = reply
        with patch.object(slots, "_register", record):
            task = asyncio.create_task(self.fetch("paddle"))
            try:
                await asyncio.wait_for(registered.wait(), 5)
                self.assertFalse(self.calls)
                meta["token_3"] = "third"
                ocr_credentials.changed("paddle")
                self.assertEqual(await asyncio.wait_for(task, 5), "API新获取")
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(self.calls["POST", "/api/v2/ocr/jobs"], 1)
        self.assertEqual(self.records(), [("paddle", "ok", 1)])
        self.assertEqual(slots.cloud_snapshot(), {})
        del meta["token"]
        self.assertIsNone(await self.fetch("paddle", "new"))
        self.assertEqual(sum(self.calls.values()), 3)

    async def test_one_lane_throttled_does_not_stop_the_other(self):
        self.cfg["paddle_api"].update(token_2="second", model="custom-model")
        async def reply(req):
            if req.method == "POST":
                if req.headers["authorization"] == "Bearer placeholder":
                    return httpx.Response(429, headers={"Retry-After": "20"})
                self.assertEqual(req.headers["authorization"], "Bearer second")
                self.assertIn(b"custom-model", req.content)
                return httpx.Response(200, json={"data": {"jobId": "accepted"}})
            if req.url.host == "example.invalid":
                self.assertEqual(req.headers["authorization"], "Bearer second")
                return httpx.Response(200, json={"data": {"state": "done",
                    "resultUrl": {"jsonUrl":"https://files.invalid/output"}}})
            return httpx.Response(200, json={"result": {"layoutParsingResults": [{"prunedResult": {}}]}})

        self.reply = reply
        with self.assertRaises(slots.Rejected):
            await self.fetch("paddle", "first")
        self.assertGreater(slots.delay("paddle"), 0)
        self.assertEqual(slots.delay("paddle:B"), 0)
        self.assertEqual(await asyncio.wait_for(self.fetch("paddle", "another"), 3), "API新获取")
        self.assertEqual(self.calls["POST", "/api/v2/ocr/jobs"], 2)

    async def test_result_backoff_does_not_hold_upload_budget(self):
        slots.defer_queries("mineru", 20)
        deadline = time.monotonic() + .15
        self.assertTrue(await slots.query_turn("mineru:B", deadline))
        self.assertFalse(await slots.query_turn("mineru", deadline))
        self.assertEqual(slots.delay("mineru"), 0)

    async def test_recover_old_workspaces_ignores_complete_outputs_and_expired_receipts(self):
        old = jobs.Book(self.root / "pt")
        now = time.time()
        for book in (self.book, old):
            book.initialize()
            book.pending_remote("test", "mineru")
            book.remember_remote("test", "mineru", "m", "prev", now - 30)
            book.remember_remote("test", "paddle", "p", "prev", now - 30)
            book.remember_remote("expired", "paddle", "q", "prev", now - 8000)
            dd = book.root / "test"
            (dd / "pages").mkdir(parents=True)
            (dd / "pages/page_0.jpg").touch()
            (dd / "pages/page_1.jpg").touch()
            cache = dd / "raw/paddle_api"
            cache.mkdir(parents=True)
            (cache / "page_0.json").write_text("[]")
        (self.out / "test/raw/paddle_api/page_1.json").write_text("[]")
        remote.recover_prefetch([self.out, old.root, self.out])
        self.assertEqual(slots.cloud_state("mineru"), (2, 0, 0))
        self.assertEqual(slots.cloud_state("paddle"), (1, 0, 0))
        self.assertFalse(self.calls)

    async def test_expired_lookup_must_return_to_the_upload_queue(self):
        self.book.initialize()
        self.book.pending_remote("test", "paddle")
        self.book.remember_remote("test", "paddle", "stamp", "old", time.time() - 9999)
        self.job["lookup_only"] = True
        self.assertIs(await self.fetch("paddle"), remote.NEEDS_UPLOAD)
        self.assertFalse(self.calls)
        self.assertIsNone(self.book.pending_remote("test", "paddle"))

    async def test_full_queue_still_resumes_and_refills_before_the_download(self):
        provider = remote.prepare(dict(self.job, ocr_provider="paddle"), self.out, self.logs.append)
        provider.bind("paddle")
        await provider.remember("saved")
        for i in range(7):
            self.book.remember_remote(f"older{i}", "paddle", "p", str(i), time.time())
        remote.recover_prefetch([self.out])
        self.assertEqual(slots.cloud_state("paddle"), (8, 0, 0))
        started, uploaded = asyncio.Event(), asyncio.Event()

        async def reply(req):
            if req.method == "POST":
                self.assertTrue(started.is_set())
                uploaded.set()
                return httpx.Response(200, json={"data": {"jobId": "replacement"}})
            if req.url.host == "result.invalid":
                return httpx.Response(200, json={"result": {"layoutParsingResults": [{"prunedResult": {}}]}})
            if req.url.path.endswith("/saved"):
                if self.calls["GET", req.url.path] == 1:
                    self.assertFalse(uploaded.is_set())
                    started.set()
                    return httpx.Response(200, json={"data": {"state": "running"}})
                await uploaded.wait()
            return httpx.Response(200, json={"data": {"state": "done",
                "resultUrl": {"jsonUrl": "https://result.invalid/pages"}}})

        self.reply = reply
        upload = asyncio.create_task(self.fetch("paddle", "new"))
        try:
            await asyncio.sleep(.25)
            self.assertEqual(sum(self.calls.values()), 0)
            result = await asyncio.wait_for(asyncio.gather(self.fetch("paddle"), upload), 6)
            self.assertEqual(result, ["API新获取"] * 2)
            self.assertEqual(self.calls["POST", "/api/v2/ocr/jobs"], 1)
            self.assertEqual(slots.cloud_state("paddle"), (7, 0, 0))
        finally:
            upload.cancel()
            await asyncio.gather(upload, return_exceptions=True)

    async def test_persisted_b_job_follows_credential_not_field_order(self):
        m = self.cfg["paddle_api"]
        m.update(token_2="second", model="PaddleOCR-VL-1.8")
        job = dict(self.job, ocr_provider="paddle")
        p = remote.prepare(job, self.out, self.logs.append)
        p.bind("paddle:B")
        await p.remember("previously-accepted")
        m["token_2"] = "replacement"
        with self.assertRaisesRegex(remote.ServiceError, "原令牌"):
            await self.fetch("paddle")
        self.assertFalse(self.calls)
        self.assertNotIn("second", str(self.book.pending_remote("test", "paddle")))
        m.update(token="second", token_2="placeholder")
        async def reply(req):
            self.assertEqual(req.method, "GET")
            if req.url.path.endswith("previously-accepted"):
                self.assertEqual(req.headers["authorization"], "Bearer second")
                return httpx.Response(200, json={"data": {"state": "done",
                    "resultUrl": {"jsonUrl": "https://files.invalid/pages"}}})
            self.assertNotIn("authorization", req.headers)
            return httpx.Response(200, json={"result": {"layoutParsingResults": [{"prunedResult": {}}]}})
        self.reply = reply
        self.assertEqual(await self.fetch("paddle"), "API新获取")
        self.assertEqual(sum(self.calls.values()), 2)
        self.assertIsNone(self.book.pending_remote("test", "paddle"))

    async def test_legacy_16_receipt_resumes_with_original_primary_during_upgrade(self):
        m = self.cfg["paddle_api"]
        m.update(token_2="extra", model="PaddleOCR-VL-1.8")
        old = remote.prepare(dict(self.job, ocr_provider="paddle"), self.out, self.logs.append)
        self.book.remember_remote("test", "paddle", old._stamp("PaddleOCR-VL-1.6"), "old-16", time.time())
        async def reply(req):
            self.assertEqual(req.method, "GET")
            if req.url.path.endswith("/old-16"):
                self.assertEqual(req.headers["authorization"], "Bearer placeholder")
                return httpx.Response(200, json={"data": {"state": "done",
                    "resultUrl": {"jsonUrl": "https://files.invalid/pages"}}})
            return httpx.Response(200, json={"result": {"layoutParsingResults": [{"prunedResult": {}}]}})
        self.reply = reply
        self.assertEqual(await self.fetch("paddle"), "API新获取")
        folder = self.out / "test" / "raw" / "paddle_api"
        self.assertEqual(pipeline_io.paddle_result_title(folder), "PaddleOCR-VL-1.6（在线）")
        self.assertEqual(pipeline_io.paddle_result_title(self.root), "PaddleOCR")
        self.assertIsNone(self.book.pending_remote("test", "paddle"))

    async def test_429_affects_only_current_uploads_and_redacts_errors(self):
        async def reply(req):
            return httpx.Response(429, headers={"Retry-After": "20"}, content=b"do-not-log")
        self.reply = reply
        with self.assertRaisesRegex(slots.Rejected, "未受理") as response:
            await self.fetch("dots")
        self.assertNotIn("do-not-log", str(response.exception))
        self.assertGreater(slots.delay("dots"), 0)
        self.assertEqual(slots.delay("mineru"), 0)
        self.assertEqual(self.records(), [("dots", "limit", None)])
        self.assertIn("dots 0/1", slots.summary())
        self.assertEqual(sum(self.calls.values()), 1)

    async def test_429_after_receiving_batch_id_does_not_repeat_submission(self):
        async def reply(req):
            if req.method == "POST":
                return httpx.Response(200, json={"code": 0, "data": {"batch_id": "one",
                    "file_urls": ["https://oss.invalid/file"]}})
            return httpx.Response(429)
        self.reply = reply
        with self.assertRaisesRegex(remote.ServiceError, "429"):
            await self.fetch("mineru")
        self.assertEqual(sum(self.calls.values()), 2)
        self.assertGreater(slots.delay("mineru"), 0)

    async def test_submission_throttle_does_not_delay_polling_an_existing_job(self):
        async def reply(req):
            if req.method == "POST":
                slots.defer("paddle", 60)
                return httpx.Response(200, json={"code": 0, "data": {"jobId": "one"}})
            if req.url.path.endswith("/one"):
                return httpx.Response(200, json={"data": {"state": "done",
                    "resultUrl": {"jsonUrl": "https://result.invalid/pages"}}})
            return httpx.Response(200, json={"result": {"layoutParsingResults": [{"prunedResult": {}}]}})
        self.reply = reply
        self.assertEqual(await asyncio.wait_for(self.fetch("paddle"), timeout=3), "API新获取")
        self.assertGreater(slots.delay("paddle"), 0)
        self.assertEqual(self.records(), [("paddle", "ok", 1)])

    async def test_dots_sse_reconnect_does_not_resubmit_inference(self):
        config = json.loads((Path(__file__).parent / "fixtures/dots_config.json").read_text("utf8"))
        payloads, ids = [], []
        image = io.BytesIO()
        Image.new("RGB", (100, 200)).save(image, format="JPEG")
        result = archive({"page_0.json": '[{"category":"Title","bbox":[0,10,50,20],"text":"OCR"}]',
                          "page_0.jpg": image.getvalue()})
        sse = []

        async def reply(req):
            path = req.url.path
            if path == "/config":
                return httpx.Response(200, json=config)
            if path.endswith("/upload"):
                self.assertIn(b'name="files"; filename="test.pdf"', req.content)
                return httpx.Response(200, json=["/tmp/test.pdf"])
            self.assertIn("dots 0/3", slots.summary())
            if path.endswith("/queue/data"):
                self.assertEqual(req.url.params["session_hash"], ids[-1])
                if self.calls["GET", path] == 1:
                    raise httpx.ReadError("interrupted")
                return httpx.Response(200, content=sse.pop(0))
            if path.endswith(".zip"):
                self.assertEqual(slots.cloud_snapshot(), {})
                return httpx.Response(200, content=result)
            msg = json.loads(req.content)
            ids.append(msg["session_hash"])
            dep = next(d for d in config["dependencies"] if d["id"] == msg["fn_index"])
            name = dep["api_name"]
            payloads.append(name)
            data = [None] * len(dep["outputs"])
            if name == dots.PROMPT:
                data[0] = "chosen prompt"
            if name == dots.PREVIEW:
                self.assertEqual(msg["data"][-1], "chosen prompt")
                data[2] = {"cached": True}
            if name == dots.RUN:
                self.assertEqual(slots.cloud_state("dots"), (1,0,0))
                self.assertEqual(msg["data"][0], {"cached": True})
                data[5] = {"value": {"path": "/tmp/test.zip", "url": "/gradio_api/file=/tmp/test.zip"}}
            if not dep["queue"]:
                return httpx.Response(200, json={"data": data})
            event = dict(event_id="a", msg="process_completed", success=True, output={"data": data})
            sse.append(b'data: {"event_id":"old","msg":"process_completed","success":false}\n\n'
                       b'data: {"event_id":"old","msg":"process_starts"}\n\n'
                       b'data: {"event_id":"a","msg":"process_starts"}\n\n'
                       + b"data: " + json.dumps(event).encode() + b"\n\n")
            return httpx.Response(200, json={"event_id": "a"})

        self.reply = reply
        self.assertEqual(await self.fetch("dots"), "API新获取")
        self.assertEqual(payloads, [dots.PROMPT, dots.PREVIEW, dots.RUN])
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(self.calls["POST", "/gradio_api/upload"], 1)
        self.assertEqual(self.calls["GET", "/gradio_api/queue/data"],
                         1 + self.calls["POST", "/gradio_api/queue/join"])
        self.assertEqual(self.records(), [("dots", "ok", 1)])
        self.assertEqual(self.phases, ["cloud", "cloud_queue", "processing", "download"])

    async def test_dots_busy_before_upload_backs_off_and_names_the_failed_step(self):
        async def reply(req):
            return httpx.Response(502, content=b"do-not-log")
        self.reply = reply
        with self.assertRaisesRegex(remote.ServiceError, "获取配置 · HTTP 502"):
            await self.fetch("dots")
        self.assertGreater(slots.delay("dots"), 0)
        self.assertEqual(slots.delay("paddle"), 0)
        self.assertEqual(slots.cloud_snapshot(), {})
        self.assertEqual(self.records(), [("dots", "busy", None)])

    async def test_preparation_resume_and_cache_checkpoint(self):
        doc = self.out / "test"
        for name in ("dots_api", "paddle_api"):
            dest = doc / "raw" / name
            dest.mkdir(parents=True)
            (dest / "page_0.json").write_text("[]")
        self.cfg["mineru_api"]["language"] = "latin"
        def render(pdf, folder):
            Path(folder).mkdir(parents=True)
            Image.new("RGB", (120, 180)).save(Path(folder) / "page_0.jpg")
            return [(120, 180)]

        self.stack.enter_context(patch.object(pipeline, "scan_inbox", return_value={}))
        self.stack.enter_context(patch.object(pipeline, "try_auto", return_value={}))
        rendered = self.stack.enter_context(patch.object(pipeline, "render_pages", side_effect=render))
        with jobs.scope(self.out, self.job) as s:
            first = stages.run("test", ["render", "acquire"], pdf=str(self.pdf), out_root=str(self.out), log=self.logs.append)
            self.assertEqual(first["ocr_pending"]["channels"], ["mineru"])
            self.assertNotIn("acquire", first["results"])
            self.assertFalse(s.missing)
        with self.book.connect() as db:
            self.assertEqual(list(db.execute("SELECT stage FROM checkpoints")), [("render",)])
        dest = doc / "raw" / "mineru_api"
        dest.mkdir()
        (dest / "test_content_list_v2.json").write_text("[]")
        self.assertEqual(await self.fetch("mineru"), "API缓存")
        sources = dict(first["ocr_pending"]["sources"], mineru="API缓存")
        job = dict(self.job, ocr_resume=dict(sources=sources, pdf_stamp=self.job["pdf_stamp"], elapsed=17))
        with jobs.scope(self.out, job):
            result = stages.run("test", ["acquire"], pdf=str(self.pdf), out_root=str(self.out), log=self.logs.append)
            self.assertGreaterEqual(result["results"]["acquire"]["elapsed"], 17)
            self.assertEqual(result["results"]["acquire"]["log_details"]["ocr_sources"], sources)
        with jobs.scope(self.out, self.job) as s:
            self.assertFalse(s.plan(["render", "acquire"]))
        self.assertEqual(rendered.call_count, 1)
        self.assertFalse(self.records())
        self.pdf.write_bytes(b"replacement PDF")
        with jobs.scope(self.out, job):
            result = stages.run("test", ["acquire"], pdf=str(self.pdf), out_root=str(self.out), log=self.logs.append)
            self.assertFalse(result["ok"])
            self.assertIn("已变更", result["error"])
        with self.assertRaisesRegex(remote.ServiceError, "已变更"):
            await self.fetch("mineru")
        self.assertFalse(self.calls)
