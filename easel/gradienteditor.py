"""The Gradient Editor, the gradient picker button (for the Gradient tool's options bar) and Gradient Map's
window."""
import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QSpinBox, QToolButton, QVBoxLayout,
    QWidget,
)

from . import gradients as G

# hooks, so tests can answer for the dialogs these would open
pick_colour = None          # (QColor initial, parent) -> QColor or None
ask_name = None             # (title, label, text, parent) -> str or None
confirm = None              # (text, parent) -> bool


def _pick_colour(initial, parent):
    if pick_colour is not None:
        return pick_colour(initial, parent)
    c = QColorDialog.getColor(initial, parent, "Stop Colour")
    return c if c.isValid() else None


def _ask_name(title, label, text, parent):
    if ask_name is not None:
        return ask_name(title, label, text, parent)
    name, ok = QInputDialog.getText(parent, title, label, QLineEdit.Normal, text)
    return name.strip() if ok and name.strip() else None


def _confirm(text, parent):
    if confirm is not None:
        return confirm(text, parent)
    return QMessageBox.question(parent, "Easel", text) == QMessageBox.Yes


def gradient_image(g, w, h, fg="#000000", bg="#ffffff", check=6):
    """A QImage of the gradient over a checkerboard (so see-through parts show)."""
    w, h = max(1, int(w)), max(1, int(h))
    s = G.sample(g, w, fg, bg)
    yy, xx = np.mgrid[0:h, 0:w]
    board = np.where(((xx // check) + (yy // check)) % 2 == 0, 255.0, 204.0)[..., None]
    a = s[None, :, 3:4]
    rgb = s[None, :, :3] * a + board * (1 - a)
    arr = np.empty((h, w, 4), np.uint8)
    arr[..., :3] = np.clip(rgb + 0.5, 0, 255)
    arr[..., 3] = 255
    arr = np.ascontiguousarray(arr)
    return QImage(arr.data, w, h, w * 4, QImage.Format_RGBA8888).copy()


def gradient_icon(g, fg="#000000", bg="#ffffff", w=64, h=18):
    pm = QPixmap.fromImage(gradient_image(g, w, h, fg, bg, check=4))
    p = QPainter(pm)
    p.setPen(QPen(QColor(0, 0, 0, 90), 1))
    p.drawRect(0, 0, w - 1, h - 1)
    p.end()
    return QIcon(pm)


class StopBar(QWidget):
    """The gradient with its stops: opacity stops above the bar, colour stops below. Click above or below the
    bar to add a stop, drag one to move it, drag it well away from the bar to take it off."""
    changed = Signal()
    selected = Signal()

    M = 10              # side margin
    TOP = 18            # the bar's top
    BAR = 30            # the bar's height

    def __init__(self, g, fg="#000000", bg="#ffffff", parent=None):
        super().__init__(parent)
        self.g = G.normalise(g)
        self.fg, self.bg = fg, bg
        self.sel = ("colors", 0)
        self._drag = None
        self.setMinimumSize(360, self.TOP + self.BAR + 22)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    def set_gradient(self, g, keep_sel=False):
        self.g = G.normalise(g)
        kind, i = self.sel
        if not keep_sel or i >= len(self.g[kind]):
            self.sel = ("colors", 0)
        self.update()
        self.selected.emit()

    # geometry
    def bar_rect(self):
        return QRectF(self.M, self.TOP, self.width() - 2 * self.M, self.BAR)

    def x_of(self, pos):
        r = self.bar_rect()
        return r.left() + pos * r.width()

    def pos_of(self, x):
        r = self.bar_rect()
        return min(1.0, max(0.0, (x - r.left()) / max(1.0, r.width())))

    def marker_at(self, pt):
        r = self.bar_rect()
        if pt.y() < r.top():
            kind = "alphas"
        elif pt.y() > r.bottom():
            kind = "colors"
        else:
            return None
        best, bi = 7.0, None
        for i, (p, _) in enumerate(self.g[kind]):
            d = abs(self.x_of(p) - pt.x())
            if d <= best:
                best, bi = d, i
        return (kind, bi) if bi is not None else None

    def stop(self):
        kind, i = self.sel
        return self.g[kind][i]

    # changes
    def add_stop(self, kind, pos):
        if len(self.g[kind]) >= G.MAX_STOPS:
            return None
        r, gg, b, a = G.colour_at(self.g, pos, self.fg, self.bg)
        s = [pos, "#%02x%02x%02x" % (r, gg, b)] if kind == "colors" else [pos, round(a, 3)]
        self.g[kind].append(s)
        self._sort(kind, s)
        self.changed.emit()
        return self.sel

    def move_stop(self, pos):
        s = self.stop()
        s[0] = min(1.0, max(0.0, pos))
        self._sort(self.sel[0], s)
        self.update()
        self.changed.emit()

    def remove_stop(self):
        kind, i = self.sel
        if len(self.g[kind]) <= 1:
            return False
        del self.g[kind][i]
        self.sel = (kind, max(0, i - 1))
        self.update()
        self.selected.emit()
        self.changed.emit()
        return True

    def set_value(self, value):
        """The selected stop's colour ("#rrggbb", "fg", "bg") or opacity (0–1)."""
        self.stop()[1] = value
        self.update()
        self.changed.emit()

    def _sort(self, kind, s):
        self.g[kind].sort(key=lambda t: t[0])
        self.sel = (kind, next(i for i, t in enumerate(self.g[kind]) if t is s))
        self.update()
        self.selected.emit()

    # mouse
    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        pt = e.position()
        hit = self.marker_at(pt)
        if hit is None:
            r = self.bar_rect()
            if pt.y() < r.top() or pt.y() > r.bottom():
                kind = "alphas" if pt.y() < r.top() else "colors"
                if self.add_stop(kind, self.pos_of(pt.x())) is None:
                    return
                hit = self.sel
            else:
                return
        self.sel = hit
        self._drag = {"x": pt.x(), "pos": self.stop()[0], "away": False}
        self.update()
        self.selected.emit()

    def mouseMoveEvent(self, e):
        d = self._drag
        if d is None:
            return
        pt = e.position()
        r = self.bar_rect()
        d["away"] = len(self.g[self.sel[0]]) > 1 and (pt.y() < r.top() - 34 or pt.y() > r.bottom() + 34)
        self.move_stop(d["pos"] + (pt.x() - d["x"]) / max(1.0, r.width()))

    def mouseReleaseEvent(self, e):
        d, self._drag = self._drag, None
        if d is not None and d["away"]:
            self.remove_stop()
        self.update()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.remove_stop()
            return
        if e.key() in (Qt.Key_Left, Qt.Key_Right):
            step = (0.1 if e.modifiers() & Qt.ShiftModifier else 0.01) * (-1 if e.key() == Qt.Key_Left else 1)
            self.move_stop(self.stop()[0] + step)
            return
        super().keyPressEvent(e)

    # drawing
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.bar_rect()
        p.drawImage(r.toRect(), gradient_image(self.g, r.width(), r.height(), self.fg, self.bg))
        p.setPen(QPen(self.palette().mid().color(), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(r)
        away = self._drag is not None and self._drag["away"]
        for kind in ("alphas", "colors"):
            for i, (pos, v) in enumerate(self.g[kind]):
                sel = self.sel == (kind, i)
                if sel and away:
                    continue
                x = self.x_of(pos)
                if kind == "alphas":
                    tip, base = r.top() - 1, r.top() - 8
                    box = QRectF(x - 6, 1, 12, base - 1)
                    fill = QColor(int(255 * (1 - v)), int(255 * (1 - v)), int(255 * (1 - v)))
                else:
                    tip, base = r.bottom() + 1, r.bottom() + 8
                    box = QRectF(x - 6, base, 12, self.height() - base - 2)
                    if v in ("fg", "bg"):
                        fill = QColor(self.fg if v == "fg" else self.bg)
                    else:
                        fill = QColor(v)
                p.setPen(QPen(QColor(0, 0, 0, 200), 1))
                p.setBrush(self.palette().highlight().color() if sel else QColor("#f4f4f4"))
                p.drawPolygon(QPolygonF([QPointF(x, tip), QPointF(x - 6, base), QPointF(x + 6, base)]))
                p.setBrush(fill)
                p.setPen(QPen(self.palette().highlight().color() if sel else QColor(0, 0, 0, 160), 2 if sel else 1))
                p.drawRect(box)
                if kind == "colors" and v in ("fg", "bg"):
                    p.setPen(QPen(QColor("white"), 1))
                    p.drawText(box, Qt.AlignCenter, "F" if v == "fg" else "B")
        p.end()


class GradientEditor(QDialog):
    """Edit a gradient: pick a preset, move, add and remove colour and opacity stops, and save your own
    presets. `result()` after OK. `changed(gradient)` fires as it changes."""
    changed = Signal(dict)

    def __init__(self, parent, g, store, fg="#000000", bg="#ffffff"):
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.setWindowTitle("Gradient Editor")
        self._updating = False
        self.store = store
        self.fg, self.bg = fg, bg
        lay = QVBoxLayout(self)

        lay.addWidget(QLabel("Presets"))
        self.presets = QListWidget()
        self.presets.setObjectName("gradientPresets")
        self.presets.setViewMode(QListView.IconMode)
        self.presets.setIconSize(QSize(56, 28))
        self.presets.setGridSize(QSize(64, 36))
        self.presets.setMovement(QListView.Static)
        self.presets.setResizeMode(QListView.Adjust)
        self.presets.setFixedHeight(120)
        self.presets.setContextMenuPolicy(Qt.CustomContextMenu)
        self.presets.customContextMenuRequested.connect(self._preset_menu)
        self.presets.itemClicked.connect(lambda it: self.load_preset(self.presets.row(it)))
        lay.addWidget(self.presets)

        row = QHBoxLayout()
        row.addWidget(QLabel("Name"))
        self.name = QLineEdit()
        self.name.setObjectName("gradientName")
        row.addWidget(self.name, 1)
        self.save_btn = QPushButton("Save as Preset")
        self.save_btn.setToolTip("Keep this gradient with the presets above")
        self.save_btn.clicked.connect(self.save_preset)
        row.addWidget(self.save_btn)
        lay.addLayout(row)

        self.bar = StopBar(g, fg, bg)
        self.bar.setToolTip("Click above the bar to add an opacity stop, below it to add a colour stop. Drag a "
                            "stop to move it; drag it off (or press Delete) to take it away.")
        self.bar.changed.connect(self._bar_changed)
        self.bar.selected.connect(self._show_stop)
        lay.addWidget(self.bar)

        # the selected stop
        stop = QHBoxLayout()
        self.stop_label = QLabel()
        stop.addWidget(self.stop_label)
        self.colour_btn = QToolButton()
        self.colour_btn.setObjectName("stopColour")
        self.colour_btn.setFixedSize(40, 22)
        self.colour_btn.setToolTip("The stop's colour: click to choose one")
        self.colour_btn.clicked.connect(self._choose_colour)
        stop.addWidget(self.colour_btn)
        self.colour_kind = QComboBox()
        self.colour_kind.setObjectName("stopKind")
        for k, t in (("fixed", "Colour"), ("fg", "Foreground"), ("bg", "Background")):
            self.colour_kind.addItem(t, k)
        self.colour_kind.setToolTip("Foreground and Background follow the current colours when you use it")
        self.colour_kind.activated.connect(self._kind_chosen)
        stop.addWidget(self.colour_kind)
        self.opacity = QSpinBox()
        self.opacity.setObjectName("stopOpacity")
        self.opacity.setRange(0, 100)
        self.opacity.setSuffix("%")
        self.opacity.valueChanged.connect(lambda v: self._updating or self.bar.set_value(v / 100.0))
        stop.addWidget(self.opacity)
        stop.addWidget(QLabel("Location"))
        self.location = QSpinBox()
        self.location.setObjectName("stopLocation")
        self.location.setRange(0, 100)
        self.location.setSuffix("%")
        self.location.valueChanged.connect(lambda v: self._updating or self.bar.move_stop(v / 100.0))
        stop.addWidget(self.location)
        stop.addStretch(1)
        self.delete_btn = QPushButton("Delete")
        self.delete_btn.setToolTip("Take the selected stop away (Delete)")
        self.delete_btn.clicked.connect(self.bar.remove_stop)
        stop.addWidget(self.delete_btn)
        self.reverse_btn = QPushButton("Reverse")
        self.reverse_btn.setToolTip("Flip the gradient end to end")
        self.reverse_btn.clicked.connect(self.reverse)
        stop.addWidget(self.reverse_btn)
        lay.addLayout(stop)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self.name.setText(self.bar.g["name"])
        self.name.textEdited.connect(lambda t: self.bar.g.__setitem__("name", t.strip() or "Custom"))
        self._fill_presets()
        self._show_stop()
        self.resize(560, 360)

    # presets
    def _fill_presets(self):
        self.presets.clear()
        for i, g in enumerate(self.store.all()):
            it = QListWidgetItem(gradient_icon(g, self.fg, self.bg, 56, 28), "")
            it.setToolTip(g["name"] + ("" if self.store.is_builtin(i) else "  (right-click to rename or delete)"))
            self.presets.addItem(it)

    def load_preset(self, i):
        gs = self.store.all()
        if 0 <= i < len(gs):
            self.bar.set_gradient(gs[i])
            self.name.setText(gs[i]["name"])
            self._bar_changed()

    def save_preset(self):
        name = self.name.text().strip() or "Custom"
        i = self.store.add(self.bar.g, name)
        self._fill_presets()
        self.presets.setCurrentRow(i)

    def _preset_menu(self, pos):
        it = self.presets.itemAt(pos)
        if it is None:
            return
        i = self.presets.row(it)
        if self.store.is_builtin(i):
            return
        m = QMenu(self)
        ren = m.addAction("Rename…")
        dele = m.addAction("Delete")
        a = self.exec_menu(m, self.presets.viewport().mapToGlobal(pos))
        if a is ren:
            self.rename_preset(i)
        elif a is dele:
            self.delete_preset(i)

    def exec_menu(self, m, at):
        a = m.exec(at)
        m.deleteLater()        # the chosen action is only compared, not used, after this
        return a

    def rename_preset(self, i):
        old = self.store.all()[i]["name"]
        name = _ask_name("Rename Gradient", "Name:", old, self)
        if name:
            self.store.rename(i, name)
            self._fill_presets()

    def delete_preset(self, i):
        if _confirm(f"Delete the gradient “{self.store.all()[i]['name']}”?", self):
            self.store.remove(i)
            self._fill_presets()

    # the selected stop
    def _show_stop(self):
        self._updating = True
        try:
            kind, i = self.bar.sel
            pos, v = self.bar.stop()
            colour = kind == "colors"
            self.stop_label.setText("Colour stop" if colour else "Opacity stop")
            self.colour_btn.setVisible(colour)
            self.colour_kind.setVisible(colour)
            self.opacity.setVisible(not colour)
            self.location.setValue(int(round(pos * 100)))
            if colour:
                self.colour_kind.setCurrentIndex(self.colour_kind.findData(v if v in ("fg", "bg") else "fixed"))
                c = QColor(self.fg if v == "fg" else self.bg if v == "bg" else v)
                self.colour_btn.setStyleSheet(f"QToolButton {{ background: {c.name()}; border: 1px solid #888;"
                                              f" border-radius: 4px; }}")
            else:
                self.opacity.setValue(int(round(v * 100)))
            self.delete_btn.setEnabled(len(self.bar.g[kind]) > 1)
        finally:
            self._updating = False

    def _choose_colour(self):
        pos, v = self.bar.stop()
        c = _pick_colour(QColor(self.fg if v == "fg" else self.bg if v == "bg" else v), self)
        if c is not None:
            self.bar.set_value(c.name())
            self._show_stop()

    def _kind_chosen(self, i):
        k = self.colour_kind.itemData(i)
        pos, v = self.bar.stop()
        if k == "fixed":
            if v in ("fg", "bg"):
                self.bar.set_value(QColor(self.fg if v == "fg" else self.bg).name())
        else:
            self.bar.set_value(k)
        self._show_stop()

    def reverse(self):
        name = self.bar.g["name"]
        g = G.flipped(self.bar.g)
        g["name"] = name
        self.bar.set_gradient(g, keep_sel=True)
        self._bar_changed()

    def _bar_changed(self):
        self._show_stop()
        self.changed.emit(self.result())

    def result(self):
        g = G.normalise(self.bar.g)
        g["name"] = self.name.text().strip() or "Custom"
        return g


class GradientButton(QToolButton):
    """Shows the gradient; click to edit it, or the arrow for the presets. `changed(gradient)`."""
    changed = Signal(dict)

    def __init__(self, g, store, colours=None, parent=None, colour_signal=None):
        """colours: () -> (fg, bg), the current colours (for gradients that follow them); colour_signal: a
        signal that fires when they change."""
        super().__init__(parent)
        self.g = G.normalise(g)
        self.store = store
        self.colours = colours or (lambda: ("#000000", "#ffffff"))
        self.setObjectName("gradientButton")
        self.setPopupMode(QToolButton.MenuButtonPopup)
        self.menu_ = QMenu(self)
        self.menu_.aboutToShow.connect(self._fill_menu)
        self.setMenu(self.menu_)
        self.clicked.connect(self.edit)
        self._refresh()
        if colour_signal is not None:
            import shiboken6
            slot = lambda *a: shiboken6.isValid(self) and self._refresh()
            colour_signal.connect(slot)

            def _drop(*a, sig=colour_signal, f=slot):
                try:
                    sig.disconnect(f)
                except (RuntimeError, TypeError):
                    pass
            self.destroyed.connect(_drop)

    def _refresh(self):
        self.setToolTip(f"{self.g['name']}: click to edit the gradient, or the arrow to pick a preset")
        self.update()

    def sizeHint(self):
        return QSize(136, 26)

    def minimumSizeHint(self):
        return QSize(100, 24)

    def paintEvent(self, e):
        # the button as usual (its frame and menu arrow), with the gradient drawn across it
        super().paintEvent(e)
        fg, bg = self.colours()
        r = self.rect().adjusted(5, 5, -22, -5)
        p = QPainter(self)
        p.drawImage(r, gradient_image(self.g, r.width(), r.height(), fg, bg, check=4))
        p.setPen(QPen(QColor(0, 0, 0, 90), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(r.adjusted(0, 0, -1, -1))
        p.end()

    def set_gradient(self, g, emit=True):
        self.g = G.normalise(g)
        self._refresh()
        if emit:
            self.changed.emit(G.copy_gradient(self.g))

    def _fill_menu(self):
        self.menu_.clear()
        fg, bg = self.colours()
        for g in self.store.all():
            a = self.menu_.addAction(gradient_icon(g, fg, bg, 56, 14), g["name"])
            a.triggered.connect(lambda c=False, g=g: self.set_gradient(g))
        self.menu_.addSeparator()
        self.menu_.addAction("Edit Gradient…", self.edit)

    def edit(self):
        fg, bg = self.colours()
        dd = GradientEditor(self.window(), self.g, self.store, fg, bg)
        if self.run_editor(dd):
            self.set_gradient(dd.result())

    def run_editor(self, dd):
        return dd.exec() == QDialog.Accepted


class GradientMapDialog(QDialog):
    """Image > Adjustments > Gradient Map: values() is {"gradient", "reverse"}; previewed through
    `preview(values)` (an empty dict while Preview is off)."""
    preview = Signal(dict)

    def __init__(self, parent, store, values=None, fg="#000000", bg="#ffffff"):
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.setWindowTitle("Gradient Map")
        values = values or {}
        g = values.get("gradient") or G.builtin("Black to White")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Dark parts take the left end's colour, light parts the right end's."))
        row = QHBoxLayout()
        row.addWidget(QLabel("Gradient"))
        # a gradient map keeps fixed colours, so later colour changes don't change the picture
        self.button = GradientButton(G.resolve(G.normalise(g), fg, bg), store, lambda: (fg, bg))
        self.button.changed.connect(lambda g: self.button.set_gradient(G.resolve(g, fg, bg), emit=False)
                                    if G.uses_colours(g) else None)
        self.button.changed.connect(lambda g: self._schedule())
        row.addWidget(self.button, 1)
        lay.addLayout(row)
        self.reverse = QCheckBox("Reverse")
        self.reverse.setChecked(bool(values.get("reverse")))
        self.reverse.toggled.connect(self._schedule)
        lay.addWidget(self.reverse)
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

    def _schedule(self, *a):
        self.timer.start()

    def _emit(self):
        self.preview.emit(self.values() if self.show_preview.isChecked() else {})

    def values(self):
        return {"gradient": G.copy_gradient(self.button.g), "reverse": self.reverse.isChecked()}
