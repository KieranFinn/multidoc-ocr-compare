"""Offline workbench tests. No production workspace, keys or paid calls."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import urllib.error

import ner_lite
import stages
import workbench_jobs as jobs
import workspaces


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"out"
        self.doc = self.root/"paper"
        self.doc.mkdir(parents=True)
        self.pdf = self.root.parent/"paper.pdf"
        self.pdf.write_bytes(b"test")
        self.job = dict(doc="paper", pdf=str(self.pdf), workbench=True, field_review=True)

    def test_capacity(self):
        c = jobs.Capacity(8)
        c.observe([("a", 1, "limit")], 1)
        self.assertEqual(c.limit, 4)
        c.observe([("a", 1, "limit")], 2)
        self.assertEqual(c.limit, 4)
        c.observe([("a", 1, "ok")]*6, 17)
        self.assertEqual(c.limit, 5)
        c.observe([("a", 10, "ok")]*3, 28)
        self.assertEqual(c.limit, 4)
        for i in range(10):
            c.observe([("a", 1, "ok")]*10, 40+i*10)
        self.assertEqual(c.limit, 8)

    def test_concurrent_first_open_and_lock_retry(self):
        barrier = threading.Barrier(8)

        def first_open(_):
            barrier.wait(timeout=5)
            jobs.Book(self.root).initialize()

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(first_open, range(8)))
        book = jobs.Book(self.root)
        with book.connect() as db:
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")

        with patch.object(book, "connect") as connect, patch.object(jobs.time, "sleep") as sleep:
            sql = connect.return_value.__enter__.return_value
            sql.execute.side_effect = [sqlite3.OperationalError("database is locked"), Mock()]
            book.initialize()
            sleep.assert_called_once()
            sql.execute.side_effect = sqlite3.OperationalError("disk I/O error")
            with self.assertRaisesRegex(sqlite3.OperationalError, "disk I/O"):
                book.initialize()
            sleep.assert_called_once()

    def test_completed_ocr_excludes_past_attempts_and_other_jobs(self):
        book = jobs.Book(self.root)
        self.assertEqual(book.completed_ocr({"a": 10}), set())
        self.assertFalse(book.path.exists())
        book.initialize()
        with book.connect() as db:
            db.executemany("INSERT INTO requests(doc,ts,stage,channel,status) VALUES (?,?,?,?,?)", [
                ("a", 9, "acquire", "mineru", "ok"),
                ("a", 10, "acquire", "dots", "ok"),
                ("a", 11, "acquire", "dots", "ok"),
                ("a", 12, "acquire", "paddle", "timeout"),
                ("a", 13, "ner", "mineru", "ok"),
                ("b", 14, "acquire", "paddle", "ok"),
                ("c", 15, "acquire", "dots", "ok"),
            ])
        self.assertEqual(book.completed_ocr({"a": 10, "b": 12}), {("a", "dots"), ("b", "paddle")})

    def test_transport_retry_cost_and_permanent(self):
        with jobs.scope(self.root, self.job) as s, patch("time.sleep"), patch("urllib.request.urlopen") as send:
            s.stage = "ner"
            response = Mock()
            response.read.return_value = json.dumps(dict(usage=dict(prompt_tokens=100, completion_tokens=50),
                choices=[{"message":{"content":"ok"}}])).encode()
            send.return_value.__enter__.return_value = response
            send.side_effect = [TimeoutError(), send.return_value]
            channel = dict(api_key="private", endpoint="http://example.invalid", model="m", label="provider")
            self.assertEqual(ner_lite._post(channel, "private"), "ok")
            self.assertEqual(send.call_count, 2)
            self.assertEqual(s.book.costs()[0][9], 2)
            s.book.rates({("provider","m"):(10,20), ("dots",""):(.1,None)})
            row = s.book.costs()[0]
            self.assertEqual(row[3:7], (2,100,50,150))
            self.assertAlmostEqual(row[8], .002)
            self.assertEqual(row[9], 1)
            s.stage = "acquire"
            s.request("dots", "", lambda _: "ok", pages=5)
            self.assertEqual(s.book.costs()[0][8], .5)
            s.request("paddle","",lambda _: None, pages=5)
            self.assertEqual(len(s.book.costs()), 2)
            interrupted = Mock(side_effect=TimeoutError)
            with self.assertRaises(TimeoutError):
                s.request("dots","",interrupted)
            interrupted.assert_called_once()
            denied = Mock(side_effect=urllib.error.HTTPError("url",401,"auth",{},None))
            with self.assertRaises(urllib.error.HTTPError):
                s.request("dots","",denied)
            denied.assert_called_once()
            with s.book.connect() as db:
                self.assertNotIn("private", str(db.execute("SELECT * FROM requests").fetchall()))
        self.assertIsNone(jobs.current.get())

    def test_resume_and_force(self):
        pages = self.doc/"pages"
        pages.mkdir()
        target = pages/"test"
        def render(ctx):
            target.write_text("ok")
        with patch.dict(stages.RUNNERS, {"render":Mock(side_effect=render)}) as runners:
            for force, n in [(False,1),(False,1),(True,2),(False,2)]:
                with jobs.scope(self.root, dict(self.job, force=force)):
                    result = stages.run("paper", ["render"], str(self.pdf), str(self.root))
                    self.assertTrue(result["ok"])
                    self.assertEqual(runners["render"].call_count,n)
            target.unlink()
            self.assertEqual(jobs.Session(self.root,self.job).plan(["render"]), ["render"])

    def test_review_independent_of_ner(self):
        audit = Path(workspaces.layout_mirror(str(self.root)))/"paper"/"metadata_audit.json"
        for f in (self.doc/"unified"/"a", self.doc/"merged"/"a", self.doc/"metadata.json",audit):
            f.parent.mkdir(exist_ok=True,parents=True)
            f.write_text("{}")
        sid = "layoutx_live"
        s = jobs.Session(self.root, self.job)
        s.mark(sid, {"log_details":{"fieldgate":{"status":"received"}}})
        self.assertEqual(s.plan(["ner",sid,"viewer"]), ["ner","viewer"])
        (self.doc/"metadata.json").write_text('{"entities":[1]}')
        self.assertEqual(s.plan([sid]), [])
        self.assertEqual(jobs.Session(self.root,dict(self.job,field_review=False)).plan([sid]),[sid])
        s.mark(sid, {"log_details":{"fieldgate":{"status":"unavailable"}}})
        self.assertEqual(s.plan([sid]),[sid])
