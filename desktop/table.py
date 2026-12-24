"""Virtual document table. Rows are stable document IDs, never filesystem reads."""
import time

from PySide6.QtCore import QAbstractTableModel, QItemSelectionModel, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QHeaderView, QStyle, QStyledItemDelegate,
                               QTableView)

import entview
import qc
from .theme import colors, icon

# Key, title, compact width. The main table stays readable down to 960 logical px.
LEADING = (("select", "", 36), ("doc", "文档 ID", 111))
DOCUMENTS = LEADING + (
    ("state", "任务状态", 88), ("qc", "质检", 85), ("language", "语言", 68),
    ("channels", "OCR 渠道", 92), ("ner", "NER", 56), ("timing", "OCR / LLM 耗时", 126),
    ("done_at", "上次完成", 100), ("runs", "历史", 58), ("note", "备注", 72))
ENTITIES = LEADING + tuple((key, title, max(76, width)) for key, title, width in entview.COLUMNS)
HEADER_TIPS = {"select": "全选或取消选择当前筛选结果", "channels": "M · MinerU    D · dots.ocr    P · PaddleOCR",
               "qc": "检查必抽项，俄语原文缺项或有标注均未通过。悬停查看原因", "timing": "历次 OCR 和 LLM 累计耗时",
               "note": "双击编辑备注", "runs": "悬停查看最近运行记录"}
STATUS = {
    "完成": ("success", "successBg", "ok"), "运行中": ("blue", "blueBg", "activity"),
    "待续跑": ("warning", "warningBg", "retry"),
    "云端排队": ("waiting", "waitingBg", "clock"),
    "已提交": ("blue", "blueBg", "clock"),
    "排队": ("waiting", "waitingBg", "clock"), "失败": ("error", "errorBg", "alert"),
    "缺渠道": ("warning", "warningBg", "alert"), "未完成": ("warning", "warningBg", "clock"),
    "无PDF": ("error", "errorBg", "alert"), "未跑": ("muted", "idleBg", "clock"),
}
PROVIDERS = (("mineru", "M", "MinerU", "accent", "successBg"),
             ("dots", "D", "dots.ocr", "blue", "blueBg"),
             ("paddle", "P", "PaddleOCR", "purple", "purpleBg"))


def qc_color(result):
    if not result or result.get("label") == "-":
        return "muted"
    if result.get("level") == "bad" and "has_manual_note" in result:
        return "error"
    issues = result.get("issues") or []
    if not issues:
        return "success" if result.get("label") == "✔" else "muted"
    if "metadata.json" in issues[0] or len(issues) >= 5:
        return "error"
    return "orange" if len(issues) >= 3 else "warning"


