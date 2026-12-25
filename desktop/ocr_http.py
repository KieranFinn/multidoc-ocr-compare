"""Non-blocking desktop OCR transports. One submit, then only polls/streams and download."""
import asyncio
from email.utils import parsedate_to_datetime
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import ssl
import tempfile
import time
from urllib.parse import quote
import uuid

import httpx

import dots_gradio as dots
import ocr_capacity as slots
import ocr_credentials
import pipeline
import pipeline_io as io
from workbench_jobs import Book, Session, error_kind, signature

NEEDS_UPLOAD = object()


class ServiceError(RuntimeError):
    def __init__(self, message, code=None, retry_after=None):
        self.code = code
        self.retry_after = retry_after
        super().__init__(message)


def _rejection(reply, message):
    """Map application-level errors to backoff without logging response bodies."""
    code = reply.get("code")
    if code in (None, 0, "0"):
        return
    text = str(reply.get("msg", "")).lower()
    if str(code) == "429" or any(word in text for word in ("too many requests", "限流", "限频")):
        code = 429
    elif str(code) == "503" or any(word in text for word in ("busy", "繁忙", "队列已满")):
        code = 503
    raise ServiceError(message, code)


@lru_cache(maxsize=2)
def _tls(paddle):
    ctx = ssl.create_default_context()
    if paddle:
        # The existing Paddle certificate chain lacks an AKI. Keep CA and hostname checks.
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return ctx


async def _chunks(body):
    while chunk := await asyncio.to_thread(body.read, 256 * 1024):
        yield chunk


def _check(response):
    if response.is_success:
        return
    code = response.status_code
    seconds = None
    retry = response.headers.get("Retry-After")
    if retry:
        try:
            seconds = int(retry)
        except ValueError:
            try:
                seconds = parsedate_to_datetime(retry).timestamp() - time.time()
            except (TypeError, ValueError, OverflowError, OSError):
                pass
    raise ServiceError(f"HTTP {code}", code, seconds)


class Provider:
    """One PDF and one provider. No request body or credentials cross a process boundary."""
    retry_safe = True
    routes = None

    def __init__(self, session, cfg, log):
        self.session = session
        self.job = session.job
        self.pdf = self.job["pdf"]
        self.channel = self.job["ocr_provider"]
        self.cfg = cfg
        self.meta = cfg.get(self.channel + "_api") or {}
        self.retry_timeout = int(self.meta.get("queue_timeout", self.meta.get("timeout", 7200)))
        self.dest = session.dd / "raw" / (self.channel + "_api")
        self.log = log
        self.client = None
        self.sent = time.time()

    async def request(self, method, url, timeout, **kwargs):
        response = await asyncio.wait_for(
            self.client.request(method, url, timeout=timeout, **kwargs), timeout=timeout)
        _check(response)
        return response.json()

    async def multipart(self, url, fields, file_field, boundary, timeout, **headers):
        boundary, body, size = await asyncio.to_thread(io._multipart_file, self.pdf, fields, file_field, boundary)
        with body:
            headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
            headers["Content-Length"] = str(size)
            return await self.request("POST", url, timeout, headers=headers, content=_chunks(body))

    async def download(self, url):
        # Reconnect only to a read-only result URL. No repeat upload or inference.
        for attempt in range(3):
            try:
                with tempfile.TemporaryFile() as output:
                    async with self.client.stream("GET", url, follow_redirects=True,
                                                  timeout=self.download_timeout) as response:
                        _check(response)
                        async for chunk in response.aiter_bytes(256 * 1024):
                            await asyncio.to_thread(output.write, chunk)
                    return await asyncio.to_thread(self.save, output)
            except (httpx.TransportError, ServiceError) as exc:
                if attempt == 2 or (isinstance(exc, ServiceError) and exc.code not in (408, 429, 500, 502, 503, 504)):
                    raise
                await asyncio.sleep(max(4, getattr(exc, "retry_after", None) or 0))

    def save(self, output):
        if self.session.pdf != signature(self.pdf):
            raise ServiceError("取数期间原稿已变更")
        output.seek(0)
        self.dest.parent.mkdir(parents=True, exist_ok=True)
        staging = tempfile.TemporaryDirectory(dir=self.dest.parent)
        try:
            target = Path(staging.name) / self.dest.name
            self.convert(output.read(), str(target))
            if not pipeline._channel_cache_ready(str(target), self.channel, self.job["n_pages"]):
                raise ServiceError("结果不完整，保留原缓存")
            old = Path(staging.name) / "previous"
            if self.dest.exists():
                self.dest.rename(old)
            try:
                target.rename(self.dest)
            except BaseException:
                if old.exists() and not self.dest.exists():
                    old.rename(self.dest)
                raise
        finally:
            try:
                staging.cleanup()
            except OSError as exc:
                # Windows may still have a handle on the staging directory.
                # This must neither mask conversion errors nor invalidate a committed result.
                self.log(f"[警告] {self.channel} 临时目录未清理 · {type(exc).__name__}")

    def record(self, status):
        self.session.stage = "acquire"
        model = self.model if self.channel == "paddle" else ""
        self.session.record(self.channel, model, max(0, time.time() - self.sent), status, {}, self.job["n_pages"])

    def recheck(self):
        if signature(self.pdf) != self.session.pdf:
            raise ServiceError("排队期间原稿已变更")
        return pipeline._cached_channel_dir(str(self.session.dd), self.channel, self.job["n_pages"])


