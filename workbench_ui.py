"""PySide6 layout and status widgets for the multilingual document workbench."""
import re
import time
from math import ceil

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (QBoxLayout, QCheckBox, QComboBox, QFrame, QHBoxLayout,
                               QLineEdit, QListView, QMenu, QPlainTextEdit, QProgressBar,
                               QSizePolicy, QSplitter, QToolButton, QVBoxLayout)

from desktop import APP_NAME, SIDEBAR_TITLE
from desktop.table import DocumentTable, Documents, PROVIDERS
from desktop.theme import (application, apply_theme, colors,
                           box, button, icon, label, rule)
from metapy.langid import LABELS
import ocr_capacity
import ocr_credentials


def combo(choices, width=None):
    field = QComboBox()
    field.setView(QListView())
    field.setCursor(Qt.PointingHandCursor)
    field.setMaxVisibleItems(16)
    for choice in choices:
        if isinstance(choice, tuple):
            field.addItem(*choice)
        else:
            field.addItem(choice, choice)
    if width:
        field.setFixedWidth(width)
    return field


class Sidebar(QFrame):
    def __init__(self, app, spaces):
        super().__init__()
        self.setObjectName("sidebar")
        self.setProperty("scheme", app.theme)
        self.app = app
        self.layout_ = layout = QVBoxLayout(self)
        layout.setSpacing(4)
        self.buttons = []
        self.wide = []
        brand, line = box(horizontal=True, margins=(5, 0, 0, 0), gap=7)
        self.mark = label("")
        line.addWidget(self.mark)
        brand.setToolTip(APP_NAME)
        self.brand_title = label(SIDEBAR_TITLE, "brand")
        line.addWidget(self.brand_title)
        line.addStretch()
        self.wide.append(self.brand_title)
        layout.addWidget(brand)
        layout.addSpacing(14)
        app.workspace_box = combo(dict.fromkeys([*spaces, app.workspace.name]))
        app.workspace_box.setObjectName("space")
        app.workspace_box.setAccessibleName("当前工作区")
        app.workspace_box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        app.workspace_box.setCurrentText(app.workspace.name)
        app.workspace_box.currentTextChanged.connect(app._on_workspace)
        layout.addWidget(app.workspace_box)
        self.space_button = button("", glyph="folder", role="side", size=19, tip="切换工作区")
        self.space_button.clicked.connect(self._choose)
        layout.addWidget(self.space_button)
        self.wide.append(app.workspace_box)
        layout.addSpacing(14)
        self.documents = self._nav("解析任务", "documents", lambda: app._switch_view(False))
        self.entities = self._nav("实体视图", "grid", lambda: app._switch_view(True))
        for widget in (self.documents, self.entities):
            widget.setCheckable(True)
        self.documents.setChecked(True)
        self._nav("已归档文献", "archive", app._open_archive_list)
        layout.addSpacing(7)
        layout.addWidget(rule())
        layout.addSpacing(7)
        self._nav("ODPS 差异报告", "report", app._open_report)
        self._nav("浏览器工作台", "web", app._open_webapp)
        layout.addStretch(1)
        meters, stack = box(margins=(7, 0, 7, 12), gap=5)
        title, line = box(horizontal=True)
        line.addWidget(label("OCR 渠道", "sideTitle"))
        line.addStretch()
        self.prefetch_label = label("", "sideSmall")
        line.addWidget(self.prefetch_label)
        stack.addWidget(title)
        self.providers = []
        self.provider_names = {}
        self.queue_labels = {}
        for key, _, name, tone, _ in PROVIDERS:
            item, line = box(horizontal=True, gap=6)
            dot = label("", "dot")
            dot.setFixedSize(7, 7)
            dot.setProperty("tone", tone)
            line.addWidget(dot)
            self.provider_names[key] = label(name, "provider")
            line.addWidget(self.provider_names[key])
            value = label("—", "provider")
            line.addStretch()
            line.addWidget(value)
            stack.addWidget(item)
            meter = QProgressBar()
            meter.setTextVisible(False)
            meter.setFixedHeight(4)
            meter.setProperty("tone", tone)
            stack.addWidget(meter)
            detail = label("", "sideSmall")
            detail.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            detail.hide()
            stack.addWidget(detail)
            self.queue_labels[key] = detail
            self.providers.append((key, value, meter))
        self.wide.append(meters)
        layout.addWidget(meters)
        self.ocr_button = button("", self._show_capacity, "activity", role="side", size=19,
                                 tip="OCR 渠道占用")
        layout.addWidget(self.ocr_button)
        layout.addWidget(rule())
        layout.addSpacing(5)
        self._nav("渠道配置", "settings", app._open_api_config)
        app.btn_restart = self._nav("重启工作台", "restart", app._restart)
        layout.addSpacing(5)
        switch, line = box(name="themes", horizontal=True, margins=(3, 3, 3, 3), gap=2)
        switch.setAccessibleName("界面主题")
        self.theme_choices = {}
        for mode, text, glyph in (("dark", "深色", "moon"), ("light", "浅色", "sun")):
            choice = button(" " + text, glyph=glyph, role="theme", size=16, tip="切换到" + text + "主题")
            choice.setCheckable(True)
            choice.setAutoExclusive(True)
            choice.setAccessibleName(text + "主题")
            choice.clicked.connect(lambda _, m=mode: app._set_theme(m))
            self.theme_choices[mode] = choice
            line.addWidget(choice, 1)
        self.theme_switch = switch
        self.theme_layout = line
        layout.addWidget(switch)
        self.compact = None
        self.adapt(False)

    def _nav(self, text, glyph, action):
        item = button("  " + text, action, glyph, role="side", size=18, tip=text)
        item.setAccessibleName(text)
        self.buttons.append((item, text, glyph))
        self.layout_.addWidget(item)
        return item

    def show_theme(self):
        self.mark.setPixmap(icon("logo").pixmap(32, 32))
        self.theme_switch.setFixedHeight(68 if self.compact else 37)
        self.theme_layout.setDirection(QBoxLayout.TopToBottom if self.compact else QBoxLayout.LeftToRight)
        for mode, choice in self.theme_choices.items():
            choice.setText("" if self.compact else (" 深色" if mode == "dark" else " 浅色"))
            selected = mode == self.app.theme
            choice.setChecked(selected)
            choice.setIcon(icon(choice.property("glyph"), "selectedInk" if selected else "minor"))

    def _choose(self):
        menu = QMenu(self)
        field = self.app.workspace_box
        for i in range(field.count()):
            choice = menu.addAction(field.itemText(i))
            choice.setCheckable(True)
            choice.setChecked(i == field.currentIndex())
            choice.triggered.connect(lambda _, n=i: field.setCurrentIndex(n))
        menu.addSeparator()
        menu.addAction("添加工作区…", self.app._new_workspace)
        menu.exec(self.space_button.mapToGlobal(self.space_button.rect().topRight()))
        menu.deleteLater()

    def _show_capacity(self):
        from PySide6.QtWidgets import QToolTip
        QToolTip.showText(self.ocr_button.mapToGlobal(self.ocr_button.rect().topRight()),
                          self.ocr_button.toolTip(), self.ocr_button)

    def set_capacity(self, routes, stats):
        snapshot = ocr_capacity.cloud_snapshot()
        if snapshot is None:
            snapshot = getattr(self, "_last_cloud", {})
        self._last_cloud = snapshot
        total = sum(row.get(state, 0) for row in snapshot.values()
                    for state in ("upload", "unconfirmed", "queued"))
        lines = []
        names = {key: name for key, _, name, _, _ in PROVIDERS}
        for key, value, meter in self.providers:
            present = {lane: row for lane, row in snapshot.items() if lane.partition(":")[0] == key}
            active, unknown, queued, processing = (
                sum(row.get(state, 0) for row in present.values())
                for state in ("upload", "unconfirmed", "queued", "running"))
            used = active + unknown + queued
            cap = ocr_capacity.PREFETCH_PER_CHANNEL
            waiting = sum(s[key].waiting for s in stats)
            cloud = sum(s[key].cloud for s in stats)
            unmonitored = max(0, unknown + queued + processing - cloud)
            downloads = sum(s[key].downloads for s in stats)
            wait = max((s[key].wait_seconds for s in stats), default=0)
            runtime = max((s[key].elapsed for s in stats), default=0)
            enabled = routes.get(key, (key,))
            lanes = tuple(dict.fromkeys((*enabled, *present)))
            self.provider_names[key].setText(names[key] + (f" ×{len(enabled)}" if len(enabled) > 1 else ""))
            pauses = {lane: ceil(ocr_capacity.delay(lane)) for lane in enabled}
            pause = min(pauses.values(), default=0)
            value.setText(f"{used} / {cap}")
            meter.setRange(0, cap)
            meter.setValue(min(used, cap))
            detail = self.queue_labels[key]
            counts = (("本地", waiting), ("解析中", processing), ("下载", downloads))
            choices = (
                "  ·  ".join(f"{name} {n}" for name, n in counts if n or (name == "解析中" and used)),
                "  ".join(f"{name}{n}" for name, n in counts if n),
                " ".join(f"{name}{n}" for name, n in counts if n and name != "下载"),
            )
            width = meter.width()
            shown = next((s for s in choices if detail.fontMetrics().horizontalAdvance(s) <= width),
                         detail.fontMetrics().elidedText(choices[-1], Qt.ElideRight, width))
            if pause and waiting:
                shown = f"本地 {waiting} · 暂缓 {self.app.duration(pause)}"
            if used >= cap and unmonitored and key != "dots":
                shown = f"待续查 {unmonitored} · 解析中 {processing}"
            elif waiting and total >= ocr_capacity.PREFETCH_TOTAL and used < cap:
                shown = f"预排已满 · 解析中 {processing}"
            elif not enabled and not shown:
                shown = "未配置 Token"
            detail.setText(detail.fontMetrics().elidedText(shown, Qt.ElideRight, width))
            detail.setVisible(bool(shown))
            tip = f"{names[key]}  提前排队 {used} / {cap}  ·  解析中 {processing}"
            tip += f"\n上传中 {active}  ·  待确认 {unknown}  ·  云端排队 {queued}"
            if unmonitored and key != "dots":
                tip += f"\n待续查 {unmonitored} 篇。选中对应工作区的待续跑文献，重新取数可续查原任务。"
            if used >= cap or total >= ocr_capacity.PREFETCH_TOTAL:
                tip += "\n预排已满，暂停新增上传。查询、解析和下载继续。"
            for lane in lanes:
                if lane == key and lanes == (key,) and enabled:
                    continue
                letter = ocr_credentials.lane_label(lane)
                row = snapshot.get(lane, {})
                tip += (f"\n{letter} 路  上传 {row.get('upload', 0)}  ·  待确认 {row.get('unconfirmed', 0)}"
                        f"  ·  云端排队 {row.get('queued', 0)}  ·  解析中 {row.get('running', 0)}")
                if lane not in enabled:
                    tip += "  ·  已移除"
                elif pauses[lane]:
                    tip += f"  ·  暂缓 {self.app.duration(pauses[lane])}"
            tip += f"\n本次云端等待结果 {cloud} 篇 · 下载 {downloads} 篇"
            if runtime:
                tip += f" · 最久运行 {self.app.duration(runtime)}"
            tip += f"\n本地排队 {waiting} 篇"
            if waiting:
                tip += f" · 最久等待 {self.app.duration(wait)}"
            if pause:
                tip += f"\n服务繁忙或限流，{self.app.duration(pause)} 后恢复提交"
            lines.append(tip)
            detail.setToolTip(tip)
            self.provider_names[key].setToolTip(tip)
            value.parentWidget().setToolTip(tip)
            value.setToolTip(tip)
            meter.setToolTip(tip)
        self.prefetch_label.setText(f"预排 {total}/{ocr_capacity.PREFETCH_TOTAL}")
        description = (f"全部工作区提前排队 {total} / {ocr_capacity.PREFETCH_TOTAL}\n"
                       "上传中、待确认和云端排队占位。开始解析后立即腾出名额，下载也不占位。")
        self.prefetch_label.setToolTip(description)
        self.ocr_button.setToolTip(description + "\n\n" + "\n\n".join(lines))

    def adapt(self, compact):
        if self.compact == compact:
            return
        self.compact = compact
        self.setFixedWidth(66 if compact else 198)
        gap = 10 if compact else 14
        self.layout_.setContentsMargins(gap, 18, gap, 13)
        for widget in self.wide:
            widget.setVisible(not compact)
        for widget in (self.space_button, self.ocr_button):
            widget.setVisible(compact)
        for widget, text, _ in self.buttons:
            widget.setText("" if compact else "  " + text)
            widget.setProperty("compact", compact)
            widget.style().unpolish(widget)
            widget.style().polish(widget)

        self.show_theme()

    def show_view(self, entities):
        self.documents.setChecked(not entities)
        self.entities.setChecked(entities)
        self.documents.setIcon(icon("documents", "minor" if entities else "selectedInk"))
        self.entities.setIcon(icon("grid", "selectedInk" if entities else "minor"))


