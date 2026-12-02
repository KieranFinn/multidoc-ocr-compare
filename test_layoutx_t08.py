# -*- coding: utf-8 -*-
"""T08 回归：Windows 下大小写别名/相对绝对拼写共用同一个信号池互斥身份。

所有临时池与锁目录都在 temp/.../kci_t08 下，不写项目 .locks，也不碰正式信号池。
doc ID 仅作测试证据；并发证据用两个独立进程分别经大小写别名写入同一个隔离池。
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

PIPE = os.path.dirname(os.path.abspath(__file__))
if PIPE not in sys.path:
    sys.path.insert(0, PIPE)

import crossproc
from layoutx import adaptation_signals as A

TEMP_ROOT = os.path.join(tempfile.gettempdir(), "kci_t08")
CASE_ROOT = os.path.join(TEMP_ROOT, "cases")

# 子进程：先重定向锁根，再经不同大小写别名写同一个隔离池。
# 回调刻意 sleep 拉长持锁窗口，放大旧实现（锁身份不同）的丢记录竞争窗口。
WRITER = """
import json, os, sys, time
pipe, locks, pool, doc = sys.argv[1:5]
sys.path.insert(0, pipe)
import crossproc
crossproc.LOCK_ROOT = locks
from layoutx import adaptation_signals as a

def update(state):
    time.sleep(0.35)
    state.setdefault("records", []).append({
        "doc": doc,
        "status": "open",
        "signals": [{"kind": "missing_title", "field": "title", "reason": "T08 测试证据"}],
        "group_key": {"primary_field": "title", "primary_kind": "missing_title"},
    })
    return "upsert", {"doc": doc}

print(json.dumps(a._mutate(pool, update), ensure_ascii=False))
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
        "signals": [{"kind": kind, "field": field, "reason": "T08 测试证据"}],
        "group_key": {"primary_field": field, "primary_kind": kind},
    }


class CaptureSlots(A.Slots):
    """记录 _mutate 实际使用的锁名，同时保留真实锁行为。"""
    seen = []

    def __init__(self, name, **kw):
        CaptureSlots.seen.append(name)
        super().__init__(name, **kw)


class SignalPoolLockIdentityT08(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(CASE_ROOT, exist_ok=True)

    def setUp(self):
        self.case = tempfile.mkdtemp(prefix="case_", dir=CASE_ROOT)
        self.pool = os.path.join(self.case, "pool.json")
        self.alias = os.path.join(self.case, "POOL.json")
        self.locks = os.path.join(self.case, "locks")
        with open(self.pool, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 1, "records": []}, fh, ensure_ascii=False, indent=2)
        self._saved_locks = crossproc.LOCK_ROOT
        crossproc.LOCK_ROOT = self.locks
        self._saved_slots = A.Slots
        A.Slots = CaptureSlots
        CaptureSlots.seen = []
        self.addCleanup(self._restore)

    def _restore(self):
        A.Slots = self._saved_slots
        crossproc.LOCK_ROOT = self._saved_locks
        shutil.rmtree(self.case, ignore_errors=True)

    def _noop(self, p):
        A._mutate(p, lambda state: ("noop", None))
        return CaptureSlots.seen[-1]

    def test_samefile_and_case_alias_share_lock_identity(self):
        self.assertTrue(os.path.samefile(self.pool, self.alias))
        lower = self._noop(self.pool)
        upper = self._noop(self.alias)
        self.assertEqual(lower, upper, (lower, upper))
        self.assertTrue(os.path.isdir(self.locks))
        self.assertFalse([n for n in os.listdir(self.locks) if n.startswith("slot_")])

    def test_relative_and_absolute_spelling_share_lock_identity(self):
        before = os.getcwd()
        try:
            os.chdir(self.case)
            relative = self._noop("pool.json")
        finally:
            os.chdir(before)
        absolute = self._noop(self.pool)
        # 相对写法 normcase(realpath) 后应与绝对写法一致
        self.assertEqual(relative, absolute, (relative, absolute))

    def test_different_directories_same_filename_stay_isolated(self):
        other = os.path.join(self.case, "other")
        os.makedirs(other, exist_ok=True)
        other_pool = os.path.join(other, "pool.json")
        with open(other_pool, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 1, "records": []}, fh, ensure_ascii=False, indent=2)
        first = self._noop(self.pool)
        second = self._noop(other_pool)
        self.assertNotEqual(first, second, (first, second))
        # 隔离池互不污染
        A.sync(other_pool, "t08-other", _record("t08-other"))
        with open(self.pool, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["records"], [])
        with open(other_pool, encoding="utf-8") as fh:
            self.assertEqual([x["doc"] for x in json.load(fh)["records"]], ["t08-other"])

    def test_sync_and_resolve_via_alias_target_same_pool(self):
        rec = _record("t08-doc-1")
        result = A.sync(self.alias, "t08-doc-1", rec)
        self.assertEqual(result["action"], "upsert")
        with open(self.pool, encoding="utf-8") as fh:
            state = json.load(fh)
        self.assertEqual([x["doc"] for x in state["records"]], ["t08-doc-1"])
        self.assertEqual(state["summary"]["open_records"], 1)
        done = A.resolve(self.alias, ["t08-doc-1"])
        self.assertEqual(done["action"], "resolved")
        with open(self.pool, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["records"], [])

    def test_two_processes_via_aliases_keep_both_records(self):
        cmds = [
            [sys.executable, "-B", "-X", "utf8", "-c", WRITER,
             PIPE, self.locks, self.pool, "t08-doc-a"],
            [sys.executable, "-B", "-X", "utf8", "-c", WRITER,
             PIPE, self.locks, self.alias, "t08-doc-b"],
        ]
        procs = [subprocess.Popen(c, cwd=PIPE, env=_env(), stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE) for c in cmds]
        outputs = []
        for proc in procs:
            out, err = proc.communicate()
            outputs.append((proc.returncode, out.decode("utf-8", "replace"),
                            err.decode("utf-8", "replace")))
        for code, out, err in outputs:
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["action"], "upsert")
        with open(self.pool, encoding="utf-8") as fh:
            state = json.load(fh)
        self.assertEqual(sorted(x["doc"] for x in state["records"]),
                         ["t08-doc-a", "t08-doc-b"])
        self.assertEqual(state["summary"]["open_records"], 2)
        self.assertEqual(len(state["groups"]), 1)
        self.assertEqual(state["groups"][0]["doc_count"], 2)
        self.assertEqual(sorted(state["groups"][0]["docs"]),
                         ["t08-doc-a", "t08-doc-b"])
        # 两个进程必须落在临时锁根下的同一个槽目录，且退出后无残留占位
        lock_dirs = [n for n in os.listdir(self.locks)
                     if os.path.isdir(os.path.join(self.locks, n))]
        self.assertEqual(len(lock_dirs), 1, lock_dirs)
        self.assertEqual(lock_dirs[0], "layout_adaptation_" + hashlib.sha1(
            os.path.normcase(os.path.realpath(self.pool)).encode("utf-8")).hexdigest()[:16])
        self.assertFalse([n for n in os.listdir(os.path.join(self.locks, lock_dirs[0]))
                          if n.startswith("slot_")])


if __name__ == "__main__":
    unittest.main(verbosity=2)