class Polling(Provider):
    """A service that returns a durable job ID and exposes an idempotent status URL."""
    def __init__(self, session, cfg, log):
        super().__init__(session, cfg, log)
        self._tokens = ocr_credentials.routes(self.channel, self.meta)
        self.routes = tuple(self._tokens)
        self.base = (self.meta.get("base") or self.default_base).rstrip("/")
        self.queue_timeout = int(self.meta.get("queue_timeout", 7200))
        self.run_timeout = int(self.meta.get("run_timeout", 300))
        self.model = io.paddle_model(self.meta) if self.channel == "paddle" else self.meta.get("model")
        self.receipt = None
        saved = session.book.pending_remote(session.doc, self.channel)
        if saved:
            self._restore(*saved)

    def _stamp(self, model):
        options = {k: self.meta.get(k) for k in ("model", "model_version", "language", "is_ocr",
                                                "enable_formula", "enable_table")}
        options["model"] = model
        return hashlib.sha256(json.dumps([self.session.pdf, self.base, options], sort_keys=True).encode()).hexdigest()

    def _bound_stamp(self, stamp, route):
        # The receipt follows its credential even when the slot number changes.
        proof = hashlib.sha256((stamp + "\0" + self._tokens[route]).encode()).hexdigest()
        return stamp + "." + proof

    def bind(self, route):
        self.route = route
        self.auth = {"Authorization": "Bearer " + self._tokens[route]}
        self.key = (self.session.doc, self.channel, self._bound_stamp(self._stamp(self.model), route))

    def _restore(self, stamp, job_id, sent):
        old_key = (self.session.doc, self.channel, stamp)
        if not 0 <= time.time() - sent < self.queue_timeout:
            self.session.book.forget_remote(*old_key)
            return
        signature, sep, _ = stamp.partition(".")
        model = self.model
        if signature != self._stamp(model):
            # Finish 1.6 requests admitted before the default changed, including
            # the old implicit model. Never label an old result as 1.8.
            if (self.channel != "paddle" or model != io.PADDLE_MODEL or
                    signature not in {self._stamp("PaddleOCR-VL-1.6"), self._stamp(None)}):
                return
            model = "PaddleOCR-VL-1.6"
        # Before dual-lane dispatch the original token was always used.
        if sep:
            route = next((k for k in self.routes if stamp == self._bound_stamp(signature, k)), None)
        else:
            route = self.channel
        if route not in self._tokens:
            raise ServiceError("已提交任务的原令牌不在当前配置中，保留任务号，未重复上传")
        self.model = model
        self.bind(route)
        self.key = old_key
        self.receipt = job_id, sent

    async def remember(self, job_id):
        if not isinstance(job_id, str) or not job_id:
            raise ServiceError("未获得云端任务编号")
        self.receipt = (job_id, self.sent)
        await asyncio.to_thread(self.session.book.remember_remote, *self.key, *self.receipt)

    async def forget(self):
        await asyncio.to_thread(self.session.book.forget_remote, *self.key)
        self.receipt = None

    async def wait(self):
        job_id, self.sent = self.receipt
        deadline = time.monotonic() + self.queue_timeout - max(0, time.time() - self.sent)
        run_spent = 0
        waiting_file = None
        interval = self.interval
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                await self.forget()
                raise TimeoutError("等待云端结果超时")
            await asyncio.sleep(min(left, interval))
            if not await slots.query_turn(self.route, deadline):
                continue
            left = deadline - time.monotonic()
            if left <= 0:
                continue
            try:
                state, url = await self.poll(quote(job_id, safe=""), min(self.poll_timeout, left))
            except (httpx.TransportError, TimeoutError, ServiceError) as exc:
                code = getattr(exc, "code", None)
                if isinstance(exc, ServiceError) and code not in (408, 429, 500, 502, 503, 504):
                    if code in (404, 410):
                        await self.forget()
                    raise
                if code in (429, 503):
                    slots.defer_queries(self.route, getattr(exc, "retry_after", None))
                interval = max(min(self.poll_timeout, interval * 1.5), getattr(exc, "retry_after", None) or 0)
                continue
            slots.query_success(self.route)
            await self.tracker.update(state)
            if state == "done":
                if not url:
                    raise ServiceError("缺少结果地址")
                return url
            if state == "failed":
                await self.forget()
                raise ServiceError("云端解析失败")
            if state == "running":
                interval = self.interval
                run_spent += self.interval
                if run_spent > self.run_timeout:
                    raise TimeoutError("云端解析超时")
            else:
                # Long provider queues need fewer polls. Return to the original
                # cadence once the service starts processing this document.
                interval = min(self.interval * 5, interval * 1.25)
            if state == "waiting-file":
                waiting_file = waiting_file or time.monotonic()
                if time.monotonic() - waiting_file > 180:
                    await self.forget()
                    raise ServiceError("云端未检测到上传文件")
            else:
                waiting_file = None