class Activity(QFrame):
    """One progress bar. Idle figures describe the workspace, busy figures the batch."""
    def __init__(self, app):
        super().__init__()
        self.setObjectName("panel")
        self.app = app
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 13, 18, 14)
        layout.setSpacing(15)
        progress, stack = box(gap=8)
        top, line = box(horizontal=True, gap=8)
        self.title = label("工作区完成度", "caption")
        self.fraction = label("—", "caption")
        line.addWidget(self.title)
        line.addStretch()
        line.addWidget(self.fraction)
        stack.addWidget(top)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        stack.addWidget(self.progress)
        self.caption = label("", "small")
        self.caption.setMinimumWidth(1)
        self.caption.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        stack.addWidget(self.caption)
        layout.addWidget(progress, 3)
        self.metrics = []
        for i in range(4):
            layout.addWidget(rule(True))
            metric, col = box(gap=2)
            title, line = box(horizontal=True, gap=6)
            image, text = label(""), label("", "small")
            image.setFixedSize(16, 16)
            line.addWidget(image)
            line.addWidget(text)
            line.addStretch()
            col.addWidget(title)
            number = label("—", "number")
            col.addWidget(number)
            layout.addWidget(metric, 1)
            self.metrics.append((image, text, number))
        self._mode = None

    def update_view(self, runner, report, routes, scanning):
        stats = {r: r.ocr_waits() for r in self.app._runners.values()}
        self.app.sidebar.set_capacity(routes, stats.values())
        with runner.lock:
            pending, finished = len(runner.queued), runner._batch_finished
            remote = self.app._cloud_waits
            running = len(runner.running.keys() - remote.keys())
            stopping = runner._stop_requested
            start = runner._batch_start
        busy = bool(pending or stopping)
        self.app.btn_stop.setVisible(busy)
        self.app.btn_stop.setEnabled(busy and not stopping)
        if busy:
            elapsed = time.monotonic()-start if start is not None else 0
            estimate = finished >= 3 and elapsed >= 10
            duration = self.app.duration(max(1, round(pending*elapsed/finished))) if estimate else "—"
            figures = [("activity", "blue", "运行中", running), ("clock", "waiting", "排队中", pending-running),
                       ("speed", "accent", "篇 / 分钟", f"{60*finished/elapsed:.1f}" if estimate else "—"),
                       ("clock", "warning", "预计剩余", duration)]
            title = "正在停止" if stopping else "本批进度"
            done, total = finished, pending + finished
            caption = "分渠道自动调度"
            if stopping:
                caption = f"已取消排队 {runner._stop_cancelled} 篇"
            elif runner in stats:
                queue = stats[runner]
                channel, _, name, _, _ = max(PROVIDERS, key=lambda p: (
                    queue[p[0]].wait_seconds, queue[p[0]].waiting, queue[p[0]].elapsed))
                state = queue[channel]
                if state.waiting:
                    caption = f"{name} 排队 {state.waiting} 篇  ·  最久等待 {self.app.duration(state.wait_seconds)}"
                elif state.cloud:
                    caption = f"{name} 云端 {state.cloud} 篇  ·  最久运行 {self.app.duration(state.elapsed)}"
                if remote:
                    unconfirmed = sum(v == "已提交" for v in remote.values())
                    waits = (("本地排队", pending-running-len(remote)), ("已提交待确认", unconfirmed),
                             ("云端排队", len(remote)-unconfirmed))
                    caption = "  ·  ".join(f"{text} {count}" for text, count in waits if count > 0)
            tip = report
        else:
            total = len(self.app.docs)
            counts = self.app.stats
            done = counts["完成"]
            figures = [("ok", "success", "已完成", done), ("clock", "muted", "未跑", counts["未跑"]),
                       ("alert", "warning", "缺渠道", counts["缺渠道"]), ("filter", "error", "质检未通过", counts["未通过"])]
            title = "扫描中" if scanning else "工作区完成度"
            caption = f"已质检 {self.app.qc_checked:,} / {self.app.qc_total:,} 篇" if total else "等待载入文档" if scanning else "尚未添加文档"
            tip = ("完成度按任务状态计算。缺渠道统计有 PDF 且至少缺一路 OCR 产物的文档，包含失败和未跑的文档。"
                   "\n质检单独统计，未跑的文档不参与质检。")
        self.title.setText(title)
        self.fraction.setText(f"{done:,} / {total:,}" if total else "—")
        self.progress.setValue(round(1000*done/total) if total else 0)
        self.caption.setText(caption)
        self.setToolTip(tip)
        for (image, text, number), (glyph, color, name, value) in zip(self.metrics, figures):
            if busy != self._mode:
                image.setPixmap(icon(glyph, color).pixmap(16, 16))
                text.setText(name)
            number.setText(f"{value:,}" if isinstance(value, int) else value)
        self._mode = busy


