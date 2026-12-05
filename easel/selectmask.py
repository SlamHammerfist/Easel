"""Select > Select and Mask: a window for refining a selection's edge, with a live preview."""
import numpy as np
from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QPushButton, QScrollArea, QSlider, QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

from . import refine as R
from .panels import _checker_brush

VIEWS = (("overlay", "Overlay"), ("black", "On Black"), ("white", "On White"), ("mask", "Black & White"),
         ("original", "Original"))
OUTPUTS = (("selection", "Selection"), ("layer_mask", "Layer Mask"), ("new_layer", "New Layer"),
           ("new_layer_mask", "New Layer with Layer Mask"))
TOOLS = (("refine", "Refine Edge Brush", "R",
          "Paint over hair, fur or other fine edges: Easel works out from the colours how see-through they are. "
          "Alt takes the refinement away."),
         ("brush", "Brush", "B", "Paint to add to the selection; Alt paints to take away."))
# (key, label, min, max, default, suffix, tip)
SETTINGS = (
    ("radius", "Radius", 0, 250, 0, " px",
     "Edge detection: how far either side of the edge Easel looks for soft, fine detail such as hair"),
    ("smooth", "Smooth", 0, 100, 0, "", "Rounds off jagged edges"),
    ("feather", "Feather", 0, 250, 0, " px", "Softens the edge"),
    ("contrast", "Contrast", 0, 100, 0, "%", "Makes soft edges crisper"),
    ("shift", "Shift Edge", -100, 100, 0, " px", "Moves the edge out (or in, below 0)"),
)


class MaskCanvas(QWidget):
    """The preview: paint on it with the Refine Edge Brush or the Brush; the wheel zooms, Space or middle drag
    pans."""
    stroke = Signal(object, object, bool)     # (from point or None, to point, alt) in pixels
    stroke_done = Signal()
    sized = Signal(int)                       # Alt + wheel changed the brush size

    def __init__(self, w, h, parent=None):
        super().__init__(parent)
        self.iw, self.ih = w, h
        self.img = None
        self.size = 40
        self.zoom = 1.0
        self.offset = QPointF(0, 0)
        self.mouse = None
        self._last = None
        self._pan = None
        self._space = False
        self._fitted = False
        self.edge = None              # QImage drawn over the picture to show where edge detection works
        self.checker = _checker_brush(6)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(400, 300)
        self.setCursor(Qt.BlankCursor)

    def fit(self):
        w, h = self.width() - 20, self.height() - 20
        self.zoom = max(0.01, min(w / self.iw, h / self.ih, 4.0))
        self.offset = QPointF((self.width() - self.iw * self.zoom) / 2, (self.height() - self.ih * self.zoom) / 2)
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
        r = QRectF(self.offset.x(), self.offset.y(), self.iw * self.zoom, self.ih * self.zoom)
        p.fillRect(r, self.checker)
        p.setRenderHint(QPainter.SmoothPixmapTransform, self.zoom < 1)
        if self.img is not None:
            p.drawImage(r, self.img)
        if self.edge is not None:
            p.drawImage(r, self.edge)
        if self.mouse is not None and self._pan is None and not self._space:
            rad = self.size / 2 * self.zoom
            for col, wd in ((QColor(0, 0, 0, 160), 3), (QColor(255, 255, 255, 230), 1)):
                p.setPen(QPen(col, wd))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(self.mouse, rad, rad)
        p.end()

    def mousePressEvent(self, e):
        self.setFocus()
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and self._space):
            self._pan = (e.position(), QPointF(self.offset))
            self.setCursor(Qt.ClosedHandCursor)
            return
        if e.button() != Qt.LeftButton:
            return
        self._last = self.to_doc(e.position())
        self.stroke.emit(None, self._last, bool(e.modifiers() & Qt.AltModifier))

    def mouseMoveEvent(self, e):
        self.mouse = e.position()
        if self._pan is not None:
            start, off = self._pan
            self.offset = off + (e.position() - start)
            self.update()
            return
        if self._last is not None:
            pt = self.to_doc(e.position())
            self.stroke.emit(self._last, pt, bool(e.modifiers() & Qt.AltModifier))
            self._last = pt
        self.update()

    def mouseReleaseEvent(self, e):
        if self._pan is not None:
            self._pan = None
            self.setCursor(Qt.OpenHandCursor if self._space else Qt.BlankCursor)
            return
        if e.button() == Qt.LeftButton and self._last is not None:
            self._last = None
            self.stroke_done.emit()

    def leaveEvent(self, e):
        self.mouse = None
        self.update()

    def wheelEvent(self, e):
        d = e.angleDelta().y() or e.angleDelta().x()
        if d and e.modifiers() & Qt.AltModifier:
            n = int(round(self.size * (1.1 if d > 0 else 1 / 1.1)))
            if n == self.size:
                n += 1 if d > 0 else -1
            self.size = max(1, min(1000, n))
            self.sized.emit(self.size)
            self.update()
            return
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