class MinerU(Polling):
    default_base = "https://mineru.net"
    interval, poll_timeout, download_timeout = 6, 60, 600

    async def submit(self):
        payload = io.mineru_payload(self.pdf, self.meta, self.log, self.job.get("language"))
        reply = await self.request("POST", self.base + "/api/v4/file-urls/batch", 120,
                                   headers=self.auth, json=payload)
        self.retry_safe = not (reply.get("data") or {}).get("batch_id")
        _rejection(reply, "申请上传地址失败")
        data = reply["data"]
        self.retry_safe = False
        with open(self.pdf, "rb") as body:
            # Preserve the signed path/query and supply Content-Length without Content-Type.
            request = httpx.Request("PUT", data["file_urls"][0], content=_chunks(body),
                                    headers={"Content-Length": str(os.fstat(body.fileno()).st_size)},
                                    extensions={"timeout": httpx.Timeout(600).as_dict()})
            response = await asyncio.wait_for(self.client.send(request), timeout=600)
            _check(response)
        await self.remember(data["batch_id"])

    async def poll(self, job, timeout):
        reply = await self.request("GET", self.base + "/api/v4/extract-results/batch/" + job, timeout,
                                   headers=self.auth)
        _rejection(reply, "状态查询失败")
        result = ((reply.get("data") or {}).get("extract_result") or [{}])[0]
        return result.get("state"), result.get("full_zip_url")

    def convert(self, raw, target):
        io.save_mineru_result(raw, target, self.cfg, self.log)


class Paddle(Polling):
    default_base = "https://paddleocr.aistudio-app.com"
    interval, poll_timeout, download_timeout = 5, 30, 180

    async def submit(self):
        fields = [("model", self.model),
                  ("optionalPayload", json.dumps({"useDocOrientationClassify": False,
                                                  "useDocUnwarping": False, "useChartRecognition": False}))]
        reply = await self.multipart(self.base + "/api/v2/ocr/jobs", fields, "file", "----kciapi1", 120, **self.auth)
        self.retry_safe = not (reply.get("data") or {}).get("jobId")
        _rejection(reply, "提交失败")
        await self.remember(reply["data"]["jobId"])

    async def poll(self, job, timeout):
        reply = await self.request("GET", self.base + "/api/v2/ocr/jobs/" + job, timeout, headers=self.auth)
        _rejection(reply, "状态查询失败")
        result = reply["data"]
        return result.get("state"), (result.get("resultUrl") or {}).get("jsonUrl")

    def convert(self, raw, target):
        io.save_paddle_result(raw, target, self.log, model=self.model)


