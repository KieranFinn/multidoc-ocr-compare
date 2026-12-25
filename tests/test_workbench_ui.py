"""Qt interaction tests. Isolated fixtures, no live jobs, OCR or model calls."""
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit, QMainWindow, QPushButton, QTableView

import gui
from desktop.table import qc_color
from desktop.theme import colors


def paper(state="完成"):
    return dict(pdf="sample.pdf", done_at=None, state=state, ch=dict.fromkeys(gui.CH, True),
                miss=[], ner=False)


class WorkbenchLayout(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.ws = gui.workspaces.custom_workspace(str(self.root / "sample")).ensure()
        stack.enter_context(patch.object(gui.ocr_capacity.crossproc, "LOCK_ROOT", str(self.root / "locks")))
        stack.enter_context(patch.object(gui, "PREFS_FP", str(self.root / "prefs.json")))
        stack.enter_context(patch.object(gui, "webapp_alive", return_value=None))
        with patch.object(gui.threading.Thread, "start"):
            self.app = a = gui.App(self.ws, autoload=False)
        self.addCleanup(self.cleanup_app)
        a.setAttribute(Qt.WA_DontShowOnScreen)
        a.resize(1240, 820)
        a.show()
        a.docs = {"sample": paper()}
        a._recount()
        a._apply_view()
        a.application.processEvents()
        QTest.mouseClick(a.tree.viewport(), Qt.LeftButton, Qt.NoModifier,
                         a.tree.visualRect(a.model.index(0, 1)).center())
        self.assertEqual(a._selected(), ["sample"])

    def cleanup_app(self):
        for runner in self.app._runners.values():
            runner.running.clear()
            runner.queued.clear()
        self.app.close()
        self.app.deleteLater()

    def wait_until(self, predicate, seconds=4):
        deadline = time.monotonic() + seconds
        while not predicate() and time.monotonic() < deadline:
            self.app._pump()
            QTest.qWait(10)
        self.assertTrue(predicate())

    def test_workbench_name_in_window_sidebar_and_single_instance_prompt(self):
        a = self.app
        title = "多语种文献解析工作台"
        self.assertEqual(a.application.applicationName(), title)
        self.assertEqual(a.application.applicationDisplayName(), title)
        self.assertEqual(a.sidebar.brand_title.text(), "文献解析工作台")
        self.assertEqual(a.sidebar.brand_title.parentWidget().toolTip(), title)
        with patch.object(gui, "_acquire_instance_sock", return_value=None), \
                patch.object(gui.QMessageBox, "information") as info:
            gui.main([])
        self.assertEqual(info.call_args.args[1], title)

    def test_workspace_names_are_displayed_verbatim(self):
        names = ("KCI_RU", "KCI_FR", "KCI_PT", "KCI11_17")
        roots = {key: str(self.root / key) for key in names}
        gui.save_prefs({"workspace_paths": roots, "workspace": "KCI_RU"})
        with patch.object(gui.threading.Thread, "start"):
            window = gui.App(autoload=False)
            self.addCleanup(window.close)
            window.setAttribute(Qt.WA_DontShowOnScreen)
            window.resize(800, 580)
            window.show()
            window.application.processEvents()
            field = window.workspace_box
            self.assertEqual(field.currentText(), "KCI_RU")
            first = window.runner
            with patch.object(window, "refresh_deferred"):
                for key in names:
                    field.setCurrentText(key)
                    self.assertEqual(field.currentData(), key)
                    self.assertEqual(window.workspace.name, key)
                    self.assertTrue(window.workspace_label.isVisible())
                    self.assertEqual(window.workspace_label.text(), key)
                    if key == "KCI_PT":
                        window.btn_stop.show()
                        window.btn_retry.setText(" 一键重试缺失渠道（267 篇）")
                        window.count_lbl.setText("1,200 篇")
                        window.application.processEvents()
                        for widget in (window.workspace_label, window.count_lbl, window.btn_retry):
                            self.assertGreaterEqual(widget.width(), widget.sizeHint().width())
                    self.assertEqual(Path(window.runner.out_root), self.root / key / "out")
                    self.assertEqual(gui.load_prefs()["workspace"], key)
                    self.assertIn(key, window.sidebar.space_button.toolTip())
                    self.assertIn(roots[key], field.toolTip())
                    window._drain()
                    self.assertIn(key, window.logtxt.toPlainText())
                field.setCurrentText("KCI_RU")
                self.assertIs(window.runner, first)
                with patch.object(gui.QMessageBox, "critical") as error, \
                        patch.object(window, "_workspace", side_effect=OSError("offline")):
                    field.setCurrentText("KCI_FR")
                    error.assert_called_once()
                self.assertEqual(field.currentData(), "KCI_RU")
                self.assertEqual(field.currentText(), "KCI_RU")
                self.assertIs(window.runner, first)
                other = self.root / "俄语文献"
                other.mkdir()
                with patch.object(gui.QFileDialog, "getExistingDirectory", return_value=str(other)):
                    window._new_workspace()
                self.assertEqual(Path(window.workspace.root), other)
                self.assertEqual(field.currentText(), "俄语文献")
                self.assertEqual(field.currentData(), "俄语文献")
                field.setCurrentText("KCI_RU")
                self.assertIs(window.runner, first)
                self.assertEqual(field.currentText(), "KCI_RU")
                self.assertEqual(gui.load_prefs()["workspace"], "KCI_RU")
            restored = gui.App(autoload=False)
            self.addCleanup(restored.close)
            self.assertEqual(restored.workspace_box.currentData(), "KCI_RU")
            self.assertEqual(restored.workspace_box.currentText(), "KCI_RU")
            self.assertEqual(restored.workspace.root, roots["KCI_RU"])

    def test_resize_and_switch(self):
        a = self.app
        self.assertIsInstance(a, QMainWindow)
        self.assertIsInstance(a.tree, QTableView)
        self.assertEqual(a.windowTitle(), "多语种文献解析工作台")
        a._qc_results["sample"] = {"language": "韩文"}
        a._sync_buttons()
        with patch.object(a, "_run_stages") as run:
            a.btn_review.click()
            run.assert_called_once_with(list(gui.stages.LEAN_IDS), "AI 复核", field_review=True)
        for width, height in ((1240, 820), (800, 580), (980, 640), (800, 670), (1280, 800)):
            a.resize(width, height)
            a.application.processEvents()
            for widget in (a.btn_rerun, a.btn_review, a.btn_ner, a.btn_view, a.btn_archive,
                           a.btn_retry, a.btn_restart, a.status_lbl,
                           *a.sidebar.theme_choices.values()):
                self.assertTrue(widget.isVisible())
                self.assertGreaterEqual(widget.x(), 0)
                self.assertLessEqual(widget.geometry().right(), widget.parentWidget().width())
                self.assertLessEqual(widget.geometry().bottom(), widget.parentWidget().height())
            self.assertFalse(a.empty_hint.isVisible())
        with patch.object(gui.entview, "matrix", return_value={"sample": {"title": "题名"}}):
            for enabled in (True, False, True, False):
                (a.sidebar.entities if enabled else a.sidebar.documents).click()
                self.wait_until(lambda: not a._entity_loading)
                self.assertEqual(a.model.rows, ("sample",))
                self.assertEqual(a.btn_ent_export.isVisible(), enabled)
                self.assertEqual(a._selected(), ["sample"])
                if enabled:
                    self.assertEqual(a.model.value("sample", "title"), "题名")
        a.search.setText("absent")
        self.assertTrue(a.empty_hint.isVisible())
        a.search.clear()
        self.assertFalse(a.empty_hint.isVisible())

    def test_checkboxes_header_and_filtered_selection(self):
        a = self.app
        a.docs = {"one": paper(), "two": paper(), "three": paper()}
        a._apply_view()
        for i in (0, 2):
            rect = a.tree.visualRect(a.model.index(i, 0))
            QTest.mouseClick(a.tree.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center())
        self.assertEqual(set(a._selected()), {"one", "two"})
        a.search.setText("T")
        self.assertEqual(a._selected(), ["two"])
        header = a.tree.horizontalHeader()
        QTest.mouseClick(header.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(12, 12))
        self.assertEqual(set(a._selected()), {"two", "three"})
        self.assertEqual(header.selected, 2)
        QTest.mouseClick(header.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(12, 12))
        self.assertEqual(a._selected(), [])
        self.assertFalse(a.btn_rerun.isEnabled())

    def test_select_all_large_filtered_table_and_deselect_range(self):
        a = self.app
        a.docs = {f"RU_{i:06d}": paper() for i in range(10000)}
        a._apply_view()
        a._toggle_select_all()
        self.assertEqual(a._selected(), list(a.docs))
        a.search.setText("RU_001")
        self.assertEqual(a._selected(), list(a.docs)[1000:2000])
        selection = gui.QItemSelection(a.model.index(20, 0), a.model.index(499, 0))
        a.tree.selectionModel().select(selection, gui.QItemSelectionModel.Deselect | gui.QItemSelectionModel.Rows)
        self.assertEqual(a._selected(), list(a.docs)[1000:1020] + list(a.docs)[1500:2000])
        self.assertEqual(a.tree.horizontalHeader().selected, 520)

    def test_live_theme_switch_and_reopen_preserve_state(self):
        a = self.app
        self.assertEqual(a.theme, "dark")
        dark = colors["panel"]
        a.search.setText("amp")
        a.log_toggle.click()
        for n in range(130):
            a._log(f"[完成] {n}")
        a._drain()
        a.application.processEvents()
        scroll = a.logtxt.verticalScrollBar()
        scroll.setValue(15)
        self.assertFalse(a.log_follow.isChecked())
        log = a.logtxt.toPlainText()
        a.runner.queued.add("sample")
        with patch.object(a, "refresh_deferred") as refresh, patch.object(a.runner, "stop_after_current") as stop:
            self.assertTrue(a.sidebar.theme_choices["dark"].isChecked())
            QTest.mouseClick(a.sidebar.theme_choices["light"], Qt.LeftButton)
            self.assertTrue(a.sidebar.theme_choices["light"].isChecked())
            a.application.processEvents()
            refresh.assert_not_called()
            stop.assert_not_called()
        self.assertEqual(a.theme, "light")
        self.assertNotEqual(colors["panel"], dark)
        self.assertEqual(a.search.text(), "amp")
        self.assertEqual(a._selected(), ["sample"])
        self.assertEqual(a.logtxt.toPlainText(), log)
        self.assertEqual(scroll.value(), 15)
        self.assertFalse(a.log_follow.isChecked())
        self.assertEqual(a.runner.queued, {"sample"})
        self.assertEqual(gui.load_prefs()["theme"], "light")
        with patch.object(gui.threading.Thread, "start"):
            reopened = gui.App(self.ws, autoload=False)
        self.assertEqual(reopened.theme, "light")
        reopened.close()
        a.resize(800, 620)
        a.application.processEvents()
        self.assertTrue(a.sidebar.theme_choices["light"].isChecked())
        QTest.mouseClick(a.sidebar.theme_choices["dark"], Qt.LeftButton)
        self.assertEqual(colors["panel"], dark)
        self.assertEqual(gui.load_prefs()["theme"], "dark")

    def test_sidebar_renders_the_active_theme_in_both_layouts(self):
        a = self.app
        sidebar = a.sidebar

        def pixel(widget, x, y):
            frame = widget.grab().toImage()
            return frame.pixelColor(int(frame.width()*x), int(frame.height()*y)).name()

        for width in (1240, 800):
            a.resize(width, 810)
            a.application.processEvents()
            for mode in ("light", "dark"):
                QTest.mouseClick(sidebar.theme_choices[mode], Qt.LeftButton)
                a.application.processEvents()
                self.assertEqual(a.theme, mode)
                self.assertEqual(pixel(sidebar, .03, .5), "#ffffff" if mode == "light" else "#101318")
                self.assertEqual(pixel(sidebar.documents, .85, .5), colors["selected"])
                self.assertEqual(pixel(sidebar.theme_choices[mode], .87, .5), colors["selected"])
                if not sidebar.compact:
                    self.assertEqual(pixel(a.workspace_box, .55, .5), colors["head"])
                    for (_, _, meter), tone in zip(sidebar.providers, ("accent", "blue", "purple")):
                        self.assertEqual(pixel(meter, .95, .5), colors["track"])
                        if meter.value():
                            self.assertEqual(pixel(meter, .1, .5), colors[tone])

    def test_upload_and_remote_progress_are_distinct_for_all_workspaces(self):
        from desktop.ocr_dispatch import Activity
        a = self.app
        a.runner.queued.add("sample")
        a.runner.running["sample"] = ("batch", time.time())
        other = Mock()
        local = dict.fromkeys(gui.CH, Activity(0, 0, 0, 0, 0))
        local["mineru"] = Activity(0, 0, 963, 64, 0)
        other.ocr_waits.return_value = dict.fromkeys(gui.CH, Activity(12, 93, 250, 17, 2))
        a._runners["second"] = other
        self.addCleanup(a._runners.pop, "second")
        snapshot = {"mineru": {"upload": 1, "running": 80, "queued": 1},
                    "dots": {"upload": 2}, "paddle": {"unconfirmed": 3}}
        with (patch.object(a.runner, "ocr_waits", return_value=local),
              patch.object(gui.ocr_capacity, "cloud_snapshot", return_value=snapshot)):
            for width, height in ((1240, 820), (1160, 652), (900, 580)):
                a.resize(width, height)
                a._refresh_activity()
                a.application.processEvents()
                sidebar = a.sidebar
                self.assertIn("云端 64 篇", a.activity.caption.text())
                self.assertIn("16m03s", a.activity.caption.text())
                self.assertIn("云端等待结果 81 篇", sidebar.ocr_button.toolTip())
                self.assertIn("最久等待 1m33s", sidebar.ocr_button.toolTip())
                self.assertEqual(sidebar.providers[0][1].text(), "2 / 8")
                self.assertEqual(sidebar.prefetch_label.text(), "预排 7/24")
                self.assertIn("解析中 80", sidebar.ocr_button.toolTip())
                if not sidebar.compact:
                    self.assertIn("解析中80", sidebar.queue_labels["mineru"].text().replace(" ", ""))
                    for label in sidebar.queue_labels.values():
                        self.assertTrue(label.isVisible())
                        self.assertGreaterEqual(label.width(), label.fontMetrics().horizontalAdvance(label.text()))
                    self.assertLessEqual(sidebar.theme_switch.geometry().bottom(), sidebar.height())

    def test_live_channel_markers_and_tooltip_do_not_change_saved_history(self):
        from desktop.ocr_dispatch import Pending
        a = self.app
        item = Pending(("sample",), time.time(), dict(ocr_pending={
            "channels": ["mineru", "dots"], "sources": {"paddle": "API缓存"}}))
        lanes = a.runner._lanes
        lanes.park(item)
        for channel, pending in lanes.claims():
            lanes.start(channel, pending)
        item.phases["mineru"] = "cloud"
        a._refresh_activity()
        self.assertEqual(a.model.value("sample", "channels").split(), ["—", "—", "P"])
        lanes.finish("dots", item, "API新获取")
        a._refresh_activity()
        self.assertEqual(a.model.value("sample", "channels").split(), ["—", "D", "P"])
        index = a.model.index(0, [c[0] for c in a.model.columns].index("channels"))
        self.assertIn("MinerU    已上传，等待云端结果", a.model.data(index, Qt.ToolTipRole))
        self.assertNotIn("sample", a.hist)
        self.assertTrue(all(a.docs["sample"]["ch"].values()))

    def test_backoff_reason_is_visible_for_the_affected_provider(self):
        from desktop.ocr_dispatch import Activity
        a = self.app
        queues = dict.fromkeys(gui.CH, Activity(2, 15, 0, 0, 0))
        with patch.object(a.runner, "ocr_waits", return_value=queues), patch.object(
                gui.ocr_capacity, "delay", side_effect=lambda ch: 12 if ch == "dots" else 0):
            a._refresh_activity()
            self.assertIn("暂缓 12s", a.sidebar.queue_labels["dots"].text())
            self.assertIn("限流", a.sidebar.queue_labels["dots"].toolTip())
            self.assertNotIn("暂缓", a.sidebar.queue_labels["mineru"].text())

    def test_retry_button_scope_includes_failed_papers_and_survives_filters(self):
        a = self.app
        a.docs = {"complete": paper(), "failed": dict(paper("缺渠道"), miss=["paddle"]),
                  "other": dict(paper("未完成"), miss=["dots", "mineru"]),
                  "no_pdf": dict(paper("无PDF"), pdf=None, miss=["paddle"])}
        a.hist = {"failed": [{"ok": False, "err": "OCR"}]}
        a._recount()
        a._apply_view()
        a._refresh_activity()
        self.assertEqual(a._display_state("failed"), "失败")
        self.assertEqual(a.activity.metrics[2][2].text(), "2")
        self.assertEqual(a.btn_retry.text().strip(), "一键重试缺失渠道（2 篇）")
        a.filter_box.setCurrentIndex(a.filter_box.findData("缺渠道"))
        self.assertEqual(a.model.rows, ("failed", "other"))
        a.search.setText("other")
        self.assertEqual(a.model.rows, ("other",))
        self.assertTrue(a.btn_retry.isVisible())
        self.assertTrue(a.btn_retry.isEnabled())
        self.assertIs(a.btn_retry.parentWidget(), a.btn_refresh.parentWidget())
        with patch.object(gui, "confirm", side_effect=[False, True]) as confirm, \
                patch.object(a.runner, "submit_many", return_value=0) as submit:
            QTest.mouseClick(a.btn_retry, Qt.LeftButton)
            submit.assert_not_called()
            self.assertIn("全部 2 篇", confirm.call_args.args[2])
            QTest.mouseClick(a.btn_retry, Qt.LeftButton)
            submit.assert_called_once()
            jobs = list(submit.call_args.args[0])
            self.assertEqual([(job[0], job[4]) for job in jobs],
                             [("failed", ("paddle",)), ("other", ("dots", "mineru"))])
            self.assertTrue(all("ner" not in job[2] for job in jobs))
        with patch.object(a, "_refresh_entities"):
            a.sidebar.entities.click()
            self.assertTrue(a.btn_retry.isVisible())
        a.docs = {"complete": paper()}
        a._recount()
        self.assertFalse(a.btn_retry.isEnabled())
        self.assertTrue(a.btn_retry.isVisible())

    def test_pending_stage_has_a_separate_status_filter_log_and_tooltip(self):
        a = self.app
        meta = gui.stages.ACTIVE_METADATA_ID
        reply = {"ok": True, "results": {meta: {"ok": True}}, "incomplete": [meta]}
        with patch.object(gui.stages, "run_one_child", return_value=reply), \
                patch("odps.workbench_sync.refresh_document", return_value=False), \
                patch.object(gui, "append_history") as saved, patch.object(a.runner, "on_result", None), \
                patch.object(a.runner, "log") as logged:
            a.runner._run_one("sample", "sample.pdf", [meta], (), "测试")
        record = saved.call_args.args[0]
        a.hist["sample"] = [record]
        self.assertIn("[待续跑] sample", logged.call_args.args[0])
        self.assertNotIn("[失败]", logged.call_args.args[0])
        self.assertEqual(a.model.value("sample", "state"), "待续跑")
        self.assertIn(gui.stages.BY_ID[meta][2], a.model.data(a.model.index(0, 2), Qt.ToolTipRole))
        for mode, count in (("待续跑", 1), ("异常", 1), ("失败", 0)):
            a.filter_box.setCurrentIndex(a.filter_box.findData(mode))
            self.assertEqual(a.model.rowCount(), count)
        self.assertEqual(gui.run_state(dict(record, err="broken")), "失败")
        self.assertEqual(gui.run_state(dict(record, stages={meta: "fail"})), "失败")

    def test_row_preset_only_submits_the_clicked_document(self):
        a = self.app
        a.docs = {"one": paper(), "two": paper()}
        a._apply_view()
        a.tree.selectAll()
        menu = gui.QMenu(a)
        a._presets(menu, "two")
        with patch.object(a.runner, "submit_many", return_value=0) as submit:
            menu.actions()[0].trigger()
            self.assertEqual([job[0] for job in submit.call_args.args[0]], ["two"])
            a.tree.selectAll()
            a.stage_menu.actions()[3].trigger()
            self.assertEqual([job[0] for job in submit.call_args.args[0]], ["one", "two"])

    def test_review_requires_a_known_language_and_a_valid_binary_model(self):
        import localblocks.fieldgate as gate
        a = self.app
        self.assertFalse(a.btn_review.isEnabled())
        with patch.object(a.runner, "submit_many", return_value=0) as submit:
            for language in ("俄语", "法语", "葡萄牙语", "未知", "混合", "中文", "英文"):
                with self.subTest(language=language):
                    a._qc_results["sample"] = {"language": language}
                    a._sync_buttons()
                    self.assertFalse(a.btn_review.isEnabled())
                    self.assertIn("二分类模型", a.btn_review.toolTip())
                    self.assertTrue(a.btn_ner.isEnabled())
                    self.assertTrue(a.btn_rerun.isEnabled())
                    self.assertFalse(a.stage_menu.actions()[-1].isEnabled())
                    a.btn_review.click()
                    a.stage_menu.actions()[-1].trigger()
                    a._run_stages(gui.stages.LEAN_IDS, field_review=True)
                    submit.assert_not_called()
            a._qc_results["sample"] = {"language": "韩文"}
            with patch.object(gate, "MODEL_SHA256", "invalid"):
                a._sync_buttons()
                self.assertFalse(a.btn_review.isEnabled())
                self.assertIn("校验失败", a.btn_review.toolTip())
            with patch.object(gate, "__file__", str(self.root / "absent" / "__init__.py")):
                a._sync_buttons()
                self.assertFalse(a.btn_review.isEnabled())
            a._sync_buttons()
            self.assertTrue(a.btn_review.isEnabled())
            self.assertTrue(a.stage_menu.actions()[-1].isEnabled())
            a.btn_review.click()
            self.assertTrue(submit.call_args.args[0][0][-1])
            a.tree.clearSelection()
            self.assertFalse(a.btn_review.isEnabled())

    def test_review_gate_updates_after_background_detection_and_prevents_select_all(self):
        a = self.app
        dialog = gui.FlowWindow(a)
        self.addCleanup(dialog.close)
        self.assertFalse(dialog.review.isEnabled())
        self.assertFalse(dialog.review_only.isEnabled())
        dialog._set(gui.stages.ORDER, True)
        self.assertFalse(dialog.review.isChecked())
        self.assertEqual(dialog.ids, gui.stages.ORDER)
        a._qc_queue.put((a._qc_generation, "sample", {"language": "韩文", "level": ""}))
        a._drain_qc()
        self.assertTrue(a.btn_review.isEnabled())
        self.assertTrue(dialog.review.isEnabled())
        self.assertTrue(dialog.review_only.isEnabled())
        dialog.review_only.click()
        self.assertTrue(dialog.review.isChecked())
        a._accept_result((self.ws.root, "sample", paper(), {"language": "俄语", "level": ""}, {}), None)
        self.assertFalse(a.btn_review.isEnabled())
        self.assertFalse(dialog.review.isChecked())
        self.assertFalse(dialog.review_only.isEnabled())
        dialog.review.setChecked(True)
        self.assertFalse(dialog.review.isChecked())
        dialog._apply()
        self.assertFalse(a.field_review)

    def test_mixed_selection_row_menu_and_full_preset_respect_document_language(self):
        a = self.app
        a.docs = {"one": paper(), "two": paper()}
        a._qc_results = {"one": {"language": "韩文"}, "two": {"language": "俄语"}}
        a._apply_view()
        a._select_docs(["one"])
        a._set_stages(gui.stages.LEAN_IDS, field_review=True)
        self.assertTrue(a.field_review)
        a.tree.selectAll()
        self.assertFalse(a.btn_review.isEnabled())
        self.assertFalse(a.field_review)
        self.assertFalse(a.stage_menu.actions()[-1].isEnabled())
        a._set_theme("light")
        self.assertFalse(a.stage_menu.actions()[-1].isEnabled())
        with patch.object(a.runner, "submit_many", return_value=0) as submit:
            full = a.stage_menu.actions()[3]
            self.assertTrue(full.isEnabled())
            self.assertIn("无 AI 复核", full.text())
            full.trigger()
            jobs = submit.call_args.args[0]
            self.assertEqual(len(jobs), 2)
            self.assertTrue(all(job[2] == gui.stages.ORDER and not job[-1] for job in jobs))
            for doc in ("two", "one"):
                menu = gui.QMenu(a)
                a._presets(menu, doc)
                action = menu.actions()[-1]
                self.assertEqual(action.isEnabled(), doc == "one")
                action.trigger()
            self.assertEqual(submit.call_count, 2)
            jobs = submit.call_args.args[0]
            self.assertEqual([job[0] for job in jobs], ["one"])
            self.assertTrue(jobs[0][-1])

    def test_stage_menu_default_force_and_custom_flow(self):
        a = self.app
        a._qc_results["sample"] = {"language": "韩文"}
        a._sync_buttons()
        self.assertIs(a.btn_rerun.menu(), a.stage_menu)
        self.assertNotIn("ner", a.stage_ids)
        self.assertFalse(a.field_review)
        with patch.object(a, "_run_stages") as run:
            QTest.mouseClick(a.btn_rerun, Qt.LeftButton, Qt.ShiftModifier, QPoint(15, 15))
            run.assert_called_once_with(a.stage_ids, field_review=False, force=True)
            a.stage_menu.actions()[3].trigger()
            self.assertEqual(run.call_args.args[0], gui.stages.ORDER)
            self.assertTrue(run.call_args.kwargs["field_review"])
        dialog = gui.FlowWindow(a)
        dialog._set((), False)
        dialog.review.setChecked(True)
        self.assertTrue(dialog.checks[gui.stages.ACTIVE_METADATA_ID].isChecked())
        self.assertNotIn("ner", dialog.ids)
        dialog.checks[gui.stages.ACTIVE_METADATA_ID].setChecked(False)
        self.assertFalse(dialog.review.isChecked())
        dialog._set(("ner", "viewer"), False)
        dialog._apply()
        self.assertEqual(a.stage_ids, ["ner", "viewer"])
        self.assertFalse(a.field_review)
        with patch.object(a.runner, "submit_many", return_value=0) as submit:
            a.btn_rerun.click()
            self.assertEqual(submit.call_args.args[0][0][2], ["ner", "viewer"])

    def test_quality_summary_and_log_toggle(self):
        a = self.app
        self.assertEqual(gui.qc_display({"issues": ["无 metadata.json"]}), "无元数据")
        self.assertEqual(gui.qc_display({"issues": ["metadata.json 解析失败"]}), "产物损坏")
        for count, tone in [(1, "warning"), (3, "orange"), (8, "error")]:
            qr = dict(label="旧标签", issues=["项目%d" % i for i in range(count)], level="bad")
            a._qc_results["sample"] = qr
            a._apply_view()
            self.assertEqual(a.model.value("sample", "qc"), f"缺 {count} 项")
            self.assertEqual(qc_color(qr), tone)
        self.assertFalse(a.logtxt.isVisible())
        height = a.tree.height()
        a.log_toggle.click()
        a.application.processEvents()
        self.assertTrue(a.logtxt.isVisible())
        self.assertLess(a.tree.height(), height)
        a.log_toggle.click()
        a.application.processEvents()
        self.assertFalse(a.logtxt.isVisible())
        self.assertGreaterEqual(a.tree.height(), height-2)
        self.assertFalse(a.tree.horizontalScrollBar().isVisible())

    def test_log_text_and_channel_tabs(self):
        a = self.app
        a._clear_log_view()
        log = "09:42:12 [完成] 文档一\n09:43:12 [警告] 渠道繁忙"
        a.logtxt.setPlainText(log)
        a.log_colors.rehighlight()
        self.assertEqual(a.logtxt.toPlainText(), log)
        for i, tone in enumerate(("success", "error")):
            block = a.logtxt.document().findBlockByNumber(i)
            ranges = block.layout().formats()
            self.assertEqual(ranges[1].format.foreground().color().name(), colors[tone])
        with patch("pipeline.load_cfg", return_value={}) as load, patch("webapp._save_cfg") as save:
            window = gui.ApiConfigWindow(a)
            load.assert_called_once_with(use_env=False)
            self.assertEqual(window.tabs.count(), len(gui.API_CONFIG_SCHEMA))
            for i, (service, _, fields) in enumerate(gui.API_CONFIG_SCHEMA):
                window.tabs.setCurrentIndex(i)
                self.assertEqual(set(window.fields[service]), {r[0] for r in fields})
            for channel in ("mineru_api", "paddle_api"):
                editor = window.fields[channel]["tokens"]
                self.assertEqual(editor.add_token().echoMode(), QLineEdit.Password)
            window.fields["paddle_api"]["timeout"].setText("300")
            window._save()
            save.assert_called_once_with({"paddle_api": {"timeout": "300"}})

    def test_add_many_tokens_from_empty_scroll_peek_and_remove(self):
        with (patch("pipeline.load_cfg", return_value={}), patch("webapp._save_cfg") as save,
              patch("ocr_credentials.environment", return_value={})):
            window = gui.ApiConfigWindow(self.app)
            window.setAttribute(Qt.WA_DontShowOnScreen)
            window.show()
            editor = window.fields["mineru_api"]["tokens"]
            self.assertTrue(editor.empty.isVisible())
            for i in range(1, 28):
                QTest.mouseClick(editor.add_button, Qt.LeftButton)
                self.app.application.processEvents()
                key = "token" if i == 1 else f"token_{i}"
                editor.fields[key].setText(f"  demo-{i}  ")
            QTest.qWait(10)
            self.assertFalse(editor.empty.isVisible())
            self.assertEqual(editor.count.text(), "27 个")
            self.assertGreaterEqual(editor.scroll.height(), 3 * 34)
            bar = editor.scroll.verticalScrollBar()
            self.assertGreater(bar.maximum(), 0)
            self.assertLessEqual(bar.maximum() - bar.value(), 1)
            field = editor.fields["token_27"]
            self.assertEqual(field.accessibleName(), "Token AA")
            self.assertEqual(field.echoMode(), QLineEdit.Password)
            peek = editor.rows["token_27"].findChild(QPushButton, "quiet")
            QTest.mousePress(peek, Qt.LeftButton)
            self.assertEqual(field.echoMode(), QLineEdit.Normal)
            QTest.mouseRelease(peek, Qt.LeftButton)
            self.assertEqual(field.echoMode(), QLineEdit.Password)
            QTest.mouseClick(editor.rows["token_26"].findChild(QPushButton, "tokenRemove"), Qt.LeftButton)
            self.assertNotIn("token_26", editor.fields)
            self.assertEqual(editor.count.text(), "26 个")
            window._save()
            expected = {"token": "demo-1", **{f"token_{i}": f"demo-{i}" for i in range(2, 28) if i != 26}}
            save.assert_called_once_with({"mineru_api": expected})

    def test_delete_middle_token_duplicate_and_cancel_never_save_other_fields(self):
        cfg = {"mineru_api": {"token": "first", "token_2": "second", "token_3": "third"},
               "paddle_api": {"token": "one"}}
        with (patch("pipeline.load_cfg", return_value=cfg), patch("webapp._save_cfg") as save,
              patch("ocr_credentials.environment", return_value={})):
            window = gui.ApiConfigWindow(self.app)
            editor = window.fields["mineru_api"]["tokens"]
            editor.remove_token("token_2")
            self.assertEqual(editor.changes(), {"token_2": None})
            self.assertEqual(editor.fields["token_3"].text(), "third")
            editor.add_token().setText(" third ")
            window.tabs.setCurrentIndex(1)
            window._save()
            save.assert_not_called()
            self.assertEqual(window.tabs.currentIndex(), 0)
            self.assertIn("B 和 C", editor.error.text())
            self.assertNotIn("third", editor.error.text())
            editor.remove_token("token_2")
            self.assertTrue(editor.error.isHidden())
            paddle = window.fields["paddle_api"]["tokens"]
            paddle.remove_token("token")
            self.assertFalse(paddle.fields)
            window._save()
            save.assert_called_once_with({"mineru_api": {"token_2": None}, "paddle_api": {"token": None}})
            window = gui.ApiConfigWindow(self.app)
            window.fields["mineru_api"]["tokens"].remove_token("token")
            window.reject()
            self.assertEqual(save.call_count, 1)

    def test_environment_only_tokens_cannot_be_copied_or_removed_in_editor(self):
        env = {"token_3": "PADDLE_API_TOKEN_3", "token_5": "PADDLE_API_TOKEN_5"}
        cfg = {"paddle_api": {"token_3": "local"}}
        with (patch("pipeline.load_cfg", return_value=cfg), patch("webapp._save_cfg") as save,
              patch("ocr_credentials.environment", side_effect=lambda ch: env if ch == "paddle" else {})):
            window = gui.ApiConfigWindow(self.app)
            editor = window.fields["paddle_api"]["tokens"]
            field = editor.fields["token_5"]
            self.assertEqual(field.text(), "")
            self.assertTrue(field.isReadOnly())
            self.assertFalse(editor.rows["token_5"].findChild(QPushButton, "tokenRemove").isEnabled())
            editor.remove_token("token_3")
            self.assertTrue(editor.fields["token_3"].isReadOnly())
            editor.add_token().setText("added")
            window._save()
            save.assert_called_once_with({"paddle_api": {"token_3": None, "token": "added"}})

    def test_external_config_edit_updates_sidebar_and_releases_waiting_claims_once(self):
        import ocr_credentials
        path = self.root / "channels.local.json"
        with (patch.object(gui.pipeline_io, "LOCAL_CFG", str(path)),
              patch.object(gui.pipeline_io, "load_cfg", return_value={"paddle_api": {"token_3": "demo"}}) as load):
            self.app._reload_channel_config()
            self.assertEqual(self.app._ocr_routes["paddle"], ("paddle:C",))
            old = ocr_credentials.revision("paddle")
            load.return_value = {"paddle_api": {"token_4": "fourth", "token_7": "seventh"}}
            path.write_text("{}", encoding="utf-8")
            self.app._reload_channel_config(external=True)
            self.app._reload_channel_config(external=True)
            self.assertEqual(self.app._ocr_routes["paddle"], ("paddle:D", "paddle:G"))
            self.assertEqual(load.call_count, 2)
            self.assertEqual(ocr_credentials.revision("paddle"), old + 1)

    def test_sidebar_counts_arbitrary_tokens_and_inflight_removed_lane(self):
        side = self.app.sidebar
        snapshot = {"mineru:B": {"queued": 2, "running": 5}, "mineru:AA": {"upload": 1}}
        with patch.object(gui.ocr_capacity, "cloud_snapshot", return_value=snapshot):
            side.set_capacity({"mineru": ("mineru", "mineru:C", "mineru:D", "mineru:AA"),
                               "paddle": ()}, [])
            self.assertIn("×4", side.provider_names["mineru"].text())
            self.assertEqual(side.providers[0][1].text(), "3 / 8")
            self.assertEqual(side.prefetch_label.text(), "预排 3/24")
            tip = side.queue_labels["mineru"].toolTip()
            self.assertIn("AA 路  上传 1", tip)
            self.assertIn("解析中 5  ·  已移除", tip)
            self.assertIn("未配置", side.queue_labels["paddle"].text())

    def test_dual_lane_hover_and_one_lane_cooling(self):
        from desktop.ocr_dispatch import Activity
        side = self.app.sidebar
        queues = dict.fromkeys(gui.CH, Activity(2, 15, 0, 0, 0))
        routes = {key: (key, key + ":B") for key in ("mineru", "paddle")}
        ticket = gui.ocr_capacity.CloudJob("mineru:B", lambda state: None)
        self.addCleanup(ticket.close)
        ticket.observe("pending")
        snapshot = gui.ocr_capacity.cloud_snapshot()
        snapshot["mineru:B"]["upload"] = 2
        with (patch.object(gui.ocr_capacity, "delay", side_effect=lambda ch: 20 if ch == "mineru" else 0),
              patch.object(gui.ocr_capacity, "cloud_snapshot", return_value=snapshot)):
            side.set_capacity(routes, [queues])
            self.assertIn("×2", side.provider_names["mineru"].text())
            self.assertNotIn("×2", side.provider_names["dots"].text())
            self.assertEqual(side.providers[0][1].text(), "3 / 8")
            self.assertNotIn("暂缓", side.queue_labels["mineru"].text())
            tip = side.queue_labels["mineru"].toolTip()
            self.assertIn("A 路  上传 0  ·  待确认 0  ·  云端排队 0  ·  解析中 0  ·  暂缓 20s",tip)
            self.assertIn("B 路  上传 2  ·  待确认 0  ·  云端排队 1",tip)
        ticket.close()
        self.assertEqual(gui.ocr_capacity.cloud_count("mineru:B"), 0)

    def test_old_backlog_distinguishes_receipt_checks_from_upload_and_processing(self):
        from desktop.ocr_dispatch import Activity
        side = self.app.sidebar
        stats = dict.fromkeys(gui.CH, Activity(125, 15, 0, 0, 0))
        stats["mineru"] = Activity(1233, 15, 60, 47, 0)
        snapshot = {"mineru": {"unconfirmed": 300, "queued": 36, "running": 11}}
        with patch.object(gui.ocr_capacity, "cloud_snapshot", return_value=snapshot):
            side.set_capacity({}, [stats])
            self.assertEqual(side.prefetch_label.text(), "预排 336/24")
            self.assertEqual(side.providers[0][1].text(), "336 / 8")
            self.assertIn("待续查 300", side.queue_labels["mineru"].toolTip())
            self.assertIn("解析中 11", side.queue_labels["mineru"].toolTip())
            self.assertIn("预排已满", side.queue_labels["paddle"].toolTip())
            side.set_capacity({}, [stats])
            self.assertEqual(side.providers[0][2].value(), 8)

    def test_mineru_autodetection_and_manual_pack_roundtrip(self):
        for old, selection, expected in [("", "east_slavic", "east_slavic"),
                                         ("korean", "auto", "auto"),
                                         ("japan", "latin", "latin"),
                                         ("auto", None, "custom_pack")]:
            config = {"mineru_api": {"language": old, "token": "not copied"}}
            with self.subTest(old=old), patch("pipeline.load_cfg", return_value=config), \
                    patch("webapp._save_cfg") as save:
                window = gui.ApiConfigWindow(self.app)
                selector = window.fields["mineru_api"]["language"]
                self.assertEqual(selector.currentData(), old or "auto")
                version = window.fields["mineru_api"]["model_version"]
                original = version.currentIndex()
                version.setCurrentText("MinerU-HTML")
                self.assertFalse(selector.isEnabled())
                version.setCurrentIndex(original)
                self.assertTrue(selector.isEnabled())
                if selection is None:
                    selector.setEditText("custom_pack")
                else:
                    selector.setCurrentIndex(selector.findData(selection))
                window._save()
                save.assert_called_once_with({"mineru_api": {"language": expected}})

    def test_background_scan_language_filter_and_stale_results(self):
        a = self.app
        with patch.object(gui, "scan_docs", return_value={"ru": paper(), "fr": paper(), "pt": paper()}), \
                patch.object(gui.qc, "qc_cached", side_effect=lambda doc, **kw: {
                    "label":"✔", "level":"", "language":{"ru":"俄语","fr":"法语","pt":"葡萄牙语"}[doc]}):
            a.refresh_deferred()
            self.wait_until(lambda: not a._scanning and not a._qc_pending)
        a._accept_scan(a._scan_gen-1, ({"old": paper()}, {}), None)
        a._qc_queue.put((a._qc_generation-1, "ru", {"language": "未知"}))
        a._pump()
        for code, language in (("ru", "俄语"), ("fr", "法语"), ("pt", "葡萄牙语")):
            a.lang_box.setCurrentIndex(a.lang_box.findData(language))
            self.assertEqual(a.model.rows, (code,))
        self.assertEqual(a.qc_checked, 3)

    def test_language_filter_and_finished_job_survive_overlapping_refresh(self):
        a = self.app
        a._qc_results["sample"] = {"language": "法语", "level": "bad"}
        a.lang_box.setCurrentIndex(a.lang_box.findData("法语"))
        self.assertEqual(a._selected(), ["sample"])
        a._scanning = True
        quality = {"language": "法语", "label": "✔"}
        record = {"doc": "sample", "ok": True}
        a._accept_result((self.ws.root, "sample", paper("完成"), quality, record), None)
        with patch.object(a, "_start_qc_loader"):
            a._accept_scan(a._scan_gen, ({"sample": paper("未完成")}, {}), None)
        self.assertEqual(a._selected(), ["sample"])
        self.assertEqual(a.model.value("sample", "state"), "完成")
        self.assertEqual(a.hist["sample"], [record])
        a._qc_queue.put((a._qc_generation, "sample", dict(quality, level="bad")))
        a._drain_qc()
        self.assertEqual(a.stats["未通过"], 1)
        self.assertEqual(a.qc_checked, 1)

    def test_ru_note_immediately_changes_filter_and_survives_late_worker_results(self):
        a = self.app
        clean = dict(language="俄语", level="", label="✔", issues=[], has_manual_note=False,
                     field_status={"volume": "extracted"}, source_note="", source_warnings=[])
        a._qc_results["sample"] = clean
        a._recount()
        a.filter_box.setCurrentIndex(a.filter_box.findData("未通过"))
        self.assertFalse(a.model.rows)
        a._save_note("sample", "核对作者")
        self.assertEqual(a.stats["未通过"], 1)
        self.assertEqual(a.model.rows, ("sample",))
        self.assertEqual(a.model.value("sample", "qc"), "未通过")
        self.assertEqual(qc_color(a._qc_results["sample"]), "error")
        a._qc_queue.put((a._qc_generation, "sample", clean))
        a._drain_qc()
        self.assertEqual(a.stats["未通过"], 1)
        a._accept_result((self.ws.root, "sample", paper(), clean, {"ok": True}), None)
        marked = a._qc_results["sample"]
        self.assertTrue(marked["has_manual_note"])
        self.assertEqual(a.stats["未通过"], 1)
        self.assertFalse(clean["issues"])
        a._save_note("sample", "")
        self.assertFalse(a.model.rows)
        self.assertEqual(a.stats["未通过"], 0)
        a._accept_result((self.ws.root, "sample", paper(), marked, {"ok": True}), None)
        self.assertEqual(a._qc_results["sample"]["label"], "✔")
        self.assertEqual(a.stats["未通过"], 0)
        a._qc_results["sample"] = dict(clean, source_note="刊载信息需核对", source_warnings=["页码冲突"])
        a._save_note("sample", "复核刊头")
        a._save_note("sample", "")
        self.assertEqual(a.stats["未通过"], 1)
        self.assertEqual(a.model.value("sample", "qc"), "未通过")
        self.assertEqual(a.model.value("sample", "note"), "刊载信息需核对")

    def test_during_batch_only_completed_document_is_reloaded(self):
        a = self.app
        a.runner.queued.add("other")
        record = {"doc": "sample", "ok": False, "ocr_s": 2}
        result = dict(label="✘", level="bad", issues=["作者"], language="法语")
        with patch.object(gui, "scan_document", return_value=paper("缺渠道")), \
                patch.object(gui.qc, "qc_cached", return_value=result), patch.object(gui, "scan_docs") as scan:
            a._result_worker(self.ws, "sample", "sample.pdf", record)
            a._pump()
            scan.assert_not_called()
        self.assertEqual(a.model.value("sample", "state"), "失败")
        self.assertEqual(a.model.value("sample", "language"), "法语")
        self.assertEqual(a.model.value("sample", "runs"), "1 次")
        self.assertEqual(a.model.value("sample", "timing"), "2s / 0s")
        self.assertEqual(a._selected(), ["sample"])

    def test_archive_cancel_then_restore_in_temporary_workspace(self):
        a = self.app
        pdf = Path(self.ws.uploads, "sample.pdf")
        pdf.write_bytes(b"sample")
        a._save_note("sample", "人工备注")
        with patch.object(gui.QMessageBox, "question", return_value=gui.QMessageBox.Yes), patch.object(gui.QInputDialog, "getText") as reason, \
                patch.object(gui.QMessageBox, "information"), patch.object(a, "refresh_deferred"):
            reason.return_value = ("", False)
            a._archive_selected()
            self.assertTrue(pdf.is_file())
            reason.return_value = ("复核完成", True)
            a._archive_selected()
            self.assertFalse(pdf.exists())
            win = gui.ArchiveWindow(a)
            self.assertEqual(len(win.items), 1)
            self.assertEqual(win.items[0]["reason"], "复核完成")
            win.tree.selectRow(0)
            win._restore()
            self.assertEqual(pdf.read_bytes(), b"sample")
            self.assertEqual(gui.load_notes(self.ws.notes), {"sample": "人工备注"})
            self.assertEqual(win.items, [])
            win.close()

    def test_ru_archive_dialog_uses_the_same_count_and_tooltip(self):
        index = gui.archive.load_index(self.ws.archive)
        index["items"]["RU_Tagged"] = dict(doc="RU_Tagged", note="请复核", qc_issues=[])
        index["items"]["KCI_Test"] = dict(doc="KCI_Test", language="韩文", note="已处理", qc_issues=[])
        gui.archive.save_index(index, self.ws.archive)
        window = gui.ArchiveWindow(self.app)
        try:
            self.assertIn("1 篇质检未通过", window.count.text())
            row = next(i for i, item in enumerate(window.items) if item["doc"] == "RU_Tagged")
            self.assertIn("未通过", window.tree.item(row, 5).text())
            self.assertEqual(window.items[row]["note"], window.tree.item(row, 8).toolTip())
        finally:
            window.close()

    def test_same_name_workspace_switch_keeps_paths_and_runners_distinct(self):
        a = self.app
        second = self.root / "other" / "sample"
        second.mkdir(parents=True)
        original = a.runner
        with patch.object(gui.QFileDialog, "getExistingDirectory", return_value=str(second)), \
                patch.object(a, "refresh_deferred"):
            a._new_workspace()
            self.assertNotEqual(a.workspace.name, self.ws.name)
            self.assertNotEqual(a.runner, original)
            self.assertEqual(Path(a.workspace.root), second)
            self.assertFalse(a._selected())
            a.workspace_box.setCurrentText(self.ws.name)
            self.assertIs(a.runner, original)

    def test_workspace_argument_with_reserved_basename_keeps_main_distinct(self):
        workspace = gui.workspaces.custom_workspace(str(self.root / "external" / "main")).ensure()
        with patch.object(gui.threading.Thread, "start"):
            a = gui.App(workspace=workspace, autoload=False)
        try:
            self.assertFalse(a.workspace.is_main)
            self.assertEqual(a.workspace_box.currentText(), a.workspace.name)
            self.assertEqual(a._workspace(a.workspace.name).root, workspace.root)
            self.assertEqual(a._workspace("main").root, gui.ROOT)
        finally:
            a.close()

    def test_rates_connected_for_shared_ner_and_review_model(self):
        rows = [(stage, "shared", "model", 5, 11, 2, 13, 0, 0.1, 0, 2.0, 4.0)
                for stage in ("ner", gui.stages.ACTIVE_METADATA_ID)]
        book = Mock()
        win = gui.RatesWindow(self.app, book, rows)
        win.table.cellWidget(0, 7).setText("1.5")
        self.assertEqual(win.table.cellWidget(1, 7).text(), "1.5")
        win._save()
        book.rates.assert_called_once_with({("shared", "model"): [1.5, 4.0]})