class LogColors(QSyntaxHighlighter):
    """Color the prefix only. The original text stays selectable and copyable."""
    def __init__(self, document):
        super().__init__(document)
        self.update_theme()

    def update_theme(self):
        self.colors = {}
        for key, color in (("time", "muted"), ("warn", "error"), ("pending", "warning"),
                           ("ok", "success"), ("event", "blue")):
            style = QTextCharFormat()
            style.setForeground(QColor(colors[color]))
            self.colors[key] = style
        self.rehighlight()

    def highlightBlock(self, text):
        match = re.match(r"^(\d\d:\d\d:\d\d )(\[[^]\n]{1,25}\])?", text)
        if not match:
            return
        self.setFormat(0, len(match[1]), self.colors["time"])
        event = match[2]
        if event:
            key = ("warn" if re.search("警告|失败|异常|错误", event)
                   else "pending" if "待续跑" in event
                   else "ok" if re.search("完成|成功", event) else "event")
            self.setFormat(len(match[1]), len(event), self.colors[key])


def console(app):
    panel, layout = box(name="panel", margins=(1, 1, 1, 1))
    bar, line = box(horizontal=True, margins=(8, 4, 10, 4), gap=5)
    app.log_toggle = button(" 运行日志", app._toggle_log, "console", role="log", color="accent")
    app.log_toggle.setCheckable(True)
    line.addWidget(app.log_toggle)
    app.log_follow = QCheckBox("自动滚动")
    app.log_follow.setChecked(True)
    app.log_follow.clicked.connect(app._follow_changed)
    app.clear_log = button("清空视图", app._clear_log_view, role="quiet")
    line.addWidget(app.log_follow)
    line.addWidget(app.clear_log)
    line.addStretch()
    app.cost_label = button("成本统计", app._edit_rates, "cost", role="quiet", tip="查看调用明细和设置单价")
    line.addWidget(app.cost_label)
    app.log_arrow = button("", app.log_toggle.click, "up", role="quiet", tip="展开或收起日志")
    line.addWidget(app.log_arrow)
    layout.addWidget(bar)
    app.logtxt = QPlainTextEdit()
    app.logtxt.setObjectName("log")
    app.logtxt.setAccessibleName("运行日志")
    app.logtxt.setReadOnly(True)
    app.logtxt.setMaximumBlockCount(3000)
    app.logtxt.setMinimumHeight(65)
    family = QFont("Consolas")
    family.setPixelSize(13)
    family.setHintingPreference(QFont.PreferNoHinting)
    app.logtxt.setFont(family)
    app.log_colors = LogColors(app.logtxt.document())
    app.logtxt.verticalScrollBar().valueChanged.connect(app._sync_log_follow)
    layout.addWidget(app.logtxt, 1)
    for widget in (app.log_follow, app.clear_log, app.logtxt):
        widget.hide()
    panel.setFixedHeight(44)
    return panel


