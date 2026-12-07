import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import qc
from layoutx import adaptation_signals, compare
from workspaces import entity_root


class SignalBatchTests(unittest.TestCase):
    def publish(self, out, doc, values):
        folder = out / doc
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "metadata.json").write_text(
            json.dumps(dict(values, doc=doc, metadata_engine="layoutx")), encoding="utf-8")
        return folder

    def test_first_run_checks_all_required_fields_without_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "out")
            self.publish(out, "new", {})
            with mock.patch.object(compare, "verdict") as verdict:
                result = adaptation_signals.review_batch(out, ["new"])
            verdict.assert_not_called()
            record, = adaptation_signals._load(result["path"])["records"]
            missing = {s["field"] for s in record["signals"] if s["kind"] == "missing_required"}
            self.assertEqual(missing, set(adaptation_signals.QC_FIELDS.values()))

    def test_review_honors_exemptions_and_resolves_repaired_doc(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "out")
            meta = {key: "value" for key, _ in qc.QC_REQUIRED}
            meta.update(title="Book review", authors=[{"name": "홍길동"}],
                        keywords=[], abstract=None, affiliations=[],
                        issue={"value": None, "confidence": {"source": "volume_only"}},
                        year=None, footnote_refs=[{"text": "Footnote"}])
            folder = self.publish(out, "review", meta)
            (folder / "unified").mkdir()
            page = {"unified": [{"type": "Text", "main_text":
                                 "서평\n저자: 이름\n출판사: 출판사\n출판연도: 2024\n분량: 123\n"
                                 + "한국어 본문입니다. " * 70}]}
            (folder / "unified" / "page_0.json").write_text(json.dumps(page), encoding="utf-8")
            ner = Path(entity_root(out), "fds_extract", "ner_lite", "review", "ner_lite.json")
            ner.parent.mkdir(parents=True)
            ner.write_text('{"records":[{"kind":"org"}]}', encoding="utf-8")

            with mock.patch.object(adaptation_signals.profile, "compute_profile", return_value={}):
                result = adaptation_signals.review_batch(out, ["review", "review"])
                record, = adaptation_signals._load(result["path"])["records"]
                self.assertEqual(["year"], [s["field"] for s in record["signals"]])
                replay = adaptation_signals.review_batch(out, ["review"])
                self.assertEqual(0, replay["upserts"])
                self.publish(out, "review", dict(meta, year=2024))
                fixed = adaptation_signals.review_batch(out, None)
                self.assertEqual(1, fixed["removed"])
                self.assertEqual([], adaptation_signals._load(fixed["path"])["records"])

    def test_real_legacy_baseline_enables_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "out")
            folder = self.publish(out, "old", {"title": {"value": "Current title"}})
            old = {"title": {"value": "Previous title"}}
            baseline = folder / "_legacy_metadata"
            baseline.mkdir()
            (baseline / "metadata.json").write_text(json.dumps(old), encoding="utf-8")
            with mock.patch.object(compare, "verdict", return_value={}) as verdict:
                adaptation_signals.review_batch(out, ["old"])
            self.assertEqual(old, verdict.call_args.args[1])

    def test_workbench_reviews_once_after_queue_drains(self):
        import gui

        started = [threading.Event(), threading.Event()]
        release = [threading.Event(), threading.Event()]
        reviewed = threading.Event()

        def run_one(job, **_):
            index = int(job["doc"])
            started[index].set()
            release[index].wait(5)
            return {"ok": True, "results": {"layoutx_live": {"ok": True}}}

        with mock.patch.object(gui.stages, "run_one_child", side_effect=run_one), \
                mock.patch.object(gui.stages, "review_layout_signals",
                                  side_effect=lambda *_, **__: reviewed.set()) as review, \
                mock.patch.object(gui, "append_history"):
            runner = gui.Runner(lambda _: None, parallel=1)
            try:
                runner.submit("0", None, ["layoutx_live"])
                self.assertTrue(started[0].wait(5))
                runner.submit("1", None, ["layoutx_live"])
                release[0].set()
                self.assertTrue(started[1].wait(5))
                review.assert_not_called()
                release[1].set()
                self.assertTrue(reviewed.wait(5))
                review.assert_called_once()
                self.assertCountEqual(["0", "1"], review.call_args.args[1])
            finally:
                for gate in release:
                    gate.set()