class Dots(Provider):
    receipt = None
    inference_pending = False

    async def submit(self):
        self.base = (self.meta.get("base") or dots.OFFICIAL).rstrip("/")
        self.timeout = int(self.meta.get("timeout", 1800))
        self.download_timeout = min(self.timeout, 300)
        self.session_hash = "kci" + uuid.uuid4().hex
        self.operation = "获取配置"
        config = await self.request("GET", self.base + "/config", min(self.timeout, 60))
        self.prefix = dots.api_prefix(config)
        self.root = self.base + self.prefix
        self.deps, self.preview, self.ids, self.data = dots._plan(config, self.meta, self.base, self.log)
        limit = config.get("max_file_size")
        if isinstance(limit, (int, float)) and limit > 0 and os.path.getsize(self.pdf) > limit:
            raise ServiceError("文件超过实例大小限制")
        # Upload is independent of the prompt. The prompt still precedes the modern preview.
        self.operation = "上传文件"
        upload = await self.multipart(self.root + "/upload", [], "files", "----" + self.session_hash, self.timeout)
        self.data[self.ids[2]] = dots.file_input(upload, self.pdf)

    async def events(self, event_id, name):
        url = self.root + "/queue/data?session_hash=" + self.session_hash
        for attempt in range(3):
            try:
                async with self.client.stream("GET", url, timeout=self.timeout) as response:
                    _check(response)
                    async for line in response.aiter_lines():
                        if name == dots.RUN and "process_starts" in line and line.startswith("data:"):
                            try:
                                event = json.loads(line[5:])
                            except ValueError:
                                continue
                            if (isinstance(event, dict) and event.get("event_id") == event_id
                                    and event.get("msg") == "process_starts"):
                                await self.tracker.update("running")
                                continue
                        try:
                            result = dots.event_result(line.encode(), event_id, name)
                        except RuntimeError as exc:
                            if "queue_full" in str(exc):
                                self.inference_pending = False
                                slots.defer(self.channel, 5)
                                raise ServiceError("云端队列已满", 503) from None
                            if "执行失败" in str(exc):
                                self.inference_pending = False
                            raise
                        if result is not None:
                            return result
            except httpx.TransportError:
                if attempt == 2:
                    raise
            if attempt < 2:
                await asyncio.sleep(1)
        raise ServiceError("结果流已断开")

    async def call(self, name):
        self.operation = {dots.RUN: "提交解析", dots.PROMPT: "设置提示词"}.get(name, "生成预览")
        index, dep = self.deps[name]
        args = dict(fn_index=index, session_hash=self.session_hash, data=[self.data[i] for i in dep["inputs"]])
        queued = dep.get("queue") is not False
        route = "/queue/join" if queued else "/run/" + name
        reply = await self.request("POST", self.root + route, min(60, self.timeout) if queued else self.timeout,
                                   json=args)
        if not queued:
            return dots._result(reply, name)
        if not isinstance(reply, dict) or not reply.get("event_id"):
            raise ServiceError("未获得排队编号")
        if name == dots.RUN:
            self.operation = "等待解析"
            self.inference_pending = True
            await self.tracker.update("pending")
        return await asyncio.wait_for(self.events(reply["event_id"], name), timeout=self.timeout)

    async def wait(self):
        order = (dots.PROMPT, self.preview) if self.preview == dots.PREVIEW else (self.preview, dots.PROMPT)
        for name in order:
            dots.apply_update(self.deps, self.ids, self.data, name, await self.call(name))
        result = await self.call(dots.RUN)
        self.inference_pending = False
        await self.tracker.update("done")
        self.operation = "下载结果"
        return dots._zip_url(result, self.base, self.prefix)

    def convert(self, raw, target):
        io.save_dots_result(raw, target, self.cfg, self.log)


def recover_prefetch(roots):
    """Account for pre-upgrade receipts locally. Never upload or poll at startup."""
    cfg = io.load_cfg()
    receipts = []
    now = time.time()
    for root in set(roots):
        book = Book(root)
        for doc, channels in book.receipt_times().items():
            folder = book.root / doc
            for channel, sent in channels.items():
                if channel not in ("mineru", "paddle"):
                    continue
                expires = sent + int((cfg.get(channel + "_api") or {}).get("queue_timeout", 7200))
                if not sent <= now < expires:
                    continue
                cache = folder / "raw" / (channel + "_api")
                if cache.is_dir():
                    pages = len(list((folder / "pages").glob("page_*.jpg")))
                    if pipeline._channel_cache_ready(str(cache), channel, pages):
                        # Older builds sometimes left a receipt after the result was saved.
                        result = (next(cache.rglob("*_content_list_v2.json"), None)
                                  if channel == "mineru" else cache / "page_0.json")
                        if result and result.is_file() and result.stat().st_mtime >= sent:
                            continue
                receipts.append((slots.receipt_key(root, doc, channel, sent), channel, expires))
    slots.recover_prefetch(receipts)


def prepare(job, out_root, log):
    channel = job["ocr_provider"]
    session = Session(out_root, job)
    if session.pdf != job["pdf_stamp"]:
        raise ServiceError("排队期间原稿已变更")
    if pipeline._cached_channel_dir(str(session.dd), channel, job["n_pages"]):
        return "API缓存"
    cfg = io.load_cfg()
    meta = cfg.get(channel + "_api") or {}
    if not meta.get("enabled", True) or (channel != "dots" and not ocr_credentials.routes(channel, meta)):
        return None
    provider = {"mineru": MinerU, "paddle": Paddle, "dots": Dots}[channel]
    return provider(session, cfg, log)


