"""Shared Qt palette and scalable glyphs. The workbench has no network assets."""
from functools import lru_cache
import re
from pathlib import Path

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from . import APP_NAME

# Each role is shared by the Qt stylesheet, icons and the table delegate.
#                    dark        light
_PALETTE = {
    'window':          ("#14171c", "#eff4f4"),
    'panel':           ("#1c2027", "#ffffff"),
    'border':          ("#30353f", "#d9e4e4"),
    'rule':            ("#313842", "#e2eaea"),
    'ink':             ("#e4eaf0", "#172f34"),
    'bright':          ("#f4f6fa", "#142e31"),
    'muted':           ("#9eaebe", "#5a7075"),
    'dim':             ("#8f9bad", "#6c8186"),
    'text':            ("#cad3df", "#385356"),
    'minor':           ("#adbaca", "#52696d"),
    'accent':          ("#53d4be", "#007e76"),
    'onAccent':        ("#092521", "#ffffff"),
    'hoverAccent':     ("#72e1cd", "#006c65"),
    'pressedAccent':   ("#3fc1ae", "#005b55"),
    'focus':           ("#4daea4", "#1c9e94"),
    'focusAccent':     ("#befff7", "#003f39"),
    'success':         ("#63d6a3", "#087650"),
    'blue':            ("#82b8ff", "#2664bb"),
    'waiting':         ("#bbc2d7", "#5c6a8a"),
    'warning':         ("#f0b862", "#a05c09"),
    'orange':          ("#ff9b72", "#bc5323"),
    'error':           ("#ff8293", "#bf3647"),
    'successBg':       ("#1d3933", "#e3f5ee"),
    'blueBg':          ("#203550", "#e5f0ff"),
    'waitingBg':       ("#2e3441", "#edf0f8"),
    'warningBg':       ("#403424", "#fff2d9"),
    'errorBg':         ("#442b35", "#fce6e9"),
    'idleBg':          ("#2a3038", "#f0f4f5"),
    'purple':          ("#c2adfa", "#7659ad"),
    'purpleBg':        ("#362e49", "#f0eafa"),
    'control':         ("#242a33", "#ffffff"),
    'outline':         ("#393f4b", "#d0dedd"),
    'hover':           ("#2c353e", "#effaf7"),
    'pressed':         ("#313c46", "#d7f1ec"),
    'outlineHover':    ("#50656d", "#9bc9c4"),
    'dangerBg':        ("#302329", "#fffafa"),
    'dangerBorder':    ("#623a44", "#f2cfd3"),
    'dangerHover':     ("#452d34", "#ffecee"),
    'dangerFocus':     ("#8f4e54", "#e6a7ae"),
    'disabledBg':      ("#20242b", "#f6f9f9"),
    'disabled':        ("#77808c", "#809494"),
    'disabledAction':  ("#254843", "#cbe7e3"),
    'disabledText':    ("#95bbb5", "#467570"),
    'input':           ("#171b21", "#f7fafa"),
    'selection':       ("#285b57", "#007e76"),
    'fieldHover':      ("#586372", "#abccca"),
    'head':            ("#232831", "#f3f7f7"),
    'popup':           ("#232831", "#ffffff"),
    'selected':        ("#213c3e", "#e0f4ef"),
    'selectedInk':     ("#7be8d2", "#00675f"),
    'check':           ("#555f6d", "#afc4c2"),
    'rowHover':        ("#252c35", "#f3faf9"),
    'rowLine':         ("#2b3039", "#eaf0ef"),
    'track':           ("#323a44", "#deebea"),
    'scroll':          ("#465160", "#c4d4d3"),
    'scrollHover':     ("#5c697b", "#91aba9"),
    'splitter':        ("#34534f", "#bbdfd9"),
}
colors = {key: pair[0] for key, pair in _PALETTE.items()}
ASSETS = Path(__file__).resolve().parent

# All glyphs use the same 24-unit grid and rounded strokes.
_PATHS = {
    "documents": "M6 3h10l4 4v13a1 1 0 0 1-1 1H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm8 0v6h6M8 12h8m-8 4h6",
    "grid": "M3 4h18v16H3zM3 10h18M3 15h18M10 4v16",
    "archive": "M3 4h18v5H3zM5 9v11h14V9m-9 4h4",
    "report": "M5 20V10m7 10V4m7 16v-7",
    "web": "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M3 12h18M12 3c-5 5-5 13 0 18 5-5 5-13 0-18",
    "settings": "M3 7h3m5 0h10M3 17h10m5 0h3M11 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0M18 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0",
    "sun": "M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5",
    "moon": "M21 14.5A9.5 9.5 0 0 1 9.5 3 9.5 9.5 0 1 0 21 14.5z",
    "restart": "M12 2v9M6 5.5a9 9 0 1 0 12 0",
    "refresh": "M20 4v6h-6M4 20v-6h6M4.4 9a8 8 0 0 1 14.2-1.7L20 10M4 14l1.4 2.7A8 8 0 0 0 19.6 15",
    "folder": "M3 6a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 10h18",
    "plus": "M5 12h14M12 5v14",
    "search": "M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 1 1 13 0M15.5 15.5 21 21",
    "run": "M6 4v16l14-8z",
    "stop": "M5 5h14v14H5z",
    "retry": "M3 4v6h6M3 10a9 9 0 1 1 1 7",
    "ai": "M10 3c1 7 2 8 9 9-7 1-8 2-9 9-1-7-2-8-8-9 6-1 7-2 8-9ZM19 2v6m-3-3h6",
    "ner": "M8 4H4v5m12-5h4v5M8 20H4v-5m12 5h4v-5M8 9h8m-8 4h5",
    "eye": "M2 12q10-15 20 0-10 15-20 0Zm13 0a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
    "export": "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
    "console": "M4 6l6 6-6 6m9 0h7",
    "cost": "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM9 8l3 4 3-4m-6 4h6m-6 3h6m-3-3v5",
    "down": "M6 9l6 6 6-6",
    "up": "M6 15l6-6 6 6",
    "right": "M9 6l6 6-6 6",
    "external": "M6 18 18 6M7 6h11v11",
    "check": "M5 12l4 4L19 6",
    "clock": "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM12 7v5l3 2",
    "speed": "M4 18a9 9 0 1 1 16 0M12 14l4-5M5 14h1M8 8l1 1m3-3v1",
    "ok": "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM8 12l3 3 5-6",
    "alert": "M12 4 2 20h20zM12 10v4m0 3v.1",
    "activity": "M2 12h5l3-8 4 16 3-8h5",
    "copy": "M8 8h12v13H8zM4 16V3h11",
    "edit": "M4 16l12-12 4 4-12 12-5 1zM13 7l4 4",
    "filter": "M3 5h18l-7 8v5l-4 2v-7z",
    "close": "M6 6l12 12M6 18 18 6",
}