class Documents(QAbstractTableModel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.rows = ()
        self.positions = {}
        self.columns = DOCUMENTS
        self.entities = False

    def replace(self, docs, entities):
        """Avoid resetting Qt's selection model when an update only changed cells."""
        docs = tuple(docs)
        if docs == self.rows and entities == self.entities:
            self.changed(docs)
            return
        self.beginResetModel()
        self.rows = docs
        self.positions = {doc: i for i, doc in enumerate(docs)}
        self.entities = entities
        self.columns = ENTITIES if entities else DOCUMENTS
        self.endResetModel()

    def changed(self, docs):
        if not self.rows:
            return
        if docs is self.rows:
            positions = range(len(self.rows))
        else:
            positions = sorted(self.positions[d] for d in docs if d in self.positions)
        if not positions:
            return
        # One signal for a contiguous batch, without invalidating thousands of other rows.
        first = last = positions[0]
        for pos in positions[1:]:
            if pos != last + 1:
                self.dataChanged.emit(self.index(first, 0), self.index(last, len(self.columns)-1))
                first = pos
            last = pos
        self.dataChanged.emit(self.index(first, 0), self.index(last, len(self.columns)-1))

    def rowCount(self, parent=None):
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def columnCount(self, parent=None):
        return 0 if parent is not None and parent.isValid() else len(self.columns)

    def headerData(self, n, orientation, role=Qt.DisplayRole):
        if orientation != Qt.Horizontal or not 0 <= n < len(self.columns):
            return None
        key, title, _ = self.columns[n]
        if role == Qt.DisplayRole:
            return title
        if role == Qt.ToolTipRole:
            return HEADER_TIPS.get(key, title)
        if role == Qt.TextAlignmentRole:
            return Qt.AlignVCenter | (Qt.AlignLeft if self.left(key) else Qt.AlignHCenter)
        return None

    def left(self, key):
        return key in ("doc", "note") or self.entities

    def channel_flags(self, doc):
        live = self.app._channel_details.get(doc)
        if live is not None:
            return {key: state == "已有产物" for key, state in live.items()}
        return self.app.docs[doc].get("ch", {})

    def value(self, doc, key):
        app = self.app
        if key == "select":
            return ""
        if key == "doc":
            return doc
        if self.entities:
            return str(app._ent_cache.get(doc, {}).get(key, "") or "")
        data = app.docs.get(doc, {})
        history = app.hist.get(doc, [])
        quality = app._qc_results.get(doc)
        unrun = data.get("state") == "未跑"
        if key == "state":
            return app._display_state(doc)
        if key == "qc":
            return "—" if unrun else app.quality_text(quality) if quality else "质检中"
        if key == "language":
            return "—" if unrun else quality.get("language", "未知") if quality else "检查中"
        if key == "channels":
            flags = self.channel_flags(doc)
            return "  ".join(letter if flags.get(ch) else "—"
                             for ch, letter, *_ in PROVIDERS)
        if key == "ner":
            return "已跑" if data.get("ner") else "未跑"
        if key == "timing":
            return app.timing_text(history).replace(" : ", " / ") if history else "—"
        if key == "done_at":
            return time.strftime("%m-%d %H:%M", time.localtime(data["done_at"])) if data.get("done_at") else "—"
        if key == "runs":
            return f"{len(history)} 次"
        if key == "note":
            return app._display_note(doc, quality)
        return ""

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        doc = self.rows[index.row()]
        key = self.columns[index.column()][0]
        if role in (Qt.DisplayRole, Qt.AccessibleTextRole):
            return self.value(doc, key)
        if role == Qt.ToolTipRole:
            if key in ("qc", "note"):
                result = self.app._qc_results.get(doc) or {}
                issues = result.get("issues", []) if key == "qc" else []
                header = "、".join(issues) or self.value(doc, key)
                return "\n".join(x for x in (header, qc.source_details(result)) if x)
            if key == "channels":
                live = self.app._channel_details.get(doc, {})
                flags = self.channel_flags(doc)
                receipts = self.app.docs[doc].get("receipts", {})
                lines = []
                for ch, _, name, *_ in PROVIDERS:
                    state = live.get(ch) or ("已有产物" if flags.get(ch) else "未获取")
                    if not live and state == "未获取" and ch in receipts:
                        sent = time.strftime("%m-%d %H:%M", time.localtime(receipts[ch]))
                        state = f"上次 {sent} 已提交，云端状态待查询"
                    lines.append(f"{name}    {state}")
                return "\n".join(lines)
            if key in ("runs", "state"):
                history = self.app.hist.get(doc, [])
                if history:
                    return "\n".join(self.app.history_text(r) for r in reversed(history[-5:]))
            if key == "doc":
                return doc + "\n双击打开对照查看器"
            return self.value(doc, key) or HEADER_TIPS.get(key)
        return None


def draw_check(painter, rect, checked, partial=False):
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    center = rect.center()
    box = QRectF(center.x()-7, center.y()-7, 14, 14)
    painter.setPen(QPen(QColor(colors["accent" if checked else "check"]), 1.1))
    painter.setBrush(QColor(colors["accent" if checked else "panel"]))
    painter.drawRoundedRect(box, 3.5, 3.5)
    if partial:
        painter.setPen(QPen(QColor(colors["onAccent"]), 2))
        painter.drawLine(center.x()-4, center.y(), center.x()+4, center.y())
    elif checked:
        icon("check", "onAccent").paint(painter, box.toRect())
    painter.restore()


class Header(QHeaderView):
    selected = 0

    def paintSection(self, painter, rect, section):
        # Native QHeaderView checks every selected row for every column when
        # painting a fully selected table. We only need the tri-state checkbox.
        painter.save()
        painter.setClipRect(rect)
        painter.fillRect(rect, QColor(colors["head"]))
        painter.setPen(QColor(colors["rule"]))
        painter.drawLine(rect.topLeft(), rect.topRight())
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        model = self.model()
        if section == 0:
            draw_check(painter, rect, bool(self.selected), 0 < self.selected < model.rowCount())
        else:
            font = painter.font()
            font.setPixelSize(12)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(colors["minor"]))
            title = model.headerData(section, Qt.Horizontal) or ""
            alignment = model.headerData(section, Qt.Horizontal, Qt.TextAlignmentRole)
            area = rect.adjusted(5, 0, -5, 0)
            painter.drawText(area, alignment, painter.fontMetrics().elidedText(title, Qt.ElideRight, area.width()))
        painter.restore()


class DocumentDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        model, rect = index.model(), option.rect
        doc = model.rows[index.row()]
        key = model.columns[index.column()][0]
        selected = bool(option.state & QStyle.State_Selected)
        painter.save()
        painter.setClipRect(rect)
        painter.setRenderHint(QPainter.Antialiasing)
        if selected or option.state & QStyle.State_MouseOver:
            painter.fillRect(rect, QColor(colors["selected" if selected else "rowHover"]))
        painter.fillRect(rect.left(), rect.bottom(), rect.width(), 1, QColor(colors["rowLine"]))
        if key == "select":
            if selected:
                painter.fillRect(rect.left(), rect.top(), 3, rect.height(), QColor(colors["accent"]))
            draw_check(painter, rect, selected)
        elif key == "state":
            self._badge(painter, rect, model.value(doc, key))
        elif key == "channels":
            self._channels(painter, rect, model.channel_flags(doc))
        else:
            value = model.value(doc, key)
            font = QFont(option.font)
            color = "text"
            if key == "doc":
                font.setFamily('Segoe UI')
                font.setWeight(QFont.DemiBold)
                color = "ink"
            elif key == "qc":
                color = qc_color(model.app._qc_results.get(doc))
            elif key == "note" and (model.app._qc_results.get(doc) or {}).get("special_type"):
                color = "warning"
            elif key == "runs" and model.app.hist.get(doc) and not model.app.hist[doc][-1].get("ok"):
                color = STATUS[model.app.run_state(model.app.hist[doc][-1])][0]
            elif key == "ner":
                color = "success" if value == "已跑" else "dim"
            elif key in ("done_at", "runs", "note", "timing"):
                color = "minor"
                font.setPixelSize(12)
            if value in ("—", "检查中", "质检中"):
                color = "dim"
            painter.setPen(QColor(colors[color]))
            painter.setFont(font)
            alignment = Qt.AlignVCenter | (Qt.AlignLeft if model.left(key) else Qt.AlignHCenter)
            text_rect = rect.adjusted(5, 0, -5, 0)
            text = painter.fontMetrics().elidedText(value.replace("\n", " "), Qt.ElideRight, text_rect.width())
            painter.drawText(text_rect, alignment, text)
        painter.restore()

    @staticmethod
    def _badge(painter, rect, value):
        ink, fill, glyph = STATUS.get(value, STATUS["未跑"])
        font = painter.font()
        font.setPixelSize(12)
        painter.setFont(font)
        width = min(rect.width()-4, max(64, painter.fontMetrics().horizontalAdvance(value)+31))
        area = QRectF(rect.x()+(rect.width()-width)/2, rect.y()+(rect.height()-23)/2, width, 23)
        painter.setBrush(QColor(colors[fill]))
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(area, 6, 6)
        icon(glyph, ink).paint(painter, area.adjusted(7, 0, 21-width, 0).toRect(), Qt.AlignCenter)
        painter.setPen(QColor(colors[ink]))
        painter.drawText(area.adjusted(21, 0, -5, 0), Qt.AlignCenter, value)

    @staticmethod
    def _channels(painter, rect, flags):
        font = QFont("Segoe UI")
        font.setPixelSize(11)
        font.setWeight(QFont.Bold)
        painter.setFont(font)
        for i, (key, letter, _, ink, fill) in enumerate(PROVIDERS):
            present = flags.get(key)
            x = rect.center().x() + (i-1)*24 - 10
            area = QRectF(x, rect.center().y()-10, 20, 20)
            painter.setBrush(QColor(colors[fill if present else "head"]))
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(area, 5, 5)
            painter.setPen(QColor(colors[ink if present else "disabled"]))
            painter.drawText(area, Qt.AlignCenter, letter if present else "–")


class DocumentTable(QTableView):
    selectAllRequested = Signal()

    def __init__(self, model):
        super().__init__()
        self.setAccessibleName("文档列表")
        self.setHorizontalHeader(Header(Qt.Horizontal, self))
        self.setModel(model)
        self.setItemDelegate(DocumentDelegate(self))
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(40)
        head = self.horizontalHeader()
        head.setMinimumSectionSize(32)
        head.setFixedHeight(35)
        head.setSectionsClickable(True)
        head.setHighlightSections(False)
        head.sectionClicked.connect(lambda col: self.selectAllRequested.emit() if not col else None)
        self.selectionModel().selectionChanged.connect(self._selection_changed)
        self._width = None

    def _selection_changed(self):
        self.horizontalHeader().selected = sum(r.bottom()-r.top()+1 for r in self.selectionModel().selection())
        self.horizontalHeader().updateSection(0)

    def mousePressEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        if (event.button() == Qt.LeftButton and index.isValid() and index.column() == 0
                and not event.modifiers() & Qt.ShiftModifier):
            self.selectionModel().setCurrentIndex(index, QItemSelectionModel.Toggle | QItemSelectionModel.Rows)
            event.accept()
            return
        super().mousePressEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_columns()

    def fit_columns(self):
        model = self.model()
        key = self.viewport().width(), model.entities
        if self._width == key:
            return
        self._width = key
        widths = [column[2] for column in model.columns]
        spare = max(0, key[0]-sum(widths))
        if model.entities:
            widths[2] += spare
        else:
            for n, percent in ((1, 22), (2, 6), (3, 8), (5, 6), (7, 10), (8, 10), (9, 4)):
                widths[n] += spare*percent//100
            widths[-1] += max(0, key[0]-sum(widths))
        for col, width in enumerate(widths):
            self.setColumnWidth(col, width)
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
