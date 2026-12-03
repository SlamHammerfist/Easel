"""Side panels: colours, layers and history."""
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QColorDialog, QComboBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMenu, QSlider, QSpinBox, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget, QGridLayout, QSizePolicy,
)

from . import theme
from .document import BLEND_MODES
from .icons import icon

SWATCHES = ["#000000", "#ffffff", "#7f7f7f", "#c3c3c3", "#ef4444", "#f97316", "#f59e0b", "#eab308",
            "#84cc16", "#22c55e", "#10b981", "#14b8a6", "#06b6d4", "#3b82f6", "#6366f1", "#8b5cf6",
            "#a855f7", "#d946ef", "#ec4899", "#f43f5e", "#7c2d12", "#365314", "#1e3a8a", "#4c1d95"]


def _checker_brush(s=5):
    pm = QPixmap(2 * s, 2 * s)
    pm.fill(QColor("#ffffff"))
    p = QPainter(pm)
    p.fillRect(0, 0, s, s, QColor("#d4d4d4"))
    p.fillRect(s, s, s, s, QColor("#d4d4d4"))
    p.end()
    return QBrush(pm)


class ColorWells(QWidget):
    """Overlapping primary / secondary colour squares with swap and reset buttons."""

    def __init__(self, opts):
        super().__init__()
        self.opts = opts
        self.setFixedSize(70, 62)
        self.setToolTip("Click to choose a colour.  X swaps, D resets to black / white.")
        opts.colors_changed.connect(self.update)

    def _rects(self):
        return QRectF(2, 2, 36, 36), QRectF(22, 22, 36, 36)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        prim, sec = self._rects()
        t = theme.current
        for r, c in ((sec, self.opts.secondary), (prim, self.opts.primary)):
            p.setPen(QPen(QColor(t["float_border"]), 1))
            p.setBrush(c)
            p.drawRoundedRect(r, 6, 6)
            p.setPen(QPen(QColor(255, 255, 255, 160), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(1.5, 1.5, -1.5, -1.5), 5, 5)
        # swap arrow & reset mini wells
        p.setPen(QPen(QColor(t["icon_soft"]), 1.4))
        p.drawArc(QRectF(44, 4, 18, 18), 0 * 16, 90 * 16)
        p.drawLine(QPointF(62, 13), QPointF(59.5, 10.5))
        p.drawLine(QPointF(62, 13), QPointF(64.5, 10.5))
        p.drawLine(QPointF(53, 4), QPointF(55.5, 1.5))
        p.drawLine(QPointF(53, 4), QPointF(55.5, 6.5))
        p.setPen(QPen(QColor(t["float_border"]), 1))
        p.setBrush(QColor("white"))
        p.drawRect(QRectF(8, 46, 8, 8))
        p.setBrush(QColor("black"))
        p.drawRect(QRectF(2, 40, 8, 8))
        p.end()

    def mousePressEvent(self, e):
        pos = e.position()
        prim, sec = self._rects()
        if QRectF(44, 0, 26, 22).contains(pos):
            self.opts.swap()
        elif QRectF(0, 38, 18, 18).contains(pos):
            self.opts.reset_colors()
        elif prim.contains(pos):
            self.choose(False)
        elif sec.contains(pos):
            self.choose(True)

    def choose(self, secondary):
        cur = self.opts.secondary if secondary else self.opts.primary
        c = QColorDialog.getColor(cur, self, "Background Colour" if secondary else "Foreground Colour")
        if c.isValid():
            self.opts.set_color(c, secondary)


class SwatchGrid(QWidget):
    def __init__(self, opts):
        super().__init__()
        self.opts = opts
        self.cell = 18
        self.cols = 12
        rows = -(-len(SWATCHES) // self.cols)
        self.setFixedHeight(rows * (self.cell + 3))
        self.setMinimumWidth(self.cols * (self.cell + 3))
        self.setToolTip("Click: foreground colour.  Right-click / Alt+click: background colour.")

    def _rect(self, i):
        r, c = divmod(i, self.cols)
        w = (self.width() - 3 * (self.cols - 1)) / self.cols
        return QRectF(c * (w + 3), r * (self.cell + 3), w, self.cell)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        for i, c in enumerate(SWATCHES):
            p.setPen(QPen(QColor(theme.current["float_border"]), 1))
            p.setBrush(QColor(c))
            p.drawRoundedRect(self._rect(i).adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
        p.end()

    def mousePressEvent(self, e):
        for i, c in enumerate(SWATCHES):
            if self._rect(i).contains(e.position()):
                sec = e.button() == Qt.RightButton or bool(e.modifiers() & Qt.AltModifier)
                self.opts.set_color(QColor(c), sec)
                return


class ColorPanel(QWidget):
    def __init__(self, opts):
        super().__init__()
        self.opts = opts
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 8)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.wells = ColorWells(opts)
        top.addWidget(self.wells)
        right = QVBoxLayout()
        right.setSpacing(4)
        self.hex = QLineEdit()
        self.hex.setObjectName("hexEdit")
        self.hex.setMaxLength(9)
        self.hex.setToolTip("Foreground colour as hex")
        self.hex.editingFinished.connect(self._hex_edited)
        self.rgb = QLabel()
        self.rgb.setObjectName("mutedLabel")
        right.addWidget(self.hex)
        right.addWidget(self.rgb)
        right.addStretch(1)
        top.addLayout(right, 1)
        lay.addLayout(top)
        self.swatches = SwatchGrid(opts)
        lay.addWidget(self.swatches)
        opts.colors_changed.connect(self._sync)
        self._sync()

    def _sync(self):
        c = self.opts.primary
        self.hex.setText(c.name().upper())
        h, s, v, _ = c.getHsv()
        self.rgb.setText(f"RGB {c.red()}, {c.green()}, {c.blue()}\nHSB {max(h, 0)}°, {round(s / 2.55)}%, {round(v / 2.55)}%")

    def _hex_edited(self):
        t = self.hex.text().strip()
        if not t.startswith("#"):
            t = "#" + t
        c = QColor(t)
        if c.isValid():
            self.opts.set_color(c)
        else:
            self._sync()


# ---------------------------------------------------------------- layers
def thumb_rects(row_rect, has_mask):
    """(pixels thumbnail, mask thumbnail or None) for a row of the layer list."""
    r = QRectF(row_rect).adjusted(4, 2, -4, -2)
    w = 44 if has_mask else 52
    img = QRectF(r.left() + 32, r.top() + 4, w, r.height() - 8)
    mask = QRectF(img.right() + 6, img.top(), w, img.height()) if has_mask else None
    return img, mask


def fx_badge_rect(row):
    """Where a layer row shows "fx" when the layer has effects (double-click it to edit them)."""
    r = QRectF(row).adjusted(4, 2, -4, -2)
    return QRectF(r.right() - 26, r.bottom() - 20, 22, 16)


class LayerDelegate(QStyledItemDelegate):
    ROW = 48

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.checker = _checker_brush(4)

    def sizeHint(self, option, index):
        return QSize(100, self.ROW)

    def paint(self, p, option, index):
        doc = self.panel.doc
        if doc is None:
            return
        li = index.data(Qt.UserRole)
        if li is None or li >= len(doc.layers):
            return
        layer = doc.layers[li]
        t = theme.current
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(option.rect).adjusted(4, 2, -4, -2)
        if li == doc.active:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t["checked_bg"]))
            p.drawRoundedRect(r, 8, 8)
        elif option.state & QStyle.State_MouseOver:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t["hover"]))
            p.drawRoundedRect(r, 8, 8)
        # eye
        eye = QRectF(r.left() + 4, r.center().y() - 11, 22, 22)
        ic = icon("eye", t["icon"] if layer.visible else t["icon_disabled"])
        ic.paint(p, eye.toRect())
        if not layer.visible:
            p.setPen(QPen(QColor(t["icon_disabled"]), 1.6))
            p.drawLine(eye.topLeft() + QPointF(4, 4), eye.bottomRight() - QPointF(4, 4))
        # thumbnails: pixels, then the mask if there is one; the one being edited gets an accent frame
        th, mth = thumb_rects(option.rect, layer.mask is not None)
        img = layer.image
        scale = min(th.width() / img.width(), th.height() / img.height())
        tw, thh = img.width() * scale, img.height() * scale
        for box, is_mask in ((th, False), (mth, True)):
            if box is None:
                continue
            tr = QRectF(box.center().x() - tw / 2, box.center().y() - thh / 2, tw, thh)
            p.setPen(Qt.NoPen)
            p.setBrush(self.checker)
            p.drawRect(tr)
            thumb = self.panel.thumb(li, is_mask)
            if not is_mask and layer.adjust is not None:
                p.setBrush(QColor(t["base"]))
                p.drawRect(tr)
                s = min(tr.width(), tr.height()) - 6
                icon("adjust", t["icon"]).paint(p, QRectF(tr.center().x() - s / 2, tr.center().y() - s / 2,
                                                          s, s).toRect())
            elif thumb is not None:
                p.drawImage(tr, thumb)
            target = layer.editing_mask == is_mask and layer.mask is not None
            if target:
                p.setPen(QPen(QColor(t["accent"]), 2))
                p.setBrush(Qt.NoBrush)
                p.drawRect(tr.adjusted(-1.5, -1.5, 1.5, 1.5))
            else:
                p.setPen(QPen(QColor(t["thumb_frame"]), 1))
                p.setBrush(Qt.NoBrush)
                p.drawRect(tr)
            if not is_mask and layer.text is not None:
                badge = QRectF(tr.right() - 15, tr.bottom() - 15, 14, 14)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(t["accent"]))
                p.drawRoundedRect(badge, 3, 3)
                bf = p.font()
                bf.setPixelSize(10)
                bf.setBold(True)
                p.setFont(bf)
                p.setPen(QColor(t["accent_text"]))
                p.drawText(badge, Qt.AlignCenter, "T")
            if is_mask and not layer.mask_enabled:
                p.setPen(QPen(QColor("#e5484d"), 2))
                p.drawLine(tr.topLeft() + QPointF(3, 3), tr.bottomRight() - QPointF(3, 3))
                p.drawLine(tr.topRight() + QPointF(-3, 3), tr.bottomLeft() + QPointF(3, -3))
        # name + details
        tx = (mth or th).right() + 10
        f = p.font()
        f.setPointSizeF(9.5)
        f.setBold(li == doc.active)
        p.setFont(f)
        p.setPen(QColor(t["checked_fg"] if li == doc.active else t["text"]))
        name_r = QRectF(tx, r.top() + 5, r.right() - tx - 24, 20)
        p.drawText(name_r, Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(layer.name, Qt.ElideRight, int(name_r.width())))
        details = []
        if layer.text is not None:
            details.append("text")
        if layer.adjust is not None:
            details.append("adjustment")
        if layer.blend != "normal":
            details.append(dict((k, l) for k, l, _, _ in BLEND_MODES)[layer.blend])
        if layer.opacity < 0.999:
            details.append(f"{round(layer.opacity * 100)}%")
        if layer.editing_mask and layer.adjust is None:
            details.append("editing mask")
        if layer.mask is not None and not layer.mask_enabled:
            details.append("mask off")
        if details:
            f.setBold(False)
            f.setPointSizeF(8.5)
            p.setFont(f)
            p.setPen(QColor(t["muted"]))
            p.drawText(QRectF(tx, r.top() + 24, r.right() - tx - 30, 16), Qt.AlignLeft | Qt.AlignVCenter,
                       "  ·  ".join(details))
        if layer.locked:
            icon("lock", t["icon_soft"]).paint(p, QRect(int(r.right() - 22), int(r.top() + 8), 14, 14))
        if layer.has_effects:
            f.setBold(True)
            f.setItalic(True)
            f.setPointSizeF(8.5)
            p.setFont(f)
            p.setPen(QColor(t["accent"]))
            p.drawText(fx_badge_rect(option.rect), Qt.AlignCenter, "fx")
        p.restore()


