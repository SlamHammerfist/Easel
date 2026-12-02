"""Dialogs: new image, image / canvas size, adjustments with live preview, text, transform."""
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QTextOption
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFontComboBox, QFormLayout,
    QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QSlider, QSpinBox, QToolButton, QVBoxLayout,
    QWidget,
)

from .imageops import LAYER_FORMAT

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


class AdjustDialog(QDialog):
    """A dialog of sliders whose values are previewed live through `preview(params)`."""
    preview = Signal(dict)

    def __init__(self, parent, title, params, checks=()):
        """params: [(key, label, lo, hi, default, decimals)], checks: [(key, label, default)]"""
        super().__init__(parent)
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


class TextDialog(QDialog):
    """Type text for a new text layer, or edit an existing one; previewed live on the canvas."""
    preview = Signal()

    def __init__(self, parent, info):
        super().__init__(parent)
        from . import text as textlib
        self._textlib = textlib
        editing = bool(info["text"])
        self.setWindowTitle("Edit Text" if editing else "Text")
        self.matrix = info["matrix"]
        self.color = QColor(info["color"])
        lay = QVBoxLayout(self)
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText("Type your text")
        self.edit.setFixedHeight(110)
        self.edit.setPlainText(info["text"])
        lay.addWidget(self.edit)
        row = QHBoxLayout()
        self.font = QFontComboBox()
        self.font.setCurrentFont(QFont(info["family"]))
        self.size = _spin(4, 2000, int(info["size"]), " px")
        self.bold = QToolButton()
        self.bold.setText("B")
        self.bold.setCheckable(True)
        self.bold.setChecked(bool(info["bold"]))
        f = self.bold.font()
        f.setBold(True)
        self.bold.setFont(f)
        self.italic = QToolButton()
        self.italic.setText("I")
        self.italic.setCheckable(True)
        self.italic.setChecked(bool(info["italic"]))
        f = self.italic.font()
        f.setItalic(True)
        self.italic.setFont(f)
        self.align = QComboBox()
        for key, label in (("left", "Left"), ("center", "Center"), ("right", "Right")):
            self.align.addItem(label, key)
        self.align.setCurrentIndex(max(0, self.align.findData(info["align"])))
        self.color_b = QToolButton()
        self.color_b.setToolTip("Text colour")
        self.color_b.setFixedSize(30, 26)
        self.color_b.clicked.connect(self._pick_color)
        self._show_color()
        row.addWidget(self.font, 1)
        row.addWidget(self.size)
        row.addWidget(self.bold)
        row.addWidget(self.italic)
        row.addWidget(self.align)
        row.addWidget(self.color_b)
        lay.addLayout(row)
        self.aa = QCheckBox("Smooth edges")
        self.aa.setChecked(bool(info["aa"]))
        lay.addWidget(self.aa)
        lay.addWidget(_buttons(self, "Update Text" if editing else "Add Text"))
        for sig in (self.edit.textChanged, self.font.currentFontChanged, self.size.valueChanged, self.bold.toggled,
                    self.italic.toggled, self.align.currentIndexChanged, self.aa.toggled):
            sig.connect(lambda *a: self.preview.emit())
        self.edit.setFocus()
        self.edit.selectAll()

    def _show_color(self):
        c = self.color
        self.color_b.setStyleSheet(f"QToolButton {{ background: {c.name()}; border: 1px solid #888; "
                                   f"border-radius: 4px; }}")

    def _pick_color(self):
        from PySide6.QtWidgets import QColorDialog
        c = QColorDialog.getColor(self.color, self, "Text Colour", QColorDialog.ShowAlphaChannel)
        if c.isValid():
            self.color = c
            self._show_color()
            self.preview.emit()

    def info(self):
        return {"text": self.edit.toPlainText(), "family": self.font.currentFont().family(),
                "size": self.size.value(), "bold": self.bold.isChecked(), "italic": self.italic.isChecked(),
                "align": self.align.currentData(), "aa": self.aa.isChecked(),
                "color": self.color.name(QColor.HexArgb), "matrix": self.matrix}

    def render(self):
        """Just the text, as an image (None while it's empty)."""
        return self._textlib.render(self.info())

    def summary(self):
        return self._textlib.summary(self.info())



class TransformDialog(QDialog):
    preview = Signal(dict)

    def __init__(self, parent, has_selection):
        super().__init__(parent)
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
