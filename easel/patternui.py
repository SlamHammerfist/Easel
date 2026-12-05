"""The pattern picker (shared by fill layers, Edit > Fill with Pattern, the Paint Bucket and Pattern Overlay) and
the Fill with Pattern window."""
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLineEdit,
    QMenu, QMessageBox, QPushButton, QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

from . import patterns as P

# hooks, so tests can answer for the dialogs these would open
ask_name = None            # (title, label, text, parent) -> str or None
confirm = None             # (text, parent) -> bool
open_file = None           # (parent) -> path or None


def _ask_name(title, label, text, parent):
    if ask_name is not None:
        return ask_name(title, label, text, parent)
    name, ok = QInputDialog.getText(parent, title, label, QLineEdit.Normal, text)
    return name if ok else None


def _confirm(text, parent):
    if confirm is not None:
        return confirm(text, parent)
    return QMessageBox.question(parent, "Patterns", text) == QMessageBox.Yes


def _open_file(parent):
    if open_file is not None:
        return open_file(parent)
    path, _ = QFileDialog.getOpenFileName(parent, "Pattern from Image File", "",
                                          "Images (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff)")
    return path or None


def pattern_icon(spec, size=32):
    """A swatch of the pattern (an image pattern scaled to fit, a shape pattern at a small scale)."""
    spec = dict({"pattern": P.SHAPES[0], "image": None, "color1": "#303030", "color2": "#ffffff"}, **spec)
    scale = 100.0 * 16 / P.TILE
    if spec["image"] is not None:
        arr = P.image_array(spec["image"])
        # a small image repeats at its own size; a big one is shrunk to fit
        scale = 100.0 if arr is None else min(100.0, 100.0 * size / max(arr.shape[:2]))
    return QIcon(QPixmap.fromImage(P.render_image(spec, size, size, scale)))


