"""Desktop-only checkpoints, request telemetry and adaptive scheduling."""
from contextlib import contextmanager, closing
from contextvars import ContextVar
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import time

current = ContextVar("workbench_job", default=None)


class Capacity:
    """The user limit bounds document workers, never individual provider slots."""
    def __init__(self, limit):
        self.ceiling = self.limit = limit
        self.baseline = {}
        self.good = self.slow = 0
        self.cooldown = 0

    def observe(self, observations, now):
        reason = ""
        for service, seconds, status in observations:
            if status in ("limit", "timeout", "busy"):
                reason = {"limit": "接口限流", "timeout": "超时", "busy": "服务繁忙"}[status]
                break
            if status != "ok" or seconds <= 0:
                continue
            avg = self.baseline.setdefault(service, seconds)
            if seconds > max(2 * avg, avg + 3):
                self.slow += 1
                self.good = 0
                if self.slow >= 3:
                    reason = "响应变慢"
                    break
            else:
                self.slow = max(0, self.slow - 1)
                self.good += 1
            self.baseline[service] = .95 * avg + .05 * min(seconds, 1.5 * avg)
        if now < self.cooldown:
            return ""
        if reason:
            self.limit = max(1, self.limit // 2 if reason == "接口限流" else self.limit - max(1, self.limit // 4))
            self.cooldown = now + 15
        elif self.good >= max(5, self.limit) and self.limit < self.ceiling:
            self.limit += 1
            self.cooldown = now + 8
            reason = "响应恢复"
        else:
            return ""
        self.good = self.slow = 0
        return reason


def error_kind(exc):
    code = getattr(exc, "code", None)
    text = str(exc).lower()
    if code in (400, 401, 403, 404) or re.search(r"\b(?:400|401|403|404)\b", text):
        return "error"
    if code == 429 or re.search(r"\b429\b|too many requests|rate limit|限流", text):
        return "limit"
    if isinstance(exc, (TimeoutError, ConnectionError)) or type(exc).__name__.endswith("Timeout") or code == 408 or re.search(
            r"timed? ?out|timeout|超时|connection reset|temporarily unavailable", text):
        return "timeout"
    if code in (500, 502, 503, 504) or re.search(r"\b50[0234]\b", text):
        return "busy"
    return "error"


def signature(path):
    path = Path(path)
    def files():
        if path.is_file():
            yield path
        elif path.is_dir():
            yield from sorted(p for p in path.rglob("*") if p.is_file())
    h = hashlib.sha256()
    count = 0
    for p in files():
        st = p.stat()
        h.update(str((str(p.relative_to(path.parent)), st.st_size, st.st_mtime_ns)).encode())
        count += 1
    return h.hexdigest() if count else None


class Book:
    def __init__(self, root):
        self.root = Path(root).absolute()
        self.path = self.root / ".workbench.sqlite3"

    @contextmanager
    def connect(self):
        self.root.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            yield db

    def initialize(self):
        with self.connect() as db:
            # Switching a new database to WAL can return SQLITE_BUSY immediately
            # despite busy_timeout when several spawned workers open it together.
            deadline = time.monotonic() + 1
            for attempt in range(8):
                try:
                    db.execute("PRAGMA journal_mode=WAL").fetchone()
                    break
                except sqlite3.OperationalError as exc:
                    if ("locked" not in str(exc).lower() or attempt == 7
                            or time.monotonic() >= deadline):
                        raise
                    time.sleep(.02 * (attempt + 1))
            db.executescript("""
                CREATE TABLE IF NOT EXISTS checkpoints (
                    doc TEXT, stage TEXT, stamp TEXT, PRIMARY KEY(doc,stage));
                CREATE TABLE IF NOT EXISTS requests (
                    doc TEXT, ts REAL, stage TEXT, channel TEXT, model TEXT,
                    seconds REAL, status TEXT, input INTEGER, output INTEGER, total INTEGER, pages INTEGER);
                CREATE INDEX IF NOT EXISTS requests_ocr_success ON requests(doc,ts,channel)
                    WHERE stage='acquire' AND status='ok';
                CREATE TABLE IF NOT EXISTS rates (
                    channel TEXT, model TEXT, a REAL, b REAL, PRIMARY KEY(channel, model));
            """)

    def completed_ocr(self, starts):
        """One entry per successful document/provider in these active runs only."""
        if not starts or not self.path.is_file():
            return set()
        # Do not count cache hits, old runs, failed requests or duplicate successes.
        values = ",".join("(?,?)" for _ in starts)
        args = [x for pair in starts.items() for x in pair]
        try:
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=.02)) as db:
                return set(db.execute(f"""
                    WITH running(doc,started) AS (VALUES {values})
                    SELECT r.doc,r.channel FROM running JOIN requests r ON r.doc=running.doc
                    WHERE r.ts>=running.started AND r.stage='acquire' AND r.status='ok'""", args))
        except sqlite3.Error:
            # A busy or not-yet-initialized ledger must not stop dispatch.
            return set()

    def pending_remote(self, doc, channel):
        """Return the receipt signature and opaque job ID, never credentials or URLs."""
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS remote_ocr(
                doc TEXT, channel TEXT, stamp TEXT, job TEXT, sent REAL, PRIMARY KEY(doc,channel))""")
            return db.execute("SELECT stamp,job,sent FROM remote_ocr WHERE doc=? AND channel=?",
                              (doc, channel)).fetchone()

    def receipt_times(self, doc=None):
        """Read-only hints for the UI and queue. The HTTP layer verifies each receipt."""
        if not self.path.is_file():
            return {}
        sql = "SELECT doc,channel,sent FROM remote_ocr"
        args = ()
        if doc is not None:
            sql += " WHERE doc=?"
            args = (doc,)
        result = {}
        try:
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=.2)) as db:
                for name, channel, sent in db.execute(sql, args):
                    result.setdefault(name, {})[channel] = sent
        except sqlite3.OperationalError:
            # A workspace without any remote jobs has no remote_ocr table yet.
            return {}
        return result

    def remote_job(self, doc, channel, stamp):
        row = self.pending_remote(doc, channel)
        return row[1:] if row and row[0] == stamp else None

    def remember_remote(self, doc, channel, stamp, job, sent):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO remote_ocr VALUES (?,?,?,?,?)",
                       (doc, channel, stamp, job, sent))

    def forget_remote(self, doc, channel, stamp):
        with self.connect() as db:
            db.execute("DELETE FROM remote_ocr WHERE doc=? AND channel=? AND stamp=?", (doc, channel, stamp))

    def rates(self, values):
        self.initialize()
        with self.connect() as db:
            for (channel, model), (a, b) in values.items():
                if any(v is not None and (not math.isfinite(v) or v < 0) for v in (a, b)):
                    raise ValueError("单价须为非负数")
                db.execute("INSERT OR REPLACE INTO rates VALUES (?,?,?,?)", (channel, model, a, b))

    def costs(self):
        if not self.path.exists():
            return []
        with self.connect() as db:
            return db.execute("""
              SELECT stage,channel,model,count(*),sum(input),sum(output),sum(total),sum(pages),
                     sum(charge),count(*)-count(charge),a,b
              FROM (SELECT r.*,coalesce(p.a,legacy.a) AS a,p.b,
                 CASE WHEN stage='acquire' THEN pages*coalesce(p.a,legacy.a)
                      ELSE (input*p.a+output*p.b)/1000000.0 END AS charge
                 FROM requests r LEFT JOIN rates p USING(channel,model)
                 LEFT JOIN rates legacy ON r.stage='acquire' AND r.channel=legacy.channel
                       AND r.model<>'' AND legacy.model='' AND p.model IS NULL)
              GROUP BY stage,channel,model ORDER BY stage,channel,model
            """).fetchall()


class Session:
    def __init__(self, root, job):
        self.book = Book(root)
        self.book.initialize()
        self.doc = job["doc"]
        self.dd = self.book.root / self.doc
        self.job = job
        self.stage = ""
        self.feedback = []
        self.missing = []
        self.skipped = []
        self.pdf = signature(job["pdf"])
        self.sources = Path(__file__).parent

    def stamp(self, sid):
        import workspaces
        d = self.dd
        files = {
            "render": [d/"pages"], "acquire": [d/"raw"],
            "merge": [d/"merged", d/"merged.json", d/"pages", d/"raw"],
            "unify": [d/"unified", d/"merged"],
            "m3": [d/"unified"],
            "ner": [Path(workspaces.entity_output(str(d.parent)))/self.doc/"ner_lite.json", d/"unified"],
            "layoutx_live": [d/"metadata.json", d/"unified", d/"merged",
                             Path(workspaces.layout_mirror(str(d.parent)))/self.doc/"metadata_audit.json"],
            "viewer": [d/"viewer_compare.html", d/"merged"],
        }[sid]
        stamps = [signature(p) for p in files]
        if not self.pdf or None in stamps:
            return None
        if sid == "layoutx_live":
            # NER may update entities without changing any reviewed fields.
            try:
                metadata = json.loads(files[0].read_bytes())
                metadata.pop("entities", None)
                stamps[0] = hashlib.sha256(json.dumps(metadata, sort_keys=True).encode()).hexdigest()
            except (ValueError, AttributeError, OSError):
                return None
            gate = self.sources/"localblocks"/"fieldgate"
            stamps.append(self.job.get("field_review"))
            if self.job.get("field_review"):
                stamps.append(self.job.get("review_scope"))
            stamps.extend(signature(p) for p in (gate/"multilingual.py", self.sources/"metapy"/"document_language.py",
                                                  self.sources/"metapy"/"langid.py", self.sources/"qc.py"))
            stamps.extend(signature(self.sources/"localblocks"/p) for p in ("workbench.py", "reference_sections.py", "hanging_references.py", "reference_margins.py", "reference_numbers.py"))
            stamps.extend(signature(self.sources/"layoutx"/p) for p in ("references.py", "reference_roles.py"))
            stamps.extend(signature(gate/p) for p in (
                "model.json", "review.py", "instructions.py", "heading.py", "scan_heading.py", "apply.py", "publish.py",
                "abstract_window.py", "abstract_extract.py", "abstract_spans.py",
                "korean_window.py", "korean_extract.py", "korean_printed.py",
                "printed.py", "byline.py", "reference_check.py", "reference_options.py"
            ))
        if sid == "viewer":
            stamps.extend(signature(d/p) for p in ("metadata.json", "unified"))
        if sid in ("ner", "layoutx_live", "acquire"):
            import pipeline
            stamps.extend(signature(p) if p else None for p in (pipeline.CFG_FP, pipeline.CFG_LOCAL))
        if sid in ("ner", "layoutx_live"):
            stamps.append(signature(self.sources/"ner_lite.py"))
        return json.dumps([self.pdf, signature(self.sources/"stages.py"), *stamps])

    def plan(self, ids):
        with self.book.connect() as db:
            saved = dict(db.execute("SELECT stage,stamp FROM checkpoints WHERE doc=?", (self.doc,)))
        todo = []
        dirty = set()
        downstream = {"render": {"acquire","merge"}, "acquire": {"merge"}, "merge": {"unify"},
                      "unify": {"m3"}, "m3": {"ner","layoutx_live"}, "ner": {"viewer"},
                      "layoutx_live": {"viewer"}, "viewer": set()}
        for sid in ids:
            if not self.job.get("force") and sid not in dirty and sid in saved and saved[sid] == self.stamp(sid):
                self.skipped.append(sid)
                continue
            todo.append(sid)
            stack = [sid]
            while stack:
                item = stack.pop()
                if item not in dirty:
                    dirty.add(item)
                    stack.extend(downstream[item])
        with self.book.connect() as db:
            db.executemany("DELETE FROM checkpoints WHERE doc=? AND stage=?", [(self.doc,s) for s in dirty])
        return todo

    def mark(self, sid, ctx):
        details = ctx.get("log_details", {})
        review = details.get("fieldgate", {})
        if ((sid == "acquire" and len(details.get("ocr_sources", {})) < 3)
                or review.get("status", "local_only") not in ("received","not_required","local_only")
                or review.get("rejected")):
            self.missing.append(sid)
            return
        stamps = {sid: self.stamp(sid)}
        # Stitching writes to the same directory as normalization.
        if sid == "m3":
            with self.book.connect() as db:
                has_unify = db.execute("SELECT 1 FROM checkpoints WHERE doc=? AND stage='unify'", (self.doc,)).fetchone()
            if has_unify:
                stamps["unify"] = self.stamp("unify")
        with self.book.connect() as db:
            for stage, stamp in stamps.items():
                if stamp:
                    db.execute("INSERT OR REPLACE INTO checkpoints VALUES (?,?,?)", (self.doc,stage,stamp))

    def request(self, channel, model, send, usage=None, pages=None):
        for attempt in range(2):
            start = time.monotonic()
            counters = {}
            status = "ok"
            try:
                result = send(counters)
                if self.stage == "acquire" and result is None:
                    status = "skipped"
                if usage is not None:
                    usage.update(counters)
                return result
            except Exception as exc:
                status = error_kind(exc)
                # call_llm already retries HTTP 408 and 429 on its own.
                # OCR has submission/download retries. Never resubmit a whole PDF here.
                if (attempt or self.stage == "acquire" or status in ("error", "limit")
                        or getattr(exc,"code",None) == 408):
                    raise
            finally:
                if status != "skipped":
                    self.record(channel, model, time.monotonic()-start, status, counters, pages)
            time.sleep(3)

    def record(self, channel, model, seconds, status, counters, pages):
        self.feedback.append((self.stage + "/" + channel + "/" + model, seconds, status))
        a, b = counters.get("prompt_tokens"), counters.get("completion_tokens")
        total = counters.get("total_tokens", a+b if None not in (a,b) else None)
        try:
            with self.book.connect() as db:
                db.execute("INSERT INTO requests VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                           (self.doc,time.time(),self.stage,channel,model,seconds,status,a,b,total,
                            pages if pages and status == "ok" else None))
        except sqlite3.Error as error:
            print("[警告] 成本记录失败", error)


@contextmanager
def scope(root, job):
    session = Session(root, job) if job.get("workbench") else None
    token = current.set(session)
    try:
        yield session
    finally:
        current.reset(token)
