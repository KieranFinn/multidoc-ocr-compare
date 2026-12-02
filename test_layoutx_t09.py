# -*- coding: utf-8 -*-
"""T09 回归：信号池读改写事务在存活持有者期间必须独占。

复现要点：外层 Slots 按槽文件 mtime 判活；把首持有者槽文件调旧（可控时钟）
后第二个写者会偷到槽。修复用信号池专用 OS 级排他锁覆盖整个读改写事务，
进程退出由内核回收，等待超时仍以 TimeoutError 暴露。

所有临时池、锁目录、屏障文件都在项目外 C:\\Users\\Administrator\\AppData\\Local\\Temp\\kci_t09，
不写项目 .locks，也不碰正式信号池。doc ID 仅作测试证据。
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

PIPE = os.path.dirname(os.path.abspath(__file__))
if PIPE not in sys.path:
    sys.path.insert(0, PIPE)

import crossproc
from layoutx import adaptation_signals as A

TEMP_ROOT = r"C:\Users\Administrator\AppData\Local\Temp\kci_t09"
CASE_ROOT = os.path.join(TEMP_ROOT, "cases")

# 首持有者：进入临界区后落 ready 屏障，等 release 屏障才返回并保存。
HOLDER = """
import json, os, sys, time
pipe, locks, pool, ready, release, doc = sys.argv[1:7]
sys.path.insert(0, pipe)
import crossproc
crossproc.LOCK_ROOT = locks
from layoutx import adaptation_signals as a

def update(state):
    state.setdefault("records", []).append({
        "doc": doc, "status": "open",
        "signals": [{"kind": "missing_title", "field": "title", "reason": "T09 测试证据"}],
        "group_key": {"primary_field": "title", "primary_kind": "missing_title"},
    })
    with open(ready, "w", encoding="utf-8") as fh:
        fh.write("ready")
    deadline = time.time() + 20
    while not os.path.exists(release) and time.time() < deadline:
        time.sleep(0.02)
    return "upsert", {"doc": doc}

print(json.dumps(a._mutate(pool, update), ensure_ascii=False))
"""

# 竞争者：wait 压到 1s；超时以 timeout 动作可见，便于断言没有进入临界区。
WRITER = """
import json, os, sys, time
pipe, locks, pool, doc = sys.argv[1:5]
sys.path.insert(0, pipe)
import crossproc
crossproc.LOCK_ROOT = locks
from layoutx import adaptation_signals as a

class FastSlots(a.Slots):
    def __init__(self, name, **kw):
        kw["wait"] = 1.0
        super().__init__(name, **kw)

a.Slots = FastSlots

def update(state):
    state.setdefault("records", []).append({
        "doc": doc, "status": "open",
        "signals": [{"kind": "missing_title", "field": "title", "reason": "T09 测试证据"}],
        "group_key": {"primary_field": "title", "primary_kind": "missing_title"},
    })
    return "upsert", {"doc": doc}

try:
    result = a._mutate(pool, update)
except TimeoutError as exc:
    result = {"action": "timeout", "error": str(exc)}
print(json.dumps(result, ensure_ascii=False))
"""

# 崩溃持有者：落 ready 后 os._exit，不执行释放路径；槽文件残留，OS 排他锁自动回收。
CRASH_HOLDER = """
import os, sys
pipe, locks, pool, ready, doc = sys.argv[1:6]
sys.path.insert(0, pipe)
import crossproc
crossproc.LOCK_ROOT = locks
from layoutx import adaptation_signals as a

def update(state):
    with open(ready, "w", encoding="utf-8") as fh:
        fh.write("ready")
    os._exit(0)