def navigation(app, spaces):
    frame, outer = box(horizontal=True)
    app.setCentralWidget(frame)
    app.sidebar = Sidebar(app, spaces)
    outer.addWidget(app.sidebar)
    app.body, stack = box(name="workspace", margins=(22, 16, 22, 9), gap=12)
    outer.addWidget(app.body, 1)
    header, line = box(horizontal=True, gap=9)
    app.header_line = line
    app.list_heading = label("解析任务", "heading")
    app.count_lbl = label("0 篇", "counter")
    app.workspace_label = label(app.workspace.name, "muted")
    line.addWidget(app.list_heading)
    app.workspace_label.setAlignment(Qt.AlignCenter)
    app.count_lbl.setAlignment(Qt.AlignCenter)
    app.header_details = QHBoxLayout()
    app.header_details.addWidget(app.workspace_label)
    app.header_details.addWidget(app.count_lbl)
    line.addLayout(app.header_details)
    line.addStretch()
    app.btn_stop = button(" 停止排队", app._stop_batch, "stop", role="danger",
                          tip="取消本地排队的请求，已提交的 OCR 继续取回结果并保存缓存")
    app.btn_retry = button(" 一键重试缺失渠道", app._retry_missing, "retry", role="retry",
                           tip="重试整个工作区缺失的 OCR 渠道，保留已有产物。无需选中文档，提交前会列出各渠道篇数。")
    app.btn_retry.setAccessibleName("一键重试缺失渠道")
    app.btn_refresh = button(" 刷新", app.refresh_deferred, "refresh", tip="重新扫描当前工作区  F5")
    app.btn_directory = button(" 目录", glyph="folder", role="directory", tip="打开目录或添加工作区")
    app.workspace_menu = QMenu(app.btn_directory)
    menu = app.workspace_menu
    menu.addAction(icon("folder"), "打开原稿目录    uploads", lambda: app._open(app.workspace.uploads))
    menu.addAction(icon("folder"), "打开输出目录    out", lambda: app._open(app.workspace.out))
    menu.addSeparator()
    menu.addAction(icon("plus"), "添加工作区…", app._new_workspace)
    app.btn_directory.setMenu(menu)
    for widget in (app.btn_stop, app.btn_retry, app.btn_refresh, app.btn_directory):
        line.addWidget(widget)
    stack.addWidget(header)
    app.activity = Activity(app)
    stack.addWidget(app.activity)
    app.conflict_lbl = label("", "warning")
    app.conflict_lbl.setWordWrap(True)
    app.conflict_lbl.hide()
    stack.addWidget(app.conflict_lbl)
    app.main_panes = QSplitter(Qt.Vertical)
    app.main_panes.setChildrenCollapsible(False)
    app.main_panes.setHandleWidth(10)
    stack.addWidget(app.main_panes, 1)
    panel, content = box(name="panel", margins=(1, 1, 1, 1))
    app.main_panes.addWidget(panel)
    filters, line = box(horizontal=True, margins=(14, 12, 14, 12), gap=9)
    app.search = QLineEdit()
    app.search.setPlaceholderText("搜索文档 ID")
    app.search.setAccessibleName("搜索文档 ID")
    app.search.setToolTip("Ctrl + F 搜索，Esc 清空")
    app.search_icon = app.search.addAction(icon("search"), QLineEdit.LeadingPosition)
    app.search.setClearButtonEnabled(True)
    app.search.setMinimumWidth(116)
    app.search.setMaximumWidth(285)
    line.addWidget(app.search, 3)
    app.filter_box = combo([("全部状态", "全部"), "运行中", "排队", "异常", ("质检未通过", "未通过"),
                            "缺渠道", "待续跑", "失败", "特殊", "未跑", ("未跑 NER", "未跑NER"), "完成"], 118)
    app.filter_box.setAccessibleName("状态筛选")
    app.lang_box = combo([("全部语言", "全部"), *dict.fromkeys(LABELS.values()), "混合", "未知"], 108)
    app.lang_box.setAccessibleName("语言筛选")
    line.addWidget(app.filter_box)
    line.addWidget(app.lang_box)
    app.btn_reset = button("", app._reset_filters, "close", role="quiet", tip="清空所有筛选")
    line.addWidget(app.btn_reset)
    line.addStretch(1)
    app.btn_ent_refresh = button(" 更新实体", app._refresh_entities, "refresh", role="quiet", tip="重读当前工作区的实体")
    app.btn_ent_export = button(" 导出 Excel", app._export_entity_xlsx, "export", tip="导出整个工作区的实体矩阵")
    for widget in (app.btn_ent_refresh, app.btn_ent_export):
        widget.hide()
        line.addWidget(widget)
    content.addWidget(filters)

    app.model = Documents(app)
    app.tree = DocumentTable(app.model)
    app.empty_hint = label("", "muted", app.tree.viewport())
    app.empty_hint.setAlignment(Qt.AlignCenter)
    app.empty_hint.setAttribute(Qt.WA_TransparentForMouseEvents)
    app.empty_hint.setWordWrap(True)
    area = QVBoxLayout(app.tree.viewport())
    area.setContentsMargins(10, 6, 10, 6)
    area.addWidget(app.empty_hint)
    content.addWidget(app.tree, 1)
    content.addWidget(rule())
    actions, row = box(horizontal=True, margins=(14, 11, 14, 11), gap=8)
    app.btn_rerun = QToolButton()
    app.btn_rerun.setObjectName("primary")
    app.btn_rerun.setIcon(icon("run", "onAccent"))
    app.btn_rerun.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    app.btn_rerun.setPopupMode(QToolButton.MenuButtonPopup)
    app.btn_rerun.setCursor(Qt.PointingHandCursor)
    app.stage_menu = QMenu(app.btn_rerun)
    app.btn_rerun.setMenu(app.stage_menu)
    app.btn_rerun.clicked.connect(app._on_rerun_click)
    app.btn_ner = button(" NER 抽取", app._rerun_ner, "ner", tip="只运行实体抽取和查看器，调用外部模型")
    app.btn_review = button(" AI 复核", app._rerun_review, "ai")
    app.btn_view = button(" 查看器", app._open_viewer, "eye", tip="打开对照查看器  Enter")
    app.btn_archive = button(" 归档", app._archive_selected, "archive", tip="归档选中文档")
    app.sel_lbl = label("未选中", "muted")
    app.btn_clear_sel = button("全选", app._toggle_select_all, role="link")
    app.btn_flow = button("", app._edit_flow, "settings", role="quiet", tip="调整一键重跑阶段")
    for widget in (app.btn_rerun, app.btn_ner, app.btn_review, app.btn_flow):
        row.addWidget(widget)
    row.addStretch()
    for widget in (app.sel_lbl, app.btn_clear_sel, app.btn_view, app.btn_archive):
        row.addWidget(widget)
    content.addWidget(actions)
    app.log_panel = console(app)
    app.main_panes.addWidget(app.log_panel)
    app.main_panes.setStretchFactor(0, 1)
    app.main_panes.setStretchFactor(1, 0)
    app.status_lbl = label("准备就绪", "status")
    app.status_lbl.setMinimumWidth(1)
    app.status_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    stack.addWidget(app.status_lbl)

    app.tree.selectionModel().selectionChanged.connect(app._sync_buttons)
    app.tree.selectAllRequested.connect(app._toggle_select_all)
    app.tree.doubleClicked.connect(app._on_double_click)
    app.tree.customContextMenuRequested.connect(app._context_menu)
    app.search.textChanged.connect(app._apply_view)
    app.filter_box.currentIndexChanged.connect(app._apply_view)
    app.lang_box.currentIndexChanged.connect(app._apply_view)
    app.sidebar.show_view(False)
    adapt(app)