class LayerList(QListWidget):
    reordered = Signal(int, int)   # from layer index, to layer index
    eye_clicked = Signal(int)
    thumb_clicked = Signal(int, bool, bool)   # layer index, mask thumbnail?, Shift held
    text_thumb_double_clicked = Signal(int)
    adjust_double_clicked = Signal(int)
    fx_double_clicked = Signal(int)

    def __init__(self):
        super().__init__()
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self._drag_from = None

    def mousePressEvent(self, e):
        item = self.itemAt(e.position().toPoint())
        if item is not None and e.position().x() < 34 and e.button() == Qt.LeftButton:
            self.eye_clicked.emit(item.data(Qt.UserRole))
            return
        if item is not None and e.button() == Qt.LeftButton:
            panel = self.parent()
            doc = getattr(panel, "doc", None)
            li = item.data(Qt.UserRole)
            if doc is not None and li < len(doc.layers) and doc.layers[li].mask is not None:
                img_r, mask_r = thumb_rects(self.visualItemRect(item), True)
                pos = e.position()
                if mask_r.adjusted(-3, -3, 3, 3).contains(pos) or img_r.adjusted(-3, -3, 3, 3).contains(pos):
                    self.thumb_clicked.emit(li, mask_r.adjusted(-3, -3, 3, 3).contains(pos),
                                            bool(e.modifiers() & Qt.ShiftModifier))
                    return
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        item = self.itemAt(e.position().toPoint())
        doc = getattr(self.parent(), "doc", None)
        if item is not None and doc is not None and e.button() == Qt.LeftButton:
            li = item.data(Qt.UserRole)
            if li < len(doc.layers) and doc.layers[li].has_effects and                     fx_badge_rect(self.visualItemRect(item)).adjusted(-4, -4, 4, 4).contains(e.position()):
                self.fx_double_clicked.emit(li)
                return
            if li < len(doc.layers) and doc.layers[li].adjust is not None:
                img_r, _ = thumb_rects(self.visualItemRect(item), True)
                if img_r.adjusted(-3, -3, 3, 3).contains(e.position()):
                    self.adjust_double_clicked.emit(li)
                    return
            if li < len(doc.layers) and doc.layers[li].text is not None:
                img_r, _ = thumb_rects(self.visualItemRect(item), doc.layers[li].mask is not None)
                if img_r.adjusted(-3, -3, 3, 3).contains(e.position()):
                    self.text_thumb_double_clicked.emit(li)
                    return
        super().mouseDoubleClickEvent(e)

    def startDrag(self, actions):
        item = self.currentItem()
        self._drag_from = item.data(Qt.UserRole) if item else None
        super().startDrag(actions)

    def dropEvent(self, e):
        super().dropEvent(e)
        if self._drag_from is None:
            return
        n = self.count()
        for row in range(n):
            if self.item(row).data(Qt.UserRole) == self._drag_from:
                self.reordered.emit(self._drag_from, n - 1 - row)
                break
        self._drag_from = None


class LayersPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.doc = None
        self._thumbs = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 6)
        lay.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.blend = QComboBox()
        for key, label, _, _ in BLEND_MODES:
            self.blend.addItem(label, key)
        self.blend.setToolTip("Blend mode")
        self.blend.currentIndexChanged.connect(self._blend_changed)
        row.addWidget(self.blend, 1)
        self.opacity = QSpinBox()
        self.opacity.setRange(0, 100)
        self.opacity.setSuffix("%")
        self.opacity.setToolTip("Layer opacity")
        self.opacity.valueChanged.connect(self._opacity_changed)
        self.opacity.editingFinished.connect(lambda: self.doc and self.doc.end_prop_edit())
        row.addWidget(self.opacity)
        lay.addLayout(row)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.valueChanged.connect(self.opacity.setValue)
        self.slider.sliderReleased.connect(lambda: self.doc and self.doc.end_prop_edit())
        self.opacity.valueChanged.connect(lambda v: self.slider.setValue(v))
        lay.addWidget(self.slider)
        self.list = LayerList()
        self.list.setItemDelegate(LayerDelegate(self))
        self.list.currentRowChanged.connect(self._row_changed)
        self.list.itemDoubleClicked.connect(lambda it: self.rename())
        self.list.eye_clicked.connect(self._toggle_eye)
        self.list.thumb_clicked.connect(self._thumb_clicked)
        self.list.text_thumb_double_clicked.connect(self._edit_text)
        self.list.adjust_double_clicked.connect(
            lambda i: hasattr(self.window(), "edit_adjustment") and (self._settle(), self.window().edit_adjustment(i)))
        self.list.fx_double_clicked.connect(
            lambda i: hasattr(self.window(), "layer_style") and self.window().layer_style(index=i))
        self.list.reordered.connect(lambda a, b: self.doc and (self._settle(), self.doc.move_layer(a, b)))
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context)
        lay.addWidget(self.list, 1)
        bar = QHBoxLayout()
        bar.setSpacing(2)
        self.buttons = {}
        for name, tip, fn in (("add", "New layer (Ctrl+Shift+N)", lambda: self.doc.add_layer()),
                              ("copy", "Duplicate layer (Ctrl+J)", lambda: self.doc.duplicate_layer()),
                              ("merge", "Merge down (Ctrl+E)", lambda: self.doc.merge_down()),
                              ("up", "Move layer up", lambda: self.doc.move_layer(self.doc.active, self.doc.active + 1)),
                              ("down", "Move layer down", lambda: self.doc.move_layer(self.doc.active, self.doc.active - 1)),
                              ("mask", "Add a layer mask (shows the selection, if any)", self._mask_button),
                              ("adjust", "New adjustment layer", self._adjust_button),
                              ("lock", "Lock transparent pixels", self._toggle_lock),
                              ("delete", "Delete layer", lambda: self.doc.delete_layer())):
            b = QToolButton()
            b.setIcon(icon(name))
            b.setProperty("icon_name", name)
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.clicked.connect(lambda _=False, fn=fn: self.doc and (self._settle(), fn()))
            self.buttons[name] = b
            bar.addWidget(b)
            if name in ("merge", "down"):
                bar.addStretch(1)
        lay.addLayout(bar)
        self._thumb_timer = QTimer(self, singleShot=True, interval=250, timeout=self._refresh_thumbs)
        self.setEnabled(False)

    def set_document(self, doc):
        if self.doc is not None:
            for sig, slot in ((self.doc.layers_changed, self.refresh), (self.doc.changed, self._pixels_changed)):
                try:
                    sig.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        self.doc = doc
        self._thumbs = {}
        self.setEnabled(doc is not None)
        if doc is not None:
            doc.layers_changed.connect(self.refresh)
            doc.changed.connect(self._pixels_changed)
        self.refresh()

    def thumb(self, i, mask=False):
        doc = self.doc
        if doc is None or i >= len(doc.layers):
            return None
        img = doc.layers[i].mask if mask else doc.layers[i].image
        if img is None:
            return None
        key = img.cacheKey()
        cached = self._thumbs.get((i, mask))
        if cached is None or cached[0] != key:
            t = img.scaled(104, 80, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self._thumbs[(i, mask)] = (key, t)
            return t
        return cached[1]

    def _thumb_clicked(self, i, mask, shift):
        doc = self.doc
        if doc is None:
            return
        self._settle()
        if mask and shift:
            doc.set_active(i)
            doc.set_mask_enabled(not doc.layers[i].mask_enabled, i)
        else:
            doc.set_edit_mask(mask, i)

    def _edit_text(self, i):
        win = self.window()
        if self.doc is not None and hasattr(win, "edit_text"):
            self._settle()
            win.edit_text(i)

    def _mask_button(self):
        win = self.window()
        if self.doc.layer.mask is None and hasattr(win, "add_mask"):
            win.add_mask(True)
        elif hasattr(win, "toggle_edit_mask"):
            win.toggle_edit_mask()

    def _adjust_button(self):
        menu = getattr(self.window(), "adjust_menu", None)
        b = self.buttons["adjust"]
        if menu is not None:
            menu.exec(b.mapToGlobal(b.rect().topLeft()) - QPoint(0, menu.sizeHint().height()))

    def _pixels_changed(self, rect):
        self._thumb_timer.start()

    def _refresh_thumbs(self):
        self.list.viewport().update()

    def refresh(self):
        doc = self.doc
        self.list.blockSignals(True)
        self.list.clear()
        if doc is not None:
            for i in reversed(range(len(doc.layers))):
                it = QListWidgetItem()
                it.setData(Qt.UserRole, i)
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled)
                self.list.addItem(it)
            self.list.setCurrentRow(len(doc.layers) - 1 - doc.active)
            l = doc.layer
            self.blend.blockSignals(True)
            self.blend.setCurrentIndex(max(0, self.blend.findData(l.blend)))
            self.blend.blockSignals(False)
            for w in (self.opacity, self.slider):
                w.blockSignals(True)
            self.opacity.setValue(round(l.opacity * 100))
            self.slider.setValue(round(l.opacity * 100))
            for w in (self.opacity, self.slider):
                w.blockSignals(False)
            self.buttons["merge"].setEnabled(doc.can_merge_down())
            self.buttons["delete"].setEnabled(len(doc.layers) > 1)
            self.buttons["up"].setEnabled(doc.active < len(doc.layers) - 1)
            self.buttons["down"].setEnabled(doc.active > 0)
            self.buttons["mask"].setToolTip("Edit the layer's pixels / its mask (Ctrl+\\)" if l.mask is not None
                                            else "Add a layer mask (shows the selection, if any)")
        self.list.blockSignals(False)
        self.list.viewport().update()

    def _settle(self):
        """Finish typing or a Free Transform in progress before the layers change."""
        v = getattr(self.window(), "view", None)
        if v is not None and getattr(v, "text_edit", None) is not None:
            v.commit_text()
        if v is not None and getattr(v, "xform", None) is not None:
            v.apply_transform()

    def _row_changed(self, row):
        if self.doc is None or row < 0:
            return
        new = len(self.doc.layers) - 1 - row
        if new != self.doc.active:
            self._settle()
        self.doc.set_active(new)

    def _blend_changed(self):
        if self.doc is not None:
            self._settle()
            self.doc.set_layer_props(self.doc.active, "Blend Mode", blend=self.blend.currentData())
            self.doc.end_prop_edit()

    def _opacity_changed(self, v):
        if self.doc is not None:
            self._settle()
            self.doc.set_layer_props(self.doc.active, "Layer Opacity", opacity=v / 100.0)

    def _toggle_eye(self, i):
        self._settle()
        l = self.doc.layers[i]
        self.doc.set_layer_props(i, "Hide Layer" if l.visible else "Show Layer", visible=not l.visible)
        self.doc.end_prop_edit()

    def _toggle_lock(self):
        l = self.doc.layer
        self.doc.set_layer_props(self.doc.active, "Lock Transparency", locked=not l.locked)
        self.doc.end_prop_edit()

    def rename(self):
        from PySide6.QtWidgets import QInputDialog
        if self.doc is None:
            return
        l = self.doc.layer
        name, ok = QInputDialog.getText(self, "Rename Layer", "Name:", text=l.name)
        if ok and name.strip():
            self.doc.set_layer_props(self.doc.active, "Rename Layer", name=name.strip())
            self.doc.end_prop_edit()

    def _context(self, pos):
        if self.doc is None:
            return
        win = self.window()
        m = QMenu(self)
        for name in ("act_new_layer", "act_dup_layer", "act_rename_layer", "act_delete_layer", None,
                     "act_merge_down", "act_merge_visible", "act_flatten", None, "act_layer_from_sel",
                     "act_lock_layer", None, "act_edit_text", "act_rasterize_text", "act_layer_style",
                     "act_clear_style", None, "act_mask_reveal", "act_mask_hide", "act_mask_edit",
                     "act_mask_disable", "act_mask_apply", "act_mask_delete", "act_mask_select"):
            if name is None:
                m.addSeparator()
            elif hasattr(win, name):
                m.addAction(getattr(win, name))
        m.exec(self.list.viewport().mapToGlobal(pos))

    def restyle(self):
        t = theme.current
        self.setStyleSheet(
            f"QListWidget {{ background:transparent; border:none; outline:none; }}"
            f"QToolButton {{ border:none; border-radius:6px; padding:4px; }}"
            f"QToolButton:hover {{ background:{t['hover']}; }}")
        for b in self.buttons.values():
            b.setIcon(icon(b.property("icon_name")))
        self.list.viewport().update()


