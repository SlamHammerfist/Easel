"""Dialogs: new image, image / canvas size, adjustments with live preview, curves, transform,
colour range."""
import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGridLayout,
    QHBoxLayout, QLabel, QPushButton, QRadioButton, QSlider, QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

PRESETS = [
    ("Custom", None),
    ("1920 × 1080  (Full HD)", (1920, 1080)),
    ("3840 × 2160  (4K UHD)", (3840, 2160)),
    ("1280 × 720  (HD)", (1280, 720)),
    ("1080 × 1080  (Square post)", (1080, 1080)),
    ("1080 × 1920  (Story / phone)", (1080, 1920)),
    ("2480 × 3508  (A4 @ 300 dpi)", (2480, 3508)),
    ("2550 × 3300  (Letter @ 300 dpi)", (2550, 3300)),
    ("1200 × 630  (Social share image)", (1200, 630)),
    ("512 × 512  (Icon)", (512, 512)),
    ("800 × 600", (800, 600)),
]


def _buttons(dlg, ok_text="OK"):
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.button(QDialogButtonBox.Ok).setText(ok_text)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    return bb


def _spin(lo, hi, val, suffix=""):
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setValue(val)
    if suffix:
        s.setSuffix(suffix)
    s.setMinimumWidth(110)
    return s


class NewImageDialog(QDialog):
    def __init__(self, parent, w=1920, h=1080, clip_size=None):
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.setWindowTitle("New Image")
        form = QFormLayout()
        self.preset = QComboBox()
        for name, size in PRESETS:
            self.preset.addItem(name, size)
        if clip_size:
            self.preset.insertItem(1, f"Clipboard  ({clip_size[0]} × {clip_size[1]})", clip_size)
        self.preset.currentIndexChanged.connect(self._preset)
        form.addRow("Preset:", self.preset)
        self.w = _spin(1, 30000, w, " px")
        self.h = _spin(1, 30000, h, " px")
        form.addRow("Width:", self.w)
        form.addRow("Height:", self.h)
        self.bg = QComboBox()
        for label, key in (("White", "#ffffff"), ("Transparent", None), ("Black", "#000000"),
                           ("Background colour", "secondary")):
            self.bg.addItem(label, key)
        form.addRow("Background:", self.bg)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(_buttons(self, "Create"))
        if clip_size:
            self.preset.setCurrentIndex(1)

    def _preset(self):
        size = self.preset.currentData()
        if size:
            self.w.setValue(size[0])
            self.h.setValue(size[1])

    def values(self):
        return self.w.value(), self.h.value(), self.bg.currentData()


class ImageSizeDialog(QDialog):
    def __init__(self, parent, w, h, title="Image Size", resample=True):
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.setWindowTitle(title)
        self.ow, self.oh = w, h
        form = QFormLayout()
        self.w = _spin(1, 30000, w, " px")
        self.h = _spin(1, 30000, h, " px")
        self.pct = QDoubleSpinBox()
        self.pct.setRange(0.1, 10000)
        self.pct.setValue(100)
        self.pct.setSuffix(" %")
        self.lock = QCheckBox("Keep proportions")
        self.lock.setChecked(True)
        form.addRow("Width:", self.w)
        form.addRow("Height:", self.h)
        form.addRow("Scale:", self.pct)
        form.addRow("", self.lock)
        self.smooth = None
        if resample:
            self.smooth = QCheckBox("Smooth resampling (turn off for pixel art)")
            self.smooth.setChecked(True)
            form.addRow("", self.smooth)
        self._busy = False
        self.w.valueChanged.connect(lambda v: self._changed("w"))
        self.h.valueChanged.connect(lambda v: self._changed("h"))
        self.pct.valueChanged.connect(lambda v: self._changed("p"))
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(_buttons(self))

    def _changed(self, which):
        if self._busy:
            return
        self._busy = True
        if which == "p":
            k = self.pct.value() / 100
            self.w.setValue(max(1, round(self.ow * k)))
            self.h.setValue(max(1, round(self.oh * k)))
        elif self.lock.isChecked():
            if which == "w":
                k = self.w.value() / self.ow
                self.h.setValue(max(1, round(self.oh * k)))
            else:
                k = self.h.value() / self.oh
                self.w.setValue(max(1, round(self.ow * k)))
            self.pct.setValue(k * 100)
        self._busy = False

    def values(self):
        return self.w.value(), self.h.value(), (self.smooth.isChecked() if self.smooth else True)