def fit_labels(app):
    """Keep the workspace and cost summary legible even on a narrow screen."""
    name = app.workspace.name
    app.workspace_box.setToolTip(app.workspace.root)
    app.sidebar.space_button.setToolTip(f"切换工作区  ·  {name}\n{app.workspace.root}")
    title = app.workspace_label
    title.setToolTip(name + "\n" + app.workspace.root)
    metrics = title.fontMetrics()
    # Allow eight full-width characters even on a compact display.
    available = max(8 * metrics.horizontalAdvance("文"), app.width() - 900)
    title.setText(metrics.elidedText(name, Qt.ElideMiddle, available))
    price = app.cost_label
    full = price.property("summary")
    if not full:
        return
    available = app.body.width() - (395 if app.log_toggle.isChecked() else 245)
    if price.fontMetrics().horizontalAdvance(full) > available:
        full = price.property("compactSummary") or full
    price.setText(price.fontMetrics().elidedText(full, Qt.ElideRight, max(85, available)))


def adapt(app):
    compact = app.width() < 1130 or app.height() < 652
    small = app.width() < 950
    app.sidebar.adapt(compact)
    fit_labels(app)
    app.btn_ner.setText(' NER' if small else ' NER 抽取')
    app.workspace_label.setVisible(compact)
    stack_details = app.width() < 1024
    app.header_details.setDirection(QBoxLayout.TopToBottom if stack_details else QBoxLayout.LeftToRight)
    app.header_details.setSpacing(0 if stack_details else 9)
    app.header_line.setSpacing(6 if small else 9)
    app.btn_refresh.setText("" if small else " 刷新")
    app.btn_directory.setText("" if small else " 目录")
    app.btn_stop.setText(" 停止" if small else " 停止排队")
    gap = 12 if compact else 22
    app.body.layout().setContentsMargins(gap, 11 if small else 16, gap, 8)
    app.body.layout().setSpacing(8 if small else 12)
    for widget, text in ((app.btn_view, " 查看器"), (app.btn_archive, " 归档"),
                         (app.btn_ent_refresh, " 更新实体")):
        widget.setText("" if small else text)
    app.btn_clear_sel.setVisible(not small)
    app.tree.verticalHeader().setDefaultSectionSize(35 if app.height() < 720 else 38)
