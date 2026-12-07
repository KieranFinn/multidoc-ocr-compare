import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import webapp


class JobJournalTests(unittest.TestCase):
    def _events(self, tmp):
        fp = Path(tmp, "_jobs.jsonl")
        if not fp.exists():
            return []
        return [json.loads(line) for line in fp.read_text(encoding="utf-8").splitlines() if line]

    def test_new_and_terminal_are_both_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(webapp, "OUT", tmp), mock.patch.object(webapp, "JOBS", {}):
                webapp._new_job("j1", "doc1")
                webapp.JOBS["j1"]["state"] = "done"
                webapp.journal_terminal("j1")
                events = self._events(tmp)
                self.assertEqual([e["event"] for e in events], ["new", "done"])
                self.assertEqual(events[0]["doc"], "doc1")
                self.assertEqual(events[1]["state"], "done")

    def test_unfinished_job_recovers_as_interrupted_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(webapp, "OUT", tmp), mock.patch.object(webapp, "JOBS", {}):
                webapp._new_job("j2", "doc2", rescue="mineru")
                webapp.JOBS.clear()  # 模拟进程重启
                self.assertEqual(webapp.recover_jobs(), 1)
                j = webapp.JOBS["j2"]
                self.assertEqual(j["state"], "error")
                self.assertEqual(j["stage"], "进程重启中断")
                self.assertEqual(j["rescue"], "mineru")
                self.assertIn("重启", j["err"])
                self.assertEqual(webapp.recover_jobs(), 0)

    def test_completed_job_is_not_recovered_after_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(webapp, "OUT", tmp), mock.patch.object(webapp, "JOBS", {}):
                webapp._new_job("j3", "doc3")
                webapp.JOBS["j3"]["state"] = "done"
                webapp.journal_terminal("j3")
                webapp.JOBS.clear()  # 模拟进程重启: 内存状态全丢
                self.assertEqual(webapp.recover_jobs(), 0)
                self.assertEqual(webapp.JOBS, {})


if __name__ == "__main__":
    unittest.main()