@lru_cache(maxsize=160)
def icon(name, color="muted"):
    color = colors.get(color, color)
    if name == "logo":
        body = (f'<path fill="{colors["accent"]}" d="M2 6 12 1l10 5v5L12 6 2 11z"/>'
                '<path fill="#24b7aa" d="M2 12.5 12 7.5l10 5V17L12 12 2 17z"/>'
                f'<path fill="{colors["bright"]}" d="M2 18.5 12 14l10 4.5L12 23z"/>')
    else:
        body = (f'<path d="{_PATHS[name]}" fill="none" stroke="{color}" stroke-width="1.85" '
                'stroke-linecap="round" stroke-linejoin="round"/>')
    svg = QSvgRenderer(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{body}</svg>'.encode())
    result = QIcon()
    for size in (16, 18, 24, 32, 48, 64):
        pix = QPixmap(size, size)
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        svg.render(painter)
        painter.end()
        result.addPixmap(pix)
    return result


def application():
    app = QApplication.instance()
    if app is None:
        app = QApplication([APP_NAME])
    if app.property("workbenchStyled"):
        return app
    app.setProperty("workbenchStyled", True)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setStyle("Fusion")
    families = set(QFontDatabase.families())
    family = next((name for name in ("Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC",
                                     "Noto Sans CJK SC") if name in families), app.font().family())
    font = QFont(family)
    font.setPixelSize(13)
    font.setHintingPreference(QFont.PreferNoHinting)
    font.setStyleStrategy(QFont.PreferAntialias | QFont.NoSubpixelAntialias)
    app.setFont(font)
    apply_theme(app, "dark")
    return app


def apply_theme(app, mode):
    if app.property("workbenchTheme") == mode:
        return
    dark = mode == "dark"
    app.setProperty("workbenchTheme", mode)
    colors.update({key: pair[0 if dark else 1] for key, pair in _PALETTE.items()})
    icon.cache_clear()
    app.setWindowIcon(icon("logo"))
    if hasattr(app.styleHints(), "setColorScheme"):
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
    palette = app.style().standardPalette()
    for role, key in [(QPalette.Window, "panel"), (QPalette.WindowText, "ink"),
                      (QPalette.Base, "panel"), (QPalette.AlternateBase, "head"), (QPalette.Text, "ink"),
                      (QPalette.Button, "control"), (QPalette.ButtonText, "ink"),
                      (QPalette.Highlight, "selection"), (QPalette.PlaceholderText, "dim")]:
        palette.setColor(role, QColor(colors[key]))
    palette.setColor(QPalette.HighlightedText, QColor("white"))
    app.setPalette(palette)
    style = (ASSETS / "theme.qss").read_text(encoding="utf-8")
    tokens = dict(colors, mode=mode, assets=ASSETS.as_posix())
    app.setStyleSheet(re.sub(r"@([a-zA-Z]+)", lambda m: tokens[m[1]], style))
    for widget in app.allWidgets():
        if isinstance(widget, QPushButton) and widget.property("glyph"):
            widget.setIcon(icon(widget.property("glyph"), widget.property("tint")))


def box(parent=None, name="", *, horizontal=False, margins=(0, 0, 0, 0), gap=0):
    widget = QFrame(parent)
    widget.setObjectName(name)
    layout = QHBoxLayout(widget) if horizontal else QVBoxLayout(widget)
    layout.setContentsMargins(*margins)
    layout.setSpacing(gap)
    return widget, layout


def label(text, name="", parent=None):
    widget = QLabel(text, parent)
    widget.setTextFormat(Qt.PlainText)
    widget.setObjectName(name)
    return widget


def button(text, action=None, glyph=None, *, role="", color=None, tip="", size=16):
    widget = QPushButton(text)
    widget.setObjectName(role)
    widget.setCursor(Qt.PointingHandCursor)
    widget.setAutoDefault(False)
    if glyph:
        tint = color or {"primary": "onAccent", "danger": "error",
                         "side": "minor", "theme": "minor", "link": "accent", "retry": "selectedInk"}.get(role, "muted")
        widget.setProperty("glyph", glyph)
        widget.setProperty("tint", tint)
        widget.setIcon(icon(glyph, tint))
        widget.setIconSize(QSize(size, size))
    if action:
        widget.clicked.connect(action)
    if tip:
        widget.setToolTip(tip)
        if not text:
            widget.setAccessibleName(tip)
    return widget


def rule(vertical=False):
    line = QWidget()
    line.setObjectName("rule")
    (line.setFixedWidth if vertical else line.setFixedHeight)(1)
    return line
