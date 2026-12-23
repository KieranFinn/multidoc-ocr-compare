"""Exercise the entity-first workflow offline with a synthetic article and in-process replies."""

import io
import json
import os
import tempfile
import unittest
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import final_output
import ner_lite
import pipeline
import qc
import stages
import workspaces
from localblocks.fieldgate import Gate
from localblocks.fieldgate.review import system_prompt as review_system
from tests.fixtures.offline_ocr import make_demo


def config():
    return {"channels": [dict(label="test", endpoint="http://offline.invalid",
                              model="test-model", api_key="no-real-credentials")]}


def read(path):
    return json.loads(path.read_bytes())


class PostOrderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "out"
        self.doc = "demo_kr"
        self.article = self.out / self.doc
        self.meta = self.article / "metadata.json"
        self.audit = self.article / "metadata_audit.json"
        self.ner = Path(workspaces.entity_output(str(self.out))) / self.doc / "ner_lite.json"
        self.pdf = self.root / "uploads" / (self.doc + ".pdf")
        self.pdf.parent.mkdir()
        self.pdf.write_bytes(make_demo.pdf_bytes())
        with patch.object(make_demo, "DEMO", str(self.root)), redirect_stdout(io.StringIO()):
            make_demo.main()
        self.cfg = self.root / "channels.json"
        self.llm = config()
        self.argv = [str(self.pdf), "--channels", str(self.cfg), "--out", str(self.article)]
        for name in ("mineru", "dots", "paddle"):
            self.argv.extend(["--" + name, str(self.root / "inbox" / (self.doc + "__" + name))])
        self.events = []
        self.logs = []
        self.prompts = []
        self.review_events = ["fields"] * 4  # title, author, Korean abstract, remaining tasks
        self.network_fail = None
        self.patch(patch.dict(os.environ, {"KCI_SKIP_NER": ""}))
        self.patch(patch.object(pipeline, "log", lambda *args: self.logs.append(" ".join(map(str, args)))))
        self.patch(patch.object(ner_lite, "_LAST_CHANNEL", [None]))
        self.patch(patch.object(ner_lite, "llm_slots", side_effect=lambda: nullcontext(SimpleNamespace(waited=0))))
        self.patch(patch.object(ner_lite, "_post", self.post))
        self.patch(patch.object(qc, "_body_stats", return_value=(0, "韩文")))
        self.patch(patch("urllib.request.urlopen", side_effect=AssertionError("network forbidden")))
        self.patch(patch.object(pipeline._io, "CFG_FP", pipeline.CFG_FP))

        # Pin the base pick. Existing policy adds same-page fields above the cutoff.
        score = Gate.decide

        def choose(gate, bundle):
            self.events.append("classify")
            decisions = score(gate, bundle)
            for name, choice in decisions.items():
                choice["send"] = name == "JOURNAL"
            return decisions

        self.patch(patch.object(Gate, "decide", choose))
        sync = final_output.sync_metadata

        def record(doc, out_root):
            self.events.append("sync")
            return sync(doc, out_root)

        self.patch(patch.object(final_output, "sync_metadata", record))

    def patch(self, context):
        value = context.start()
        self.addCleanup(context.stop)
        return value

    def post(self, channel, prompt, *, system_prompt=None, direct=False, usage=None, timeout=180):
        is_review = system_prompt is not None
        if is_review:
            self.assertIn(system_prompt, (review_system(prompt), review_system(prompt, packed=True)))
        self.events.append("fields" if is_review else "ner")
        if self.network_fail == "malformed" and system_prompt is None:
            return "invalid JSON"
        if self.network_fail == self.events[-1]:
            raise TimeoutError("offline test timeout")
        if is_review:
            self.prompts.append(prompt)
            data = json.loads(prompt)
            answers = {}
            for field, task in data["tasks"].items():
                if field == "ABSTRACT" and task.get("mode") == "korean_spans_v1":
                    self.assertEqual(set(data["tasks"]), {"ABSTRACT"})
                    self.assertNotIn("current", task)
                    self.assertIsInstance(data["views"], list)
                    answers[field] = {"action": "extract", "parts": [2, 3, 4], "reason": "printed paragraphs"}
                    continue
                page = task["pages"][0]
                blocks = data["views"][str(page)]["blocks"]
                uid, _, _, readings = next(b for b in blocks if b[3] and b[2])
                proof = [{"page": page, "uid": uid, "channel": next(iter(readings)).split("+")[0]}]
                answers[field] = {"action": "keep", "evidence": proof, "reason": "confirmed"}
            return json.dumps({"ticket": data["ticket"], "answers": answers})
        return json.dumps([{"kind": "software", "name": "광학 문자 인식 엔진"}])

    def run_pipeline(self, *flags):
        self.cfg.write_text(json.dumps(dict(make_demo.channels_json(), llm=self.llm)), encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            pipeline.main(self.argv + list(flags))

    def test_automatic_order_and_deferred_entity_sync(self):
        self.article.mkdir(parents=True)
        old = b'{"entities":[{"name":"previous"}]}'
        self.meta.write_bytes(old)
        self.run_pipeline()
        self.assertEqual(self.events, ["ner", "classify", *self.review_events, "sync"])
        self.assertEqual((self.article / "_legacy_metadata" / "metadata.json").read_bytes(), old)
        meta, audit = read(self.meta), read(self.audit)
        self.assertEqual(meta["publish_id"], audit["publish_id"])
        self.assertEqual(meta["entities"], read(self.ner)["records"])
        self.assertEqual(len(meta["entities"]), 1)
        self.assertEqual(audit["fieldgate"]["log"]["JOURNAL"]["status"], "keep")
        self.assertNotIn("chain_failures", meta)
        self.assertNotIn("no-real-credentials", json.dumps([meta, audit, self.logs]))
        self.assertTrue((self.article / "viewer_compare.html").is_file())
        progress = [line for line in self.logs if line.startswith("⑥ ") and line.endswith("开始")]
        self.assertEqual(progress, ["⑥ 跨页拼接 开始", "⑥ ner_lite 开始",
                                    "⑥ 元数据 layoutx_live 开始", "⑥ 终版对照查看器 开始"])

    def test_explicit_stages_share_one_snapshot_ignoring_the_order_of_arguments(self):
        self.run_pipeline()
        self.events.clear()
        with patch.object(pipeline, "load_cfg", return_value={"llm": self.llm}) as load, \
                patch.object(ner_lite, "call_llm", wraps=ner_lite.call_llm) as call, \
                redirect_stdout(io.StringIO()):
            result = stages.run(self.doc, ["viewer", "layoutx_live", "ner", "m3"],
                                out_root=str(self.out), log=self.logs.append)
        self.assertTrue(result["ok"], result)
        self.assertEqual(list(result["results"]), ["m3", "ner", "layoutx_live", "viewer"])
        self.assertEqual(self.events, ["ner", "classify", *self.review_events, "sync"])
        load.assert_called_once_with()
        self.assertEqual(len(call.call_args_list), 1 + len(self.review_events))
        self.assertTrue(all(x.args[0] is self.llm for x in call.call_args_list))

    def test_workbench_independent_model_switches(self):
        self.llm["ner_lite_auto"] = False
        self.run_pipeline()
        for ner in (False, True):
            for review in (False, True):
                with self.subTest(ner=ner, review=review):
                    self.events.clear()
                    ids = (["ner"] if ner else []) + [stages.ACTIVE_METADATA_ID]
                    with patch.object(pipeline, "load_cfg", return_value={"llm": self.llm}) as load, redirect_stdout(io.StringIO()):
                        result = stages.run(self.doc, ids, out_root=str(self.out), field_review=review,
                                            log=self.logs.append)
                    self.assertTrue(result["ok"], result)
                    self.assertEqual(load.call_count, int(ner or review))
                    self.assertEqual(self.events, (["ner"] if ner else []) + ["classify"]
                                     + (self.review_events if review else []) + ["sync"])
                    gate = read(self.audit)["fieldgate"]
                    self.assertEqual(gate["status"], "received" if review else "local_only")
                    self.assertEqual(bool(gate["sent"]), review)

    def test_ner_network_failure_keeps_previous_product_and_reviews_fields(self):
        self.ner.parent.mkdir(parents=True)
        previous = [{"kind": "org", "name_model": "earlier", "locations": []}]
        self.ner.write_text(json.dumps({"records": previous}), encoding="utf-8")
        self.network_fail = "ner"
        self.run_pipeline()
        self.assertEqual(self.events, ["ner", "classify", *self.review_events, "sync"])
        self.assertEqual(read(self.meta)["entities"], previous)
        self.assertEqual(read(self.meta)["chain_failures"], ["ner"])
        self.assertTrue(read(self.ner.with_name("ner_lite_audit.json"))["kept_previous_product"])
        self.assertEqual(read(self.audit)["fieldgate"]["status"], "received")
        self.assertTrue((self.article / "viewer_compare.html").is_file())

    def test_malformed_entity_result_keeps_the_preceding_successful_product(self):
        self.run_pipeline()
        previous = self.ner.read_bytes()
        self.network_fail = "malformed"
        self.events.clear()
        self.run_pipeline()
        self.assertEqual(self.events, ["ner", "classify", *self.review_events, "sync"])
        self.assertEqual(self.ner.read_bytes(), previous)
        self.assertEqual(read(self.meta)["entities"], read(self.ner)["records"])
        self.assertEqual(read(self.meta)["chain_failures"], ["ner"])

    def test_ner_exception_does_not_disable_review_or_hide_failure(self):
        self.run_pipeline()
        self.events.clear()
        with patch.object(ner_lite, "run_doc", side_effect=ValueError("NER stopped")), \
                redirect_stdout(io.StringIO()):
            result = stages.run(self.doc, stages.POST_IDS, out_root=str(self.out),
                                log=self.logs.append, review_llm=self.llm)
        self.assertEqual(self.events, ["classify", *self.review_events, "sync"])
        self.assertFalse(result["ok"])
        self.assertFalse(result["results"]["ner"]["ok"])
        self.assertTrue(result["results"]["layoutx_live"]["ok"])
        self.assertEqual(read(self.meta)["entities"], read(self.ner)["records"])

    def test_field_timeout_keeps_entity_results(self):
        self.network_fail = "fields"
        self.run_pipeline()
        self.assertEqual(self.events, ["ner", "classify", *self.review_events, "sync"])
        gate = read(self.audit)["fieldgate"]
        self.assertEqual(gate["status"], "unavailable")
        self.assertFalse(gate["changed"])
        self.assertEqual(len(read(self.meta)["entities"]), 1)
        self.assertTrue(any("字段复核未完成" in line for line in self.logs))

    def test_failed_metadata_publish_does_not_rewrite_previous_document(self):
        self.article.mkdir(parents=True)
        old = b'{"entities":[{"name":"previous"}]}'
        self.meta.write_bytes(old)
        with patch.object(stages, "extract_layoutx_candidate", side_effect=ValueError("extract failed")):
            self.run_pipeline()
        self.assertEqual(self.events, ["ner"])
        self.assertEqual(self.meta.read_bytes(), old)
        self.assertEqual(len(read(self.ner)["records"]), 1)
        self.assertTrue(any("元数据失败" in line for line in self.logs))

    def test_local_only_and_entity_only_runs(self):
        self.llm["ner_lite_auto"] = False
        self.run_pipeline()
        self.assertEqual(self.events, ["classify", "sync"])
        self.assertEqual(read(self.audit)["fieldgate"]["status"], "local_only")
        self.assertFalse(self.ner.exists())
        self.events.clear()
        existing = self.audit.read_bytes()
        result = stages.run(self.doc, ["ner"], out_root=str(self.out), log=self.logs.append,
                            review_llm=self.llm)
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.events, ["ner", "sync"])
        self.assertEqual(len(read(self.meta)["entities"]), 1)
        self.assertEqual(self.audit.read_bytes(), existing)
        self.events.clear()
        with patch.object(pipeline, "load_cfg") as load, redirect_stdout(io.StringIO()):
            result = stages.run(self.doc, stages.LEAN_IDS, out_root=str(self.out), log=self.logs.append)
        self.assertTrue(result["ok"], result)
        load.assert_not_called()
        self.assertEqual(self.events, ["classify", "sync"])
        self.assertEqual(read(self.meta)["entities"], read(self.ner)["records"])

    def test_review_without_ner_has_identical_input_and_preserves_latest_entities(self):
        self.run_pipeline()
        previous = read(self.meta)["entities"]
        self.events.clear()
        with redirect_stdout(io.StringIO()):
            result = stages.run(self.doc, ["layoutx_live"], out_root=str(self.out),
                                log=self.logs.append, review_llm=self.llm)
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.events, ["classify", *self.review_events, "sync"])
        self.assertEqual(len(self.prompts), 8)
        self.assertEqual(self.prompts[:4], self.prompts[4:])
        tasks = [set(json.loads(body)["tasks"]) for body in self.prompts[:4]]
        self.assertEqual(tasks, [{"TITLE"}, {"AUTHOR"}, {"ABSTRACT"}, {"JOURNAL", "PAGES", "AFFILIATION"}])
        self.assertEqual(len({json.loads(body)["ticket"] for body in self.prompts}), 4)
        self.assertEqual(json.loads(self.prompts[2])["tasks"]["ABSTRACT"]["mode"], "korean_spans_v1")
        self.assertEqual(read(self.meta)["entities"], previous)
        self.assertEqual(set(json.loads(self.prompts[1])), {"ticket", "tasks", "views"})

    def test_web_progress_and_failed_ner_keep_successful_metadata(self):
        import webapp
        jobs = {}
        entry = pipeline.main
        def simulate_upload(_argv):
            # Execute the full pipeline using the synthetic channels. The browser's log
            # callback records states exactly as it does for an uploaded PDF.
            self.cfg.write_text(json.dumps(dict(make_demo.channels_json(), llm=self.llm)), encoding="utf-8")
            entry(self.argv)
        self.network_fail = "ner"
        with patch.object(webapp, "JOBS", jobs), patch.object(webapp, "OUT", str(self.out)), \
                patch.object(webapp, "_journal"), patch.object(pipeline, "main", side_effect=simulate_upload), \
                redirect_stdout(io.StringIO()):
            # webapp normally calls main([pdf]); inject the fixture's explicit arguments.
            webapp._new_job("demo", self.doc)
            webapp.run_pipeline("demo", str(self.pdf))
        job = jobs["demo"]
        self.assertEqual(job["state"], "degraded", job.get("err"))
        self.assertEqual(job["stages"]["entities"], "error")
        self.assertEqual(job["stages"]["metadata"], "done")
        self.assertEqual(job["stages"]["publish"], "done")
        order = list(job["stages"])
        self.assertLess(order.index("entities"), order.index("metadata"))
        self.assertIn("ner", read(self.meta)["chain_failures"])

    def test_no_fresh_pages_never_reuse_old_ocr(self):
        with patch.dict(os.environ, {"KCI_SKIP_NER": "1"}):
            self.run_pipeline()
        self.assertEqual(self.events, ["classify", "sync"])
        self.events.clear()
        old = self.meta.read_bytes()
        # Even a fresh-looking summary is unusable when this run failed.
        stamp = self.article / "unified" / "_unified_summary.json"
        os.utime(stamp, (2_000_000_000, 2_000_000_000))
        self.run_pipeline("--no-unify")
        self.run_pipeline("--no-merge")
        with patch("unify.unify_doc", side_effect=RuntimeError("fresh unify failed")):
            self.run_pipeline()
        with patch("unify.unify_doc", return_value=None):
            result = stages.run(self.doc, ["unify", "ner", "layoutx_live"], out_root=str(self.out),
                                log=self.logs.append, review_llm=self.llm)
        self.assertFalse(result["ok"])
        self.assertTrue(result["results"]["ner"]["skipped"])
        self.assertEqual(self.events, [])
        self.assertEqual(self.meta.read_bytes(), old)


if __name__ == "__main__":
    unittest.main()