a._mutate(pool, update)
"""


def _env():
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _record(doc, field="title", kind="missing_title"):
    return {
        "doc": doc,
        "status": "open",
        "signals": [{"kind": kind, "field": field, "reason": "T09 测试证据"}],
        "group_key": {"primary_field": field, "primary_kind": kind},
    }


class SignalPoolExclusiveT09(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(CASE_ROOT, exist_ok=True)

    def setUp(self):
        self.case = tempfile.mkdtemp(prefix="case_", dir=CASE_ROOT)
        self.pool = os.path.join(self.case, "pool.json")
        self.locks = os.path.join(self.case, "locks")
        self._init_pool(self.pool)
        self._saved_locks = crossproc.LOCK_ROOT
        crossproc.LOCK_ROOT = self.locks
        self.addCleanup(self._restore)

    def _restore(self):
        crossproc.LOCK_ROOT = self._saved_locks
        shutil.rmtree(self.case, ignore_errors=True)

    @staticmethod
    def _init_pool(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 1, "records": []}, fh, ensure_ascii=False, indent=2)

    def _lock_dir(self):
        identity = os.path.normcase(os.path.realpath(self.pool))
        name = "layout_adaptation_" + hashlib.sha1(identity.encode("utf-8")).hexdigest()[:16]
        return os.path.join(self.locks, name)

    def _age_slot(self):
        """可控时钟：把存活持有者的槽文件 mtime 调到 ttl 之外。"""
        d = self._lock_dir()
        for fn in os.listdir(d):
            if fn.startswith("slot_"):
                fp = os.path.join(d, fn)
                old = time.time() - 3600
                os.utime(fp, (old, old))
                return fp
        raise AssertionError("未找到槽文件: %s" % d)

    @staticmethod
    def _wait_file(path, timeout=10.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if os.path.exists(path):
                return True
            time.sleep(0.02)
        return False

    @staticmethod
    def _run(cmd):
        return subprocess.run(cmd, cwd=PIPE, env=_env(), capture_output=True,
                              text=True, encoding="utf-8")

    def _holder_cmd(self, ready, release, doc):
        return [sys.executable, "-B", "-X", "utf8", "-c", HOLDER,
                PIPE, self.locks, self.pool, ready, release, doc]

    def _writer_cmd(self, doc):
        return [sys.executable, "-B", "-X", "utf8", "-c", WRITER,
                PIPE, self.locks, self.pool, doc]

    def _crash_cmd(self, ready, doc):
        return [sys.executable, "-B", "-X", "utf8", "-c", CRASH_HOLDER,
                PIPE, self.locks, self.pool, ready, doc]

    @staticmethod
    def _pool_state(path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def test_live_holder_blocks_second_and_third_writer(self):
        ready = os.path.join(self.case, "ready")
        release = os.path.join(self.case, "release")
        holder = subprocess.Popen(self._holder_cmd(ready, release, "t09-holder"),
                                  cwd=PIPE, env=_env(), stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE)
        try:
            self.assertTrue(self._wait_file(ready), "首持有者未进入临界区")
            self._age_slot()  # 存活持有者被调旧时间：旧实现会被抢占
            for doc in ("t09-second", "t09-third"):
                done = self._run(self._writer_cmd(doc))
                self.assertEqual(done.returncode, 0, done.stderr)
                result = json.loads(done.stdout)
                self.assertEqual(result["action"], "timeout",
                                 "存活持有者期间写者不得进入: %s" % result)
                self.assertIn("等待信号池写入锁超时", result["error"])
            self.assertEqual(self._pool_state(self.pool)["records"], [],
                             "超时的写者不得改动信号池")
        finally:
            with open(release, "w", encoding="utf-8") as fh:
                fh.write("go")
            out, err = holder.communicate(timeout=20)
        self.assertEqual(holder.returncode, 0, err)
        self.assertEqual(json.loads(out)["action"], "upsert")

        # 首进程正常退出后，槽与排他锁都已释放，新写者可以进入。
        after = self._run(self._writer_cmd("t09-after-exit"))
        self.assertEqual(after.returncode, 0, after.stderr)
        self.assertEqual(json.loads(after.stdout)["action"], "upsert")
        state = self._pool_state(self.pool)
        self.assertEqual(sorted(x["doc"] for x in state["records"]),
                         ["t09-after-exit", "t09-holder"])
        self.assertEqual(state["summary"]["open_records"], 2)
        self.assertEqual(len(state["groups"]), 1)
        self.assertEqual(state["groups"][0]["doc_count"], 2)
        self.assertEqual(sorted(state["groups"][0]["docs"]),
                         ["t09-after-exit", "t09-holder"])

    def test_crash_releases_guard_after_stale_slot(self):
        ready = os.path.join(self.case, "crash_ready")
        crash = subprocess.Popen(self._crash_cmd(ready, "t09-crashed"),
                                 cwd=PIPE, env=_env(), stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE)
        self.assertTrue(self._wait_file(ready), "崩溃持有者未进入临界区")
        crash.communicate(timeout=10)
        self.assertEqual(crash.returncode, 0)
        self._age_slot()  # 残留槽按 mtime 视为过期；OS 排他锁已随进程退出回收
        done = self._run(self._writer_cmd("t09-after-crash"))
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual(result["action"], "upsert", result)
        state = self._pool_state(self.pool)
        self.assertEqual([x["doc"] for x in state["records"]], ["t09-after-crash"])
        self.assertFalse([n for n in os.listdir(self._lock_dir()) if n.startswith("slot_")])

    def test_two_writers_merge_records_and_groups(self):
        procs = [subprocess.Popen(self._writer_cmd(doc), cwd=PIPE, env=_env(),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                 for doc in ("t09-merge-a", "t09-merge-b")]
        for proc in procs:
            out, err = proc.communicate(timeout=20)
            self.assertEqual(proc.returncode, 0, err)
            self.assertEqual(json.loads(out)["action"], "upsert")
        state = self._pool_state(self.pool)
        self.assertEqual(sorted(x["doc"] for x in state["records"]),
                         ["t09-merge-a", "t09-merge-b"])
        self.assertEqual(state["summary"]["open_records"], 2)
        self.assertEqual(len(state["groups"]), 1)
        self.assertEqual(state["groups"][0]["doc_count"], 2)
        self.assertEqual(sorted(state["groups"][0]["docs"]),
                         ["t09-merge-a", "t09-merge-b"])

    def test_sync_resolve_and_grouping_regression(self):
        first = A.sync(self.pool, "t09-doc-1", _record("t09-doc-1"))
        second = A.sync(self.pool, "t09-doc-1", _record("t09-doc-1"))
        self.assertEqual(first["action"], "upsert")
        self.assertEqual(second["action"], "upsert")
        state = self._pool_state(self.pool)
        self.assertEqual(len(state["records"]), 1)
        self.assertEqual(state["records"][0]["seen_count"], 2)
        auto = A.sync(self.pool, "t09-doc-1", None)
        self.assertEqual(auto["action"], "resolved")
        self.assertEqual(self._pool_state(self.pool)["records"], [])

        A.sync(self.pool, "t09-doc-2", _record("t09-doc-2"))
        explicit = A.resolve(self.pool, ["t09-doc-2"])
        self.assertEqual(explicit["action"], "resolved")
        self.assertEqual(explicit["removed"], 1)
        self.assertEqual(self._pool_state(self.pool)["records"], [])

        A.sync(self.pool, "t09-doc-3", _record("t09-doc-3"))
        A.sync(self.pool, "t09-doc-4", _record("t09-doc-4"))
        state = self._pool_state(self.pool)
        self.assertEqual(state["summary"]["open_records"], 2)
        self.assertEqual(len(state["groups"]), 1)
        self.assertEqual(state["groups"][0]["doc_count"], 2)

    def test_alias_lock_identity_still_shared(self):
        seen = []

        class Capture(A.Slots):
            def __init__(self, name, **kw):
                seen.append(name)
                super().__init__(name, **kw)

        saved = A.Slots
        A.Slots = Capture
        try:
            alias = os.path.join(self.case, "POOL.json")
            self.assertTrue(os.path.samefile(self.pool, alias))
            A._mutate(self.pool, lambda state: ("noop", None))
            A._mutate(alias, lambda state: ("noop", None))
            other = os.path.join(self.case, "other", "pool.json")
            self._init_pool(other)
            A._mutate(other, lambda state: ("noop", None))
        finally:
            A.Slots = saved
        self.assertEqual(seen[0], seen[1])
        self.assertEqual(seen[0], os.path.basename(self._lock_dir()))
        self.assertFalse(os.path.exists(os.path.join(PIPE, ".locks", seen[0])))
        self.assertNotEqual(seen[-1], seen[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
