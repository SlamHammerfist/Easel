"""The Properties panel: what the current layer is, its size and position (editable), flip / rotate / align,
quick actions that suit it, and the canvas."""
from PySide6.QtCore import QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QTransform
from PySide6.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QSpinBox, QVBoxLayout, QWidget,
)

from . import adjustments as adjlib

# quick actions for each kind of layer: (action key, button text)
QUICK = {
    "pixel": [("transform", "Free Transform"), ("sel_opaque", "Select Pixels"), ("layer_style", "Layer Style…"),
              ("liquify", "Liquify…"), ("dup_layer", "Duplicate"), ("clip", "Clipping Mask")],
    "text": [("edit_text", "Edit Text…"), ("transform", "Free Transform"), ("rasterize_text", "Rasterize"),
             ("layer_style", "Layer Style…"), ("sel_opaque", "Select Pixels"), ("dup_layer", "Duplicate")],
    "adjust": [("edit_adjust", "Edit Adjustment…"), ("clip", "Clipping Mask"), ("dup_layer", "Duplicate")],
    "group": [("ungroup", "Ungroup"), ("dup_layer", "Duplicate"), ("layer_style", "Layer Style…")],
}
MASK_QUICK = [("mask_edit", "Edit Mask"), ("mask_disable", "Disable"), ("mask_select", "Load Selection"),
              ("mask_apply", "Apply"), ("mask_delete", "Delete")]
NO_MASK_QUICK = [("mask_reveal", "Add Mask")]
CANVAS_QUICK = [("image_size", "Image Size…"), ("canvas_size", "Canvas Size…"), ("trim", "Trim"),
                ("crop_sel", "Crop to Selection"), ("rot_ccw", "Rotate 90° Left"), ("rot_cw", "Rotate 90° Right")]


def layer_kind(l):
    if l.is_group:
        return "group"
    if l.adjust is not None:
        return "adjust"
    if l.text is not None:
        return "text"
    return "pixel"


