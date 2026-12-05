"""Filter > Liquify: a window of its own with the picture, the liquify brushes and their settings."""
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPen, QShortcut, QTransform
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSlider,
    QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

from .liquify import CONTINUOUS, Liquify
from .panels import _checker_brush

# (key, name, shortcut letter, tip)
TOOL_INFO = (
    ("warp", "Forward Warp", "W", "Push pixels along as you drag"),
    ("reconstruct", "Reconstruct", "R", "Paint parts back to how they were"),
    ("twirl", "Twirl", "C", "Turn pixels clockwise while you hold the mouse down (Alt: anticlockwise)"),
    ("pucker", "Pucker", "S", "Draw pixels in towards the middle of the brush (Alt: Bloat)"),
    ("bloat", "Bloat", "B", "Push pixels out from the middle of the brush (Alt: Pucker)"),
)


class LiquifyCanvas(QWidget):
    """The picture being liquified: paint on it with the current tool; wheel zooms, Space or middle drag pans."""
    edited = Signal()
    size_changed = Signal(int)

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.img = QImage(engine.out.data, engine.w, engine.h, engine.w * 4, QImage.Format_RGBA8888)
        self.tool = "warp"
        self.size = 100
        self.density = 0.5
        self.rate = 0.5
        self.use_pressure = True
        self.zoom = 1.0
        self.offset = QPointF(0, 0)
        self.mouse = None
        self._last = None
        self._pan = None
        self._space = False
        self._pressure = 1.0
        self._tablet_pressure = 1.0
        self._tablet_time = 0.0
        self._alt = False
        self._fitted = False
        self.checker = _checker_brush(6)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(400, 300)
        self.setCursor(Qt.BlankCursor)
        self.timer = QTimer(self, interval=33, timeout=self._tick)   # tools that work while held still

    # ------------------------------------------------------------ view
    def fit(self):
        w, h = self.width() - 20, self.height() - 20
        self.zoom = max(0.01, min(w / self.engine.w, h / self.engine.h, 4.0))
        self._centre()

    def _centre(self):
        self.offset = QPointF((self.width() - self.engine.w * self.zoom) / 2,
                              (self.height() - self.engine.h * self.zoom) / 2)
        self.update()

    def zoom_by(self, f, at=None):
        at = at if at is not None else QPointF(self.width() / 2, self.height() / 2)
        doc = self.to_doc(at)
        self.zoom = max(0.02, min(32.0, self.zoom * f))
        self.offset = at - doc * self.zoom
        self.update()

    def resizeEvent(self, e):
        if not self._fitted:
            self._fitted = True
            self.fit()
        super().resizeEvent(e)

    def to_doc(self, p):
        return (QPointF(p) - self.offset) / self.zoom

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), self.palette().window())
        r = QRectF(self.offset.x(), self.offset.y(), self.engine.w * self.zoom, self.engine.h * self.zoom)
        p.fillRect(r, self.checker)
        p.setRenderHint(QPainter.SmoothPixmapTransform, self.zoom < 1 and self._last is None)
        p.drawImage(r, self.img)
        if self.mouse is not None and self._pan is None and not self._space:
            rad = self.size / 2 * self.zoom
            for col, wd in ((QColor(0, 0, 0, 160), 3), (QColor(255, 255, 255, 230), 1)):
                p.setPen(QPen(col, wd))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(self.mouse, rad, rad)
            # the inner ring shows where the brush is at full strength
            inner = rad * (0.25 + 0.6 * self.density)
            p.setPen(QPen(QColor(255, 255, 255, 140), 1, Qt.DashLine))
            p.drawEllipse(self.mouse, inner, inner)
        p.end()

    # ------------------------------------------------------------ painting
    def _event_pressure(self, e):
        if not self.use_pressure:
            return 1.0
        dev = e.pointingDevice()
        from PySide6.QtGui import QInputDevice
        if dev is not None and dev.type() in (QInputDevice.DeviceType.Stylus, QInputDevice.DeviceType.Airbrush):
            return self._tablet_pressure
        if e.source() != Qt.MouseEventNotSynthesized and time.monotonic() - self._tablet_time < 0.25:
            return self._tablet_pressure
        return 1.0

    def tabletEvent(self, e):
        # note the pressure, and let Qt turn the pen into mouse events
        if e.type() != e.Type.TabletRelease:
            self._tablet_pressure = e.pressure()
        self._tablet_time = time.monotonic()
        e.ignore()

    def _pt(self, pos):
        d = self.to_doc(pos)
        return (d.x() - 0.5, d.y() - 0.5)      # pixel centres sit at whole numbers in the engine

    def _rate(self):
        return self.rate * max(0.05, self._pressure)

    def mousePressEvent(self, e):
        self.setFocus()
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and self._space):
            self._pan = (e.position(), QPointF(self.offset))
            self.setCursor(Qt.ClosedHandCursor)
            return
        if e.button() != Qt.LeftButton:
            return
        self._pressure = self._event_pressure(e)
        self._alt = bool(e.modifiers() & Qt.AltModifier)
        self.engine.begin_stroke()
        self._last = self._pt(e.position())
        if self.tool in CONTINUOUS:
            self._apply(self.engine.dab(self.tool, *self._last, self.size / 2, self.density, self._rate(),
                                        reverse=self._alt))
            self.timer.start()

    def mouseMoveEvent(self, e):
        self.mouse = e.position()
        if self._pan is not None:
            start, off = self._pan
            self.offset = off + (e.position() - start)
            self.update()
            return
        if self._last is not None:
            self._pressure = self._event_pressure(e)
            self._alt = bool(e.modifiers() & Qt.AltModifier)
            pt = self._pt(e.position())
            self._apply(self.engine.stroke_to(self.tool, self._last, pt, self.size / 2, self.density, self._rate(),
                                              reverse=self._alt))
            self._last = pt
        self.update()

    def mouseReleaseEvent(self, e):
        if self._pan is not None:
            self._pan = None
            self.setCursor(Qt.OpenHandCursor if self._space else Qt.BlankCursor)
            return
        if e.button() == Qt.LeftButton and self._last is not None:
            self.timer.stop()
            self.engine.end_stroke()
            self._last = None
            self.edited.emit()
            self.update()

    def _tick(self):
        if self._last is None:
            self.timer.stop()
            return
        self._apply(self.engine.dab(self.tool, *self._last, self.size / 2, self.density, self._rate(),
                                    reverse=self._alt))

    def _apply(self, box):
        if box is not None:
            self.update()

    def leaveEvent(self, e):
        self.mouse = None
        self.update()

    def wheelEvent(self, e):
        d = e.angleDelta().y()
        if d:
            self.zoom_by(1.2 if d > 0 else 1 / 1.2, e.position())

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space = True
            self.setCursor(Qt.OpenHandCursor)
            self.update()
            return
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space = False
            if self._pan is None:
                self.setCursor(Qt.BlankCursor)
            self.update()
            return
        super().keyReleaseEvent(e)


