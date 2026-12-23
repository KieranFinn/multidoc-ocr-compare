"""Qt interaction tests. Isolated fixtures, no live jobs, OCR or model calls."""
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit, QMainWindow, QTableView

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
        stack.enter_context(patch.object(gui, "PREFS_FP", str(self.root / "prefs.json")))
        stack.enter_context(patch.object(gui.ocr_capacity, "summary", return_value="mineru 1/3 · dots 2/6 · paddle 0/4"))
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
        with patch.object(a, "_run_stages") as run:
            a.btn_review.click()
            run.assert_called_once_with(list(gui.stages.LEAN_IDS), "二分类 + AI 复核", field_review=True)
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

    def test_stage_menu_default_force_and_custom_flow(self):
        a = self.app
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
            self.assertEqual(window.fields["mineru_api"]["token"].echoMode(), QLineEdit.Password)
            window.fields["paddle_api"]["timeout"].setText("300")
            window._save()
            save.assert_called_once_with({"paddle_api": {"timeout": "300"}})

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