class PropertiesPanel(QScrollArea):
    """Rebuilt when the current layer changes kind; otherwise its numbers just follow the layer."""

    def __init__(self, actions=None, parent=None):
        super().__init__(parent)
        self.actions = actions or {}
        self.doc = None
        self._sig = None
        self.bounds = None
        self.fields = {}
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.timer = QTimer(self, singleShot=True, interval=120, timeout=self.refresh)
        self._build()

    # ------------------------------------------------------------ document
    def set_document(self, doc):
        if self.doc is not None:
            for sig in (self.doc.layers_changed, self.doc.changed, self.doc.selection_changed, self.doc.size_changed):
                try:
                    sig.disconnect(self._later)
                except (RuntimeError, TypeError):
                    pass
        self.doc = doc
        if doc is not None:
            for sig in (doc.layers_changed, doc.changed, doc.selection_changed, doc.size_changed):
                sig.connect(self._later)
        self._sig = None
        self.refresh()

    def _later(self, *a):
        self.timer.start()

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()

    # ------------------------------------------------------------ building
    def _signature(self):
        d = self.doc
        if d is None:
            return None
        l = d.layer
        return (id(d), l.uid, layer_kind(l), l.mask is not None, l.editing_mask and l.adjust is None,
                l.adjust["kind"] if l.adjust else None)

    def refresh(self):
        sig = self._signature()
        if sig != self._sig:
            self._sig = sig
            self._build()
        self._update_values()

    def _build(self):
        old = self.takeWidget()       # setWidget would delete it straight away; let pending signals finish first
        body = QWidget()
        body.setObjectName("propertiesBody")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(12, 10, 12, 12)
        lay.setSpacing(6)
        self.fields = {}
        self.buttons = {}
        self.lay = lay
        d = self.doc
        if d is None:
            note = QLabel("Open or create an image to see its properties.")
            note.setObjectName("mutedLabel")
            note.setWordWrap(True)
            lay.addWidget(note)
            lay.addStretch(1)
            self.setWidget(body)
            if old is not None:
                old.deleteLater()
            return
        l = d.layer
        kind = layer_kind(l)
        title = {"pixel": "Pixel Layer", "text": "Text Layer", "group": "Group",
                 "adjust": "Adjustment Layer"}[kind]
        if kind == "adjust":
            title += ": " + adjlib.LAYER_KINDS.get(l.adjust["kind"], l.adjust["kind"])
        head = QLabel(title)
        head.setObjectName("propertiesTitle")
        f = head.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.1)
        head.setFont(f)
        lay.addWidget(head)
        self.name_label = QLabel()
        self.name_label.setObjectName("mutedLabel")
        lay.addWidget(self.name_label)

        if kind != "adjust":
            self._section("Transform")
            if l.editing_mask:
                self._note("You're editing the layer mask. Click the layer's thumbnail in the Layers panel to "
                           "transform its pixels.")
            else:
                self._transform_section()
                self._section("Align")
                self._align_section()
        self._section("Quick Actions")
        self._quick(QUICK[kind])
        if kind != "group":
            self._section("Layer Mask")
            self._quick(MASK_QUICK if l.mask is not None else NO_MASK_QUICK)
        self._section("Canvas")
        self.canvas_label = QLabel()
        lay.addWidget(self.canvas_label)
        self._quick(CANVAS_QUICK)
        lay.addStretch(1)
        # buttons and boxes share the column's width instead of insisting on their text width (no sideways
        # scrolling in a narrow side panel)
        for w in body.findChildren(QWidget):
            if isinstance(w, (QPushButton, QSpinBox, QDoubleSpinBox)):
                w.setMinimumWidth(0)
                w.setSizePolicy(QSizePolicy.Ignored, w.sizePolicy().verticalPolicy())
        body.setMinimumWidth(0)
        self.setWidget(body)
        if old is not None:
            old.deleteLater()

    def _section(self, text):
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setObjectName("propertiesRule")
        self.lay.addSpacing(4)
        self.lay.addWidget(line)
        h = QLabel(text)
        f = h.font()
        f.setBold(True)
        h.setFont(f)
        self.lay.addWidget(h)

    def _note(self, text):
        n = QLabel(text)
        n.setObjectName("mutedLabel")
        n.setWordWrap(True)
        self.lay.addWidget(n)
        return n

    def _spin(self, key, prefix, tip, lo=-30000, hi=30000, suffix=" px", fn=None):
        sp = QSpinBox()
        sp.setRange(lo, hi)
        sp.setPrefix(prefix)
        sp.setSuffix(suffix)
        sp.setKeyboardTracking(False)        # act on Enter or leaving the box, not every keystroke
        sp.setToolTip(tip)
        sp.setObjectName("prop_" + key)
        sp.valueChanged.connect(fn or (lambda v, k=key: self._edit(k, v)))
        self.fields[key] = sp
        return sp

    def _button(self, key, text, tip, fn):
        b = QPushButton(text)
        b.setObjectName("prop_" + key)
        b.setToolTip(tip)
        b.clicked.connect(fn)
        self.buttons[key] = b
        return b

    def _transform_section(self):
        g = QGridLayout()
        g.setHorizontalSpacing(6)
        g.setVerticalSpacing(4)
        g.addWidget(self._spin("w", "W ", "Width of the layer's contents", 1), 0, 0)
        g.addWidget(self._spin("h", "H ", "Height of the layer's contents", 1), 0, 1)
        self.link = QCheckBox("Keep proportions")
        self.link.setObjectName("prop_link")
        self.link.setChecked(True)
        self.link.setToolTip("Change the width and height together")
        g.addWidget(self.link, 1, 0, 1, 2)
        g.addWidget(self._spin("x", "X ", "Left edge of the layer's contents"), 2, 0)
        g.addWidget(self._spin("y", "Y ", "Top edge of the layer's contents"), 2, 1)
        ang = QDoubleSpinBox()
        ang.setRange(-360, 360)
        ang.setDecimals(1)
        ang.setPrefix("Rotate ")
        ang.setSuffix("°")
        ang.setKeyboardTracking(False)
        ang.setObjectName("prop_angle")
        ang.setToolTip("Type an angle and press Enter to turn the layer about its centre (positive is clockwise)")
        ang.valueChanged.connect(self._rotate_typed)
        self.fields["angle"] = ang
        g.addWidget(ang, 3, 0, 1, 2)
        self.lay.addLayout(g)
        row = QGridLayout()
        row.setSpacing(4)
        for i, (key, text, tip, fn) in enumerate((
                ("flip_h", "Flip H", "Flip the layer horizontally", lambda: self.flip(True)),
                ("flip_v", "Flip V", "Flip the layer vertically", lambda: self.flip(False)),
                ("rot_l", "90° L", "Rotate the layer 90° anticlockwise", lambda: self.rotate(-90)),
                ("rot_r", "90° R", "Rotate the layer 90° clockwise", lambda: self.rotate(90)))):
            row.addWidget(self._button(key, text, tip, fn), 0, i)
        self.lay.addLayout(row)
        self.empty_note = self._note("The layer is empty: there's nothing to transform.")

    def _align_section(self):
        g = QGridLayout()
        g.setSpacing(4)
        for i, (key, text, tip) in enumerate((
                ("left", "Left", "Line up the layer's left edge"), ("hcentre", "Centre", "Centre it across"),
                ("right", "Right", "Line up its right edge"), ("top", "Top", "Line up its top edge"),
                ("vcentre", "Middle", "Centre it up and down"), ("bottom", "Bottom", "Line up its bottom edge"))):
            g.addWidget(self._button("align_" + key, text, tip, lambda c=False, k=key: self.align(k)), i // 3, i % 3)
        self.lay.addLayout(g)
        self.align_note = self._note("")

    def _quick(self, items):
        g = QGridLayout()
        g.setSpacing(4)
        n = 0
        for key, text in items:
            a = self.actions.get(key)
            if a is None:
                continue
            b = QPushButton(text)
            b.setObjectName("quick_" + key)
            tip = a.toolTip() or a.text().replace("&", "")
            sc = a.shortcut().toString()
            b.setToolTip(tip + (f" ({sc})" if sc and sc not in tip else ""))
            b.clicked.connect(a.trigger)
            b.setEnabled(a.isEnabled())
            a.changed.connect(lambda b=b, a=a: self._sync(b, a))
            g.addWidget(b, n // 2, n % 2)
            self.buttons["quick_" + key] = b
            n += 1
        self.lay.addLayout(g)

    @staticmethod
    def _sync(b, a):
        try:
            b.setEnabled(a.isEnabled())
        except RuntimeError:       # the button has gone with an old layout
            pass

    # ------------------------------------------------------------ values
    def _update_values(self):
        d = self.doc
        if d is None:
            return
        l = d.layer
        try:
            self.name_label.setText(l.name)
            self.canvas_label.setText(f"{d.width} × {d.height} px")
        except RuntimeError:
            return
        if "w" not in self.fields:
            return
        b = d.layer_bounds()
        self.bounds = b
        for k, v in (("w", b.width() if b else 1), ("h", b.height() if b else 1),
                     ("x", b.x() if b else 0), ("y", b.y() if b else 0)):
            sp = self.fields[k]
            if not sp.hasFocus() or b is None:
                sp.blockSignals(True)
                sp.setValue(v)
                sp.blockSignals(False)
        for w in list(self.fields.values()) + [self.link] + [self.buttons[k] for k in self.buttons
                                                             if not k.startswith("quick_")]:
            w.setEnabled(b is not None)
        self.empty_note.setVisible(b is None)
        if "align_left" in self.buttons:
            self.align_note.setText("Lines up with the selection." if d.selection is not None else
                                    "Lines up with the canvas.")

    # ------------------------------------------------------------ edits
    def _apply(self, t, label, smooth=True):
        d = self.doc
        if d is None or t.isIdentity():
            return
        d.transform_layer(t, label, smooth, whole=True)
        self.refresh()

    def _edit(self, key, v):
        b = self.bounds
        if b is None or self.doc is None:
            return
        x, y, w, h = b.x(), b.y(), b.width(), b.height()
        if key in ("x", "y"):
            dx, dy = (v - x, 0) if key == "x" else (0, v - y)
            self._apply(QTransform.fromTranslate(dx, dy), "Move Layer", smooth=False)
            return
        nw, nh = (v, h) if key == "w" else (w, v)
        if self.link.isChecked():
            if key == "w":
                nh = max(1, round(h * v / w))
            else:
                nw = max(1, round(w * v / h))
        if (nw, nh) != (w, h):
            self.doc.resize_layer(QRect(b), QRect(x, y, nw, nh))
            self.refresh()

    def _about_centre(self, t, label, smooth):
        b = self.bounds or (self.doc.layer_bounds() if self.doc else None)
        if b is None:
            return
        c = QRectF(b).center()
        # Qt applies the left-hand transform first: to the origin, t, then back
        self._apply(QTransform.fromTranslate(-c.x(), -c.y()) * t * QTransform.fromTranslate(c.x(), c.y()),
                    label, smooth)

    def flip(self, horizontal):
        self._about_centre(QTransform.fromScale(-1, 1) if horizontal else QTransform.fromScale(1, -1),
                           "Flip Layer Horizontal" if horizontal else "Flip Layer Vertical", False)

    def rotate(self, degrees):
        self._about_centre(QTransform().rotate(degrees), f"Rotate Layer {degrees:g}°", degrees % 90 != 0)

    def _rotate_typed(self, v):
        sp = self.fields["angle"]
        if v:
            self.rotate(v)
        sp.blockSignals(True)
        sp.setValue(0)
        sp.blockSignals(False)

    def align(self, how):
        d = self.doc
        b = d.layer_bounds() if d else None
        if b is None:
            return
        to = d.selection_bounds() if d.selection is not None else QRect(0, 0, d.width, d.height)
        dx = dy = 0
        if how == "left":
            dx = to.x() - b.x()
        elif how == "right":
            dx = (to.x() + to.width()) - (b.x() + b.width())
        elif how == "hcentre":
            dx = round((to.x() + to.width() / 2) - (b.x() + b.width() / 2))
        elif how == "top":
            dy = to.y() - b.y()
        elif how == "bottom":
            dy = (to.y() + to.height()) - (b.y() + b.height())
        elif how == "vcentre":
            dy = round((to.y() + to.height() / 2) - (b.y() + b.height() / 2))
        self._apply(QTransform.fromTranslate(dx, dy), "Align Layer", smooth=False)