class PatternChooser(QWidget):
    """A list of the patterns (the shapes, then your own) and a menu to add, rename and delete your own.
    `changed` fires when another is chosen; value() is {"pattern", "image"}."""
    changed = Signal()

    def __init__(self, store, value=None, parent=None):
        super().__init__(parent)
        self.store = store
        self.extra = None              # an image pattern that isn't in the library (from a document)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.combo = QComboBox()
        self.combo.setObjectName("patternChoice")
        self.combo.setIconSize(QSize(28, 28))
        self.combo.setMinimumWidth(150)
        self.combo.currentIndexChanged.connect(lambda i: self._loading or self.changed.emit())
        lay.addWidget(self.combo, 1)
        self.more = QToolButton()
        self.more.setObjectName("patternMenu")
        self.more.setText("⋯")
        self.more.setToolTip("Add, rename or delete your patterns")
        self.more.setPopupMode(QToolButton.InstantPopup)
        self.menu = QMenu(self.more)
        self.menu.aboutToShow.connect(self._fill_menu)
        self.more.setMenu(self.menu)
        lay.addWidget(self.more)
        self._loading = False
        self._refill(value or {"pattern": P.SHAPES[0], "image": None})

    # ------------------------------------------------------------ the list
    def _refill(self, value):
        self._loading = True
        self.combo.clear()
        for name in P.SHAPES:
            self.combo.addItem(pattern_icon({"pattern": name, "image": None, "color1": "#303030",
                                             "color2": "#ffffff"}), name, ("shape", name))
        lib = self.store.all() if self.store is not None else []
        if lib:
            self.combo.insertSeparator(self.combo.count())
        for i, p in enumerate(lib):
            self.combo.addItem(pattern_icon({"image": p}), p["name"], ("lib", i))
        img = value.get("image")
        if img is not None and not any(P.same_image(img, p) for p in lib):
            self.extra = img
            self.combo.insertSeparator(self.combo.count())
            self.combo.addItem(pattern_icon({"image": img}), f"{img['name']} (in this image)", ("extra", 0))
        else:
            self.extra = None if img is None else self.extra
        self._select(value)
        self._loading = False

    def _select(self, value):
        img = value.get("image")
        want = None
        for i in range(self.combo.count()):
            d = self.combo.itemData(i)
            if d is None:
                continue
            if img is None and d == ("shape", value.get("pattern")):
                want = i
            elif img is not None and d[0] == "lib" and P.same_image(img, self.store.items[d[1]]):
                want = i
            elif img is not None and d[0] == "extra":
                want = i if want is None else want
        self.combo.setCurrentIndex(want if want is not None else 0)

    def value(self):
        d = self.combo.currentData() or ("shape", P.SHAPES[0])
        if d[0] == "shape":
            return {"pattern": d[1], "image": None}
        img = self.store.items[d[1]] if d[0] == "lib" else self.extra
        return {"pattern": P.SHAPES[0], "image": dict(img)}

    def set_value(self, value):
        self._refill(value)

    def is_image(self):
        return self.value()["image"] is not None

    # ------------------------------------------------------------ managing your patterns
    def _fill_menu(self):
        self.menu.clear()
        self.menu.addAction("Pattern from Image &File…", self.from_file)
        d = self.combo.currentData() or ("shape", "")
        own = d[0] == "lib"
        a = self.menu.addAction("&Rename Pattern…", self.rename)
        a.setEnabled(own)
        a = self.menu.addAction("&Delete Pattern", self.delete)
        a.setEnabled(own)
        if not own:
            self.menu.addSeparator()
            note = self.menu.addAction("Make your own with Edit → Define Pattern")
            note.setEnabled(False)

    def add(self, p):
        i = self.store.add(p)
        if i is not None:
            self._refill({"image": self.store.items[i]})
            self.changed.emit()
        return i

    def from_file(self):
        from .imageops import to_array
        from PySide6.QtGui import QImage
        import os
        path = _open_file(self)
        if not path:
            return None
        img = QImage(path)
        if img.isNull():
            QMessageBox.warning(self, "Patterns", "That file couldn't be opened as an image.")
            return None
        if max(img.width(), img.height()) > P.MAX_SIDE:
            img = img.scaled(P.MAX_SIDE, P.MAX_SIDE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        name = os.path.splitext(os.path.basename(path))[0] or self.store.unique_name()
        return self.add(P.make_image(name, to_array(img)))

    def rename(self):
        d = self.combo.currentData()
        if not d or d[0] != "lib":
            return
        name = _ask_name("Rename Pattern", "Name:", self.store.items[d[1]]["name"], self)
        if name and name.strip():
            self.store.rename(d[1], name)
            self._refill({"image": self.store.items[d[1]]})

    def delete(self):
        d = self.combo.currentData()
        if not d or d[0] != "lib":
            return
        if not _confirm(f"Delete the pattern “{self.store.items[d[1]]['name']}”? Images that use it keep it.", self):
            return
        self.store.remove(d[1])
        self._refill({"pattern": P.SHAPES[0], "image": None})
        self.changed.emit()


class ColourPair(QWidget):
    """A shape pattern's two colours, a swap button and Transparent background."""
    changed = Signal()

    def __init__(self, c1, c2, transparent=False, parent=None):
        from .filldialog import ColourSwatch
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.color1 = ColourSwatch(c1, "Shape colour")
        self.color2 = ColourSwatch(c2, "Background colour")
        swap = QPushButton("⇄")
        swap.setToolTip("Swap the two colours")
        swap.setFixedWidth(30)
        swap.clicked.connect(self.swap)
        for w in (self.color1, swap, self.color2):
            row.addWidget(w)
        row.addStretch(1)
        lay.addLayout(row)
        self.transparent = QCheckBox("Transparent background")
        self.transparent.setChecked(transparent)
        self.transparent.toggled.connect(self._toggled)
        lay.addWidget(self.transparent)
        self.color2.setDisabled(transparent)
        self.color1.changed.connect(self.changed)
        self.color2.changed.connect(self.changed)

    def _toggled(self, on):
        self.color2.setDisabled(on)
        self.changed.emit()

    def swap(self):
        a, b = self.color1.colour, self.color2.colour
        self.color1.set_colour(b, emit=False)
        self.color2.set_colour(a, emit=False)
        self.changed.emit()

    def value(self):
        return {"color1": self.color1.colour, "color2": self.color2.colour,
                "transparent": self.transparent.isChecked()}


class PatternFillDialog(QDialog):
    """Edit > Fill with Pattern: values() is {"spec", "scale", "opacity"}; previewed through `preview`
    (an empty dict while Preview is off)."""
    preview = Signal(dict)

    def __init__(self, parent, store, values=None, fg="#000000", bg="#ffffff"):
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.setWindowTitle("Fill with Pattern")
        v = values or {}
        spec = P.clean_spec(v.get("spec") or P.default_spec(fg, bg))
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.chooser = PatternChooser(store, spec)
        self.chooser.changed.connect(self._changed)
        form.addRow("Pattern", self.chooser)
        self.colours = ColourPair(spec["color1"], spec["color2"], spec["transparent"])
        self.colours.changed.connect(self._schedule)
        form.addRow("Colours", self.colours)
        self.scale = QSpinBox()
        self.scale.setObjectName("patternScale")
        self.scale.setRange(10, 1000)
        self.scale.setSuffix(" %")
        self.scale.setValue(int(v.get("scale", 100)))
        self.scale.setKeyboardTracking(False)
        self.scale.valueChanged.connect(self._schedule)
        form.addRow("Scale", self.scale)
        self.opacity = QSpinBox()
        self.opacity.setObjectName("patternOpacity")
        self.opacity.setRange(1, 100)
        self.opacity.setSuffix(" %")
        self.opacity.setValue(int(round(v.get("opacity", 1.0) * 100)))
        self.opacity.setKeyboardTracking(False)
        self.opacity.valueChanged.connect(self._schedule)
        form.addRow("Opacity", self.opacity)
        lay.addLayout(form)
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
        self._changed()

    def _changed(self):
        self.colours.setEnabled(not self.chooser.is_image())
        self._schedule()

    def _schedule(self, *a):
        self.timer.start()

    def _emit(self):
        self.preview.emit(self.values() if self.show_preview.isChecked() else {})

    def values(self):
        spec = dict(self.chooser.value(), **self.colours.value())
        return {"spec": P.clean_spec(spec), "scale": float(self.scale.value()), "opacity": self.opacity.value() / 100}
