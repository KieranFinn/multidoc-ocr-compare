"""Desktop OCR admission by provider, shared by the document subprocesses."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import sqlite3
import threading
import time

import crossproc
from workbench_jobs import error_kind

CHANNELS = ("mineru", "dots", "paddle")
START = 3
MAX_DOCUMENTS = 32
STEPS = (1, 2, 3, 4, 6, 8, 12, 16, 24, MAX_DOCUMENTS)


def ceiling(channel):
    raw = os.getenv("KCI_" + channel.upper() + "_PARALLEL") or os.getenv("KCI_API_PARALLEL") or MAX_DOCUMENTS
    try:
        return min(MAX_DOCUMENTS, max(1, int(raw)))
    except ValueError:
        return 3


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
            elif not slow:
                self.good += 1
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
                if not waiting:
                    self.good = 0
                return ""
            self.limit = min(maximum, next(step for step in STEPS if step > self.limit))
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
    if not row or now - row[-1] > 1800 or now < row[-1]:
        return State(min(START, maximum))
    return State(min(row[0], maximum), *row[1:])


def _save(db, channel, state):
    db.execute("INSERT OR REPLACE INTO limits VALUES (?,?,?,?,?,?,?)",
               (channel, state.limit, state.baseline, state.slow, state.good, state.until, state.updated))


def _enqueue(db, channel):
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS limits(
            channel TEXT PRIMARY KEY, slots INTEGER, baseline REAL, slow INTEGER,
            good INTEGER, until_ts REAL, updated REAL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS queue(
            id INTEGER PRIMARY KEY AUTOINCREMENT, channel TEXT, active INTEGER, pulse REAL)""")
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


@contextmanager
def slot(channel, pages, log):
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
                time.sleep(.5)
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
            change = ""
            try:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    db.execute("DELETE FROM queue WHERE id=?", (ticket,))
                    if result["status"] != "skipped":
                        now = time.time()
                        state = _state(db, channel, now)
                        before = state.limit
                        waiting = db.execute(
                            "SELECT 1 FROM queue WHERE channel=? AND active=0 AND pulse>? LIMIT 1",
                            (channel, now - 120)).fetchone() is not None
                        reason = state.observe(ceiling(channel), duration, pages, result["status"], now,
                                               waiting=waiting)
                        _save(db, channel, state)
                        if before != state.limit:
                            change = "[OCR 并发] %s %s %d → %d" % (channel, reason, before, state.limit)
            except sqlite3.Error as exc:
                log("[OCR 并发] 无法更新名额，租约将自动过期 %s" % exc)
            if change:
                log(change)


def run(channel, pages, log, send):
    with slot(channel, pages, log) as result:
        value = send()
        if value is not None:
            result["status"] = "ok"
        return value


def document_limit():
    """Keep two spare documents for the busiest provider. Idle queues stay small."""
    if not _path().exists():
        return START + 2
    try:
        with closing(sqlite3.connect(_path().as_uri() + "?mode=ro", uri=True, timeout=.02)) as db:
            now = time.time()
            active = db.execute("SELECT DISTINCT channel FROM queue WHERE pulse>?", (now - 120,))
            peak = max((_state(db, channel, now).limit for channel, in active), default=START)
            return min(MAX_DOCUMENTS, max(START, peak) + 2)
    except sqlite3.Error:
        return START + 2


def summary():
    """Read-only, nonblocking GUI status. No scheduler database until the first miss."""
    if not _path().exists():
        return " · ".join("%s 0/%d" % (k, min(START, ceiling(k))) for k in CHANNELS)
    try:
        with closing(sqlite3.connect(_path().as_uri() + "?mode=ro", uri=True, timeout=.01)) as db:
            now = time.time()
            counts = dict(db.execute("SELECT channel,count(*) FROM queue WHERE active=1 AND pulse>? GROUP BY channel",
                                     (now - 120,)))
            return " · ".join("%s %d/%d" % (k, counts.get(k, 0), _state(db, k, now).limit) for k in CHANNELS)
    except sqlite3.Error:
        return "OCR 名额读取中"