class LiquifyDialog(QDialog):
    """Filter > Liquify. `arr` is the layer (h, w, 4 RGBA); after OK, `result()` is the liquified picture."""

    def __init__(self, parent, arr, settings=None, selection=None):
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.setWindowTitle("Liquify")
        self.settings = settings
        self.engine = Liquify(arr)
        self.canvas = LiquifyCanvas(self.engine)
        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        # tools
        tools = QVBoxLayout()
        tools.setSpacing(4)
        self.tool_group = QButtonGroup(self)
        self.tool_buttons = {}
        for key, name, letter, tip in TOOL_INFO:
            b = QToolButton()
            b.setText(name)
            b.setCheckable(True)
            b.setObjectName("liquify_" + key)
            b.setToolTip(f"{name} ({letter}): {tip}")
            b.setToolButtonStyle(Qt.ToolButtonTextOnly)
            b.setMinimumWidth(110)
            self.tool_group.addButton(b)
            b.clicked.connect(lambda c=False, k=key: self.set_tool(k))
            tools.addWidget(b)
            self.tool_buttons[key] = b
            QShortcut(QKeySequence(letter), self, activated=lambda k=key: self.set_tool(k))
        tools.addStretch(1)
        root.addLayout(tools)
        root.addWidget(self.canvas, 1)
        # settings
        side = QVBoxLayout()
        grid = QGridLayout()
        grid.setVerticalSpacing(6)
        self.spins = {}
        for r, (key, label, lo, hi, tip) in enumerate((
                ("size", "Brush Size", 2, 1500, "[ and ] change it"),
                ("density", "Brush Density", 0, 100, "How far out from the middle the brush stays strong"),
                ("rate", "Brush Pressure", 1, 100, "How strongly each tool works"))):
            name = QLabel(label)
            sp = QSpinBox()
            sp.setRange(lo, hi)
            sp.setSuffix(" px" if key == "size" else "%")
            sp.setFixedWidth(84)
            sl = QSlider(Qt.Horizontal)
            sl.setRange(lo, min(hi, 500))
            sl.setMinimumWidth(150)
            for w in (name, sp, sl):
                w.setToolTip(tip)
            sl.valueChanged.connect(sp.setValue)
            sp.valueChanged.connect(lambda v, sl=sl, k=key: (sl.blockSignals(True), sl.setValue(v),
                                                             sl.blockSignals(False), self._setting(k, v)))
            grid.addWidget(name, 2 * r, 0)
            grid.addWidget(sp, 2 * r, 1)
            grid.addWidget(sl, 2 * r + 1, 0, 1, 2)
            self.spins[key] = sp
        side.addLayout(grid)
        self.pen = QCheckBox("Pen pressure")
        self.pen.setToolTip("With a graphics tablet, press harder for a stronger effect")
        self.pen.toggled.connect(lambda on: setattr(self.canvas, "use_pressure", on))
        side.addWidget(self.pen)
        side.addSpacing(10)
        row = QHBoxLayout()
        self.undo_btn = QPushButton("Undo")
        self.undo_btn.setToolTip("Take back the last stroke (Ctrl+Z)")
        self.undo_btn.clicked.connect(self.undo)
        self.restore_btn = QPushButton("Restore All")
        self.restore_btn.setToolTip("Put the whole picture back as it was")
        self.restore_btn.clicked.connect(self.restore_all)
        row.addWidget(self.undo_btn)
        row.addWidget(self.restore_btn)
        side.addLayout(row)
        side.addSpacing(10)
        hint = QLabel("Drag on the picture with a tool.\nAlt reverses Twirl, Pucker and Bloat.\n"
                      "[ ] brush size · wheel zooms\nSpace or middle-drag pans · Ctrl+0 fits")
        hint.setObjectName("mutedLabel")
        side.addWidget(hint)
        if selection is not None:
            note = QLabel("Only the selected part of the layer will change.")
            note.setObjectName("mutedLabel")
            note.setWordWrap(True)
            side.addWidget(note)
        side.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        side.addWidget(bb)
        root.addLayout(side)
        for keys, fn in (("Ctrl+Z", self.undo), ("[", lambda: self._resize(-1)), ("]", lambda: self._resize(1)),
                         ("Ctrl+0", self.canvas.fit), ("Ctrl++", lambda: self.canvas.zoom_by(1.25)),
                         ("Ctrl+=", lambda: self.canvas.zoom_by(1.25)), ("Ctrl+-", lambda: self.canvas.zoom_by(0.8))):
            QShortcut(QKeySequence(keys), self, activated=fn)
        self.canvas.edited.connect(self._update_buttons)
        # last time's settings
        s = settings
        val = (lambda k, d: int(s.value("liquify/" + k, d))) if s is not None else (lambda k, d: d)
        try:
            vals = {"size": val("size", 100), "density": val("density", 50), "rate": val("rate", 50)}
            tool = s.value("liquify/tool", "warp") if s is not None else "warp"
            pen = s.value("liquify/pen", True) in (True, "true", "1") if s is not None else True
        except (TypeError, ValueError):
            vals, tool, pen = {"size": 100, "density": 50, "rate": 50}, "warp", True
        for k, v in vals.items():
            self.spins[k].setValue(v)
            self._setting(k, self.spins[k].value())
        self.pen.setChecked(pen)
        self.canvas.use_pressure = pen
        self.set_tool(tool if tool in self.tool_buttons else "warp")
        self._update_buttons()
        scr = self.screen().availableGeometry() if self.screen() else None
        self.resize(min(1280, scr.width() - 80) if scr else 1200, min(860, scr.height() - 80) if scr else 800)

    def set_tool(self, key):
        self.canvas.tool = key
        self.tool_buttons[key].setChecked(True)

    def _setting(self, key, v):
        if key == "size":
            self.canvas.size = v
        elif key == "density":
            self.canvas.density = v / 100
        else:
            self.canvas.rate = v / 100
        self.canvas.update()

    def _resize(self, d):
        s = self.spins["size"].value()
        step = 2 if s < 20 else 10 if s < 100 else 25 if s < 300 else 50
        self.spins["size"].setValue(s + d * step)

    def undo(self):
        if self.engine.undo() is not None:
            self.canvas.update()
        self._update_buttons()

    def restore_all(self):
        if self.engine.restore_all() is not None:
            self.canvas.update()
        self._update_buttons()

    def _update_buttons(self):
        self.undo_btn.setEnabled(self.engine.can_undo())
        self.restore_btn.setEnabled(self.engine.changed())

    def done(self, r):
        self.canvas.timer.stop()
        if self.settings is not None:
            for k, sp in self.spins.items():
                self.settings.setValue("liquify/" + k, sp.value())
            self.settings.setValue("liquify/tool", self.canvas.tool)
            self.settings.setValue("liquify/pen", self.pen.isChecked())
        super().done(r)

    def result_array(self):
        """The liquified picture (h, w, 4 RGBA), or None if nothing was changed."""
        return self.engine.result() if self.engine.changed() else None
