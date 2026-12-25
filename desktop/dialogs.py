"""Modal editors keep each operation bound to the workspace it was opened in."""
import os
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog,
                               QFormLayout, QFrame, QLayout, QLineEdit, QMessageBox, QPlainTextEdit, QScrollArea,
                               QSizePolicy, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

import archive
import ocr_capacity
import ocr_credentials as credentials
import qc
import stages
from .theme import colors, box, button, icon, label, rule


def confirm(parent, title, text):
    return QMessageBox.question(parent, title, text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes


class Editor(QDialog):
    def __init__(self, app, title, width):
        super().__init__(app)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.app = app
        self.setWindowTitle(title)
        self.setMinimumWidth(width)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(22, 18, 22, 18)
        self.body.setSpacing(13)
        self.body.addWidget(label(title, "section"))

    def actions(self, title, callback):
        row, line = box(horizontal=True, gap=8)
        line.addStretch()
        line.addWidget(button("取消", self.reject))
        save = button(title, callback, role="primary")
        save.setDefault(True)
        line.addWidget(save)
        self.body.addWidget(row)


class TokenList(QWidget):
    """Edit only local slots. A numbered environment override always wins at runtime."""
    def __init__(self, channel, meta):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.env = credentials.environment(channel)
        self.original = {key: meta[key].strip() for key in credentials.token_keys(meta)
                         if isinstance(meta[key], str) and meta[key].strip()}
        self.fields = {}
        self.rows = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        head, bar = box(horizontal=True, gap=8)
        bar.addWidget(label("访问令牌", "section"))
        self.count = label("", "counter")
        bar.addWidget(self.count, 0, Qt.AlignVCenter)
        bar.addStretch()
        self.add_button = button("添加 Token", self.add_token, "plus", role="link")
        bar.addWidget(self.add_button)
        layout.addWidget(head)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidgetResizable(True)
        self.scroll.setObjectName("tokenScroll")
        content, self.stack = box(name="tokenRows", gap=7)
        self.stack.setAlignment(Qt.AlignTop)
        self.stack.setSizeConstraint(QLayout.SetMinAndMaxSize)
        self.scroll.setWidget(content)
        layout.addWidget(self.scroll)
        self.empty = label("尚未配置令牌，点击「添加 Token」后粘贴。", "small")
        layout.addWidget(self.empty)
        self.hint = label(f"不同令牌可同时处理不同文献，共享本渠道的 {ocr_capacity.PREFETCH_PER_CHANNEL} 个预排名额。", "small")
        layout.addWidget(self.hint)
        self.error = label("", "tokenError")
        self.error.hide()
        layout.addWidget(self.error)
        layout.addWidget(rule())
        for key in credentials.token_keys(self.original.keys() | self.env.keys()):
            self._insert(key, self.original.get(key, ""))
        self._refresh()

    def _insert(self, key, value):
        name = credentials.label(credentials.token_number(key))
        row, line = box(horizontal=True, gap=6)
        badge = label(name, "tokenId")
        badge.setAlignment(Qt.AlignCenter)
        badge.setFixedSize(34, 34)
        line.addWidget(badge)
        field = QLineEdit()
        field.setAccessibleName(f"Token {name}")
        field.setEchoMode(QLineEdit.Password)
        field.setPlaceholderText("粘贴 Token")
        field.setText(value)
        field.textChanged.connect(self._refresh)
        line.addWidget(field, 1)
        peek = button("", glyph="eye", role="quiet", tip=f"按住查看 Token {name}")
        peek.setFixedWidth(34)
        peek.pressed.connect(lambda: field.setEchoMode(QLineEdit.Normal))
        peek.released.connect(lambda: field.setEchoMode(QLineEdit.Password))
        remove = button("删除", lambda: self.remove_token(key), role="tokenRemove")
        remove.setAccessibleName(f"删除 Token {name}")
        if key in self.env:
            source = self.env[key]
            tag = label("环境变量", "counter")
            tag.setToolTip(f"{source} 优先。本机编辑不会修改环境变量。")
            line.addWidget(tag)
            field.setToolTip(tag.toolTip())
            if not value:
                field.setPlaceholderText(source)
                field.setReadOnly(True)
                peek.setEnabled(False)
                remove.setEnabled(False)
                remove.setToolTip("请在环境变量中移除此令牌")
            else:
                remove.setToolTip("只删除本机值，环境变量仍然生效")
        line.addWidget(peek)
        line.addWidget(remove)
        self.rows[key] = row
        self.fields[key] = field
        self.stack.insertWidget(credentials.token_keys(self.rows).index(key), row)
        return field

    def _refresh(self):
        self.error.hide()
        self.hint.setVisible(bool(self.fields))
        self.empty.setVisible(not self.fields)
        self.scroll.setVisible(bool(self.fields))
        self.scroll.setFixedHeight(max(1, min(3, len(self.fields))) * 41 - 6)
        n = sum(bool(field.text().strip()) or key in self.env for key, field in self.fields.items())
        self.count.setText(f"{n} 个")

    def _focus(self, field):
        field.setFocus()
        row = field.parentWidget()
        QTimer.singleShot(0, row, lambda: self.scroll.ensureWidgetVisible(row, 0, 1))

    def add_token(self):
        number = 1
        while credentials.token_key(number) in self.fields:
            number += 1
        field = self._insert(credentials.token_key(number), "")
        self._refresh()
        self._focus(field)
        return field

    def remove_token(self, key):
        if self.fields[key].isReadOnly():
            return
        row = self.rows.pop(key)
        self.stack.removeWidget(row)
        row.hide()
        self.fields.pop(key).clear()
        row.deleteLater()
        if key in self.env:
            self._insert(key, "")
        self._refresh()

    def changes(self):
        values = {k: f.text().strip() for k, f in self.fields.items() if f.text().strip()}
        changes = {k: values.get(k) for k in self.original.keys() | values.keys()
                   if values.get(k) != self.original.get(k)}
        seen = {}
        for key in credentials.token_keys(values):
            value = values[key]
            other = seen.setdefault(value, key)
            if other != key and (key in changes or other in changes):
                first, second = (credentials.label(credentials.token_number(k)) for k in (other, key))
                self.hint.hide()
                self.error.setText(f"Token {first} 和 {second} 重复，请修改或删除其中一个。")
                self.error.show()
                self._focus(self.fields[key if key in changes else other])
                return None
        return changes


class ApiConfigWindow(Editor):
    def __init__(self, app):
        super().__init__(app, "OCR 渠道配置", 590)
        import pipeline
        # Environment overrides must never be copied into the local JSON file.
        cfg = pipeline.load_cfg(use_env=False)
        self.fields = {}
        self.original = {}
        self.tabs = QTabWidget()
        self.body.addWidget(self.tabs)
        for section, title, fields in app.api_schema:
            panel = QWidget()
            form = QFormLayout(panel)
            form.setContentsMargins(18, 16, 18, 16)
            form.setHorizontalSpacing(24)
            form.setVerticalSpacing(11)
            self.tabs.addTab(panel, title.replace(" 云端 API", ""))
            self.fields[section] = {}
            for key, caption, kind in fields:
                if kind == "tokens":
                    field = TokenList(section.removesuffix("_api"), cfg.get(section) or {})
                    field.setAccessibleName(caption)
                    self.fields[section][key] = field
                    form.addRow(field)
                    continue
                value = cfg.get(section, {}).get(key)
                text = "" if value is None else str(value)
                if section == "mineru_api" and key == "language":
                    field = QComboBox()
                    field.setEditable(True)
                    field.setInsertPolicy(QComboBox.NoInsert)
                    for code, title in (("auto", "自动检测 · 按篇选择"), ("korean", "韩语 · korean"),
                                        ("east_slavic", "俄语 · east_slavic"), ("latin", "法语 / 葡萄牙语 · latin"),
                                        ("en", "英语 · en"), ("ch", "中文 · ch")):
                        field.addItem(title, code)
                    code = text.strip() or "auto"
                    if field.findData(code) < 0:
                        field.addItem(code, code)
                    field.setCurrentIndex(field.findData(code))
                    field.setToolTip("先读 PDF 文本层。扫描件或语种不明时使用服务端默认值。也可输入其他 MinerU 语言包代码。")
                    model = self.fields[section]["model_version"]
                    field.setEnabled(model.currentText() != "MinerU-HTML")
                    model.currentTextChanged.connect(
                        lambda version, selector=field: selector.setEnabled(version != "MinerU-HTML"))
                elif kind == "bool":
                    field = QCheckBox()
                    field.setChecked(bool(value))
                elif isinstance(kind, tuple):
                    field = QComboBox()
                    field.addItems(kind)
                    if text and text not in kind:
                        field.addItem(text)
                    field.setCurrentIndex(field.findText(text))
                else:
                    field = QLineEdit(text)
                field.setAccessibleName(caption)
                self.fields[section][key] = field
                self.original[section, key] = self._value(field)
                form.addRow(caption, field)
        self.body.addWidget(label("仅保存在本机。已提交的任务沿用原令牌，未上传的任务使用更新后的令牌。", "small"))
        self.actions("保存配置", self._save)

    @staticmethod
    def _value(widget):
        if isinstance(widget, QCheckBox):
            return widget.isChecked()
        if isinstance(widget, QComboBox):
            if widget.isEditable():
                i = widget.findText(widget.currentText())
                return widget.itemData(i) if i >= 0 else widget.currentText().strip() or "auto"
            return widget.currentText()
        return widget.text()

    def _save(self):
        updates = {}
        for section, _, fields in self.app.api_schema:
            for key, caption, kind in fields:
                field = self.fields[section][key]
                if kind == "tokens":
                    changes = field.changes()
                    if changes is None:
                        self.tabs.setCurrentIndex(list(self.fields).index(section))
                        return
                    if changes:
                        updates.setdefault(section, {}).update(changes)
                    continue
                value = self._value(field)
                if value == self.original[section, key]:
                    continue
                if kind == "int" and not (value.isdecimal() and int(value) > 0):
                    self.tabs.setCurrentIndex(list(self.fields).index(section))
                    field.setFocus()
                    QMessageBox.warning(self, "配置未保存", f"{caption}须为正整数。")
                    return
                updates.setdefault(section, {})[key] = value
        if updates:
            try:
                import webapp
                webapp._save_cfg(updates)
            except Exception as exc:
                QMessageBox.critical(self, "保存失败", str(exc))
                return
            self.app._log("[配置] 渠道配置已保存，下一篇新任务生效")
        self.accept()


class FlowWindow(Editor):
    def __init__(self, app):
        super().__init__(app, "自定义重跑阶段", 530)
        self.checks = {}
        docs = app._selected()
        available = stages.availability(docs[0], app.workspace.out) if docs else {}
        self.body.addWidget(label("按处理顺序执行勾选项。缺少的上游产物需先生成或在本轮一并生成。", "small"))
        form = QFormLayout()
        form.setHorizontalSpacing(20)
        form.setVerticalSpacing(7)
        self.body.addLayout(form)
        for sid, group, name, hint, *_ in stages.STAGES:
            if sid == stages.ACTIVE_METADATA_ID:
                name, hint = "字段抽取 + 疑点筛查", "韩语二分类，俄、法、葡核对 OCR 读法"
            elif sid == "ner":
                name, hint = "NER 实体抽取", "独立调用外部模型"
            check = QCheckBox(name)
            check.setChecked(sid in app.stage_ids)
            self.checks[sid] = check
            _, missing, _ = available.get(sid, (True, [], None))
            detail = label("首篇缺少 " + "、".join(missing) if missing else hint, "small")
            detail.setWordWrap(True)
            check.setToolTip(group + "  ·  " + hint)
            form.addRow(check, detail)
            if sid == stages.ACTIVE_METADATA_ID:
                self.review = QCheckBox("AI 复核")
                self.review_hint = label("", "small")
                self.review_hint.setWordWrap(True)
                form.addRow(self.review, self.review_hint)
        self.body.addWidget(rule())
        row, line = box(horizontal=True, gap=6)
        line.addWidget(button("全选", lambda: self._set(stages.ORDER, True), role="quiet"))
        line.addWidget(button("清空", lambda: self._set((), False), role="quiet"))
        self.review_only = button("只选字段抽取 + AI 复核", lambda: self._set(stages.META_IDS, True), role="link")
        line.addWidget(self.review_only)
        line.addStretch()
        self.body.addWidget(row)
        self.flow = label("", "muted")
        self.flow.setWordWrap(True)
        self.flow.setMinimumHeight(46)
        self.body.addWidget(self.flow)
        for check in self.checks.values():
            check.toggled.connect(self._sync)
        self.review.toggled.connect(self._review_changed)
        app.reviewAvailabilityChanged.connect(self._review_access)
        self._review_access(app._review_block_reason(docs))
        self.review.setChecked(app.field_review and self.review.isEnabled())
        self._sync()
        self.actions("应用阶段", self._apply)

    def _review_access(self, reason):
        self.review_hint.setText(reason or "仅将二分类命中的疑点送给外部模型")
        for control in (self.review, self.review_only):
            control.setEnabled(not reason)
            control.setToolTip(reason)
        if reason:
            self.review.setChecked(False)

    def _set(self, ids, review):
        for sid, check in self.checks.items():
            check.setChecked(sid in ids)
        self.review.setChecked(review and self.review.isEnabled())

    def _review_changed(self, checked):
        if checked and not self.review.isEnabled():
            self.review.setChecked(False)
            return
        if checked:
            self.checks[stages.ACTIVE_METADATA_ID].setChecked(True)
        self._sync()

    def _sync(self):
        if not self.checks[stages.ACTIVE_METADATA_ID].isChecked():
            self.review.setChecked(False)
        self.ids = [sid for sid, check in self.checks.items() if check.isChecked()]
        self.flow.setText(self.app.flow_text(self.ids, self.review.isChecked()))

    def _apply(self):
        self.app._set_stages(self.ids, field_review=self.review.isChecked())
        self.accept()


class NoteWindow(Editor):
    def __init__(self, app, doc):
        super().__init__(app, "文档备注", 480)
        self.body.addWidget(label(doc, "muted"))
        details = qc.source_details(app._qc_results.get(doc))
        if details:
            source = label("原文核对记录\n" + details, "muted")
            source.setWordWrap(True)
            source.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.body.addWidget(source)
        self.editor = QPlainTextEdit(app._notes.get(doc, ""))
        self.editor.setObjectName("notes")
        self.editor.setPlaceholderText("添加人工复核备注…")
        self.body.addWidget(self.editor)
        self.actions("保存备注", lambda: app._save_note(doc, self.editor.toPlainText(), self))


def table_for(headers):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(38)
    table.horizontalHeader().setFixedHeight(34)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
    return table


def cells(table, row, values):
    for col, value in enumerate(values):
        item = QTableWidgetItem("—" if value is None else str(value))
        item.setToolTip(item.text())
        table.setItem(row, col, item)


class RatesWindow(Editor):
    def __init__(self, app, book, rows):
        super().__init__(app, "调用明细与单价", 740)
        self.book = book
        self.resize(min(1060, app.screen().availableGeometry().width()-32), 430)
        self.body.addWidget(label("工作区累计费用。OCR 按元 / 页计价，模型按元 / 百万 Token 计价。留空表示未计价。", "muted"))
        self.table = table = table_for(("阶段", "渠道 / 模型", "次数", "输入或页数", "输出",
                                       "未计价", "估算金额", "输入或页单价", "输出单价"))
        self.body.addWidget(table, 1)
        self.fields = {}
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            sid, channel, model, count, a, b, _, pages, fee, missing, x, y = row
            ocr = sid == "acquire"
            stage = {"acquire":"OCR", "layoutx_live":"AI 复核", "ner":"NER"}.get(sid, sid)
            cells(table, i, (stage, f"{channel} {model}", count, pages if ocr else a, b, missing,
                             f"¥{fee:.4f}" if fee is not None else None))
            for j, value in enumerate((x,) if ocr else (x, y)):
                edit = QLineEdit("" if value is None else str(value))
                edit.setPlaceholderText("未设置")
                edit.setAccessibleName(f"{channel} {model} " + ("输出" if j else "输入") + "单价")
                key = channel, model
                fields = self.fields.setdefault(key, [None, None])
                if fields[j] is None:
                    fields[j] = edit
                else:
                    # NER and AI review may use the same model and share its rate.
                    fields[j].textChanged.connect(edit.setText)
                    edit.textChanged.connect(fields[j].setText)
                table.setCellWidget(i, 7+j, edit)
        for i, width in enumerate((75, 208, 62, 102, 74, 70, 95, 122, 101)):
            table.setColumnWidth(i, width)
        table.horizontalHeader().setStretchLastSection(True)
        self.actions("保存并重算", self._save)

    def _save(self):
        try:
            self.book.rates({key: [float(edit.text()) if edit and edit.text().strip() else None
                                   for edit in pair] for key, pair in self.fields.items()})
        except ValueError:
            QMessageBox.warning(self, "单价", "请填写非负数字或留空。")
            return
        except Exception as exc:
            QMessageBox.critical(self, "保存失败", str(exc))
            return
        self.accept()


class ArchiveWindow(Editor):
    COLUMNS = (("doc", 123, "文档 ID"), ("title", 218, "标题"), ("journal", 104, "刊名"),
               ("year", 58, "年"), ("language", 65, "语言"), ("qc", 126, "归档时质检"),
               ("when", 143, "归档时间"), ("reason", 114, "归档原因"), ("note", 90, "备注"))

    def __init__(self, app):
        super().__init__(app, "已归档文献", 720)
        self.workspace = app.workspace
        self.resize(min(1110, app.screen().availableGeometry().width()-42), 555)
        top, row = box(horizontal=True, gap=10)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索文档 ID、标题或期刊")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search"), QLineEdit.LeadingPosition)
        self.count = label("", "muted")
        row.addWidget(self.search)
        row.addWidget(self.count)
        row.addStretch()
        row.addWidget(button(" 刷新", self.refresh, "refresh"))
        row.addWidget(button(" 打开归档目录", lambda: app._open(self.workspace.archive), "folder"))
        self.body.addWidget(top)
        self.tree = table_for([title for _, _, title in self.COLUMNS])
        self.tree.doubleClicked.connect(self._open_item)
        self.body.addWidget(self.tree, 1)
        bottom, row = box(horizontal=True, gap=9)
        row.addWidget(button(" 打开产物", self._open_item, "eye", role="primary"))
        row.addWidget(button("恢复选中", self._restore))
        row.addWidget(button(" 导出清单", self._export, "export"))
        self.hint = label("双击打开对照查看器", "small")
        self.hint.setWordWrap(True)
        row.addWidget(self.hint, 1)
        row.addWidget(button("关闭", self.reject))
        self.body.addWidget(bottom)
        self.search.textChanged.connect(self.refresh)
        self.refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "tree"):
            self._fit_columns()

    def _fit_columns(self):
        available = self.tree.viewport().width()
        ratio = available / sum(width for _, width, _ in self.COLUMNS)
        for i, (_, width, _) in enumerate(self.COLUMNS):
            self.tree.setColumnWidth(i, int(ratio * width))
        self.tree.horizontalHeader().setStretchLastSection(True)

    def refresh(self):
        try:
            self.items = archive.list_items(arch_root=self.workspace.archive, q=self.search.text().strip())
        except (ValueError, OSError) as exc:
            QMessageBox.critical(self, "读取归档失败", str(exc))
            self.items = []
        self.tree.setRowCount(len(self.items))
        bad = 0
        for row, record in enumerate(self.items):
            quality = archive.quality_label(record, counts=True)
            values = dict(record, qc=quality, when=(record.get("archived_at") or "").replace("T", " ")[:16],
                          note=archive.display_note(record), reason=record.get("reason") or record.get("note") or "—")
            cells(self.tree, row, [values.get(key) for key, *_ in self.COLUMNS])
            if quality != "通过":
                bad += 1
                self.tree.item(row, 5).setForeground(QColor(colors["error"]))
        self.count.setText(f"共 {len(self.items)} 篇  ·  {bad} 篇质检未通过")
        self._fit_columns()

    def _selected(self):
        return [self.items[index.row()] for index in self.tree.selectionModel().selectedRows()]

    def _open_item(self):
        for item in self._selected():
            doc = item["doc"]
            path = os.path.join(self.workspace.archive, doc, "out", "viewer_compare.html")
            if os.path.isfile(path):
                self.app._open(path)
            else:
                self.hint.setText(f"{doc} 没有对照查看器")

    def _restore(self):
        items = self._selected()
        if not items:
            return
        if not confirm(self, "恢复归档", f"将 {len(items)} 篇搬回当前工作区？\n\n"
                       + "\n".join(it["doc"] for it in items[:10])):
            return
        messages = []
        ws = self.workspace
        for item in items:
            doc = item["doc"]
            try:
                ok, msg = archive.restore_doc(doc, out_root=ws.out, up_root=ws.uploads,
                                              arch_root=ws.archive, keep_note=True)
                messages.append(("已恢复 " if ok else "未恢复 ") + doc + "  " + msg)
                if ok:
                    qc.clear_cache(doc)
                    if item.get("note"):
                        self.app._save_note(doc, item["note"])
            except Exception as exc:
                messages.append(f"{doc} 恢复失败  {exc}")
        QMessageBox.information(self, "恢复结果", "\n".join(messages))
        self.refresh()
        self.app.refresh_deferred()

    def _export(self):
        if not self.items:
            QMessageBox.information(self, "没有可导出的内容", "当前清单为空。")
            return
        path, fmt = QFileDialog.getSaveFileName(self, "导出已归档文献清单",
                                                time.strftime("已归档文献_%Y%m%d"),
                                                "Markdown (*.md);;CSV (*.csv)")
        if not path:
            return
        if not path.lower().endswith((".md", ".csv")):
            path += ".csv" if fmt.startswith("CSV") else ".md"
        csv = path.lower().endswith(".csv")
        try:
            body = archive.export_csv(self.items) if csv else archive.export_markdown(self.items)
            with open(path, "w", encoding="utf-8-sig" if csv else "utf-8") as fh:
                fh.write(body)
            self.hint.setText(f"已导出 {len(self.items)} 篇")
        except Exception as exc:
            QMessageBox.critical(self, "导出失败", str(exc))
