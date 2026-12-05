"""The window for a fill layer's settings (Layer > New Fill Layer, or double-click a fill layer's thumbnail):
a solid colour, a gradient or a pattern, previewed on the canvas as it changes."""
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)

from . import fills as F
from . import gradienteditor as GE
from . import gradients as G


class ColourSwatch(QPushButton):
    """A button showing a colour; click it to choose another."""
    changed = Signal(str)

    def __init__(self, colour, title, parent=None):
        super().__init__(parent)
        self.colour = QColor(colour).name()
        self.title = title
        self.setFixedSize(46, 24)
        self.setToolTip(f"{title}: click to change")
        self.clicked.connect(self.choose)

    def set_colour(self, c, emit=True):
        c = QColor(c).name()
        if c != self.colour:
            self.colour = c
            self.update()
            if emit:
                self.changed.emit(c)

    def choose(self):
        c = GE._pick_colour(QColor(self.colour), self)
        if c is not None:
            self.set_colour(c.name())

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        r = self.rect().adjusted(5, 5, -5, -5)
        p.fillRect(r, QColor(self.colour))
        p.setPen(QColor(0, 0, 0, 110))
        p.drawRect(r.adjusted(0, 0, -1, -1))
        p.end()


def _spin(lo, hi, value, suffix):
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setValue(int(round(value)))
    s.setSuffix(suffix)
    s.setKeyboardTracking(False)
    return s


