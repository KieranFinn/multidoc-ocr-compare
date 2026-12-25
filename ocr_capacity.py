"""Desktop OCR admission by provider, shared by the document subprocesses."""
from contextlib import asynccontextmanager, closing, contextmanager
import asyncio
from dataclasses import dataclass
import hashlib
import math
import os
from pathlib import Path
import sqlite3
import threading
import time
import uuid

import crossproc
import ocr_credentials
from workbench_jobs import error_kind

CHANNELS = ("mineru", "dots", "paddle")
# Only the lead before the service starts work is bounded. All credentials
# share the same provider allocation across all workspaces.
PREFETCH_TOTAL = 24
PREFETCH_PER_CHANNEL = 8
START = 3
STEPS = (1, 2, 3, 4, 6, 8, 12, 16, 24)


def ceiling(channel):
    """Only a user-supplied provider or deployment quota limits automatic growth."""
    channel = channel.partition(":")[0]
    raw = os.getenv("KCI_" + channel.upper() + "_PARALLEL") or os.getenv("KCI_API_PARALLEL")
    if not raw:
        return math.inf
    try:
        return max(1, int(raw))
    except ValueError:
        return math.inf


@dataclass
class State:
    limit: int
    baseline: float = 0.
    slow: int = 0
    good: int = 0
    until: float = 0.
    updated: float = 0.

    def observe(self, maximum, seconds, pages, status, now, *, waiting=False):
        self.updated = now
        self.limit = min(maximum, self.limit)
        reason = {"busy": "服务繁忙", "timeout": "超时", "limit": "接口限流"}.get(status)
        if status == "ok":
            # Fixed submission cost plus page-dependent processing time.
            unit = seconds / (5 + max(1, pages or 1))
            if not self.baseline:
                self.baseline = unit
            slow = seconds > 30 and unit > 2.5 * self.baseline
            self.baseline = .85 * self.baseline + .15 * min(unit, self.baseline * 2)
            self.slow = self.slow + 1 if slow else 0
            if self.slow >= 3:
                reason = "连续三次按页耗时偏高"
            elif slow:
                self.good = 0
            elif waiting or self.limit < START:
                self.good += 1
        else:
            self.good = 0
        if reason:
            self.good = self.slow = 0
            if now >= self.until:
                reduction = max(1, self.limit // 4)
                self.limit = max(1, self.limit // 2 if status == "limit" else self.limit - reduction)
                self.until = now + 30
            return reason
        if status == "ok" and not self.slow and self.limit < maximum and now >= self.until:
            if self.limit < START:
                if self.good < 2 and now < self.until + 60:
                    return ""
            elif not waiting or self.good < self.limit:
                # Other workers may consume the last wait ticket between
                # completions. Only count successes under pressure, but keep
                # those samples across transient gaps in the provider queue.
                return ""
            growth = next((step for step in STEPS if step > self.limit), self.limit + self.limit // 3)
            self.limit = min(maximum, growth)
            self.until = now + 15
            self.good = 0
            return "自动扩容"
        return ""


def _path():
    return Path(crossproc.LOCK_ROOT) / "ocr_capacity.sqlite3"


def _connect():
    return sqlite3.connect(_path(), timeout=10)


def _state(db, channel, now):
    row = db.execute("SELECT slots,baseline,slow,good,until_ts,updated FROM limits WHERE channel=?",
                     (channel,)).fetchone()
    maximum = ceiling(channel)
    if not row or now < row[-1]:
        return State(min(START, maximum))
    if now - row[-1] > 1800:
        # A live request can take longer than the idle reset interval.
        active = db.execute("SELECT 1 FROM queue WHERE channel=? AND active=1 AND pulse>? LIMIT 1",
                            (channel, now - 120)).fetchone()
        if not active:
            return State(min(START, maximum))
    return State(min(row[0], maximum), *row[1:])


def _save(db, channel, state):
    db.execute("INSERT OR REPLACE INTO limits VALUES (?,?,?,?,?,?,?)",
               (channel, state.limit, state.baseline, state.slow, state.good, state.until, state.updated))


def _schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS limits(
        channel TEXT PRIMARY KEY, slots INTEGER, baseline REAL, slow INTEGER,
        good INTEGER, until_ts REAL, updated REAL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS queue(
        id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT, active INTEGER, pulse REAL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS prefetch(
        item TEXT PRIMARY KEY, lane TEXT NOT NULL, state TEXT NOT NULL, expires REAL NOT NULL)""")


def _enqueue(db, channel):
    with db:
        db.execute("BEGIN IMMEDIATE")
        _schema(db)
        return db.execute("INSERT INTO queue(channel,active,pulse) VALUES (?,0,?)",
                          (channel, time.time())).lastrowid


def _rank(db, channel, ticket, now):
    # Count all active requests, including later arrivals during a reduction.
    return db.execute("""SELECT count(*) FROM queue WHERE channel=? AND pulse>?
                         AND (active=1 OR id<?)""", (channel, now - 120, ticket)).fetchone()[0]


def _claim(db, channel, ticket):
    now = time.time()
    if _rank(db, channel, ticket, now) >= _state(db, channel, now).limit:
        return False
    with db:
        db.execute("BEGIN IMMEDIATE")
        now = time.time()
        db.execute("DELETE FROM queue WHERE pulse<=?", (now - 120,))
        if _rank(db, channel, ticket, now) >= _state(db, channel, now).limit:
            return False
        if not db.execute("UPDATE queue SET active=1,pulse=? WHERE id=? AND channel=? AND active=0",
                          (now, ticket, channel)).rowcount:
            raise RuntimeError("OCR 排队名额已过期")
        return True


def _pulse(ticket, stop):
    # No fixed lifetime for a long document. Abandoned leases expire after a crash.
    while not stop.wait(25):
        try:
            with closing(_connect()) as db, db:
                if not db.execute("UPDATE queue SET pulse=? WHERE id=?", (time.time(), ticket)).rowcount:
                    return
        except sqlite3.OperationalError:
            continue


class Cancelled(Exception):
    """A queued request was withdrawn before it acquired a provider lease."""


class Rejected(Exception):
    """An explicit admission refusal. No server job was created."""
    code = 429

    def __init__(self, timeout):
        super().__init__("服务端限流，未受理")
        self.timeout = timeout


# A user-confirmed restart exits immediately, without unwinding active coroutines.
# Only tickets registered by this GUI process belong to it.
_owned = set()
_owned_lock = threading.Lock()


def release_for_restart():
    path = _path()
    with _owned_lock:
        owned = [entry for entry in _owned if entry[0] == path]
    if not owned or not path.is_file():
        return 0
    try:
        with closing(sqlite3.connect(path, timeout=.5)) as db, db:
            count = db.executemany("DELETE FROM queue WHERE id=? AND (channel=? OR channel GLOB ?)",
                                   [(ticket, channel, channel + ":*") for _, ticket, channel in owned]).rowcount
    except sqlite3.Error:
        # A busy database will reclaim the expired heartbeat as after a crash.
        return 0
    with _owned_lock:
        _owned.difference_update(owned)
    return count


@contextmanager
def slot(channel, pages, log, *, cancelled=None):
    if channel not in CHANNELS:
        raise ValueError("unknown OCR channel")
    _path().parent.mkdir(parents=True, exist_ok=True)
    with closing(_connect()) as db:
        ticket = _enqueue(db, channel)
        stop = threading.Event()
        queued = time.monotonic()
        result = {"status": "skipped"}
        start = None
        try:
            threading.Thread(target=_pulse, args=(ticket, stop), daemon=True).start()
            while not _claim(db, channel, ticket):
                if cancelled and cancelled():
                    raise Cancelled()
                time.sleep(.25)
            if cancelled and cancelled():
                raise Cancelled()
            waited = time.monotonic() - queued
            if waited > 1:
                log("[OCR 并发] %s 排队 %.1f 秒" % (channel, waited))
            start = time.monotonic()
            try:
                yield result
            except Exception as exc:
                result["status"] = error_kind(exc)
                raise
        finally:
            stop.set()
            duration = time.monotonic() - start if start is not None else 0
            _release(ticket, channel, pages, result, duration, log)


def _release(ticket, channel, pages, result, duration, log):
    change = ""
    try:
        with closing(_connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            if result["status"] != "skipped":
                state = _state(db, channel, now)
            if ticket is not None:
                db.execute("DELETE FROM queue WHERE id=?", (ticket,))
            # A single transaction switches from uploading to awaiting a start.
            # No other workspace can use the same place during this handoff.
            if "cloud" in result:
                result["cloud"].register(db)
            if result["status"] != "skipped":
                before = state.limit
                waiting = result.get("backlog") or db.execute(
                    "SELECT 1 FROM queue WHERE channel=? AND active=0 AND pulse>? LIMIT 1",
                    (channel.partition(":")[0], now - 120)).fetchone() is not None
                reason = state.observe(ceiling(channel), duration, pages, result["status"], now, waiting=waiting)
                _save(db, channel, state)
                if before != state.limit:
                    change = "[OCR 并发] %s %s %d → %d" % (channel, reason, before, state.limit)
        if ticket is not None:
            with _owned_lock:
                _owned.discard((_path(), ticket, channel.partition(":")[0]))
            if result["status"] == "ok":
                with _pace_lock:
                    pace = _pacing.get((_path(), channel))
                    if pace:
                        pace.accepted(time.monotonic())
    except sqlite3.Error as exc:
        log("[OCR 并发] 无法更新名额，租约将自动过期 %s" % exc)
    if change:
        log(change)


def _register(channel):
    _path().parent.mkdir(parents=True, exist_ok=True)
    with closing(_connect()) as db:
        ticket = _enqueue(db, channel)
    with _owned_lock:
        _owned.add((_path(), ticket, channel))
    return ticket


def _admit(channel, ticket):
    return _admit_lane(channel, ticket, (channel,)) is not None


_last_lane = {}


def _admit_lane(channel, ticket, routes):
    """Keep a single FIFO ticket until an upload lane is available.

    Lanes adapt independently. Count all provider reservations, including those
    of a removed credential whose last jobs are still in flight.
    """
    routes = routes or (channel,)
    key = (_path(), channel)
    with closing(_connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        now = time.time()
        db.execute("DELETE FROM queue WHERE pulse<=?", (now - 120,))
        first = db.execute("SELECT min(id) FROM queue WHERE channel=? AND active=0",
                           (channel,)).fetchone()[0]
        if first != ticket:
            if first is None or first > ticket:
                raise RuntimeError("OCR 排队名额已过期")
            return None
        busy = dict(db.execute("""SELECT channel,count(*) FROM queue
            WHERE active=1 GROUP BY channel"""))
        active = sum(n for k, n in busy.items() if k.partition(":")[0] == channel)
        if active >= ceiling(channel):
            return None
        db.execute("DELETE FROM prefetch WHERE expires<=?", (now,))
        pending = dict(db.execute("""SELECT lane,count(*) FROM prefetch
            WHERE state IN ('unconfirmed','queued') GROUP BY lane"""))
        waiting = sum(n for k, n in pending.items() if k.partition(":")[0] == channel)
        if (active + waiting >= PREFETCH_PER_CHANNEL
                or sum(busy.values()) + sum(pending.values()) >= PREFETCH_TOTAL):
            return None
        limits = {lane: _state(db, lane, now).limit for lane in routes}
        with _pace_lock:
            clock = time.monotonic()
            ready = []
            # Rotate the tie-breaker even for sequential starts. Merely avoiding
            # the last lane would alternate A/B forever and starve C and later.
            last = _last_lane.get(key)
            offset = routes.index(last) + 1 if last in routes else 0
            for lane in routes[offset:] + routes[:offset]:
                pace = _pacing.get((key[0], lane))
                if busy.get(lane, 0) < limits[lane] and (not pace or pace.ready(clock)):
                    ready.append(lane)
            if not ready:
                return None
            lane = min(ready, key=lambda k: (busy.get(k, 0) + pending.get(k, 0),
                                             busy.get(k, 0) / limits[k]))
            db.execute("UPDATE queue SET active=1,channel=?,pulse=? WHERE id=?", (lane, now, ticket))
            _last_lane[key] = lane
            pace = _pacing.get((key[0], lane))
            if pace:
                pace.take(clock)
            return lane


def _refresh(ticket):
    try:
        with closing(_connect()) as db, db:
            db.execute("UPDATE queue SET pulse=? WHERE id=?", (time.time(), ticket))
    except sqlite3.OperationalError:
        pass


async def _heartbeat(ticket):
    while True:
        await asyncio.sleep(25)
        await asyncio.to_thread(_refresh, ticket)


@dataclass
class Pacing:
    """Slow only submissions after a rejection. Polls and downloads continue."""
    until: float = 0.
    spacing: float = 0.
    next_send: float = 0.

    def refuse(self, now, seconds):
        # A burst of simultaneous refusals is one congestion event.
        if now >= self.until:
            self.spacing = min(60., max(1., self.spacing * 2))
        pause = seconds if seconds is not None else max(5., self.spacing * 2)
        self.until = max(self.until, now + max(1., pause))

    def ready(self, now):
        return now >= max(self.until, self.next_send)

    def take(self, now):
        if not self.ready(now):
            return False
        self.next_send = now + self.spacing
        return True

    def accepted(self, now):
        if now >= self.until:
            self.spacing *= .85
            if self.spacing < .05:
                self.spacing = 0.


_pacing = {}
_pace_lock = threading.Lock()
_query_pacing = {}


def receipt_key(root, doc, channel, sent):
    """Use the same opaque key on restart. Store no document name, job ID or token."""
    folder = os.path.normcase(os.path.realpath(root))
    return hashlib.sha256(repr((folder, doc, channel, float(sent))).encode()).hexdigest()


def recover_prefetch(receipts):
    """Import receipts from earlier versions without resetting known starts."""
    if not receipts:
        return
    _path().parent.mkdir(parents=True, exist_ok=True)
    with closing(_connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _schema(db)
        db.executemany("INSERT OR IGNORE INTO prefetch VALUES (?,?,'unconfirmed',?)", receipts)
        db.execute("DELETE FROM prefetch WHERE expires<=?", (time.time(),))


class CloudJob:
    """Hold one place until the first positive start, completion or rejection."""
    def __init__(self, lane, notify, *, key=None, expires=None, lease=None):
        self.lane, self.notify = lane, notify
        self.key = key or uuid.uuid4().hex
        self.expires = expires if expires is not None else time.time() + 7200
        self.state = "unconfirmed"
        if lease is not None:
            lease["cloud"] = self
        else:
            # Resumes bypass the upload queue even if an old backlog exceeds the budget.
            _path().parent.mkdir(parents=True, exist_ok=True)
            with closing(_connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                _schema(db)
                self.register(db)

    def register(self, db):
        db.execute("""INSERT INTO prefetch VALUES (?,?,'unconfirmed',?)
            ON CONFLICT(item) DO UPDATE SET lane=excluded.lane, expires=excluded.expires""",
                   (self.key, self.lane, self.expires))
        self.state = db.execute("SELECT state FROM prefetch WHERE item=?", (self.key,)).fetchone()[0]

    def _next(self, status):
        if self.state in ("done", "failed"):
            return self.state
        if status in ("done", "failed"):
            return status
        if self.state == "running" or status in ("running", "converting", "processing"):
            return "running"
        return "queued"

    def observe(self, status):
        state = self._next(status)
        if state == self.state:
            return
        with closing(_connect()) as db, db:
            db.execute("UPDATE prefetch SET state=? WHERE item=?", (state, self.key))
        self.state = state
        if state in ("queued", "running"):
            self.notify("cloud_queue" if state == "queued" else "processing")

    async def update(self, status):
        if self._next(status) != self.state:
            await asyncio.to_thread(self.observe, status)

    def close(self):
        with closing(_connect()) as db, db:
            db.execute("DELETE FROM prefetch WHERE item=?", (self.key,))
        self.state = "done"


def cloud_snapshot():
    """One read transaction for both halves of an upload handoff."""
    if not _path().is_file():
        return {}
    try:
        with closing(sqlite3.connect(_path().as_uri() + "?mode=ro", uri=True, timeout=.01)) as db:
            db.execute("BEGIN")
            now = time.time()
            rows = db.execute("""SELECT channel, 'upload', count(*) FROM queue
                                 WHERE active=1 AND pulse>? GROUP BY channel
                                 UNION ALL
                                 SELECT lane, state, count(*) FROM prefetch
                                 WHERE expires>? AND state IN ('unconfirmed','queued','running')
                                 GROUP BY lane,state""", (now - 120, now))
            result = {}
            for lane, state, count in rows:
                result.setdefault(lane, {})[state] = count
            return result
    except sqlite3.OperationalError:
        # Old databases have no prefetch table until the first submission.
        return None


def cloud_state(lane):
    row = (cloud_snapshot() or {}).get(lane, {})
    return tuple(row.get(k, 0) for k in ("unconfirmed", "queued", "running"))


def cloud_count(lane):
    return sum(cloud_state(lane))


def defer_queries(lane, seconds):
    with _pace_lock:
        pace = _query_pacing.setdefault((_path(), lane), Pacing())
        pace.refuse(time.monotonic(), seconds)


async def query_turn(lane, deadline):
    """Spread simultaneous resumes without holding an upload slot or a worker.

    MinerU's status API allows 1,000 queries/minute (mineru.net/doc/docs/limit/).
    Use a separate clock for queries on each credential and respect Retry-After.
    """
    key = (_path(), lane)
    interval = 60 / 1000 if lane.partition(":")[0] == "mineru" else 0.
    while True:
        with _pace_lock:
            pace = _query_pacing.setdefault(key, Pacing())
            now = time.monotonic()
            start = max(now, pace.until, pace.next_send)
            if start < deadline:
                pace.next_send = start + max(interval, pace.spacing)
        if start > now:
            await asyncio.sleep(max(0., min(deadline, start) - now))
        if time.monotonic() >= deadline:
            return False
        with _pace_lock:
            if time.monotonic() >= pace.until:
                return True


def query_success(lane):
    with _pace_lock:
        pace = _query_pacing.get((_path(), lane))
        if pace:
            pace.accepted(time.monotonic())


def defer(channel, seconds):
    with _pace_lock:
        pace = _pacing.setdefault((_path(), channel), Pacing())
        pace.refuse(time.monotonic(), seconds)


def delay(channel):
    with _pace_lock:
        pace = _pacing.get((_path(), channel))
        return max(0., max(pace.until, pace.next_send) - time.monotonic()) if pace else 0.


@asynccontextmanager
async def submission(channel, pages, log, cancelled, *, routes=None):
    """Lease an upload, never a remote queue wait, status poll or download."""
    if channel not in CHANNELS:
        raise ValueError("unknown OCR channel")
    routes = tuple(routes or ())
    if any(not ocr_credentials.valid_lane(channel, k) for k in routes):
        raise ValueError("unknown OCR lane")
    ticket = await asyncio.to_thread(_register, channel)
    pulse = asyncio.create_task(_heartbeat(ticket))
    result = {"status": "skipped", "route": channel}
    start = None
    try:
        while not cancelled():
            if any(not delay(lane) for lane in (routes or (channel,))):
                lane = await asyncio.to_thread(_admit_lane, channel, ticket, routes)
                if lane:
                    result["route"] = lane
                    break
            await asyncio.sleep(.1)
        if cancelled():
            raise Cancelled()
        start = time.monotonic()
        try:
            yield result
        except Exception as exc:
            result["status"] = error_kind(exc)
            raise
    finally:
        pulse.cancel()
        await asyncio.gather(pulse, return_exceptions=True)
        duration = time.monotonic() - start if start is not None else 0
        await asyncio.to_thread(_release, ticket, result["route"], pages, result, duration, log)


async def remote_feedback(channel, status, log):
    # An upload can succeed and be rate-limited later while checking the result.
    if status in ("limit", "busy", "timeout"):
        await asyncio.to_thread(_release, None, channel, 0, {"status": status}, 0, log)


def run(channel, pages, log, send):
    with slot(channel, pages, log) as result:
        value = send()
        if value is not None:
            result["status"] = "ok"
        return value


def summary(routes=None, *, detail=False):
    """Read-only, nonblocking GUI status. No scheduler database until the first miss."""
    def render(db=None):
        now = time.time()
        counts = {} if db is None else dict(db.execute(
            "SELECT channel,count(*) FROM queue WHERE active=1 AND pulse>? GROUP BY channel", (now - 120,)))
        parts = []
        for channel in CHANNELS:
            lanes = (routes or {}).get(channel, (channel,))
            limits = {k: _state(db, k, now).limit if db is not None else min(START, ceiling(k))
                      for k in lanes}
            used = sum(n for k, n in counts.items() if k.partition(":")[0] == channel)
            cap = min(ceiling(channel), sum(limits.values()))
            parts.append("%s %d/%d" % (channel, used, cap))
            if detail and lanes != (channel,):
                for k in lanes:
                    parts.append("%s_%s %d/%d" % (channel, ocr_credentials.lane_label(k),
                                                    counts.get(k, 0), limits[k]))
        return " · ".join(parts)

    if not _path().exists():
        return render()
    try:
        with closing(sqlite3.connect(_path().as_uri() + "?mode=ro", uri=True, timeout=.01)) as db:
            return render(db)
    except sqlite3.Error:
        return "OCR 名额读取中"
