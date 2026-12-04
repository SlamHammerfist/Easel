"""Window chrome for the modern look: floating panels with soft shadows, grouped tool buttons for the
floating palette."""
import os
import tempfile

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPolygon
from PySide6.QtWidgets import (
    QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QApplication, QComboBox, QFrame, QHBoxLayout, QLabel,
    QMenu, QScrollBar, QSizePolicy, QToolButton, QVBoxLayout,
)

from . import theme
from .icons import glyph_pixmap, GLYPHS

SHADOW = 10   # room around a floating panel for its shadow
RADIUS = 12


def paint_shadow(p, rect, radius, strength):
    """Soft drop shadow around `rect` (QRectF), drawn as stacked translucent rounded rects."""
    p.setPen(Qt.NoPen)
    steps = SHADOW
    for k in range(steps, 0, -1):
        a = int(strength * (1 - k / (steps + 1)) ** 2 / 3)
        if a <= 0:
            continue
        p.setBrush(QColor(0, 0, 0, a))
        r = rect.adjusted(-k * 0.8, -k * 0.8 + 2, k * 0.8, k * 0.8 + 2)
        p.drawRoundedRect(r, radius + k * 0.8, radius + k * 0.8)


class FloatPanel(QFrame):
    """A rounded panel that floats over the document, with a soft shadow."""

    def __init__(self, parent=None, vertical=False, radius=RADIUS, name="floatPanel"):
        super().__init__(parent)
        self.setObjectName(name)
        self.radius = radius
        self.lay = QVBoxLayout(self) if vertical else QHBoxLayout(self)
        pad = 5
        self.lay.setContentsMargins(SHADOW + pad, SHADOW + pad - 2, SHADOW + pad, SHADOW + pad + 2)
        self.lay.setSpacing(2)

    def panel_rect(self):
        return QRectF(self.rect()).adjusted(SHADOW, SHADOW - 2, -SHADOW, -SHADOW + 2)

    def paintEvent(self, e):
        t = theme.current
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.panel_rect()
        paint_shadow(p, r, self.radius, t["shadow"])
        p.setPen(QColor(t["float_border"]))
        p.setBrush(QColor(t["float_bg"]))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), self.radius, self.radius)
        p.end()

    def add_separator(self):
        line = QFrame()
        line.setObjectName("floatSep")
        vertical = isinstance(self.lay, QVBoxLayout)
        if vertical:
            line.setFixedHeight(1)
        else:
            line.setFixedWidth(1)
        self.lay.addWidget(line)
        return line

    def restyle(self):
        t = theme.current
        self.setStyleSheet(
            f"#floatSep {{ background:{t['float_border']}; margin:4px 3px; }}"
            f"QToolButton {{ border:none; border-radius:8px; padding:5px; color:{t['text']}; background:transparent; }}"
            f"QToolButton:hover {{ background:{t['hover']}; }}"
            f"QToolButton:checked {{ background:{t['checked_bg']}; }}"
            "QToolButton::menu-indicator { image:none; width:0; }"
            f"QLabel {{ color:{t['subtext']}; background:transparent; }}"
        )
        self.update()


class ToolGroupButton(QToolButton):
    """One palette button for a group of related tools. It shows the group's last-used tool; click to use
    it, click again (or hold) to choose another tool from the group."""

    def __init__(self, actions, menu=None):
        super().__init__()
        self.group_actions = actions
        self.setDefaultAction(actions[0])
        self.setIconSize(QSize(22, 22))
        self.setToolButtonStyle(Qt.ToolButtonIconOnly)
        if menu is None and len(actions) > 1:
            menu = QMenu(self)
            menu.addActions(actions)
        if menu is not None:
            self.setMenu(menu)
            self.setPopupMode(QToolButton.DelayedPopup)
        for a in actions:
            a.toggled.connect(lambda on, a=a: on and self._show(a))

    def _show(self, a):
        if self.defaultAction() is not a:
            menu = self.menu()
            self.setDefaultAction(a)
            if menu is not None:
                self.setMenu(menu)
                self.setPopupMode(QToolButton.DelayedPopup)

    def mousePressEvent(self, e):
        a = self.defaultAction()
        if e.button() == Qt.LeftButton and self.menu() is not None and a is not None and a.isChecked():
            self.setDown(False)
            self.showMenu()
            return
        super().mousePressEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.menu() is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.current["icon_soft"]))
        r = self.rect()
        x, y = r.right() - 3, r.bottom() - 3
        p.drawPolygon(QPolygon([QPoint(x, y - 5), QPoint(x, y), QPoint(x - 5, y)]))
        p.end()


def icon_file(name, color, size=32):
    """A theme-coloured glyph saved as a PNG, for style sheets that need an image URL."""
    folder = os.path.join(tempfile.gettempdir(), "easel-ui")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{name}-{color.lstrip('#')}-{size}.png")
    if not os.path.exists(path):
        glyph_pixmap(chr(GLYPHS[name]), size, color).save(path)
    return path.replace("\\", "/")


class WheelGuard(QObject):
    """Stops the mouse wheel changing number boxes, sliders and drop-down lists by accident while scrolling past
    them. The wheel goes to the panel they sit in instead, so that still scrolls. Install it on the application."""

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Wheel and isinstance(obj, (QAbstractSpinBox, QComboBox, QAbstractSlider)) \
                and not isinstance(obj, QScrollBar):
            w = obj.parentWidget()
            while w is not None and not isinstance(w, QAbstractScrollArea):
                w = w.parentWidget()
            if w is not None:
                bar = w.verticalScrollBar()
                if bar is not None and bar.isVisible():
                    QApplication.sendEvent(bar, e)
            return True
        return False


class HintLabel(QLabel):
    """Grey help text for the end of the options bar. It takes whatever room the controls leave and shortens
    itself with "…" rather than pushing them out of sight; hovering shows all of it."""

    def __init__(self, text, tip=None):
        super().__init__(text)
        self.setObjectName("mutedLabel")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setToolTip(text + ("\n\n" + tip if tip else ""))

    def sizeHint(self):
        h = super().sizeHint()
        return QSize(min(h.width(), 60), h.height())

    def minimumSizeHint(self):
        return QSize(0, super().minimumSizeHint().height())

    def shown_text(self):
        return self.fontMetrics().elidedText(self.text(), Qt.ElideRight, max(0, self.contentsRect().width()))

    def paintEvent(self, e):
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.setFont(self.font())
        p.drawText(self.contentsRect(), int(Qt.AlignLeft | Qt.AlignVCenter), self.shown_text())
        p.end()