class FillDialog(QDialog):
    """values() is the fill; previewed through `preview(fill)` (an empty dict while Preview is off)."""
    preview = Signal(dict)

    def __init__(self, parent, fill, store=None, fg="#000000", bg="#ffffff", patterns=None):
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.kind = fill["kind"]
        self.fg, self.bg = fg, bg
        p = F.copy_fill(fill)["params"]
        self.setWindowTitle(F.title(fill))
        lay = QVBoxLayout(self)
        if self.kind == "solid":
            self._solid(lay, p)
        elif self.kind == "gradient":
            self._gradient(lay, p, store)
        else:
            self._pattern(lay, p, patterns)
        bottom = QHBoxLayout()
        self.show_preview = QCheckBox("Preview")
        self.show_preview.setChecked(True)
        self.show_preview.toggled.connect(self._schedule)
        bottom.addWidget(self.show_preview)
        bottom.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        bottom.addWidget(bb)
        lay.addLayout(bottom)
        self.timer = QTimer(self, singleShot=True, interval=60, timeout=self._emit)
        self.timer.start()

    # ------------------------------------------------------------ the three kinds
    def _solid(self, lay, p):
        self.picker = QColorDialog(QColor(p["color"]), self)
        self.picker.setObjectName("fillColour")
        self.picker.setWindowFlags(Qt.Widget)
        self.picker.setOptions(QColorDialog.NoButtons | QColorDialog.DontUseNativeDialog)
        self.picker.currentColorChanged.connect(self._schedule)
        lay.addWidget(self.picker)

    def _gradient(self, lay, p, store):
        store = store if store is not None else G.GradientStore(None)
        form = QFormLayout()
        fg, bg = self.fg, self.bg
        # a fill layer keeps fixed colours, so later colour changes don't change the picture
        self.button = GE.GradientButton(G.resolve(p["gradient"], fg, bg), store, lambda: (fg, bg))
        self.button.changed.connect(lambda g: self.button.set_gradient(G.resolve(g, fg, bg), emit=False)
                                    if G.uses_colours(g) else None)
        self.button.changed.connect(self._schedule)
        form.addRow("Gradient", self.button)
        self.style = QComboBox()
        self.style.setObjectName("fillStyle")
        for k, title in F.STYLES.items():
            self.style.addItem(title, k)
        self.style.setCurrentIndex(self.style.findData(p["style"]))
        self.style.currentIndexChanged.connect(self._schedule)
        form.addRow("Style", self.style)
        self.angle = _spin(-180, 180, p["angle"], "°")
        self.angle.setObjectName("fillAngle")
        self.angle.setWrapping(True)
        self.angle.valueChanged.connect(self._schedule)
        form.addRow("Angle", self.angle)
        # a radial gradient looks the same at any angle
        self.style.currentIndexChanged.connect(lambda i: self.angle.setEnabled(self.style.currentData() != "radial"))
        self.angle.setEnabled(p["style"] != "radial")
        self.scale = _spin(10, 1000, p["scale"], " %")
        self.scale.setObjectName("fillScale")
        self.scale.valueChanged.connect(self._schedule)
        form.addRow("Scale", self.scale)
        off = QHBoxLayout()
        self.offset_x = _spin(-100, 100, p["offset_x"], " %")
        self.offset_y = _spin(-100, 100, p["offset_y"], " %")
        for s, tip in ((self.offset_x, "Move the centre across (percent of the width)"),
                       (self.offset_y, "Move the centre down (percent of the height)")):
            s.setToolTip(tip)
            s.valueChanged.connect(self._schedule)
        off.addWidget(QLabel("X"))
        off.addWidget(self.offset_x)
        off.addWidget(QLabel("Y"))
        off.addWidget(self.offset_y)
        centre = QPushButton("Centre")
        centre.setToolTip("Put the gradient's centre back in the middle")
        centre.clicked.connect(lambda: (self.offset_x.setValue(0), self.offset_y.setValue(0)))
        off.addWidget(centre)
        form.addRow("Offset", off)
        checks = QHBoxLayout()
        self.reverse = QCheckBox("Reverse")
        self.reverse.setChecked(p["reverse"])
        self.dither = QCheckBox("Dither")
        self.dither.setChecked(p["dither"])
        self.dither.setToolTip("A little noise, so smooth gradients don't show bands")
        for c in (self.reverse, self.dither):
            c.toggled.connect(self._schedule)
            checks.addWidget(c)
        checks.addStretch(1)
        form.addRow("", checks)
        lay.addLayout(form)

    def _pattern(self, lay, p, patterns):
        from .patternui import ColourPair, PatternChooser
        form = QFormLayout()
        self.chooser = PatternChooser(patterns, p)
        self.pattern = self.chooser.combo
        self.pattern.setObjectName("fillPattern")
        self.chooser.changed.connect(self._pattern_changed)
        form.addRow("Pattern", self.chooser)
        self.colours = ColourPair(p["color1"], p["color2"], p["transparent"])
        self.color1, self.color2, self.transparent = self.colours.color1, self.colours.color2, self.colours.transparent
        self.colours.changed.connect(self._schedule)
        form.addRow("Colours", self.colours)
        self.scale = _spin(10, 1000, p["scale"], " %")
        self.scale.setObjectName("fillScale")
        self.scale.setToolTip(f"100%: a shape pattern's tile is {F.TILE} pixels across, an image pattern its own size")
        self.scale.valueChanged.connect(self._schedule)
        form.addRow("Scale", self.scale)
        lay.addLayout(form)
        self.colours.setEnabled(not self.chooser.is_image())

    def _pattern_changed(self):
        self.colours.setEnabled(not self.chooser.is_image())    # an image pattern has its own colours
        self._schedule()

    def swap_colours(self):
        self.colours.swap()

    # ------------------------------------------------------------ results
    def _schedule(self, *a):
        self.timer.start()

    def _emit(self):
        self.preview.emit(self.values() if self.show_preview.isChecked() else {})

    def values(self):
        if self.kind == "solid":
            p = {"color": self.picker.currentColor().name()}
        elif self.kind == "gradient":
            p = {"gradient": G.copy_gradient(self.button.g), "style": self.style.currentData(),
                 "angle": float(self.angle.value()), "scale": float(self.scale.value()),
                 "reverse": self.reverse.isChecked(), "dither": self.dither.isChecked(),
                 "offset_x": float(self.offset_x.value()), "offset_y": float(self.offset_y.value())}
        else:
            p = dict(self.chooser.value(), **self.colours.value(), scale=float(self.scale.value()))
        return F.new(self.kind, p)
