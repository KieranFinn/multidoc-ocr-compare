import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

import stages


def flood_logs(doc, ids, *, pdf, out_root, log, field_review=None):
    if doc == "crash":
        os._exit(7)
    for line in range(6000):
        log("detail %d " % line + "x" * stages.LOG_LINE_LIMIT)
    log("[阶段] layoutx_live 警告: last-alert-" + doc)
    return {"doc": doc, "results": {}, "ok": doc == "ok",
            "error": "" if doc == "ok" else "expected failure"}


def check_spawned_workers():
    stages.run = flood_logs
    lines = []

    def slow_log(line):
        lines.append(line[:200])
        time.sleep(0.002)

    jobs = [{"doc": doc, "ids": ["layoutx_live"]} for doc in ("ok", "bad", "crash")]
    results = stages.run_batch(jobs, workers=3, log=slow_log, review=False)
    assert results["ok"]["ok"], results
    assert results["bad"]["error"] == "expected failure", results
    assert "exitcode=7" in results["crash"]["error"], results
    for doc in ("ok", "bad"):
        assert any("last-alert-" + doc in line for line in lines), lines[-10:]
        assert any(line.startswith("[%s] [日志] 子进程队列已满" % doc) for line in lines), lines[-10:]


class SpawnedLogTransportTest(unittest.TestCase):
    def test_log_burst_preserves_alerts_and_success_or_failure_results(self):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "tests.test_log_transport"],
            cwd=Path(__file__).parents[1],
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            capture_output=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(0, result.returncode, result.stderr)


if __name__ == "__mp_main__":
    stages.run = flood_logs
elif __name__ == "__main__":
    check_spawned_workers()