class HistoryPanel(QListWidget):
    def __init__(self):
        super().__init__()
        self.doc = None
        self.itemClicked.connect(self._clicked)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)

    def set_document(self, doc):
        if self.doc is not None:
            try:
                self.doc.history_changed.disconnect(self.refresh)
            except (RuntimeError, TypeError):
                pass
        self.doc = doc
        if doc is not None:
            doc.history_changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        self.blockSignals(True)
        self.clear()
        if self.doc is not None:
            labels, cur = self.doc.history_labels()
            t = theme.current
            for i, l in enumerate(labels):
                it = QListWidgetItem(l)
                it.setData(Qt.UserRole, i)
                if i > cur:
                    it.setForeground(QColor(t["icon_disabled"]))
                self.addItem(it)
            self.setCurrentRow(cur)
            self.scrollToItem(self.item(cur))
        self.blockSignals(False)

    def _clicked(self, item):
        if self.doc is not None:
            self.doc.jump_to(item.data(Qt.UserRole))

    def restyle(self):
        t = theme.current
        self.setStyleSheet(
            f"QListWidget {{ background:transparent; border:none; outline:none; padding:4px; }}"
            "QListWidget::item { padding:6px 8px; border-radius:6px; }"
            f"QListWidget::item:selected {{ background:{t['checked_bg']}; color:{t['checked_fg']}; }}"
            f"QListWidget::item:hover:!selected {{ background:{t['hover']}; }}")
        self.refresh()