class SelectMaskDialog(QDialog):
    """Select and Mask. `rgba` is the picture to refine against ((h, w, 4) RGBA uint8: the layer, or every layer
    with Sample All Layers); `sel` the selection ((h, w) uint8, or None). After OK: result_alpha(),
    result_pixels(), output()."""

    def __init__(self, parent, rgba, sel, settings=None, all_layers=None, can_layer=True):
        super().__init__(parent)
        self.finished.connect(self.deleteLater)     # freed once closed
        self.setWindowTitle("Select and Mask")
        self.settings = settings
        self.layer_rgba = rgba
        self.all_rgba = all_layers
        h, w = rgba.shape[:2]
        self.h, self.w = h, w
        self.base = (sel.astype(np.float32) / 255.0) if sel is not None else np.zeros((h, w), np.float32)
        self.touch = np.zeros((h, w), np.float32)      # Brush: +1 adds, -1 takes away
        self.band = np.zeros((h, w), np.float32)       # Refine Edge Brush: where to work out the edge
        self.alpha = self.base.copy()
        self.undo_stack = []
        self.tool = "refine"
        self._use_source(rgba)
        self._dirty = None
        self._busy = False
        self.timer = QTimer(self, singleShot=True, interval=80, timeout=self._recompute)
        self.canvas = MaskCanvas(w, h)
        self.canvas.stroke.connect(self._paint)
        self.canvas.stroke_done.connect(self._stroke_done)
        self.canvas.sized.connect(lambda v: self.size_spin.setValue(v))

        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        # tools
        tools = QVBoxLayout()
        tools.setSpacing(4)
        self.tool_group = QButtonGroup(self)
        self.tool_buttons = {}
        for key, name, letter, tip in TOOLS:
            b = QToolButton()
            b.setText(name)
            b.setCheckable(True)
            b.setObjectName("sm_" + key)
            b.setToolTip(f"{name} ({letter}): {tip}")
            b.setToolButtonStyle(Qt.ToolButtonTextOnly)
            b.setMinimumWidth(130)
            self.tool_group.addButton(b)
            b.clicked.connect(lambda c=False, k=key: self.set_tool(k))
            tools.addWidget(b)
            self.tool_buttons[key] = b
            QShortcut(QKeySequence(letter), self, activated=lambda k=key: self.set_tool(k))
        tools.addSpacing(8)
        tools.addWidget(QLabel("Brush Size"))
        self.size_spin = QSpinBox()
        self.size_spin.setRange(1, 1000)
        self.size_spin.setSuffix(" px")
        self.size_spin.setValue(40)
        self.size_spin.setToolTip("[ and ] (or Alt + wheel) change it")
        self.size_spin.valueChanged.connect(lambda v: (setattr(self.canvas, "size", v), self.canvas.update()))
        tools.addWidget(self.size_spin)
        tools.addStretch(1)
        root.addLayout(tools)
        root.addWidget(self.canvas, 1)

        # settings, in a scrolling column
        side_w = QWidget()
        side = QVBoxLayout(side_w)
        side.setContentsMargins(4, 0, 4, 0)

        def title(text):
            l = QLabel(text)
            l.setObjectName("sectionTitle")
            side.addSpacing(6)
            side.addWidget(l)

        title("View")
        row = QHBoxLayout()
        self.view = QComboBox()
        self.view.setObjectName("sm_view")
        for k, t in VIEWS:
            self.view.addItem(t, k)
        self.view.setToolTip("How to show what's selected (F cycles; P shows the original)")
        self.view.currentIndexChanged.connect(lambda i: self._refresh_preview())
        row.addWidget(self.view, 1)
        side.addLayout(row)
        self.show_edge = QCheckBox("Show Edge")
        self.show_edge.setToolTip("Show where edge detection works (the Radius and the Refine Edge Brush)")
        self.show_edge.toggled.connect(lambda on: self._refresh_preview())
        side.addWidget(self.show_edge)
        self.sample_all = QCheckBox("Sample All Layers")
        self.sample_all.setToolTip("Work out edges from the whole picture rather than just this layer")
        self.sample_all.setEnabled(all_layers is not None)
        self.sample_all.toggled.connect(self._sample_all)
        side.addWidget(self.sample_all)

        grid = QGridLayout()
        grid.setVerticalSpacing(4)
        self.spins = {}
        r = 0
        for key, label, lo, hi, val, suffix, tip in SETTINGS:
            if key == "radius":
                title_l = QLabel("Edge Detection")
            elif key == "smooth":
                title_l = QLabel("Global Refinements")
            else:
                title_l = None
            if title_l is not None:
                title_l.setObjectName("sectionTitle")
                grid.addWidget(title_l, r, 0, 1, 2)
                r += 1
            name = QLabel(label)
            sp = QSpinBox()
            sp.setObjectName("sm_" + key)
            sp.setRange(lo, hi)
            sp.setValue(val)
            sp.setSuffix(suffix)
            sp.setFixedWidth(84)
            sl = QSlider(Qt.Horizontal)
            sl.setRange(lo, hi)
            sl.setValue(val)
            sl.setMinimumWidth(150)
            for wdg in (name, sp, sl):
                wdg.setToolTip(tip)
            sl.valueChanged.connect(sp.setValue)
            sp.valueChanged.connect(lambda v, sl=sl: (sl.blockSignals(True), sl.setValue(v), sl.blockSignals(False),
                                                      self._changed()))
            grid.addWidget(name, r, 0)
            grid.addWidget(sp, r, 1)
            grid.addWidget(sl, r + 1, 0, 1, 2)
            r += 2
            self.spins[key] = sp
        side.addLayout(grid)

        title("Output")
        self.decon = QCheckBox("Decontaminate Colours")
        self.decon.setToolTip("Take the background's colour out of see-through edges (new layers only)")
        side.addWidget(self.decon)
        row = QHBoxLayout()
        row.addWidget(QLabel("Amount"))
        self.decon_amount = QSpinBox()
        self.decon_amount.setRange(0, 100)
        self.decon_amount.setValue(100)
        self.decon_amount.setSuffix("%")
        row.addWidget(self.decon_amount)
        row.addStretch(1)
        side.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("Output To"))
        self.out = QComboBox()
        self.out.setObjectName("sm_output")
        for k, t in OUTPUTS:
            self.out.addItem(t, k)
        row.addWidget(self.out, 1)
        side.addLayout(row)
        self.can_layer = can_layer
        self.decon.toggled.connect(self._decon_toggled)
        self.decon.setEnabled(can_layer)
        self.decon_amount.setEnabled(False)
        self._sync_outputs()

        side.addSpacing(10)
        row = QHBoxLayout()
        self.undo_btn = QPushButton("Undo")
        self.undo_btn.setToolTip("Take back the last brush stroke (Ctrl+Z)")
        self.undo_btn.clicked.connect(self.undo)
        self.reset_btn = QPushButton("Reset")
        self.reset_btn.setToolTip("Back to the selection you started with and the settings at zero")
        self.reset_btn.clicked.connect(self.reset)
        row.addWidget(self.undo_btn)
        row.addWidget(self.reset_btn)
        side.addLayout(row)
        hint = QLabel("Refine Edge Brush: paint over hair and fur.\nBrush: paint to add, Alt to take away.\n"
                      "[ ] brush size · wheel zooms\nSpace or middle-drag pans · Ctrl+0 fits")
        hint.setObjectName("mutedLabel")
        side.addWidget(hint)
        side.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidget(side_w)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(side_w.sizeHint().width() + 24)
        col = QVBoxLayout()
        col.addWidget(scroll, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        col.addWidget(bb)
        root.addLayout(col)

        for keys, fn in (("Ctrl+Z", self.undo), ("[", lambda: self._resize(-1)), ("]", lambda: self._resize(1)),
                         ("Ctrl+0", self.canvas.fit), ("Ctrl++", lambda: self.canvas.zoom_by(1.25)),
                         ("Ctrl+=", lambda: self.canvas.zoom_by(1.25)), ("Ctrl+-", lambda: self.canvas.zoom_by(0.8)),
                         ("F", self._next_view), ("P", self._toggle_original)):
            QShortcut(QKeySequence(keys), self, activated=fn)
        self._load_settings()
        self.set_tool("refine")
        self._recompute()
        self._update_buttons()
        scr = self.screen().availableGeometry() if self.screen() else None
        self.resize(min(1320, scr.width() - 80) if scr else 1200, min(880, scr.height() - 80) if scr else 800)

    # ------------------------------------------------------------ settings
    def params(self):
        return {k: sp.value() for k, sp in self.spins.items()}

    def _load_settings(self):
        s = self.settings
        if s is None:
            return
        for k, sp in self.spins.items():
            try:
                sp.setValue(int(s.value("selectmask/" + k, sp.value())))
            except (TypeError, ValueError):
                pass
        try:
            self.view.setCurrentIndex(max(0, self.view.findData(s.value("selectmask/view", "overlay"))))
            out = s.value("selectmask/output", "selection")
            i = self.out.findData(out)
            if i >= 0 and self.output_allowed(out):
                self.out.setCurrentIndex(i)
            self.size_spin.setValue(int(s.value("selectmask/size", 40)))
        except (TypeError, ValueError):
            pass

    def _save_settings(self):
        s = self.settings
        if s is None:
            return
        for k, sp in self.spins.items():
            s.setValue("selectmask/" + k, sp.value())
        s.setValue("selectmask/view", self.view.currentData())
        s.setValue("selectmask/output", self.out.currentData())
        s.setValue("selectmask/size", self.size_spin.value())

    def set_tool(self, key):
        self.tool = key
        self.tool_buttons[key].setChecked(True)

    def _resize(self, d):
        v = self.size_spin.value()
        step = 1 if v < 10 else 5 if v < 50 else 10 if v < 100 else 25
        self.size_spin.setValue(v + d * step)

    def _next_view(self):
        self.view.setCurrentIndex((self.view.currentIndex() + 1) % (self.view.count() - 1))

    def _toggle_original(self):
        i = self.view.findData("original")
        if self.view.currentIndex() == i:
            self.view.setCurrentIndex(getattr(self, "_before_original", 0))
        else:
            self._before_original = self.view.currentIndex()
            self.view.setCurrentIndex(i)

    def output_allowed(self, key):
        """Layer outputs need a layer with pixels; cleaned-up colours only go to a new layer."""
        if key == "selection":
            return not self.decon.isChecked()
        if not self.can_layer:
            return False
        return key.startswith("new_") or not self.decon.isChecked()

    def _sync_outputs(self):
        for i, (k, _) in enumerate(OUTPUTS):
            self.out.model().item(i).setEnabled(self.output_allowed(k))
        if not self.output_allowed(self.out.currentData()):
            self.out.setCurrentIndex(self.out.findData("new_layer_mask" if self.decon.isChecked() else "selection"))

    def _decon_toggled(self, on):
        self.decon_amount.setEnabled(on)
        self._sync_outputs()

    def _sample_all(self, on):
        self._use_source(self.all_rgba if on and self.all_rgba is not None else self.layer_rgba)
        self._changed()

    def _use_source(self, rgba):
        self.rgba = rgba
        self.rgb = rgba[..., :3].astype(np.float32) / 255.0

    # ------------------------------------------------------------ painting
    def _paint(self, a, b, alt):
        if a is None:
            self.undo_stack.append((self.touch.copy(), self.band.copy()))
            del self.undo_stack[:-20]
            a = b
        r = self.size_spin.value() / 2
        x0, x1 = int(max(0, min(a.x(), b.x()) - r - 1)), int(min(self.w, max(a.x(), b.x()) + r + 2))
        y0, y1 = int(max(0, min(a.y(), b.y()) - r - 1)), int(min(self.h, max(a.y(), b.y()) + r + 2))
        if x0 >= x1 or y0 >= y1:
            return
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32) + 0.5
        # distance from each pixel to the segment a–b
        ax, ay, bx, by = a.x(), a.y(), b.x(), b.y()
        dx, dy = bx - ax, by - ay
        ll = dx * dx + dy * dy
        t = np.clip(((xx - ax) * dx + (yy - ay) * dy) / ll, 0, 1) if ll > 0 else 0.0
        dist = np.hypot(xx - (ax + t * dx), yy - (ay + t * dy))
        dab = np.clip(r + 0.5 - dist, 0, 1)          # a hard round brush, anti-aliased by a pixel
        if self.tool == "refine":
            sub = self.band[y0:y1, x0:x1]
            self.band[y0:y1, x0:x1] = np.minimum(sub, 1 - dab) if alt else np.maximum(sub, dab)
        else:
            sub = self.touch[y0:y1, x0:x1]
            if alt:
                self.touch[y0:y1, x0:x1] = np.where(dab > 0, np.minimum(sub, -dab), sub)
            else:
                self.touch[y0:y1, x0:x1] = np.where(dab > 0, np.maximum(sub, dab), sub)
        self._changed(QRect(x0, y0, x1 - x0, y1 - y0))

    def _stroke_done(self):
        self._update_buttons()

    def undo(self):
        if not self.undo_stack:
            return
        self.touch, self.band = self.undo_stack.pop()
        self._changed()
        self._update_buttons()

    def reset(self):
        self.undo_stack.append((self.touch.copy(), self.band.copy()))
        self.touch[:] = 0
        self.band[:] = 0
        for key, _, _, _, val, _, _ in SETTINGS:
            self.spins[key].blockSignals(True)
            self.spins[key].setValue(val)
            self.spins[key].blockSignals(False)
            self.spins[key].valueChanged.emit(val)
        self._changed()
        self._update_buttons()

    def _update_buttons(self):
        self.undo_btn.setEnabled(bool(self.undo_stack))

    # ------------------------------------------------------------ working it out
    def _start(self):
        """The selection with the Brush's strokes added and taken away."""
        t = self.touch
        m = np.where(t > 0, np.maximum(self.base, t), self.base)
        return np.where(t < 0, np.minimum(m, 1 + t), m).astype(np.float32)

    def _changed(self, rect=None):
        """Something changed: work the mask out again soon (only near `rect`, if given)."""
        if rect is None:
            self._dirty = "all"
        elif self._dirty != "all":
            self._dirty = rect if self._dirty is None else self._dirty.united(rect)
        self.timer.start()

    def compute(self, rect=None):
        """The refined mask for the whole picture, or just around `rect` (written into self.alpha)."""
        m0 = self._start()
        p = self.params()
        mg = R.margin(p)
        if rect is None:
            on = (m0 > 0) | (self.band > 0)
            if not on.any():
                self.alpha = m0
                return
            ys, xs = np.nonzero(on.any(1))[0], np.nonzero(on.any(0))[0]
            rect = QRect(int(xs[0]), int(ys[0]), int(xs[-1] - xs[0] + 1), int(ys[-1] - ys[0] + 1))
            out_rect = rect.adjusted(-mg, -mg, mg, mg).intersected(QRect(0, 0, self.w, self.h))
            self.alpha = m0.copy()
        else:
            out_rect = rect.adjusted(-mg, -mg, mg, mg).intersected(QRect(0, 0, self.w, self.h))
        work = out_rect.adjusted(-mg - 40, -mg - 40, mg + 40, mg + 40).intersected(QRect(0, 0, self.w, self.h))
        if work.isEmpty():
            return
        ys = slice(work.top(), work.bottom() + 1)
        xs = slice(work.left(), work.right() + 1)
        res = R.refine(m0[ys, xs], self.rgb[ys, xs], p, self.band[ys, xs])
        oy, ox = out_rect.top() - work.top(), out_rect.left() - work.left()
        self.alpha[out_rect.top():out_rect.bottom() + 1, out_rect.left():out_rect.right() + 1] = \
            res[oy:oy + out_rect.height(), ox:ox + out_rect.width()]

    def _recompute(self):
        if self._busy:
            self.timer.start()
            return
        self._busy = True
        try:
            dirty, self._dirty = self._dirty, None
            if dirty == "all" or dirty is None:
                self.compute()
            else:
                self.compute(dirty)
            self._refresh_preview()
        finally:
            self._busy = False

    def _refresh_preview(self):
        v = self.view.currentData()
        rgb = self.rgba[..., :3].astype(np.float32)
        a = self.alpha[..., None]
        if v == "original":
            out = self.rgba[..., :3].astype(np.float32)
            alpha_out = self.rgba[..., 3]
        elif v == "mask":
            g = np.repeat(self.alpha[..., None] * 255, 3, -1)
            out, alpha_out = g, None
        elif v == "black":
            out, alpha_out = rgb * a * (self.rgba[..., 3:4] / 255.0), None
        elif v == "white":
            k = a * (self.rgba[..., 3:4] / 255.0)
            out, alpha_out = rgb * k + 255 * (1 - k), None
        else:   # overlay: what isn't selected is tinted red
            red = np.array([255.0, 40.0, 40.0])
            out = rgb * a + (rgb * 0.45 + red * 0.55) * (1 - a)
            alpha_out = np.maximum(self.rgba[..., 3], ((1 - self.alpha) * 140).astype(np.uint8))
        arr = np.empty((self.h, self.w, 4), np.uint8)
        arr[..., :3] = np.clip(out + 0.5, 0, 255)
        arr[..., 3] = 255 if alpha_out is None else alpha_out
        self._preview_arr = np.ascontiguousarray(arr)
        self.canvas.img = QImage(self._preview_arr.data, self.w, self.h, self.w * 4, QImage.Format_RGBA8888)
        if self.show_edge.isChecked():
            band = np.maximum(R.edge_band(self._start(), self.spins["radius"].value()), self.band)
            e = np.zeros((self.h, self.w, 4), np.uint8)
            e[..., 0], e[..., 1], e[..., 2] = 40, 220, 255
            e[..., 3] = (band * 150).astype(np.uint8)
            self._edge_arr = e
            self.canvas.edge = QImage(e.data, self.w, self.h, self.w * 4, QImage.Format_RGBA8888)
        else:
            self.canvas.edge = None
        self.canvas.update()

    # ------------------------------------------------------------ results
    def done(self, r):
        self.timer.stop()
        self._save_settings()
        super().done(r)

    def output(self):
        return self.out.currentData()

    def result_alpha(self):
        """(h, w) uint8, worked out in full."""
        self.compute()
        return np.clip(self.alpha * 255 + 0.5, 0, 255).astype(np.uint8)

    def result_pixels(self):
        """The layer's pixels for a new layer (RGBA uint8), edge colours cleaned up if asked."""
        rgba = self.layer_rgba.copy()
        if self.decon.isChecked() and self.decon_amount.value() > 0:
            rgb = self.layer_rgba[..., :3].astype(np.float32) / 255.0
            rgb = R.decontaminate(rgb, self.alpha, self.decon_amount.value() / 100.0,
                                  max(6.0, self.spins["radius"].value()))
            rgba[..., :3] = np.clip(rgb * 255 + 0.5, 0, 255).astype(np.uint8)
        return rgba
