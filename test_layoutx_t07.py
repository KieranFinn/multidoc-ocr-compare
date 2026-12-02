# -*- coding: utf-8 -*-
"""T07 回归：信号池脚本命令在干净进程中可用，且只用项目外隔离池。

覆盖 GENERALIZATION_PROMPT_V2.md 公布的 show / resolve 两条直接脚本命令、
缺失池只读查询、包方式导入。所有临时文件与锁目录都在 temp/.../kci_t07 下，
不写项目 .locks，也不碰正式信号池。doc ID 仅作测试证据。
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
SCRIPT = os.path.join(PIPE, "layoutx", "adaptation_signals.py")
TEMP_ROOT = os.path.join(tempfile.gettempdir(), "kci_t07")
CASE_ROOT = os.path.join(TEMP_ROOT, "cases")

# 子进程里先重定向 crossproc 的锁根，再以 __main__ 运行真实脚本。
RESOLVE_WRAPPER = """
import runpy, sys
pipe, lock, script, pool, doc = sys.argv[1:6]
sys.path.insert(0, pipe)
import crossproc
crossproc.LOCK_ROOT = lock
sys.argv = [script, "resolve", pool, doc]
runpy.run_path(script, run_name="__main__")
"""

PKG_PROBE = """
import os, sys
sys.path.insert(0, sys.argv[1])
import crossproc
crossproc.LOCK_ROOT = sys.argv[2]
from layoutx import adaptation_signals as a
assert a.profile.__name__ == "layoutx.profile", a.profile.__name__
assert a._load(os.path.join(sys.argv[2], "never.json")) == {"schema_version": 1, "records": []}
p = os.path.join(sys.argv[2], "never.json")
assert a.resolve(p, ["t07-doc-1"])["action"] == "noop"
assert a.sync(p, "t07-doc-1", None)["action"] == "noop"
assert not os.path.exists(p), "只读查询不得创建信号池"
print("PKG_OK")
"""


def _env():
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _cli(*args):
    """文档公布的直接脚本命令，干净进程，cwd 为项目根。"""
    cmd = [sys.executable, "-B", "-X", "utf8", SCRIPT] + [str(a) for a in args]
    return subprocess.run(cmd, cwd=PIPE, env=_env(), capture_output=True,
                          text=True, encoding="utf-8")


def _record(doc, field="title", kind="missing_title"):
    return {
        "doc": doc,
        "status": "open",
        "signals": [{"kind": kind, "field": field, "reason": "T07 测试证据"}],
        "group_key": {"primary_field": field, "primary_kind": kind},
    }


class SignalPoolScriptT07(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.makedirs(CASE_ROOT, exist_ok=True)
        cls.case = tempfile.mkdtemp(prefix="case_", dir=CASE_ROOT)
        cls.pool = os.path.join(cls.case, "pool.json")
        cls.locks = os.path.join(cls.case, "locks")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.case, ignore_errors=True)

    def setUp(self):
        self.docs = ["t07-doc-1", "t07-doc-2", "t07-doc-3"]
        self.state = {"schema_version": 1,
                      "records": [_record(d) for d in self.docs]}
        with open(self.pool, "w", encoding="utf-8") as fh:
            json.dump(self.state, fh, ensure_ascii=False, indent=2)

    def test_show_direct_script_clean_process(self):
        with open(self.pool, "rb") as fh:
            before = fh.read()
        mtime = os.stat(self.pool).st_mtime_ns
        done = _cli("show", self.pool)
        self.assertEqual(done.returncode, 0, done.stderr)
        state = json.loads(done.stdout)
        self.assertEqual(state["schema_version"], 1)
        self.assertEqual([x["doc"] for x in state["records"]], self.docs)
        with open(self.pool, "rb") as fh:
            self.assertEqual(fh.read(), before)
        self.assertEqual(os.stat(self.pool).st_mtime_ns, mtime)
        self.assertFalse([n for n in os.listdir(self.case) if n.endswith(".tmp")])

    def test_show_missing_pool_is_read_only(self):
        missing = os.path.join(self.case, "missing.json")
        done = _cli("show", missing)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"schema_version": 1, "records": []})
        self.assertFalse(os.path.exists(missing))

    def test_resolve_only_targets_named_doc_with_temp_locks(self):
        cmd = [sys.executable, "-B", "-X", "utf8", "-c", RESOLVE_WRAPPER,
               PIPE, self.locks, SCRIPT, self.pool, "t07-doc-2"]
        done = subprocess.run(cmd, cwd=PIPE, env=_env(), capture_output=True,
                              text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual(result["action"], "resolved")
        self.assertEqual(result["removed"], 1)
        self.assertEqual(result["summary"]["open_records"], 2)
        with open(self.pool, encoding="utf-8") as fh:
            left = json.load(fh)["records"]
        self.assertEqual([x["doc"] for x in left], ["t07-doc-1", "t07-doc-3"])
        lock_name = "layout_adaptation_" + hashlib.sha1(
            os.path.abspath(self.pool).encode("utf-8")).hexdigest()[:16]
        self.assertFalse(os.path.exists(os.path.join(PIPE, ".locks", lock_name)))
        self.assertTrue(os.path.isdir(self.locks))
        self.assertFalse([n for n in os.listdir(self.locks) if n.startswith("slot_")])

    def test_package_import_and_readonly_queries(self):
        cmd = [sys.executable, "-B", "-X", "utf8", "-c", PKG_PROBE, PIPE, self.locks]
        done = subprocess.run(cmd, cwd=PIPE, env=_env(), capture_output=True,
                              text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), "PKG_OK")


if __name__ == "__main__":
    unittest.main(verbosity=2)
