"""No network calls, production locks or workspace data."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch
import urllib.error

import crossproc
import ocr_capacity as slots
import ocr_credentials
import pipeline
import pipeline_io
import workbench_jobs as jobs


class Scheduling(unittest.TestCase):
    def _enter(self, manager):
        """兼容 3.10：TestCase.enterContext 自 3.11 才有，CI 同时跑 3.10。"""
        value = manager.__enter__()
        self.addCleanup(manager.__exit__, None, None, None)
        return value

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self._enter(patch.object(crossproc, "LOCK_ROOT", str(self.root / "locks")))
        self._enter(patch.dict(os.environ, {"KCI_API_PARALLEL": "3"}))
        for name in slots.CHANNELS:
            os.environ.pop("KCI_" + name.upper() + "_PARALLEL", None)

    def test_quick_recovery_and_cooldown(self):
        state = slots.State(3)
        state.observe(3, 1, 2, "limit", 100)
        self.assertEqual(state.limit, 1)
        for ts in (105, 115):
            state.observe(3, 10, 5, "ok", ts)
        self.assertEqual(state.limit, 1)
        state.observe(3, 10, 5, "ok", 132)
        self.assertEqual(state.limit, 2)
        state.observe(3, 10, 5, "ok", 235)
        self.assertEqual(state.limit, 3)

    def test_admission_backoff_increases_once_per_burst_and_eases_on_success(self):
        pace = slots.Pacing()
        pace.refuse(1, 10)
        pace.refuse(1, 10)
        self.assertEqual(1, pace.spacing)
        self.assertFalse(pace.take(10))
        self.assertTrue(pace.take(11))
        self.assertFalse(pace.take(11.1))
        pace.refuse(12, None)
        self.assertEqual(2, pace.spacing)
        self.assertFalse(pace.take(13))
        self.assertTrue(pace.take(17))
        for _ in range(40):
            pace.accepted(18)
        self.assertEqual(0, pace.spacing)

    def test_page_normalization(self):
        state = slots.State(3)
        state.observe(3, 20, 5, "ok", 1)
        for ts in (50, 100, 150):
            state.observe(3, 200, 95, "ok", ts)
        self.assertEqual(state.limit, 3)
        for ts in (200, 250, 300):
            state.observe(3, 200, 5, "ok", ts)
        self.assertEqual(state.limit, 2)

    def test_auto_scales_only_with_backlog(self):
        os.environ.pop("KCI_API_PARALLEL")
        maximum = slots.ceiling("dots")
        self.assertEqual(maximum, float("inf"))
        s = slots.State(3)
        for t in range(20):
            s.observe(maximum, 15, 2, "ok", t)
        self.assertEqual(s.limit, 3)
        t = 30
        for expected in (*slots.STEPS[3:], 32, 42, 56):
            for _ in range(s.limit):
                t += 16
                s.observe(maximum, 15, 2, "ok", t, waiting=True)
            self.assertEqual(s.limit, expected)
        s.observe(maximum, 1, 2, "limit", t + 40)
        self.assertEqual(s.limit, 28)

    def test_explicit_deployment_quota_can_exceed_32(self):
        os.environ["KCI_DOTS_PARALLEL"] = "47"
        self.assertEqual(slots.ceiling("dots"), 47)
        self.assertEqual(slots.ceiling("mineru"), 3)
        state = slots.State(42)
        for i in range(120):
            state.observe(slots.ceiling("dots"), 15, 2, "ok", i, waiting=True)
        self.assertEqual(state.limit, 47)
        with slots.slot("dots", 10, lambda _: None):
            db = slots._connect()
            self.addCleanup(db.close)
            with db:
                slots._save(db, "dots", slots.State(47, updated=time.time()))
            self.assertIn("dots 1/47", slots.summary())
        self.assertIn("dots 0/47", slots.summary())

    def test_cancelled_lease_does_not_send_or_change_feedback(self):
        with self.assertRaises(slots.Cancelled):
            with slots.slot("mineru", 5, self.fail, cancelled=lambda: True):
                self.fail("issued a cancelled request")
        db = slots._connect()
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT count(*) FROM queue").fetchone(), (0,))
        self.assertEqual(db.execute("SELECT count(*) FROM limits").fetchone(), (0,))

    def test_live_leases_prevent_a_false_idle_reset(self):
        os.environ.pop("KCI_API_PARALLEL")
        slots._path().parent.mkdir(parents=True, exist_ok=True)
        db = slots._connect()
        self.addCleanup(db.close)
        tickets = [slots._enqueue(db, "mineru") for _ in range(4)]
        with db:
            slots._save(db, "mineru", slots.State(4, updated=time.time()))
        for ticket in tickets:
            self.assertTrue(slots._claim(db, "mineru", ticket))
        with db:
            db.execute("UPDATE limits SET updated=updated-2000")
        self.assertIn("mineru 4/4", slots.summary())
        with db:
            db.execute("UPDATE queue SET pulse=pulse-130")
        self.assertIn("mineru 0/3", slots.summary())

    def test_restart_releases_only_own_uploads_and_waiters(self):
        upload = slots._register("mineru")
        self.assertTrue(slots._admit("mineru", upload))
        slots._register("paddle")
        db = slots._connect()
        self.addCleanup(db.close)
        other = slots._enqueue(db, "mineru")
        self.assertTrue(slots._claim(db, "mineru", other))
        self.assertEqual(slots.release_for_restart(), 2)
        self.assertEqual(slots.release_for_restart(), 0)
        self.assertEqual(list(db.execute("SELECT id,active FROM queue")), [(other, 1)])

    def test_restart_cleanup_runs_before_immediate_exit(self):
        import gui
        order = []
        with (patch.object(gui.QTimer, "singleShot", side_effect=lambda _, callback: callback()),
              patch.object(slots, "release_for_restart", side_effect=lambda: order.append("release")),
              patch.object(gui.os, "_exit", side_effect=lambda _: order.append("exit"))):
            gui.App._exit_after_restart(None)
        self.assertEqual(order, ["release", "exit"])

    def test_brief_queue_gaps_do_not_erase_evidence_of_backlog(self):
        s = slots.State(3)
        for t in range(5):
            s.observe(8, 10, 5, "ok", 100 + t, waiting=t % 2 == 0)
            self.assertEqual(s.limit, 4 if t == 4 else 3)
        s.observe(8, 1, 5, "limit", 130, waiting=True)
        self.assertEqual((s.limit, s.good), (2, 0))
        s = slots.State(3)
        for status in ("ok", "ok", "error", "ok"):
            s.observe(8, 10, 5, status, 200, waiting=True)
        self.assertEqual((s.limit, s.good), (3, 1))

    def test_provider_isolation_and_fifo(self):
        def fail():
            raise urllib.error.HTTPError("https://example.invalid", 429, "limit", {}, None)
        with self.assertRaises(urllib.error.HTTPError):
            slots.run("paddle", 2, lambda _: None, fail)
        self.assertEqual(slots.summary(), "mineru 0/3 · dots 0/3 · paddle 0/1")
        db = slots._connect()
        self.addCleanup(db.close)
        first, second = (slots._enqueue(db, "paddle") for _ in range(2))
        self.assertFalse(slots._claim(db, "paddle", second))
        self.assertTrue(slots._claim(db, "paddle", first))
        self.assertFalse(slots._claim(db, "paddle", second))
        for channel in ("dots", "mineru"):
            ids = [slots._enqueue(db, channel) for _ in range(4)]
            self.assertEqual([slots._claim(db, channel, i) for i in ids], [True, True, True, False])
        self.assertEqual(slots.summary(), "mineru 3/3 · dots 3/3 · paddle 1/1")
        # A crashed worker's lease is not permanent.
        with db:
            db.execute("UPDATE queue SET pulse=? WHERE id=?", (time.time() - 130, first))
        self.assertTrue(slots._claim(db, "paddle", second))

    def test_empty_and_custom_ceiling(self):
        os.environ["KCI_DOTS_PARALLEL"] = "6"
        self.assertEqual(slots.ceiling("dots"), 6)
        self.assertIn("dots 0/3", slots.summary())
        self.assertFalse(slots._path().exists())
        self.assertIsNone(slots.run("dots", 20, lambda _: None, lambda: None))
        self.assertIn("dots 0/3", slots.summary())

    def test_pooled_capacity_balances_two_simultaneous_uploads_and_respects_total(self):
        lanes = ("mineru", "mineru:B")
        tickets = [slots._register("mineru") for _ in range(4)]
        self.addCleanup(slots.release_for_restart)
        self.assertIsNone(slots._admit_lane("mineru", tickets[1], lanes))
        admitted = [slots._admit_lane("mineru", t, lanes) for t in tickets]
        self.assertEqual(admitted, ["mineru", "mineru:B", "mineru", None])
        self.assertIn("mineru 3/3", slots.summary({"mineru": lanes}))
        self.assertEqual(slots.release_for_restart(), 4)
        os.environ.pop("KCI_API_PARALLEL")
        tickets = [slots._register("mineru") for _ in range(7)]
        admitted = [slots._admit_lane("mineru", t, lanes) for t in tickets]
        self.assertEqual(admitted.count("mineru"), 3)
        self.assertEqual(admitted.count("mineru:B"), 3)
        self.assertIsNone(admitted[-1])
        slots._release(tickets[0], admitted[0], 1, {"status":"limit"}, 1, lambda msg: None)
        detail = slots.summary({"mineru": lanes}, detail=True)
        self.assertIn("mineru 5/4", detail)
        self.assertEqual(slots.release_for_restart(), 6)

    def test_duplicate_and_empty_credentials_do_not_create_concurrency(self):
        self.assertEqual(ocr_credentials.routes("paddle", {"token": " same ", "token_2":"same"}),
                         {"paddle": "same"})
        self.assertEqual(ocr_credentials.routes("paddle", {"token": "", "token_2": "different"}),
                         {"paddle:B": "different"})
        self.assertFalse(ocr_credentials.routes("paddle", {"token":" ", "token_2":""}))

    def test_numbered_credentials_are_sparse_ordered_and_unbounded_by_alphabet(self):
        meta = {"token_27": "twenty-seven", "token_10": "ten", "token_3": " third ",
                "token_4": "third", "token_12": "", "token_1": "bad", "token_03": "bad",
                "token_not_a_number": "bad", "token_2": "second", "token": ""}
        self.assertEqual(list(ocr_credentials.routes("mineru", meta).items()),
                         [("mineru:B", "second"), ("mineru:C", "third"), ("mineru:J", "ten"),
                          ("mineru:AA", "twenty-seven")])
        self.assertEqual(ocr_credentials.first_token("mineru", meta), "second")
        self.assertEqual(ocr_credentials.label(703), "AAA")
        for lane in ("mineru:A", "mineru:", "mineru:1", "mineru:B:C", "paddle:B", "mineru:bad"):
            self.assertFalse(ocr_credentials.valid_lane("mineru", lane))
        self.assertTrue(ocr_credentials.valid_lane("mineru", "mineru:AA"))

    def test_round_robin_does_not_starve_later_lanes_and_skips_throttled_ones(self):
        lanes = ("paddle", "paddle:B", "paddle:C", "paddle:D")
        self.addCleanup(slots.release_for_restart)
        def send():
            ticket = slots._register("paddle")
            lane = slots._admit_lane("paddle", ticket, lanes)
            slots._release(ticket, lane, 1, {"status": "ok"}, .1, self.fail)
            return lane
        self.assertEqual(tuple(send() for _ in range(8)), lanes * 2)
        slots.defer("paddle:B", 60)
        self.assertEqual([send() for _ in range(3)], ["paddle", "paddle:C", "paddle:D"])

    def test_many_credentials_share_provider_prefetch_even_after_removal(self):
        os.environ.pop("KCI_API_PARALLEL")
        self.addCleanup(slots.release_for_restart)
        lanes = tuple(ocr_credentials.routes("mineru", {
            ocr_credentials.token_key(i): f"example-{i}" for i in range(1, 31)}))
        old = slots.CloudJob("mineru:AA", lambda _: None)
        self.addCleanup(old.close)
        old.observe("pending")
        present = tuple(k for k in lanes if k != "mineru:AA")
        tickets = [slots._register("mineru") for _ in range(9)]
        self.assertEqual([slots._admit_lane("mineru", t, present) for t in tickets[:7]], list(lanes[:7]))
        self.assertIsNone(slots._admit_lane("mineru", tickets[7], present))
        old.observe("running")
        self.assertEqual(slots._admit_lane("mineru", tickets[7], present), "mineru:H")
        self.assertIsNone(slots._admit_lane("mineru", tickets[8], present))
        detail = slots.summary({"mineru": present}, detail=True)
        self.assertIn("mineru_H 1/3", detail)
        self.assertIn("mineru_AB 0/3", detail)
        self.assertEqual(slots.release_for_restart(), 9)
        self.assertEqual(slots.cloud_state("mineru:AA"), (0,0,1))

    def test_local_edits_preserve_other_slots_and_environment_overrides(self):
        import json
        import webapp
        base, local = self.root / "channels.json", self.root / "channels.local.json"
        base.write_text('{"mineru_api":{"token":"","timeout":900}}', encoding="utf-8")
        local.write_text('{"mineru_api":{"token":"legacy","token_2":"prior"},"other":{"k":1}}', encoding="utf-8")
        with (patch.object(pipeline, "LOCAL_CFG", str(local)),
              patch.object(pipeline_io, "CFG_FP", str(base)),
              patch.object(webapp, "CFG_FP", str(base)),
              patch.dict(os.environ, {"MINERU_API_TOKEN_3":"env-third", "MINERU_API_TOKEN_27":"env-extra"})):
            webapp._save_cfg({"mineru_api": {"token_3": "new-third", "token_11": "eleven"}})
            stored = json.loads(local.read_text("utf8"))
            self.assertEqual(stored["mineru_api"]["token"], "legacy")
            self.assertNotIn("env-third", str(stored))
            self.assertNotIn("env-extra", str(stored))
            if os.name == "nt":
                self.assertTrue(stored["mineru_api"]["token_3"].startswith("dpapi:"))
                self.assertNotIn("new-third", str(stored))
            self.assertEqual(pipeline_io.load_cfg()["mineru_api"]["token_3"], "env-third")
            self.assertEqual(pipeline_io.load_cfg()["mineru_api"]["token_27"], "env-extra")
            self.assertEqual(pipeline_io.load_cfg(use_env=False)["mineru_api"]["token_3"], "new-third")
            webapp._save_cfg({"mineru_api": {"token": "new-first", "token_2": None}})
            current = json.loads(local.read_text("utf8"))
            self.assertEqual(current["other"], {"k":1})
            self.assertNotIn("token_2", current["mineru_api"])
            self.assertEqual(current["mineru_api"]["token_11"], stored["mineru_api"]["token_11"])
            if os.name == "nt":
                self.assertNotIn("new-first", str(current))
            loaded = pipeline_io.load_cfg(use_env=False)["mineru_api"]
            self.assertEqual(ocr_credentials.routes("mineru", loaded),
                             {"mineru":"new-first", "mineru:C":"new-third", "mineru:K":"eleven"})
            self.assertNotIn("token_3", pipeline_io.load_cfg(str(base))["mineru_api"])

    def test_browser_manages_shared_slots_without_disclosing_tokens_or_erasing_blank_fields(self):
        import io
        import json
        import webapp
        base, local = self.root / "channels.json", self.root / "channels.local.json"
        base.write_text('{"mineru_api":{"token":"original-value","timeout":900}}', encoding="utf-8")
        local.write_text('{"mineru_api":{"token_3":"third-value","timeout":330}}', encoding="utf-8")
        req = MagicMock(path="/api/config")

        def request(updates=None):
            if updates is None:
                webapp.H.do_GET(req)
            else:
                body = json.dumps(updates).encode()
                req.rfile = io.BytesIO(body)
                req.headers = {"Content-Length": str(len(body))}
                webapp.H.do_POST(req)
            status, data, _ = req._send.call_args.args
            self.assertEqual(status, 200)
            for secret in ("original-value", "third-value", "new-entry", "env-only", "dpapi:"):
                self.assertNotIn(secret, data)
            return json.loads(data)

        with (patch.object(pipeline, "LOCAL_CFG", str(local)), patch.object(webapp, "CFG_FP", str(base)),
              patch.object(pipeline_io, "CFG_FP", str(base)),
              patch.dict(os.environ, {"MINERU_API_TOKEN_4": "env-only"}, clear=True)):
            section = request()["mineru_api"]
            self.assertEqual(section["timeout"], 330)
            self.assertEqual(section["_token_slots"], [
                dict(number=1, saved=True, env=False), dict(number=3, saved=True, env=False),
                dict(number=4, saved=False, env=True)])
            self.assertNotIn("token", section)
            request({"mineru_api": {"token": " ", "token_3": "", "timeout": "120"}})
            self.assertEqual(pipeline_io.load_cfg(use_env=False)["mineru_api"],
                             dict(token="original-value", token_3="third-value", timeout=120))
            reply = request({"mineru_api": {"token": None, "token_27": "new-entry"}})
            self.assertEqual([s["number"] for s in reply["cfg"]["mineru_api"]["_token_slots"]], [3, 4, 27])
            self.assertEqual(ocr_credentials.routes("mineru", pipeline_io.load_cfg()["mineru_api"]),
                             {"mineru:C": "third-value", "mineru:D": "env-only", "mineru:AA": "new-entry"})
            self.assertNotIn("env-only", local.read_text("utf-8"))
            self.assertEqual(request(), reply["cfg"])

    def test_unreadable_local_configuration_is_not_replaced_or_broadcast(self):
        import json
        import webapp
        local = self.root / "channels.local.json"
        local.write_bytes(b'{"mineru_api":{')
        revision = ocr_credentials.revision("mineru")
        with patch.object(pipeline, "LOCAL_CFG", str(local)), self.assertRaises(json.JSONDecodeError):
            webapp._save_cfg({"mineru_api": {"token_3": "new-entry"}})
        self.assertEqual(ocr_credentials.revision("mineru"), revision)
        self.assertEqual(local.read_bytes(), b'{"mineru_api":{')

    def test_waiting_budget_includes_both_lanes_but_not_running_or_completed(self):
        phases = []
        lanes = ("paddle", "paddle:B")
        self.addCleanup(slots.release_for_restart)
        waiting = []
        for i in range(8):
            cloud = slots.CloudJob(lanes[i % 2], phases.append)
            waiting.append(cloud)
            self.addCleanup(cloud.close)
            if i % 2:
                cloud.observe("pending")
        self.assertEqual(slots.cloud_state("paddle"), (4, 0, 0))
        self.assertEqual(slots.cloud_state("paddle:B"), (0, 4, 0))
        first = slots._register("paddle")
        self.assertIsNone(slots._admit_lane("paddle", first, lanes))
        waiting[-1].observe("running")
        self.assertEqual(slots._admit_lane("paddle", first, lanes), "paddle:B")
        self.assertEqual(phases[-1], "processing")
        second = slots._register("paddle")
        for status in ("running", "pending", "converting", "done"):
            waiting[-1].observe(status)
            self.assertIsNone(slots._admit_lane("paddle", second, lanes))
        self.assertEqual(slots.cloud_state("paddle:B"), (0, 3, 0))
        waiting[0].observe("converting")
        self.assertEqual(slots._admit_lane("paddle", second, lanes), "paddle")
        self.assertEqual(slots.cloud_state("paddle"), (3, 0, 1))
        third = slots._register("paddle")
        self.assertIsNone(slots._admit_lane("paddle", third, lanes))
        waiting[2].observe("done")
        self.assertEqual(slots._admit_lane("paddle", third, lanes), "paddle")
        for cloud in waiting:
            cloud.close()
            cloud.close()
        self.assertEqual(slots.cloud_count("paddle"), 0)
        self.assertEqual(slots.cloud_count("paddle:B"), 0)

    def test_aggregate_guard_counts_legacy_backlog_and_prevents_double_counting_handoff(self):
        self.addCleanup(slots.release_for_restart)
        for _ in range(23):
            old = slots.CloudJob("mineru", self.fail)
            self.addCleanup(old.close)
        ticket = slots._register("dots")
        self.assertEqual(slots._admit_lane("dots", ticket, ()), "dots")
        paddle = slots._register("paddle")
        self.assertIsNone(slots._admit_lane("paddle", paddle, ("paddle",)))
        result = dict(status="ok")
        cloud = slots.CloudJob("dots", lambda _: None, lease=result)
        self.addCleanup(cloud.close)
        slots._release(ticket, "dots", 1, result, .2, self.fail)
        self.assertEqual(slots.cloud_snapshot()["dots"], {"unconfirmed": 1})
        cloud.observe("pending")
        self.assertIsNone(slots._admit_lane("paddle", paddle, ("paddle",)))
        cloud.observe("failed")
        self.assertEqual(slots._admit_lane("paddle", paddle, ("paddle",)), "paddle")

    def test_receipts_are_idempotent_across_restarts_and_never_recharge_a_start(self):
        sent = time.time()
        key = slots.receipt_key(self.root, "paper", "mineru", sent)
        rows = [(key, "mineru", sent + 60), ("expired", "mineru", sent - 1)]
        slots.recover_prefetch(rows)
        slots.recover_prefetch(rows)
        self.assertEqual(slots.cloud_state("mineru"), (1, 0, 0))
        original = slots.CloudJob("mineru:B", lambda _: None, key=key)
        original.observe("running")
        slots.recover_prefetch(rows)
        restored = slots.CloudJob("mineru:B", self.fail, key=key)
        self.addCleanup(restored.close)
        restored.observe("pending")
        self.assertEqual(slots.cloud_state("mineru"), (0, 0, 0))
        self.assertEqual(slots.cloud_state("mineru:B"), (0, 0, 1))

    def test_secondary_key_saved_locally_and_env_precedence(self):
        import webapp
        import json
        base, local = self.root / "channels.json", self.root / "channels.local.json"
        base.write_text('{"paddle_api":{"model":"PaddleOCR-VL-1.8"}}', encoding="utf-8")
        with (patch.object(pipeline, "LOCAL_CFG", str(local)),
              patch.object(pipeline_io, "CFG_FP", str(base)),
              patch.object(webapp, "CFG_FP", str(base)),
              patch.dict(os.environ, {"PADDLE_API_TOKEN":"a-env", "PADDLE_API_TOKEN_2":"b-env"})):
            webapp._save_cfg({"paddle_api": {"token_2":"local-example"}})
            stored = json.loads(local.read_text("utf-8"))["paddle_api"]
            self.assertNotIn("token", stored)
            if os.name=="nt":
                self.assertTrue(stored["token_2"].startswith("dpapi:"))
                self.assertNotIn("local-example", stored["token_2"])
            self.assertEqual(pipeline_io.load_cfg()["paddle_api"]["token_2"],"b-env")
            self.assertEqual(pipeline_io.load_cfg(use_env=False)["paddle_api"]["token_2"],"local-example")
            self.assertNotIn("token_2",pipeline_io.load_cfg(str(base))["paddle_api"])
            webapp._save_cfg({"paddle_api": {"token_2":""}})
            self.assertFalse(pipeline_io.load_cfg(use_env=False)["paddle_api"]["token_2"])

    def test_explicit_runner_keeps_manual_parallelism_on_busy(self):
        import gui
        messages = []

        def child(job, log, out_root):
            log("[OCR 并发] paddle 服务繁忙 3 → 2")
            return dict(ok=False, results={}, feedback=[("acquire/paddle/", 2, "busy")])

        with (patch.object(gui.threading.Thread, "start"),
              patch.object(gui.stages, "run_one_child", side_effect=child) as run,
              patch.object(gui, "append_history")):
            runner = gui.Runner(messages.append, parallel=48, out_root=str(self.root))
            runner._run_one("paper", "paper.pdf", ["acquire"], (), "test")
            self.assertEqual(run.call_args.args[0]["ocr_scheduling"], "independent")
            self.assertEqual(runner.parallel, 48)
            self.assertTrue(any("paddle 服务繁忙" in msg for msg in messages))
            runner.submit("paper", "paper.pdf", ("acquire",))
            self.assertIn("手动并发 48 篇", runner.status())

    def test_workbench_dispatch(self):
        out = self.root / "out"
        pdf = self.root / "sample.pdf"
        pdf.write_bytes(b"test")
        job = dict(doc="sample", pdf=str(pdf), workbench=True, ocr_scheduling="per_channel")
        with jobs.scope(out, job) as session:
            session.stage = "acquire"
            with (patch.object(pipeline, "scan_inbox", return_value={}),
                  patch.object(pipeline, "try_auto", return_value={}),
                  patch.object(pipeline, "CFG", {"mineru_api": {"enabled": True}}),
                  patch.object(pipeline, "fetch_mineru_api", return_value="a"),
                  patch.object(pipeline, "fetch_dots_api", return_value="b"),
                  patch.object(pipeline, "fetch_paddle_api", side_effect=TimeoutError) as paddle,
                  patch.object(crossproc, "Slots", side_effect=AssertionError("legacy slot"))):
                got, _ = pipeline.fetch_channels("sample", str(pdf), str(out), {}, echo=lambda _: None, n_pages=6)
            self.assertEqual(got, {"mineru": "a", "dots": "b"})
            self.assertEqual(paddle.call_count, 1)
            self.assertEqual(len(session.feedback), 3)
            self.assertEqual(slots.summary(), "mineru 0/3 · dots 0/3 · paddle 0/2")

    def test_paddle_poll_errors_respect_deadline_and_release_slot(self):
        pdf = self.root / "sample.pdf"
        pdf.write_bytes(b"test")
        config = {"paddle_api": {"token": "dummy", "queue_timeout": 12,
                                 "base": "https://example.invalid"}}
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"code":0,"data":{"jobId":"sample"}}'
        clock = [100.]

        def wait(seconds):
            clock[0] += seconds
            self.assertLessEqual(clock[0], 112)

        with (patch.object(pipeline_io, "load_cfg", return_value=config),
              patch.object(pipeline_io, "log"),
              patch("time.monotonic", side_effect=lambda: clock[0]),
              patch("time.sleep", side_effect=wait),
              patch("urllib.request.urlopen", side_effect=[response, OSError(), OSError()]) as send,
              self.assertRaisesRegex(TimeoutError, "paddle 排队总超时")):
            slots.run("paddle", 1, lambda _: None,
                      lambda: pipeline_io.fetch_paddle_api(str(pdf), str(self.root / "raw")))
        self.assertEqual([call.args[0].get_method() for call in send.call_args_list], ["POST", "GET", "GET"])
        self.assertEqual(send.call_args.kwargs["timeout"], 2)
        self.assertEqual(slots.summary(), "mineru 0/3 · dots 0/3 · paddle 0/2")