class CanvasSizeDialog(QDialog):
    def __init__(self, parent, w, h):
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.setWindowTitle("Canvas Size")
        form = QFormLayout()
        self.w = _spin(1, 30000, w, " px")
        self.h = _spin(1, 30000, h, " px")
        form.addRow("Width:", self.w)
        form.addRow("Height:", self.h)
        grid = QGridLayout()
        grid.setSpacing(2)
        self.anchor = QButtonGroup(self)
        arrows = ["↖", "↑", "↗", "←", "•", "→", "↙", "↓", "↘"]
        for i in range(9):
            b = QToolButton()
            b.setCheckable(True)
            b.setFixedSize(28, 28)
            b.setText(arrows[i])
            self.anchor.addButton(b, i)
            grid.addWidget(b, i // 3, i % 3)
        self.anchor.button(4).setChecked(True)
        aw = QWidget()
        aw.setLayout(grid)
        form.addRow("Anchor:", aw)
        self.fill = QComboBox()
        for label, key in (("Transparent", None), ("White", "#ffffff"), ("Black", "#000000"),
                           ("Background colour", "secondary")):
            self.fill.addItem(label, key)
        form.addRow("New area:", self.fill)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(_buttons(self))

    def values(self):
        i = self.anchor.checkedId()
        return self.w.value(), self.h.value(), (i % 3) / 2, (i // 3) / 2, self.fill.currentData()


class StrokePathDialog(QDialog):
    """Edit > Stroke Path: paint along the path with the Brush, Pencil or Eraser."""

    TOOLS = (("brush", "Brush"), ("pencil", "Pencil"), ("eraser", "Eraser"))

    def __init__(self, parent, tool="brush", size=20, simulate=False):
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.setWindowTitle("Stroke Path")
        form = QFormLayout()
        self.tool = QComboBox()
        for k, label in self.TOOLS:
            self.tool.addItem(label, k)
        self.tool.setCurrentIndex(max(0, self.tool.findData(tool)))
        form.addRow("Tool:", self.tool)
        self.size = _spin(1, 2000, size, " px")
        form.addRow("Size:", self.size)
        self.simulate = QCheckBox("Simulate pressure")
        self.simulate.setChecked(simulate)
        self.simulate.setToolTip("Taper each end, as if drawn with a pen")
        form.addRow("", self.simulate)
        note = QLabel("Uses the foreground colour and the brush settings, hardness and opacity.")
        note.setObjectName("mutedLabel")
        note.setWordWrap(True)
        form.addRow("", note)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(_buttons(self))

    def values(self):
        return self.tool.currentData(), self.size.value(), self.simulate.isChecked()


class NewGuideDialog(QDialog):
    """View > New Guide: a horizontal or vertical guide at an exact position."""

    def __init__(self, parent, w, h, orient="v"):
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.setWindowTitle("New Guide")
        self._size = (w, h)
        form = QFormLayout()
        row = QHBoxLayout()
        self.orient = QButtonGroup(self)
        for i, label in enumerate(("&Vertical", "&Horizontal")):
            b = QRadioButton(label)
            self.orient.addButton(b, i)
            row.addWidget(b)
        self.orient.setExclusive(True)
        self.orient.button(0 if orient == "v" else 1).setChecked(True)
        ow = QWidget()
        ow.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        form.addRow("Orientation:", ow)
        self.pos = _spin(-30000, 60000, (w if orient == "v" else h) // 2, " px")
        form.addRow("Position:", self.pos)
        self.hint = QLabel()
        self.hint.setObjectName("mutedLabel")
        form.addRow("", self.hint)
        self.orient.idToggled.connect(self._orient)
        self._orient()
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(_buttons(self))

    def _orient(self, *a):
        w, h = self._size
        self.hint.setText(f"From the left edge (the image is {w} px wide)" if self.orient.checkedId() == 0
                          else f"From the top edge (the image is {h} px tall)")

    def values(self):
        return ("v" if self.orient.checkedId() == 0 else "h"), self.pos.value()


class AdjustDialog(QDialog):
    """A dialog of sliders whose values are previewed live through `preview(params)`."""
    preview = Signal(dict)

    def __init__(self, parent, title, params, checks=(), values=None):
        """params: [(key, label, lo, hi, default, decimals)], checks: [(key, label, default)];
        `values` starts the controls somewhere other than their defaults (Reset still goes to the defaults)."""
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.setWindowTitle(title)
        self.setMinimumWidth(380)
        self.controls = {}
        form = QFormLayout()
        for key, label, lo, hi, default, dec in params:
            row = QHBoxLayout()
            sl = QSlider(Qt.Horizontal)
            scale = 10 ** dec
            sl.setRange(int(lo * scale), int(hi * scale))
            sl.setValue(int(round(default * scale)))
            if dec:
                sp = QDoubleSpinBox()
                sp.setDecimals(dec)
                sp.setSingleStep(1 / scale)
            else:
                sp = QSpinBox()
            sp.setRange(lo, hi)
            sp.setValue(default)
            sp.setFixedWidth(80)
            sl.valueChanged.connect(lambda v, sp=sp, s=scale: sp.setValue(v / s))
            sp.valueChanged.connect(lambda v, sl=sl, s=scale: (sl.blockSignals(True), sl.setValue(int(round(v * s))),
                                                               sl.blockSignals(False), self._schedule()))
            row.addWidget(sl, 1)
            row.addWidget(sp)
            form.addRow(label + ":", row)
            self.controls[key] = (sp, default)
        for key, label, default in checks:
            cb = QCheckBox(label)
            cb.setChecked(default)
            cb.toggled.connect(self._schedule)
            form.addRow("", cb)
            self.controls[key] = (cb, default)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        bottom = QHBoxLayout()
        self.show_preview = QCheckBox("Preview")
        self.show_preview.setChecked(True)
        self.show_preview.toggled.connect(self._schedule)
        reset = QPushButton("Reset")
        reset.clicked.connect(self._reset)
        bottom.addWidget(self.show_preview)
        bottom.addStretch(1)
        bottom.addWidget(reset)
        lay.addLayout(bottom)
        lay.addWidget(_buttons(self))
        self.timer = QTimer(self, singleShot=True, interval=90, timeout=self._emit)
        for k, v in (values or {}).items():
            if k in self.controls:
                w = self.controls[k][0]
                w.setChecked(bool(v)) if isinstance(w, QCheckBox) else w.setValue(v)
        QTimer.singleShot(0, self._emit)

    def _reset(self):
        for w, default in self.controls.values():
            if isinstance(w, QCheckBox):
                w.setChecked(default)
            else:
                w.setValue(default)

    def _schedule(self, *a):
        self.timer.start()

    def _emit(self):
        self.preview.emit(self.values() if self.show_preview.isChecked() else {})

    def values(self):
        out = {}
        for k, (w, _) in self.controls.items():
            out[k] = w.isChecked() if isinstance(w, QCheckBox) else w.value()
        return out


class TransformDialog(QDialog):
    preview = Signal(dict)

    def __init__(self, parent, has_selection):
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.setWindowTitle("Transform " + ("Selection" if has_selection else "Layer"))
        form = QFormLayout()
        self.sx = QDoubleSpinBox()
        self.sy = QDoubleSpinBox()
        for s in (self.sx, self.sy):
            s.setRange(1, 2000)
            s.setValue(100)
            s.setSuffix(" %")
        self.lock = QCheckBox("Keep proportions")
        self.lock.setChecked(True)
        self.angle = QDoubleSpinBox()
        self.angle.setRange(-360, 360)
        self.angle.setSuffix(" °")
        self.dx = _spin(-30000, 30000, 0, " px")
        self.dy = _spin(-30000, 30000, 0, " px")
        self.smooth = QCheckBox("Smooth")
        self.smooth.setChecked(True)
        form.addRow("Width:", self.sx)
        form.addRow("Height:", self.sy)
        form.addRow("", self.lock)
        form.addRow("Rotate:", self.angle)
        form.addRow("Move X:", self.dx)
        form.addRow("Move Y:", self.dy)
        form.addRow("", self.smooth)
        self.sx.valueChanged.connect(lambda v: self.lock.isChecked() and self.sy.setValue(v))
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(_buttons(self, "Apply"))
        for sig in (self.sx.valueChanged, self.sy.valueChanged, self.angle.valueChanged, self.dx.valueChanged,
                    self.dy.valueChanged, self.smooth.toggled):
            sig.connect(lambda *a: self.preview.emit(self.values()))

    def values(self):
        return {"sx": self.sx.value() / 100, "sy": self.sy.value() / 100, "angle": self.angle.value(),
                "dx": self.dx.value(), "dy": self.dy.value(), "smooth": self.smooth.isChecked()}


class UpdateDialog(QDialog):
    """'A new version is available' with release notes. Sets self.choice to
    'install', 'page', 'skip' or 'later'."""

    def __init__(self, info, current, can_install=True, parent=None):
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        from PySide6.QtWidgets import QTextBrowser
        from . import theme
        self.setWindowTitle("Update available")
        self.resize(560, 420)
        self.choice = "later"
        lay = QVBoxLayout(self)
        head = QLabel(f"<b style='font-size:15px'>Easel {info.version} is available</b>"
                      f"<br><span style='color:{theme.current['subtext']}'>You have version {current}.</span>")
        lay.addWidget(head)
        notes = QTextBrowser()
        notes.setOpenExternalLinks(True)
        notes.setMarkdown(info.notes.strip() or "_No release notes._")
        lay.addWidget(QLabel("What's new:"))
        lay.addWidget(notes, 1)
        if not can_install:
            hint = QLabel("This copy of Easel isn't running from an installation, so the update can't be "
                          "installed automatically. Open the download page to get it.")
            hint.setWordWrap(True)
            hint.setStyleSheet(f"color:{theme.current['muted']}")
            lay.addWidget(hint)
        row = QHBoxLayout()
        skip = QPushButton("Skip This Version")
        later = QPushButton("Remind Me Later")
        main = QPushButton("Download and Install" if can_install else "Open Download Page")
        main.setDefault(True)
        row.addWidget(skip)
        row.addStretch()
        row.addWidget(later)
        row.addWidget(main)
        lay.addLayout(row)
        skip.clicked.connect(lambda: self._done("skip"))
        later.clicked.connect(lambda: self._done("later"))
        main.clicked.connect(lambda: self._done("install" if can_install else "page"))

    def _done(self, choice):
        self.choice = choice
        self.accept()


# ---------------------------------------------------------------- Curves
CURVE_CHANNELS = [("rgb", "RGB"), ("red", "Red"), ("green", "Green"), ("blue", "Blue")]
CURVE_COLORS = {"red": "#e5484d", "green": "#30a46c", "blue": "#3b82f6"}
CURVE_PRESETS = [
    ("Default", [(0, 0), (255, 255)]),
    ("Increase Contrast", [(0, 0), (64, 54), (192, 202), (255, 255)]),
    ("Strong Contrast", [(0, 0), (64, 38), (192, 218), (255, 255)]),
    ("Lighter", [(0, 0), (128, 160), (255, 255)]),
    ("Darker", [(0, 0), (128, 96), (255, 255)]),
    ("Faded", [(0, 40), (128, 136), (255, 238)]),
    ("Negative", [(0, 255), (255, 0)]),
]


class CurveWidget(QWidget):
    """The Curves graph: drag points to shape the curve, click to add one, double-click or drag a point off
    the graph to remove it. Arrow keys nudge the selected point (Shift: 10), Delete removes it."""
    changed = Signal()
    selection_changed = Signal()
    MARGIN = 10

    def __init__(self, hist=None):
        super().__init__()
        self.setFixedSize(320, 320)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.curves = {k: [(0, 0), (255, 255)] for k, _ in CURVE_CHANNELS}
        self.channel = "rgb"
        self.sel = None
        self._drag = False
        self.hist = hist or {}

    # geometry
    def graph(self):
        m = self.MARGIN
        return QRectF(m, m, self.width() - 2 * m, self.height() - 2 * m)

    def to_view(self, x, y):
        g = self.graph()
        return QPointF(g.left() + x / 255 * g.width(), g.bottom() - y / 255 * g.height())

    def to_curve(self, pos):
        g = self.graph()
        return ((pos.x() - g.left()) / g.width() * 255, (g.bottom() - pos.y()) / g.height() * 255)

    @property
    def points(self):
        return self.curves[self.channel]

    def set_channel(self, ch):
        self.channel = ch
        self.sel = None
        self.selection_changed.emit()
        self.update()

    def set_points(self, pts, channel=None):
        self.curves[channel or self.channel] = [tuple(map(int, p)) for p in pts]
        self.sel = None
        self.selection_changed.emit()
        self.changed.emit()
        self.update()

    def _hit(self, pos):
        for i, (x, y) in enumerate(self.points):
            v = self.to_view(x, y)
            if abs(v.x() - pos.x()) <= 7 and abs(v.y() - pos.y()) <= 7:
                return i
        return None

    def move_point(self, i, x, y):
        """Move point i, kept between its neighbours so the curve stays a function."""
        pts = list(self.points)
        lo = pts[i - 1][0] + 1 if i > 0 else 0
        hi = pts[i + 1][0] - 1 if i < len(pts) - 1 else 255
        pts[i] = (int(round(max(lo, min(hi, x)))), int(round(max(0, min(255, y)))))
        self.curves[self.channel] = pts
        self.changed.emit()
        self.selection_changed.emit()
        self.update()

    def remove_point(self, i):
        pts = self.points
        if len(pts) <= 2 or i is None:
            return
        del pts[i]
        self.sel = None
        self.changed.emit()
        self.selection_changed.emit()
        self.update()

    def add_point(self, x, y):
        x = int(round(max(0, min(255, x))))
        pts = self.points
        if any(px == x for px, _ in pts) or not pts[0][0] < x < pts[-1][0]:
            return None
        pts.append((x, int(round(max(0, min(255, y))))))
        pts.sort()
        self.sel = pts.index(next(p for p in pts if p[0] == x))
        self.changed.emit()
        self.selection_changed.emit()
        self.update()
        return self.sel

    # input
    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self.setFocus()
        pos = e.position()
        i = self._hit(pos)
        if i is None and self.graph().adjusted(-4, -4, 4, 4).contains(pos):
            x, y = self.to_curve(pos)
            i = self.add_point(x, y)
        self.sel = i
        self._drag = i is not None
        self.selection_changed.emit()
        self.update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if not self._drag or self.sel is None:
            self.setCursor(Qt.SizeAllCursor if self._hit(pos) is not None else Qt.CrossCursor)
            return
        g = self.graph()
        inner = 0 < self.sel < len(self.points) - 1
        if inner and not g.adjusted(-28, -28, 28, 28).contains(pos):
            self._drag = False      # dragged off the graph: remove it
            self.remove_point(self.sel)
            return
        x, y = self.to_curve(pos)
        self.move_point(self.sel, x, y)

    def mouseReleaseEvent(self, e):
        self._drag = False

    def mouseDoubleClickEvent(self, e):
        i = self._hit(e.position())
        if i is not None and 0 < i < len(self.points) - 1:
            self.remove_point(i)

    def keyPressEvent(self, e):
        if self.sel is None:
            return super().keyPressEvent(e)
        k = e.key()
        if k in (Qt.Key_Delete, Qt.Key_Backspace):
            if 0 < self.sel < len(self.points) - 1:
                self.remove_point(self.sel)
            return
        step = 10 if e.modifiers() & Qt.ShiftModifier else 1
        dx = {Qt.Key_Left: -step, Qt.Key_Right: step}.get(k, 0)
        dy = {Qt.Key_Down: -step, Qt.Key_Up: step}.get(k, 0)
        if dx or dy:
            x, y = self.points[self.sel]
            self.move_point(self.sel, x + dx, y + dy)
            return
        super().keyPressEvent(e)

    # drawing
    def paintEvent(self, e):
        from . import imageops as ops
        from . import theme
        t = theme.current
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        g = self.graph()
        p.fillRect(g, QColor(t["base"]))
        # histogram of the channel being edited
        h = self.hist.get(self.channel)
        if h is not None and h.max() > 0:
            hn = np.sqrt(h / h.max())
            col = QColor(CURVE_COLORS.get(self.channel, t["muted"]))
            col.setAlpha(60)
            path = QPainterPath(QPointF(g.left(), g.bottom()))
            for x in range(256):
                path.lineTo(g.left() + (x + 0.5) / 256 * g.width(), g.bottom() - hn[x] * g.height() * 0.9)
            path.lineTo(g.right(), g.bottom())
            path.closeSubpath()
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawPath(path)
        # grid and the unchanged diagonal
        p.setPen(QPen(QColor(t["border"]), 1))
        for k in (1, 2, 3):
            x = g.left() + g.width() * k / 4
            y = g.top() + g.height() * k / 4
            p.drawLine(QPointF(x, g.top()), QPointF(x, g.bottom()))
            p.drawLine(QPointF(g.left(), y), QPointF(g.right(), y))
        p.setPen(QPen(QColor(t["muted"]), 1, Qt.DashLine))
        p.drawLine(g.bottomLeft(), g.topRight())
        p.setPen(QPen(QColor(t["border"]), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(g)

        def draw_curve(pts, color, width):
            ys = ops.curve_values(pts)
            path = QPainterPath(self.to_view(0, max(0, min(255, ys[0]))))
            for x in range(1, 256):
                path.lineTo(self.to_view(x, max(0, min(255, ys[x]))))
            p.setPen(QPen(QColor(color), width))
            p.drawPath(path)

        # on RGB, the colour channels' own curves show faintly
        if self.channel == "rgb":
            for ch, color in CURVE_COLORS.items():
                if self.curves[ch] != [(0, 0), (255, 255)]:
                    c = QColor(color)
                    c.setAlpha(140)
                    draw_curve(self.curves[ch], c, 1)
        draw_curve(self.points, CURVE_COLORS.get(self.channel, t["text"]), 2)
        for i, (x, y) in enumerate(self.points):
            v = self.to_view(x, y)
            r = QRectF(v.x() - 4, v.y() - 4, 8, 8)
            p.setPen(QPen(QColor(t["text"]), 1.2))
            p.setBrush(QColor(t["text"]) if i == self.sel else QColor(t["base"]))
            p.drawRect(r)
        p.end()


class CurvesDialog(QDialog):
    """Curves with live preview; `values()` is passed to imageops.curves."""
    preview = Signal(dict)

    def __init__(self, parent, arr=None, mask=None, values=None):
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.setWindowTitle("Curves")
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Channel:"))
        self.channel = QComboBox()
        for key, label in CURVE_CHANNELS:
            self.channel.addItem(label, key)
        top.addWidget(self.channel)
        top.addStretch(1)
        top.addWidget(QLabel("Preset:"))
        self.preset = QComboBox()
        self.preset.addItem("Custom", None)
        for label, pts in CURVE_PRESETS:
            self.preset.addItem(label, pts)
        self.preset.setToolTip("A starting curve for the RGB channel")
        top.addWidget(self.preset)
        lay.addLayout(top)
        self.graph = CurveWidget(_curve_histograms(arr, mask))
        lay.addWidget(self.graph, 0, Qt.AlignHCenter)
        io = QHBoxLayout()
        self.inp = QSpinBox()
        self.out = QSpinBox()
        for s in (self.inp, self.out):
            s.setRange(0, 255)
            s.setFixedWidth(70)
        io.addWidget(QLabel("Input:"))
        io.addWidget(self.inp)
        io.addSpacing(12)
        io.addWidget(QLabel("Output:"))
        io.addWidget(self.out)
        io.addStretch(1)
        lay.addLayout(io)
        tip = QLabel("Click the graph to add a point and drag it to shape the curve. Double-click a point, "
                     "drag it off the graph or press Delete to remove it.")
        tip.setWordWrap(True)
        tip.setObjectName("mutedLabel")
        tip.setMaximumWidth(340)
        lay.addWidget(tip)
        bottom = QHBoxLayout()
        self.show_preview = QCheckBox("Preview")
        self.show_preview.setChecked(True)
        self.show_preview.toggled.connect(self._schedule)
        reset = QPushButton("Reset")
        reset.setToolTip("Reset every channel")
        reset.clicked.connect(self._reset)
        bottom.addWidget(self.show_preview)
        bottom.addStretch(1)
        bottom.addWidget(reset)
        lay.addLayout(bottom)
        lay.addWidget(_buttons(self))
        self.channel.currentIndexChanged.connect(lambda i: self.graph.set_channel(self.channel.currentData()))
        self.preset.activated.connect(self._apply_preset)
        self.graph.changed.connect(self._curve_changed)
        self.graph.selection_changed.connect(self._show_point)
        self.inp.valueChanged.connect(self._spin_changed)
        self.out.valueChanged.connect(self._spin_changed)
        self.timer = QTimer(self, singleShot=True, interval=60, timeout=self._emit)
        if values:
            for key, _ in CURVE_CHANNELS:
                if values.get(key):
                    self.graph.curves[key] = [tuple(map(int, pt)) for pt in values[key]]
            self.graph.set_points(self.graph.curves[self.channel.currentData()], self.channel.currentData())
        self._show_point()
        QTimer.singleShot(0, self._emit)

    def _apply_preset(self, i):
        pts = self.preset.itemData(i)
        if pts is None:
            return
        self._from_preset = True
        for key, _ in CURVE_CHANNELS[1:]:
            self.graph.curves[key] = [(0, 0), (255, 255)]
        self.channel.setCurrentIndex(0)
        self.graph.set_points(pts, "rgb")
        self._from_preset = False

    def _curve_changed(self):
        if not getattr(self, "_from_preset", False):
            self.preset.blockSignals(True)
            self.preset.setCurrentIndex(0)
            self.preset.blockSignals(False)
        self._schedule()

    def _show_point(self):
        g = self.graph
        on = g.sel is not None
        for s in (self.inp, self.out):
            s.blockSignals(True)
            s.setEnabled(on)
        if on:
            x, y = g.points[g.sel]
            self.inp.setValue(x)
            self.out.setValue(y)
        for s in (self.inp, self.out):
            s.blockSignals(False)

    def _spin_changed(self):
        g = self.graph
        if g.sel is not None:
            g.move_point(g.sel, self.inp.value(), self.out.value())

    def _reset(self):
        for key, _ in CURVE_CHANNELS:
            self.graph.curves[key] = [(0, 0), (255, 255)]
        self.graph.set_points([(0, 0), (255, 255)])
        self.preset.setCurrentIndex(1)

    def _schedule(self, *a):
        self.timer.start()

    def _emit(self):
        self.preview.emit(self.values() if self.show_preview.isChecked() else {})

    def values(self):
        ident = [(0, 0), (255, 255)]
        return {k: (list(self.graph.curves[k]) if self.graph.curves[k] != ident else None) for k, _ in CURVE_CHANNELS}


def _curve_histograms(arr, mask=None):
    """Per-channel histograms (256 counts) of the visible pixels, for the Curves graph."""
    if arr is None or arr.size == 0:
        return {}
    step = max(1, int((arr.shape[0] * arr.shape[1] / 1_000_000) ** 0.5))
    a = arr[::step, ::step]
    keep = a[..., 3] > 0
    if mask is not None:
        keep &= mask[::step, ::step] > 0
    px = a[keep]
    if not len(px):
        return {}
    r, g, b = (px[:, i].astype(np.int32) for i in range(3))
    lum = (r * 77 + g * 150 + b * 29 + 128) >> 8
    out = {"rgb": np.bincount(lum, minlength=256)[:256].astype(np.float64)}
    for key, c in (("red", r), ("green", g), ("blue", b)):
        out[key] = np.bincount(c, minlength=256)[:256].astype(np.float64)
    return out


class _MaskPreview(QLabel):
    """The colour-range result as a black-and-white thumbnail; clicking it picks a colour."""
    picked = Signal(int, int)          # image coordinates

    def __init__(self, w, h, box=300):
        super().__init__()
        self.scale = min(box / w, box / h, 1.0)
        self.setFixedSize(max(1, int(w * self.scale)), max(1, int(h * self.scale)))
        self.setCursor(Qt.CrossCursor)
        self.setToolTip("Click to pick the colour to select")
        self.img_size = (w, h)

    def mousePressEvent(self, e):
        x = int(e.position().x() / self.scale)
        y = int(e.position().y() / self.scale)
        w, h = self.img_size
        self.picked.emit(max(0, min(w - 1, x)), max(0, min(h - 1, y)))


class ColorRangeDialog(QDialog):
    """Select > Color Range: pick a colour (or a range like Reds or Shadows) and a fuzziness, see which
    pixels it selects, then make the selection. `result()` gives the (h, w) bool mask and the mode."""

    def __init__(self, parent, arr, color):
        from .selecttools import COLOR_RANGES
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.setWindowTitle("Color Range")
        self.arr = arr
        h, w = arr.shape[:2]
        # the preview works on a smaller copy, so dragging the slider stays quick
        step = max(1, int(np.ceil(max(w, h) / 300)))
        self.small = arr[::step, ::step]
        self.color = QColor(color)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.kind = QComboBox()
        for key, label in COLOR_RANGES:
            self.kind.addItem(label, key)
        form.addRow("Select:", self.kind)
        row = QHBoxLayout()
        self.swatch = QToolButton()
        self.swatch.setFixedSize(36, 22)
        self.swatch.setToolTip("The sampled colour: click the preview below to pick another")
        row.addWidget(self.swatch)
        row.addStretch(1)
        form.addRow("Colour:", row)
        self.fuzz = QSlider(Qt.Horizontal)
        self.fuzz.setRange(0, 200)
        self.fuzz.setValue(40)
        self.fuzz_val = QLabel("40")
        self.fuzz_val.setMinimumWidth(30)
        fr = QHBoxLayout()
        fr.addWidget(self.fuzz, 1)
        fr.addWidget(self.fuzz_val)
        form.addRow("Fuzziness:", fr)
        self.mode = QComboBox()
        for key, label in (("new", "New selection"), ("add", "Add to selection"),
                           ("subtract", "Subtract from selection"), ("intersect", "Intersect with selection")):
            self.mode.addItem(label, key)
        form.addRow("Result:", self.mode)
        self.invert = QCheckBox("Invert")
        form.addRow("", self.invert)
        lay.addLayout(form)
        self.preview = _MaskPreview(self.small.shape[1], self.small.shape[0])
        self.preview.picked.connect(lambda x, y: self._pick(x * step, y * step))
        lay.addWidget(self.preview, 0, Qt.AlignHCenter)
        self.count = QLabel()
        self.count.setObjectName("mutedLabel")
        lay.addWidget(self.count, 0, Qt.AlignHCenter)
        lay.addWidget(_buttons(self, "Select"))
        self.kind.currentIndexChanged.connect(self._update)
        self.fuzz.valueChanged.connect(self._update)
        self.invert.toggled.connect(self._update)
        self._update()

    def _pick(self, x, y):
        r, g, b, a = (int(v) for v in self.arr[y, x])
        self.color = QColor(r, g, b)
        self.kind.setCurrentIndex(0)
        self._update()

    def _weights(self, arr):
        from .selecttools import color_range
        c = self.color
        w = color_range(arr, self.kind.currentData(), (c.red(), c.green(), c.blue()), self.fuzz.value())
        return 1.0 - w if self.invert.isChecked() else w

    def _update(self, *a):
        sampled = self.kind.currentData() == "sampled"
        self.swatch.setEnabled(sampled)
        self.swatch.setStyleSheet(f"QToolButton {{ background: {self.color.name() if sampled else 'transparent'}; "
                                  "border: 1px solid #888; border-radius: 4px; }")
        self.fuzz_val.setText(str(self.fuzz.value()))
        w = self._weights(self.small)
        # white = selected; near misses show as dim grey so you can see what more fuzziness would add
        g = np.ascontiguousarray(np.where(w >= 0.5, 255, np.clip(w * 150, 0, 75)).astype(np.uint8))
        img = QImage(g.data, g.shape[1], g.shape[0], g.shape[1], QImage.Format_Grayscale8).copy()
        self.preview.setPixmap(QPixmap.fromImage(img).scaled(self.preview.size(), Qt.IgnoreAspectRatio,
                                                            Qt.SmoothTransformation))
        pct = 100.0 * float((w >= 0.5).mean()) if w.size else 0.0
        self.count.setText(f"White is selected: about {pct:.0f}% of the image")

    def result(self):
        """((h, w) bool mask, mode)"""
        return self._weights(self.arr) >= 0.5, self.mode.currentData()


class RecoveryDialog(QDialog):
    """Offer back the unsaved images an earlier Easel left behind. choice: "restore", "discard" or None
    (decide later); selected(): the entries ticked."""

    def __init__(self, parent, entries, crashed=True):
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        import time as _time
        import zipfile
        from PySide6.QtGui import QIcon, QImage, QPixmap
        from PySide6.QtWidgets import QListWidget, QListWidgetItem
        self.setWindowTitle("Recover Unsaved Images")
        self.entries = entries
        self.choice = None
        lay = QVBoxLayout(self)
        n = len(entries)
        head = QLabel(("<b style='font-size:14px'>Easel didn't close properly last time</b><br>"
                       if crashed else "<b style='font-size:14px'>Unsaved images from an earlier session</b><br>") +
                      ("This image had unsaved changes. Easel kept a copy:" if n == 1 else
                       f"These {n} images had unsaved changes. Easel kept a copy of each:"))
        head.setWordWrap(True)
        lay.addWidget(head)
        self.list = QListWidget()
        self.list.setIconSize(QSize(64, 64))
        self.list.setSpacing(2)
        for e in entries:
            when = _time.strftime("%d %b %Y, %H:%M", _time.localtime(e.get("saved", 0))).lstrip("0")
            where = e.get("path") or "Never saved"
            layers = e.get("layers", 1)
            text = (f"{e.get('title') or 'Untitled'}\n{where}\n"
                    f"{e.get('width', '?')} × {e.get('height', '?')} px · {layers} layer{'s' if layers != 1 else ''}"
                    f" · copy from {when}")
            it = QListWidgetItem(text)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            try:
                with zipfile.ZipFile(e["ora"]) as z:
                    img = QImage.fromData(z.read("Thumbnails/thumbnail.png"))
                if not img.isNull():
                    it.setIcon(QIcon(QPixmap.fromImage(img)))
            except Exception:
                pass
            it.setToolTip(where)
            self.list.addItem(it)
        lay.addWidget(self.list)
        note = QLabel("Restored images open as unsaved changes; save them to keep them. Their undo history "
                      "isn't kept.")
        note.setWordWrap(True)
        lay.addWidget(note)
        row = QHBoxLayout()
        self.discard_btn = QPushButton("Delete Copies…")
        self.discard_btn.setToolTip("Delete the ticked copies. This can't be undone.")
        self.discard_btn.clicked.connect(lambda: self._done("discard"))
        later = QPushButton("Decide Later")
        later.setToolTip("Keep the copies: File > Recover Unsaved Images opens this again")
        later.clicked.connect(self.reject)
        self.restore_btn = QPushButton("Restore")
        self.restore_btn.setDefault(True)
        self.restore_btn.clicked.connect(lambda: self._done("restore"))
        row.addWidget(self.discard_btn)
        row.addStretch(1)
        row.addWidget(later)
        row.addWidget(self.restore_btn)
        lay.addLayout(row)
        self.list.itemChanged.connect(self._ticks)
        self.resize(560, min(520, 210 + 78 * n))

    def _ticks(self):
        any_ = bool(self.selected())
        self.restore_btn.setEnabled(any_)
        self.discard_btn.setEnabled(any_)

    def _done(self, choice):
        self.choice = choice
        self.accept()

    def selected(self):
        return [e for i, e in enumerate(self.entries) if self.list.item(i).checkState() == Qt.Checked]


class ContentAwareFillDialog(QDialog):
    """Edit > Content-Aware Fill: where the texture comes from and where the result goes."""

    def __init__(self, parent, values=None, empty_layer=False):
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.setWindowTitle("Content-Aware Fill")
        v = dict(all_layers=False, whole=False, expand=2, new_layer=False)
        v.update(values or {})
        if empty_layer:
            v.update(all_layers=True, new_layer=True)
        form = QFormLayout()
        self.source = QComboBox()
        self.source.addItem("This layer", False)
        self.source.addItem("All layers", True)
        self.source.setCurrentIndex(1 if v["all_layers"] else 0)
        form.addRow("Sample from:", self.source)
        self.area = QComboBox()
        self.area.addItem("Around the selection", False)
        self.area.addItem("Whole image (slower)", True)
        self.area.setCurrentIndex(1 if v["whole"] else 0)
        form.addRow("Sample area:", self.area)
        self.expand = _spin(0, 50, v["expand"], " px")
        self.expand.setToolTip("Grow the area a little, so an object's soft edge or halo is filled too")
        form.addRow("Expand selection:", self.expand)
        self.new_layer = QCheckBox("Fill on a new layer")
        self.new_layer.setToolTip("Put the fill on its own layer above, leaving this layer untouched")
        self.new_layer.setChecked(v["new_layer"])
        form.addRow("", self.new_layer)
        lay = QVBoxLayout(self)
        intro = QLabel("Fills the selection with texture from around it, as if what was there had never "
                       "been. Select a little more than the object, shadow included.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        if empty_layer:
            note = QLabel("This layer is empty around the selection, so the fill samples all layers and "
                          "goes on a new layer.")
            note.setWordWrap(True)
            lay.addWidget(note)
        lay.addLayout(form)
        lay.addWidget(_buttons(self, "Fill"))
        self.setMinimumWidth(380)

    def values(self):
        return dict(all_layers=self.source.currentData(), whole=self.area.currentData(),
                    expand=self.expand.value(), new_layer=self.new_layer.isChecked())


class _ColorButton(QPushButton):
    """A button showing a colour; clicking it opens the colour picker."""
    changed = Signal(str)

    def __init__(self, color, title):
        super().__init__()
        self.title = title
        self.setFixedSize(64, 26)
        self.set_color(color)
        self.clicked.connect(self._choose)

    def set_color(self, color):
        self.color = QColor(color).name()
        pm = QPixmap(46, 14)
        pm.fill(QColor(self.color))
        p = QPainter(pm)
        p.setPen(QColor(0, 0, 0, 90))
        p.drawRect(0, 0, 45, 13)
        p.end()
        self.setIcon(pm)
        self.setIconSize(pm.size())
        self.setToolTip(self.color)

    def _choose(self):
        from PySide6.QtWidgets import QColorDialog
        c = QColorDialog.getColor(QColor(self.color), self, self.title)
        if c.isValid():
            self.set_color(c.name())
            self.changed.emit(self.color)


class LayerStyleDialog(QDialog):
    """Layer > Layer Style: drop shadow, outer glow, stroke and colour overlay, previewed live through
    `preview(effects)` (None while Preview is off, to show the layer as it was)."""
    preview = Signal(object)

    # (key, label, kind, lo, hi, suffix) per effect; kinds: color, pct (0..1 stored), int, combo
    FIELDS = {
        "drop_shadow": [("color", "Colour", "color"), ("opacity", "Opacity", "pct", 0, 100, " %"),
                        ("angle", "Angle", "int", -180, 180, "°"), ("distance", "Distance", "int", 0, 250, " px"),
                        ("spread", "Spread", "int", 0, 100, " %"), ("size", "Size", "int", 0, 250, " px")],
        "outer_glow": [("color", "Colour", "color"), ("opacity", "Opacity", "pct", 0, 100, " %"),
                       ("spread", "Spread", "int", 0, 100, " %"), ("size", "Size", "int", 0, 250, " px")],
        "stroke": [("size", "Size", "int", 1, 250, " px"),
                   ("position", "Position", "combo", [("outside", "Outside"), ("inside", "Inside"),
                                                     ("center", "Centre")]),
                   ("color", "Colour", "color"), ("opacity", "Opacity", "pct", 0, 100, " %")],
        "color_overlay": [("color", "Colour", "color"), ("opacity", "Opacity", "pct", 0, 100, " %")],
        "pattern_overlay": [("spec", "Pattern", "pattern"), ("scale", "Scale", "int", 10, 1000, " %"),
                            ("opacity", "Opacity", "pct", 0, 100, " %")],
    }

    def __init__(self, parent, effects=None, first=None):
        from PySide6.QtWidgets import QListWidget, QListWidgetItem, QStackedWidget
        from . import fx as fxlib
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.setWindowTitle("Layer Style")
        self.fxlib = fxlib
        self.fx = fxlib.normalized(effects) if effects is not None else fxlib.default_effects()
        self.widgets = {k: {} for k in fxlib.EFFECTS}
        self._loading = True
        self.list = QListWidget()
        self.list.setFixedWidth(170)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.pages = QStackedWidget()
        for k in fxlib.EFFECTS:
            it = QListWidgetItem(fxlib.LABELS[k])
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if self.fx[k]["on"] else Qt.Unchecked)
            self.list.addItem(it)
            self.pages.addWidget(self._page(k))
        self.list.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.list.itemChanged.connect(self._checked)
        start = fxlib.EFFECTS.index(first) if first in fxlib.EFFECTS else \
            next((i for i, k in enumerate(fxlib.EFFECTS) if self.fx[k]["on"]), 0)
        self.list.setCurrentRow(start)
        body = QHBoxLayout()
        body.addWidget(self.list)
        body.addWidget(self.pages, 1)
        lay = QVBoxLayout(self)
        lay.addLayout(body)
        bottom = QHBoxLayout()
        self.show_preview = QCheckBox("Preview")
        self.show_preview.setChecked(True)
        self.show_preview.toggled.connect(self._schedule)
        clear = QPushButton("Clear All")
        clear.setToolTip("Turn every effect off")
        clear.clicked.connect(self._clear)
        bottom.addWidget(self.show_preview)
        bottom.addStretch(1)
        bottom.addWidget(clear)
        lay.addLayout(bottom)
        lay.addWidget(_buttons(self))
        self.setMinimumWidth(560)
        self.timer = QTimer(self, singleShot=True, interval=60, timeout=self._emit)
        self._loading = False

    def _page(self, k):
        w = QWidget()
        form = QFormLayout(w)
        for spec in self.FIELDS[k]:
            key, label, kind = spec[:3]
            val = self.fx[k][key]
            if kind == "pattern":
                from .patternui import ColourPair, PatternChooser
                from . import patterns as patlib
                store = getattr(self.parent(), "pattern_store", None) or patlib.PatternStore(None)
                c = PatternChooser(store, val)
                pair = ColourPair(val["color1"], val["color2"], val["transparent"])
                pair.setEnabled(not c.is_image())

                def spec_changed(c=c, pair=pair, k=k, key=key):
                    pair.setEnabled(not c.is_image())
                    self._set(k, key, patlib.clean_spec(dict(c.value(), **pair.value())))
                c.changed.connect(spec_changed)
                pair.changed.connect(spec_changed)
                form.addRow(label + ":", c)
                form.addRow("Colours:", pair)
                self.widgets[k]["colours"] = pair
            elif kind == "color":
                c = _ColorButton(val, f"{self.fxlib.LABELS[k]} Colour")
                c.changed.connect(lambda v, k=k, key=key: self._set(k, key, v))
                form.addRow(label + ":", c)
            elif kind == "combo":
                c = QComboBox()
                for data, text in spec[3]:
                    c.addItem(text, data)
                c.setCurrentIndex(max(0, c.findData(val)))
                c.currentIndexChanged.connect(lambda _i, c=c, k=k, key=key: self._set(k, key, c.currentData()))
                form.addRow(label + ":", c)
            else:
                lo, hi, suffix = spec[3:6]
                row = QHBoxLayout()
                sl = QSlider(Qt.Horizontal)
                sl.setRange(lo, hi)
                sp = QSpinBox()
                sp.setRange(lo, hi)
                sp.setSuffix(suffix)
                sp.setFixedWidth(84)
                v = round(val * 100) if kind == "pct" else int(val)
                sl.setValue(v)
                sp.setValue(v)
                sl.valueChanged.connect(sp.setValue)
                sp.valueChanged.connect(sl.setValue)
                sp.valueChanged.connect(lambda v, k=k, key=key, pct=kind == "pct":
                                        self._set(k, key, v / 100.0 if pct else int(v)))
                row.addWidget(sl, 1)
                row.addWidget(sp)
                c = sp
                form.addRow(label + ":", row)
            self.widgets[k][key] = c
        return w

    def _set(self, k, key, value):
        if self._loading:
            return
        self.fx[k][key] = value
        if not self.fx[k]["on"]:              # changing a setting turns its effect on
            self.list.item(self.fxlib.EFFECTS.index(k)).setCheckState(Qt.Checked)
        self._schedule()

    def _checked(self, item):
        k = self.fxlib.EFFECTS[self.list.row(item)]
        self.fx[k]["on"] = item.checkState() == Qt.Checked
        if not self._loading:
            self.list.setCurrentItem(item)
            self._schedule()

    def _clear(self):
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(Qt.Unchecked)

    def _schedule(self, *a):
        self.timer.start()

    def _emit(self):
        self.preview.emit(self.fxlib.copy_effects(self.fx) if self.show_preview.isChecked() else None)

    def effects(self):
        """The chosen style, or None when every effect is off."""
        return self.fxlib.copy_effects(self.fx) if self.fxlib.active(self.fx) else None