async def fetch(job, out_root, log, *, cancelled, start, phase, backlog):
    """Refresh queued claims after an edit, never resubmit a started request."""
    channel = job["ocr_provider"]
    while not cancelled():
        revision = ocr_credentials.revision(channel)

        def withdrawn():
            return cancelled() or ocr_credentials.revision(channel) != revision

        source = await _fetch_once(job, out_root, log, cancelled=withdrawn,
                                   start=start, phase=phase, backlog=backlog)
        if source is not None or ocr_credentials.revision(channel) == revision:
            return source


async def _fetch_once(job, out_root, log, *, cancelled, start, phase, backlog):
    """Bound the lead before a server start, independently of the upload lease."""
    channel = job["ocr_provider"]
    if cancelled():
        return None
    provider = await asyncio.to_thread(prepare, job, out_root, log)
    if not isinstance(provider, Provider):
        return provider
    if job.get("lookup_only") and not provider.receipt:
        return NEEDS_UPLOAD
    ctx = await asyncio.to_thread(_tls, channel == "paddle")
    status = None
    submitted = False
    route = channel
    tracker = None
    try:
        async with httpx.AsyncClient(verify=ctx, limits=httpx.Limits(max_connections=None)) as client:
            provider.client = client
            if provider.receipt:
                if cancelled() or not start():
                    return None
                route = provider.route
                sent = provider.receipt[1]
                tracker = provider.tracker = await asyncio.to_thread(
                    slots.CloudJob, route, phase, key=slots.receipt_key(out_root, job["doc"], channel, sent),
                    expires=sent + provider.queue_timeout)
                log("[OCR 并发] %s 继续查询已提交任务" % route)
            else:
                async with slots.submission(channel, job["n_pages"], log, cancelled,
                                            routes=provider.routes) as lease:
                    if await asyncio.to_thread(provider.recheck):
                        return "API缓存"
                    if cancelled() or not start():
                        return None
                    route = lease["route"]
                    if isinstance(provider, Polling):
                        provider.bind(route)
                    provider.sent = time.time()
                    try:
                        await provider.submit()
                        lease.update(status="ok", backlog=backlog())
                    except ServiceError as exc:
                        if exc.code in (429, 500, 502, 503, 504):
                            slots.defer(route, exc.retry_after)
                        if exc.code == 429 and provider.retry_safe and not provider.receipt:
                            raise slots.Rejected(provider.retry_timeout) from None
                        raise
                    finally:
                        # The service may have accepted the job just before a local
                        # receipt write failed. It still counts against the budget.
                        if provider.receipt or lease["status"] == "ok":
                            tracker = provider.tracker = slots.CloudJob(
                                route, phase, key=slots.receipt_key(out_root, job["doc"], channel, provider.sent),
                                expires=provider.sent + provider.queue_timeout if isinstance(provider, Polling)
                                else time.time() + provider.retry_timeout, lease=lease)
            submitted = True
            phase({"queued": "cloud_queue", "running": "processing",
                   "done": "download"}.get(tracker.state, "cloud"))
            url = await provider.wait()
            await tracker.update("done")
            phase("download")
            await provider.download(url)
            if isinstance(provider, Polling):
                await provider.forget()
            status = "ok"
            return "API新获取"
    except slots.Cancelled:
        return None
    except slots.Rejected:
        status = "limit"
        raise
    except Exception as exc:
        status = error_kind(exc)
        if submitted:
            await slots.remote_feedback(route, status, log)
            if isinstance(provider, Dots) and status in ("limit", "busy"):
                slots.defer(route, getattr(exc, "retry_after", None))
        # Raw exceptions can contain signed URLs or credentials.
        detail = str(exc) if isinstance(exc, ServiceError) else type(exc).__name__
        if isinstance(provider, Dots) and getattr(provider, "operation", None):
            detail = provider.operation + " · " + detail
        raise ServiceError(detail, getattr(exc, "code", None)) from None
    finally:
        # Preserve an unconfirmed receipt across interruptions. A resumed lookup
        # reuses its place and never waits for a free upload ticket.
        if tracker and not provider.receipt and not getattr(provider, "inference_pending", False):
            await asyncio.to_thread(tracker.close)
        if status is not None:
            await asyncio.to_thread(provider.record, status)
