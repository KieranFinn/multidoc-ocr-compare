"""Queue progress and view updates, without opening a window or launching jobs."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import gui


class WorkbenchBatchTests(unittest.TestCase):
    def test_progress_and_reset(self):
        with patch.object(gui.threading.Thread, "start"), patch.object(gui.time, "monotonic", return_value=100):
            runner = gui.Runner(Mock())
            for i in range(10):
                self.assertTrue(runner.submit(str(i), None, ("viewer",)))
            self.assertFalse(runner.submit("0", None, ("viewer",)))
            self.assertNotIn("预计", runner.status())
            with patch.object(runner, "_run_one"):
                for i in range(4):
                    doc, pdf, ids, clear, trigger, _, root, history, review = runner.q.get()
                    runner.running[doc] = (trigger, 0)
                    runner._task(doc, pdf, ids, clear, trigger, root, history, review)
            with patch.object(gui.time, "monotonic", return_value=120):
                self.assertIn("4/10 篇", runner.status())
                self.assertIn("12.0 篇/分", runner.status())
                self.assertIn("预计剩余 30s", runner.status())
            snapshot = runner.view_snapshot()
            runner.stop_after_current()
            self.assertEqual(len(snapshot[1]), 6)
            self.assertFalse(runner.is_busy())
            runner.submit("fresh", None, ("viewer",))
            self.assertIn("0/1 篇", runner.status())

    def test_only_changed_rows_are_updated(self):
        app = Mock(_scanning=False, docs={str(i): {} for i in range(5000)}, _qc_results={})
        app.filter_box.currentData.return_value = "全部"
        queued = frozenset(app.docs)
        old = frozenset(), queued
        new = frozenset(["42"]), queued
        gui.App._update_queue_rows(app, old, new)
        app.model.changed.assert_called_once_with({"42"})
        app.model.replace.assert_not_called()
        app._apply_view.assert_not_called()
        app.model.reset_mock()
        app.entities = True
        gui.App._update_queue_rows(app, old, new)
        app.model.changed.assert_called_once_with({"42"})
        app.filter_box.currentData.return_value = "完成"
        gui.App._update_queue_rows(app, old, new)
        app._apply_view.assert_called_once()

    def test_open_only_bound_html(self):
        app = Mock()
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "config.json"
            with patch("odps.workbench_sync.CONFIG_PATH", config), patch.object(gui.QMessageBox, "warning") as warn:
                for suffix in (".txt", ".html"):
                    target = Path(folder) / ("报告" + suffix)
                    target.touch()
                    config.write_text(json.dumps({"report": str(target)}), encoding="utf-8")
                    gui.App._open_report(app)
                warn.assert_called_once()
                app._open.assert_called_once_with(os.path.abspath(target))

    def test_quick_routes_and_custom_flow(self):
        app = Mock()
        gui.App._rerun_fast(app)
        local = app._run_stages.call_args.args[0]
        self.assertEqual(local, ["m3", gui.stages.ACTIVE_METADATA_ID, "viewer"])
        self.assertIn("二分类", gui.workbench_flow(local))
        self.assertIn("AI 复核关闭", gui.workbench_flow(local))
        gui.App._rerun_review(app)
        online = app._run_stages.call_args.args[0]
        self.assertEqual(online, local)
        self.assertTrue(app._run_stages.call_args.kwargs["field_review"])
        flow = gui.workbench_flow(online, field_review=True)
        self.assertNotIn("NER", flow)
        gui.App._rerun_ner(app)
        app._run_stages.assert_called_with(["ner", "viewer"], "NER 实体抽取")
        self.assertLess(flow.index("二分类"), flow.index("AI 复核"))
        self.assertIn("调用外部模型", flow)
        self.assertNotIn("AI 复核", gui.workbench_flow(["ner"]))
        self.assertNotIn("二分类", gui.workbench_flow(["viewer"]))
        self.assertFalse(any("收敛链" in name for name, _, _ in gui.workbench_presets()))
        app._set_stages.assert_not_called()

    def test_automatic_dispatch_ignores_old_parallel_preference(self):
        import io
        with patch.object(gui.io, "open", return_value=io.StringIO('{"parallel":1,"workspace":"RU"}')):
            self.assertEqual(gui.load_prefs(), {"workspace": "RU"})
        with patch.object(gui.threading.Thread, "start"):
            app = Mock(_runners={}, _prefs={"parallel": 1})
            workspace = Mock(root="ru", out="out", history="runs")
            runner = gui.App._runner_for(app, workspace)
            self.assertTrue(runner._automatic)
            self.assertEqual(runner.parallel, gui.DEFAULT_PARALLEL)
            self.assertNotIn("文档上限", runner.status())
            self.assertFalse(hasattr(gui.App, "_on_parallel"))
