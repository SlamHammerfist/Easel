"""Side panels: colours, layers, paths and history."""
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMenu, QPushButton, QSlider, QWidgetAction, QSpinBox, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget, QGridLayout, QSizePolicy,
)

from . import theme
from .document import BLEND_MODES, PASS
from .icons import icon
from . import paths as pathlib
from . import brushes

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
INDENT = 14    # px per group level in the layer list


def thumb_rects(row_rect, has_mask, indent=0):
    """(pixels thumbnail, mask thumbnail or None) for a row of the layer list (`indent`: group levels)."""
    r = QRectF(row_rect).adjusted(4, 2, -4, -2)
    w = 44 if has_mask else 52
    img = QRectF(r.left() + 32 + indent * INDENT, r.top() + 4, w, r.height() - 8)
    mask = QRectF(img.right() + 6, img.top(), w, img.height()) if has_mask else None
    return img, mask


def arrow_rect(row_rect, indent=0):
    """A group row's fold / unfold arrow."""
    r = QRectF(row_rect).adjusted(4, 2, -4, -2)
    return QRectF(r.left() + 30 + indent * INDENT, r.center().y() - 9, 18, 18)


def _draw_folder(p, box, color, open_):
    """A simple folder outline in `box`."""
    w, h = box.width(), box.height()
    s = min(w, h * 1.25) * 0.8
    x, y = box.center().x() - s / 2, box.center().y() - s * 0.4
    path = QPainterPath()
    path.moveTo(x, y + s * 0.8)
    path.lineTo(x, y)
    path.lineTo(x + s * 0.38, y)
    path.lineTo(x + s * 0.48, y + s * 0.12)
    path.lineTo(x + s, y + s * 0.12)
    path.lineTo(x + s, y + s * 0.8)
    path.closeSubpath()
    p.setPen(QPen(QColor(color), 1.6))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    p.drawLine(QPointF(x, y + s * 0.26), QPointF(x + s, y + s * 0.26))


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
        if doc.is_current(li):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t["checked_bg"]))
            p.drawRoundedRect(r, 8, 8)
        elif option.state & QStyle.State_MouseOver:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t["hover"]))
            p.drawRoundedRect(r, 8, 8)
        # eye (faint when the layer is in a hidden group)
        eye = QRectF(r.left() + 4, r.center().y() - 11, 22, 22)
        ic = icon("eye", t["icon"] if doc.shown(li) else t["icon_disabled"])
        ic.paint(p, eye.toRect())
        if not layer.visible:
            p.setPen(QPen(QColor(t["icon_disabled"]), 1.6))
            p.drawLine(eye.topLeft() + QPointF(4, 4), eye.bottomRight() - QPointF(4, 4))
        depth = doc.depth(li)
        if depth:
            # a thin line for each group level, so the layers read as being inside
            p.setPen(QPen(QColor(t["thumb_frame"]), 1))
            for k in range(depth):
                x = r.left() + 32 + k * INDENT + 5
                p.drawLine(QPointF(x, r.top() + 2), QPointF(x, r.bottom() - 2))
        clipped = doc.clip_base(li) is not None
        if clipped:
            ax = r.left() + 32 + depth * INDENT + 4
            p.setPen(QPen(QColor(t["icon"]), 1.5))
            p.setBrush(Qt.NoBrush)
            cy = r.center().y()
            p.drawPolyline([QPointF(ax, cy - 6), QPointF(ax, cy + 4), QPointF(ax + 8, cy + 4)])
            p.drawPolyline([QPointF(ax + 5, cy + 1), QPointF(ax + 8, cy + 4), QPointF(ax + 5, cy + 7)])
        if layer.is_group:
            self._paint_group(p, option, r, li, layer, depth + (1 if clipped else 0), t)
            p.restore()
            return
        # thumbnails: pixels, then the mask if there is one; the one being edited gets an accent frame
        th, mth = thumb_rects(option.rect, layer.mask is not None, depth + (1 if clipped else 0))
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
            if not is_mask and layer.smart is not None:
                # a smart object's badge: a little page with its corner folded
                badge = QRectF(tr.right() - 15, tr.bottom() - 15, 14, 14)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(t["accent"]))
                p.drawRoundedRect(badge, 3, 3)
                page = badge.adjusted(3.5, 2.5, -3.5, -2.5)
                p.setPen(QPen(QColor(t["accent_text"]), 1.2))
                p.setBrush(Qt.NoBrush)
                p.drawRect(page)
                p.drawLine(page.topLeft() + QPointF(0, 3), page.topRight() + QPointF(0, 3))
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
        f.setBold(doc.is_current(li))
        f.setUnderline(doc.is_clip_base(li))    # the base of a clipping mask, as in Photoshop
        p.setFont(f)
        p.setPen(QColor(t["checked_fg"] if doc.is_current(li) else t["text"]))
        name_r = QRectF(tx, r.top() + 5, r.right() - tx - 24, 20)
        p.drawText(name_r, Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(layer.name, Qt.ElideRight, int(name_r.width())))
        details = []
        if layer.text is not None:
            details.append("text")
        if layer.adjust is not None:
            details.append("adjustment")
        if layer.fill is not None:
            details.append("fill")
        if layer.smart is not None:
            n = len(layer.smart["filters"])
            details.append("smart object" + (f" · {n} filter{'s' if n != 1 else ''}" if n else ""))
        if layer.blend != "normal":
            details.append(dict((k, l) for k, l, _, _ in BLEND_MODES)[layer.blend])
        if layer.opacity < 0.999:
            details.append(f"{round(layer.opacity * 100)}%")
        if layer.editing_mask and layer.adjust is None and layer.fill is None:
            details.append("editing mask")
        if layer.mask is not None and not layer.mask_enabled:
            details.append("mask off")
        if details:
            f.setBold(False)
            f.setUnderline(False)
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

    def _paint_group(self, p, option, r, li, layer, depth, t):
        doc = self.panel.doc
        a = arrow_rect(option.rect, depth)
        p.setPen(QPen(QColor(t["icon"]), 1.6))
        p.setBrush(Qt.NoBrush)
        c = a.center()
        if layer.collapsed:     # ▸
            p.drawPolyline([c + QPointF(-2, -4), c + QPointF(2, 0), c + QPointF(-2, 4)])
        else:                   # ▾
            p.drawPolyline([c + QPointF(-4, -2), c + QPointF(0, 2), c + QPointF(4, -2)])
        box = QRectF(a.right() + 2, r.top() + 6, 34, r.height() - 12)
        _draw_folder(p, box, t["icon"], not layer.collapsed)
        tx = box.right() + 10
        f = p.font()
        f.setPointSizeF(9.5)
        f.setBold(doc.is_current(li))
        f.setUnderline(doc.is_clip_base(li))
        p.setFont(f)
        p.setPen(QColor(t["checked_fg"] if doc.is_current(li) else t["text"]))
        name_r = QRectF(tx, r.top() + 5, r.right() - tx - 8, 20)
        p.drawText(name_r, Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(layer.name, Qt.ElideRight, int(name_r.width())))
        n = len(doc.children(li))
        details = [f"group · {n} layer{'s' if n != 1 else ''}" if n else "empty group"]
        if layer.blend != PASS:
            details.append(dict((k, l) for k, l, _, _ in BLEND_MODES)[layer.blend])
        if layer.opacity < 0.999:
            details.append(f"{round(layer.opacity * 100)}%")
        f.setBold(False)
        f.setUnderline(False)
        f.setPointSizeF(8.5)
        p.setFont(f)
        p.setPen(QColor(t["muted"]))
        p.drawText(QRectF(tx, r.top() + 24, r.right() - tx - 8, 16), Qt.AlignLeft | Qt.AlignVCenter,
                   "  ·  ".join(details))


class LayerList(QListWidget):
    reordered = Signal(int, int, str)   # layer index, next to which layer index, "above" / "below" / "into"
    arrow_clicked = Signal(int)         # a group's fold / unfold arrow
    clip_clicked = Signal(int)          # Alt+click: clip the layer to the one below, or release it
    eye_clicked = Signal(int)
    thumb_clicked = Signal(int, bool, bool)   # layer index, mask thumbnail?, Shift held
    text_thumb_double_clicked = Signal(int)
    adjust_double_clicked = Signal(int)
    fill_double_clicked = Signal(int)
    smart_double_clicked = Signal(int)
    fx_double_clicked = Signal(int)
    empty_clicked = Signal()            # a click below the layers: deselect them

    def __init__(self):
        super().__init__()
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self._drag_from = None

    def _doc(self):
        return getattr(self.parent(), "doc", None)

    def _depth(self, li):
        """How far a row is stepped in: one step per group, and one more when it's clipped."""
        doc = self._doc()
        if doc is None or li >= len(doc.layers):
            return 0
        return doc.depth(li) + (1 if doc.clip_base(li) is not None else 0)

    def mousePressEvent(self, e):
        item = self.itemAt(e.position().toPoint())
        if item is None and e.button() == Qt.LeftButton:
            self.empty_clicked.emit()
            return
        if item is not None and e.position().x() < 34 and e.button() == Qt.LeftButton:
            self.eye_clicked.emit(item.data(Qt.UserRole))
            return
        if item is not None and e.button() == Qt.LeftButton and e.modifiers() & Qt.AltModifier:
            self.clip_clicked.emit(item.data(Qt.UserRole))
            return
        if item is not None and e.button() == Qt.LeftButton:
            doc = self._doc()
            li = item.data(Qt.UserRole)
            if doc is not None and li < len(doc.layers) and doc.layers[li].is_group and \
                    arrow_rect(self.visualItemRect(item), self._depth(li)).adjusted(-3, -3, 3, 3).contains(e.position()):
                self.arrow_clicked.emit(li)
                return
            if doc is not None and li < len(doc.layers) and doc.layers[li].mask is not None:
                img_r, mask_r = thumb_rects(self.visualItemRect(item), True, self._depth(li))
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
            if li < len(doc.layers) and doc.layers[li].has_effects and \
                    fx_badge_rect(self.visualItemRect(item)).adjusted(-4, -4, 4, 4).contains(e.position()):
                self.fx_double_clicked.emit(li)
                return
            if li < len(doc.layers) and doc.layers[li].adjust is not None:
                img_r, _ = thumb_rects(self.visualItemRect(item), True, self._depth(li))
                if img_r.adjusted(-3, -3, 3, 3).contains(e.position()):
                    self.adjust_double_clicked.emit(li)
                    return
            if li < len(doc.layers) and doc.layers[li].smart is not None:
                img_r, _ = thumb_rects(self.visualItemRect(item), doc.layers[li].mask is not None, self._depth(li))
                if img_r.adjusted(-3, -3, 3, 3).contains(e.position()):
                    self.smart_double_clicked.emit(li)
                    return
            if li < len(doc.layers) and doc.layers[li].fill is not None:
                img_r, _ = thumb_rects(self.visualItemRect(item), True, self._depth(li))
                if img_r.adjusted(-3, -3, 3, 3).contains(e.position()):
                    self.fill_double_clicked.emit(li)
                    return
            if li < len(doc.layers) and doc.layers[li].text is not None:
                img_r, _ = thumb_rects(self.visualItemRect(item), doc.layers[li].mask is not None, self._depth(li))
                if img_r.adjusted(-3, -3, 3, 3).contains(e.position()):
                    self.text_thumb_double_clicked.emit(li)
                    return
        super().mouseDoubleClickEvent(e)

    def startDrag(self, actions):
        item = self.currentItem()
        self._drag_from = item.data(Qt.UserRole) if item else None
        super().startDrag(actions)

    def drop_target(self, pos):
        """(layer index, "above" / "below" / "into") for a drop at `pos`, or None."""
        doc = self._doc()
        if doc is None or self.count() == 0:
            return None
        item = self.itemAt(pos)
        if item is None:
            # below the last row: the bottom of the image, outside any group
            last = self.item(self.count() - 1).data(Qt.UserRole)
            while doc.layers[last].parent is not None:
                last = doc.index_of(doc.layers[last].parent)
            return last, "below"
        li = item.data(Qt.UserRole)
        r = self.visualItemRect(item)
        y = (pos.y() - r.top()) / max(1, r.height())
        if doc.layers[li].is_group:
            if y < 0.25:
                return li, "above"
            if y > 0.75 and doc.layers[li].collapsed:
                return li, "below"
            return li, "into"
        return li, ("above" if y < 0.5 else "below")

    def dropEvent(self, e):
        # the document decides where the layer goes (groups move with all their layers); the list is then
        # rebuilt from it, so Qt's own row move isn't used
        src, self._drag_from = self._drag_from, None
        e.setDropAction(Qt.IgnoreAction)
        e.accept()
        spot = self.drop_target(e.position().toPoint())
        if src is not None and spot is not None:
            self.reordered.emit(src, *spot)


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
        self.list.smart_double_clicked.connect(
            lambda i: hasattr(self.window(), "edit_smart_contents") and (
                self._settle(), self.window().edit_smart_contents(i)))
        self.list.fill_double_clicked.connect(
            lambda i: hasattr(self.window(), "edit_fill") and (self._settle(), self.window().edit_fill(i)))
        self.list.fx_double_clicked.connect(
            lambda i: hasattr(self.window(), "layer_style") and self.window().layer_style(index=i))
        self.list.reordered.connect(lambda a, b, where: self.doc and (self._settle(), self.doc.place(a, b, where)))
        self.list.arrow_clicked.connect(lambda i: self.doc and self.doc.set_collapsed(i, not self.doc.layers[i].collapsed))
        self.list.clip_clicked.connect(lambda i: hasattr(self.window(), "toggle_clip") and self.window().toggle_clip(i))
        self.list.empty_clicked.connect(lambda: self.doc and (self._settle(), self.doc.deselect_layers()))
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context)
        lay.addWidget(self.list, 1)
        bar = QHBoxLayout()
        bar.setSpacing(2)
        self.buttons = {}
        for name, tip, fn in (("copy", "Duplicate layer (Ctrl+J)", lambda: self.doc.duplicate_layer()),
                              ("merge", "Merge down (Ctrl+E)", lambda: self.doc.merge_down()),
                              ("up", "Move layer up (Ctrl+])", lambda: self.doc.raise_layer()),
                              ("down", "Move layer down (Ctrl+[)", lambda: self.doc.lower_layer()),
                              ("mask", "Add a layer mask (shows the selection, if any)", self._mask_button),
                              ("adjust", "New fill or adjustment layer", self._adjust_button),
                              ("group", "New group (Ctrl+G groups the current layer)", lambda: self.doc.new_group()),
                              ("lock", "Lock transparent pixels", self._toggle_lock),
                              ("add", "New layer (Ctrl+Shift+N)", lambda: self.doc.add_layer()),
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
        if img is None or doc.layers[i].is_group:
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
        win = self.window()
        menu = getattr(win, "fill_adjust_menu", None) or getattr(win, "adjust_menu", None)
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
            current = 0
            for i in reversed(range(len(doc.layers))):
                if any(g.collapsed for g in doc.ancestors(i)):
                    continue                     # folded away inside a group
                it = QListWidgetItem()
                it.setData(Qt.UserRole, i)
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled)
                self.list.addItem(it)
                if i == doc.active:
                    current = self.list.count() - 1
            if doc.layer_selected:
                self.list.setCurrentRow(current)
            else:
                self.list.setCurrentRow(-1)     # so clicking any layer, even the last one, selects it
                self.list.clearSelection()
            l = doc.layer
            self.blend.blockSignals(True)
            has_pass = self.blend.itemData(0) == PASS
            if l.is_group and not has_pass:
                self.blend.insertItem(0, "Pass Through", PASS)
            elif not l.is_group and has_pass:
                self.blend.removeItem(0)
            self.blend.setCurrentIndex(max(0, self.blend.findData(l.blend)))
            self.blend.setToolTip("Blend mode (Pass Through: the group's layers blend with what's below as if "
                                  "they weren't grouped)" if l.is_group else "Blend mode")
            self.blend.blockSignals(False)
            for w in (self.opacity, self.slider):
                w.blockSignals(True)
            self.opacity.setValue(round(l.opacity * 100))
            self.slider.setValue(round(l.opacity * 100))
            for w in (self.opacity, self.slider):
                w.blockSignals(False)
            self.buttons["merge"].setEnabled(doc.can_merge_down())
            self.buttons["delete"].setEnabled(any(not x.is_group for k, x in enumerate(doc.layers)
                                                  if k < doc.block_start(doc.active) or k > doc.active))
            self.buttons["up"].setEnabled(doc.active < len(doc.layers) - 1)
            self.buttons["down"].setEnabled(doc.block_start(doc.active) > 0 or l.parent is not None)
            for name in ("mask", "lock"):
                self.buttons[name].setEnabled(not l.is_group)
            if not doc.layer_selected:
                for name in ("copy", "merge", "up", "down", "mask", "lock", "delete"):
                    self.buttons[name].setEnabled(False)
            for w in (self.blend, self.opacity, self.slider):
                w.setEnabled(doc.layer_selected)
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
        if self.doc is None or row < 0 or self.list.item(row) is None:
            return
        new = self.list.item(row).data(Qt.UserRole)
        if not self.doc.is_current(new):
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
                     "act_new_group", "act_group", "act_ungroup", "act_clip", None,
                     "act_merge_down", "act_merge_visible", "act_flatten", None, "act_layer_from_sel",
                     "act_lock_layer", None, "act_to_smart", "act_edit_contents", "act_rasterize_smart", "act_edit_text",
                     "act_rasterize_text", "act_edit_fill",
                     "act_rasterize_fill", "act_layer_style",
                     "act_clear_style", None, "act_mask_reveal", "act_mask_hide", "act_mask_edit",
                     "act_mask_disable", "act_mask_apply", "act_mask_delete", "act_mask_select"):
            if name is None:
                m.addSeparator()
            elif hasattr(win, name):
                m.addAction(getattr(win, name))
        m.exec(self.list.viewport().mapToGlobal(pos))
        m.deleteLater()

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


class _PathList(QListWidget):
    """Clicking below the paths puts the active one away (nothing shown on the canvas)."""
    def mousePressEvent(self, e):
        if self.itemAt(e.position().toPoint()) is None:
            self.setCurrentRow(-1)
            self.clearSelection()
            return
        super().mousePressEvent(e)


class PathsPanel(QWidget):
    """The document's vector paths: choose the one shown and edited, rename, fill, stroke, make selections."""
    THUMB = QSize(44, 32)

    def __init__(self):
        super().__init__()
        self.doc = None
        self._refreshing = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 6)
        lay.setSpacing(6)
        self.list = _PathList()
        self.list.setIconSize(self.THUMB)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.list.currentRowChanged.connect(self._row_changed)
        self.list.itemChanged.connect(self._renamed)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context)
        lay.addWidget(self.list, 1)
        self.empty = QLabel("No paths yet. Draw one with the Pen tool (P), or make one from a selection.")
        self.empty.setWordWrap(True)
        self.empty.setObjectName("mutedLabel")
        self.empty.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        lay.addWidget(self.empty)
        bar = QHBoxLayout()
        bar.setSpacing(2)
        self.buttons = {}
        for name, tip, method in (("fill", "Fill the path with the foreground colour", "fill_path"),
                                  ("brush", "Stroke the path with the brush", "stroke_path_brush"),
                                  ("path_sel", "Load the path as a selection (Ctrl+Enter)", "path_to_selection"),
                                  ("sel_path", "Make a path from the selection", "selection_to_path"),
                                  (None, None, None),
                                  ("add", "New path", "new_path"),
                                  ("copy", "Duplicate path", "duplicate_path"),
                                  ("delete", "Delete path", "delete_path")):
            if name is None:
                bar.addStretch(1)
                continue
            b = QToolButton()
            b.setIcon(icon(name))
            b.setProperty("icon_name", name)
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.clicked.connect(lambda _=False, m=method: self.doc and hasattr(self.window(), m)
                              and getattr(self.window(), m)())
            self.buttons[name] = b
            bar.addWidget(b)
        lay.addLayout(bar)
        self._thumb_timer = QTimer(self, singleShot=True, interval=200, timeout=self._refresh_thumbs)
        self.setEnabled(False)
        self.refresh()

    def set_document(self, doc):
        if self.doc is not None:
            for sig, slot in ((self.doc.paths_changed, self._changed), (self.doc.size_changed, self._changed),
                              (self.doc.selection_changed, self._update_buttons)):
                try:
                    sig.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        self.doc = doc
        self.setEnabled(doc is not None)
        if doc is not None:
            doc.paths_changed.connect(self._changed)
            doc.size_changed.connect(self._changed)
            doc.selection_changed.connect(self._update_buttons)
        self.refresh()

    def _changed(self):
        # names and the current row at once; thumbnails a moment later (a drag changes them constantly)
        self.refresh(thumbs=False)
        self._thumb_timer.start()

    def thumb(self, path):
        doc = self.doc
        t = theme.current
        pm = QPixmap(self.THUMB)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.THUMB.width(), self.THUMB.height()
        s = min((w - 4) / max(1, doc.width), (h - 4) / max(1, doc.height))
        box = QRectF((w - doc.width * s) / 2, (h - doc.height * s) / 2, doc.width * s, doc.height * s)
        p.setPen(QPen(QColor(t["icon_disabled"]), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(box)
        p.translate(box.topLeft())
        p.scale(s, s)
        col = QColor(t["icon"])
        fill = QColor(col)
        fill.setAlpha(70)
        p.fillPath(pathlib.fill_qpath(path), fill)
        pen = QPen(col, 1.2)
        pen.setCosmetic(True)
        p.strokePath(pathlib.to_qpath(path), pen)
        p.end()
        return QIcon(pm)

    def refresh(self, thumbs=True):
        self._refreshing = True
        self.list.blockSignals(True)
        doc = self.doc
        paths = doc.paths if doc is not None else []
        if self.list.count() != len(paths):
            self.list.clear()
            for _ in paths:
                it = QListWidgetItem()
                it.setFlags(it.flags() | Qt.ItemIsEditable)
                self.list.addItem(it)
            thumbs = True
        for i, path in enumerate(paths):
            it = self.list.item(i)
            if it.text() != path["name"]:
                it.setText(path["name"])
            if thumbs:
                it.setIcon(self.thumb(path))
        cur = doc.active_path if doc is not None else None
        self.list.setCurrentRow(cur if cur is not None else -1)
        if cur is None:
            self.list.clearSelection()
        self.list.blockSignals(False)
        self._refreshing = False
        self.empty.setVisible(not paths)
        self._update_buttons()

    def _refresh_thumbs(self):
        if self.doc is not None:
            for i, path in enumerate(self.doc.paths):
                if i < self.list.count():
                    self.list.item(i).setIcon(self.thumb(path))

    def _update_buttons(self):
        doc = self.doc
        vp = doc.vpath if doc is not None else None
        drawn = vp is not None and not pathlib.is_empty(vp)
        for name in ("fill", "brush", "path_sel"):
            self.buttons[name].setEnabled(drawn)
        for name in ("copy", "delete"):
            self.buttons[name].setEnabled(vp is not None)
        self.buttons["sel_path"].setEnabled(doc is not None and doc.selection is not None)

    def _row_changed(self, row):
        if self.doc is not None and not self._refreshing:
            self.doc.set_active_path(row if row >= 0 else None)

    def _renamed(self, item):
        if self.doc is None or self._refreshing:
            return
        i = self.list.row(item)
        if 0 <= i < len(self.doc.paths):
            name = item.text().strip()
            if name:
                self.doc.rename_path(i, name)
            else:
                self.refresh(thumbs=False)

    def rename(self):
        it = self.list.currentItem()
        if it is not None:
            self.list.editItem(it)

    def _context(self, pos):
        if self.doc is None:
            return
        it = self.list.itemAt(pos)
        if it is not None:
            self.doc.set_active_path(self.list.row(it))
        win = self.window()
        m = QMenu(self)
        for name in ("act_new_path", "act_dup_path", "act_rename_path", "act_delete_path", None,
                     "act_fill_path", "act_stroke_path", None, "act_path_sel", "act_sel_path"):
            if name is None:
                m.addSeparator()
            elif hasattr(win, name):
                m.addAction(getattr(win, name))
        m.exec(self.list.viewport().mapToGlobal(pos))
        m.deleteLater()

    def restyle(self):
        t = theme.current
        self.setStyleSheet(
            f"QListWidget {{ background:transparent; border:none; outline:none; }}"
            "QListWidget::item { padding:4px 6px; border-radius:6px; }"
            f"QListWidget::item:selected {{ background:{t['checked_bg']}; color:{t['checked_fg']}; }}"
            f"QListWidget::item:hover:!selected {{ background:{t['hover']}; }}"
            f"QToolButton {{ border:none; border-radius:6px; padding:4px; }}"
            f"QToolButton:hover {{ background:{t['hover']}; }}")
        for b in self.buttons.values():
            b.setIcon(icon(b.property("icon_name")))
        self.refresh()


class BrushSettings(QWidget):
    """The Brush Settings popup: tip shape, spacing, scatter and pen pressure, with a preview stroke."""

    def __init__(self, opts, tool, parent=None, store=None):
        super().__init__(parent)
        self._brushes = brushes
        self.store = store
        self.opts = opts
        self.tool = tool
        self._busy = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        self.preview = QLabel()
        self.preview.setFixedSize(260, 70)
        self.preview.setObjectName("brushPreview")
        self.preview.setToolTip("How a stroke looks with these settings, drawn with a pen that presses "
                                "harder in the middle")
        lay.addWidget(self.preview)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        self.rows = {}
        for r, (key, label, lo, hi, suffix, scale, tip) in enumerate((
                ("spacing", "Spacing", 1, 500, "%", 100, "Distance between dabs, as a share of the brush size. "
                                                         "Higher leaves gaps between them"),
                ("angle", "Angle", -180, 180, "°", 1, "Turns a flattened tip"),
                ("roundness", "Roundness", 5, 100, "%", 100, "100% is round; lower flattens the tip, like a "
                                                             "calligraphy pen"),
                ("scatter", "Scatter", 0, 500, "%", 100, "Scatters dabs to either side of the stroke"))):
            name = QLabel(label)
            sl = QSlider(Qt.Horizontal)
            sl.setRange(lo, min(hi, 200) if key in ("spacing", "scatter") else hi)
            sp = QSpinBox()
            sp.setRange(lo, hi)
            sp.setSuffix(suffix)
            sp.setFixedWidth(72)
            for w in (name, sl, sp):
                w.setToolTip(tip)
            sl.valueChanged.connect(sp.setValue)
            sp.valueChanged.connect(lambda v, k=key, s=scale, sl=sl: self._changed(k, v / s, sl, v))
            grid.addWidget(name, r, 0)
            grid.addWidget(sl, r, 1)
            grid.addWidget(sp, r, 2)
            self.rows[key] = (sl, sp, scale)
        lay.addLayout(grid)
        head = QLabel("Pen pressure")
        head.setObjectName("mutedLabel")
        lay.addWidget(head)
        prow = QHBoxLayout()
        self.p_size = QCheckBox("Size")
        self.p_size.setToolTip("Press lightly for a thinner line (pen tablets)")
        self.p_size.toggled.connect(lambda v: self._set(pressure_size=v))
        prow.addWidget(self.p_size)
        prow.addWidget(QLabel("smallest"))
        self.min_size = QSpinBox()
        self.min_size.setRange(0, 100)
        self.min_size.setSuffix("%")
        self.min_size.setFixedWidth(64)
        self.min_size.setToolTip("How thin the lightest touch paints, as a share of the brush size")
        self.min_size.valueChanged.connect(lambda v: self._set(min_size=v / 100))
        prow.addWidget(self.min_size)
        prow.addStretch(1)
        lay.addLayout(prow)
        self.p_opacity = QCheckBox("Opacity")
        self.p_opacity.toggled.connect(lambda v: self._set(pressure_opacity=v))
        lay.addWidget(self.p_opacity)
        foot = QHBoxLayout()
        note = QLabel("A mouse always paints at full pressure.")
        note.setObjectName("mutedLabel")
        foot.addWidget(note, 1)
        reset = QPushButton("Reset")
        reset.setToolTip("Back to a plain round brush")
        reset.clicked.connect(self.reset)
        foot.addWidget(reset)
        if store is not None:
            sv = QPushButton("Save as Preset…")
            sv.setObjectName("brushSettingsSave")
            sv.setToolTip("Keep this brush (size, hardness and these settings) in the presets list")
            sv.clicked.connect(self._save_preset)
            foot.addWidget(sv)
        lay.addLayout(foot)
        self.load()
        opts.changed.connect(self._opts_changed)
        opts.colors_changed.connect(self._render)

    def _save_preset(self):
        # close the popup this panel sits in first, so the name dialog belongs to the main window
        w = self.parentWidget()
        while w is not None and not isinstance(w, QMenu):
            w = w.parentWidget()
        if w is not None:
            w.hide()
        top = w.parentWidget().window() if w is not None and w.parentWidget() is not None else self.window()
        save_preset(self.store, self.opts, top)

    def _opts_changed(self):
        if not self._busy:
            self.load()

    def load(self):
        o = self.opts
        self._busy = True
        try:
            for key, (sl, sp, scale) in self.rows.items():
                v = int(round(getattr(o, key) * scale))
                sp.setValue(v)
                sl.setValue(v)
            self.p_size.setChecked(o.pressure_size)
            self.min_size.setValue(int(round(o.min_size * 100)))
            self.min_size.setEnabled(o.pressure_size)
            self.p_opacity.setChecked(o.pressure_opacity)
            ok = self.tool in self._brushes.OPACITY_TOOLS
            self.p_opacity.setEnabled(ok)
            self.p_opacity.setToolTip("Press lightly for a fainter stroke (pen tablets)" if ok else
                                      "Only the Brush, Pencil and Eraser can set opacity with pressure")
            self.rows["angle"][0].setEnabled(o.roundness < 1.0)
            self.rows["angle"][1].setEnabled(o.roundness < 1.0)
        finally:
            self._busy = False
        self._render()

    def _changed(self, key, value, slider, raw):
        slider.blockSignals(True)
        slider.setValue(raw)
        slider.blockSignals(False)
        if not self._busy:
            self._set(**{key: int(value) if key == "angle" else value})

    def _set(self, **kw):
        self._busy = True
        try:
            self.opts.set(**kw)
        finally:
            self._busy = False
        self.load()

    def reset(self):
        self._set(**self._brushes.DEFAULTS)

    def _render(self):
        try:
            w, h = self.preview.width(), self.preview.height()
        except RuntimeError:
            return
        dpr = self.devicePixelRatioF()
        t = theme.current
        img = self._brushes.preview(self.opts, self.tool, int(w * dpr), int(h * dpr),
                                    QColor(t["text"]) if self.tool in ("eraser", "clone", "heal")
                                    else self.opts.primary)
        pm = QPixmap(img.size())
        pm.fill(QColor(t["panel"]) if "panel" in t else Qt.white)
        p = QPainter(pm)
        if self.tool not in ("eraser", "clone", "heal"):
            p.fillRect(pm.rect(), _checker_brush(int(5 * dpr)))
        p.drawImage(0, 0, img)
        p.end()
        pm.setDevicePixelRatio(dpr)
        self.preview.setPixmap(pm)


# ------------------------------------------------------------ brush presets
def _ask_name(parent, title, label, text=""):
    """Ask for a name (tests replace this). None if cancelled."""
    from PySide6.QtWidgets import QInputDialog
    name, ok = QInputDialog.getText(parent, title, label, QLineEdit.Normal, text)
    return name if ok else None


def _confirm(parent, title, text, yes="OK"):
    """Ask before something that can't be undone (tests replace this)."""
    from PySide6.QtWidgets import QMessageBox
    box = QMessageBox(QMessageBox.Question, title, text, QMessageBox.Cancel, parent)
    ok = box.addButton(yes, QMessageBox.AcceptRole)
    box.setDefaultButton(ok)
    box.exec()
    return box.clickedButton() is ok


def _tell(parent, title, text):
    from PySide6.QtWidgets import QMessageBox
    QMessageBox.information(parent, title, text)


def save_preset(store, opts, parent=None):
    """Save the current brush as a preset of yours, asking for its name. Returns the name, or None."""
    cur = store.match(opts)
    name = cur if cur and store.is_user(cur) else ""
    while True:
        name = _ask_name(parent, "Save Brush Preset",
                         "Name for this brush (its size, hardness and Brush Settings):", name)
        if name is None:
            return None
        why = store.check_name(name)
        if why:
            _tell(parent, "Save Brush Preset", why)
            continue
        if store.is_user(name) and not _confirm(
                parent, "Save Brush Preset", f"You already have a preset called “{name.strip()}”. Replace it?",
                "Replace"):
            continue
        return store.save(name, opts)["name"]


def rename_preset(store, old, parent=None):
    new = old
    while True:
        new = _ask_name(parent, "Rename Brush Preset", "New name:", new)
        if new is None or new.strip() == old:
            return None
        try:
            store.rename(old, new)
            return new.strip()
        except ValueError as e:
            _tell(parent, "Rename Brush Preset", str(e))


def delete_preset(store, name, parent=None):
    if _confirm(parent, "Delete Brush Preset", f"Delete the preset “{name}”? This can't be undone.", "Delete"):
        store.delete(name)
        return True
    return False


def preset_icon(store_preset, opts, tool, w=72, h=22):
    """A small sample stroke for the presets menu."""
    dpr = 2
    t = theme.current
    o = brushes.PresetOptions(opts, store_preset)
    col = QColor(t["text"])
    img = brushes.preview(_FullOpacity(o), tool, w * dpr, h * dpr, col)
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(dpr)
    return QIcon(pm)


class _FullOpacity:
    def __init__(self, o):
        self._o = o
        self.opacity = 1.0

    def __getattr__(self, k):
        return getattr(self._o, k)


class BrushPresetButton(QPushButton):
    """Options-bar button showing the brush preset in use; its menu picks, saves, renames and deletes presets."""

    def __init__(self, store, opts, tool, parent=None, on_apply=None):
        super().__init__(parent)
        self.on_apply = on_apply
        self.store = store
        self.opts = opts
        self.tool = tool
        self.setObjectName("brushPresetButton")
        self.setToolTip("Brush presets: pick a ready-made brush, or save the current one as your own")
        m = QMenu(self)
        m.setObjectName("brushPresetMenu")
        m.aboutToShow.connect(self._fill_menu)
        self.setMenu(m)
        opts.changed.connect(self.refresh)
        store.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        name = self.store.match(self.opts)
        self.setText(name or "Custom")
        self.setProperty("preset", name)

    def pick(self, name):
        if self.store.apply(name, self.opts) and self.on_apply:
            self.on_apply()

    def _fill_menu(self):
        m = self.menu()
        m.clear()
        cur = self.store.match(self.opts)
        # a list rather than menu items, so each preset can show a sample stroke
        lst = QListWidget()
        lst.setObjectName("brushPresetList")
        lst.setIconSize(QSize(72, 22))
        lst.setFrameShape(QListWidget.NoFrame)
        lst.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        def add(p):
            it = QListWidgetItem(preset_icon(p, self.opts, self.tool), p["name"])
            it.setData(Qt.UserRole, p["name"])
            lst.addItem(it)
            if p["name"] == cur:
                it.setSelected(True)
                lst.setCurrentItem(it)

        for p in self.store.builtin:
            add(p)
        if self.store.user:
            head = QListWidgetItem("Your presets")
            head.setFlags(Qt.NoItemFlags)
            f = head.font()
            f.setBold(True)
            head.setFont(f)
            lst.addItem(head)
            for p in self.store.user:
                add(p)
        if cur is None:
            lst.clearSelection()
        rows = lst.count()
        lst.setFixedHeight(min(12, rows) * max(26, lst.sizeHintForRow(0)) + 4)
        lst.setMinimumWidth(240)

        def clicked(it):
            n = it.data(Qt.UserRole)
            if n:
                m.hide()
                self.pick(n)

        lst.itemClicked.connect(clicked)
        lst.itemActivated.connect(clicked)
        wa = QWidgetAction(m)
        wa.setDefaultWidget(lst)
        m.addAction(wa)
        self._list = lst
        m.addSeparator()
        a = m.addAction("Save as Preset…")
        a.setObjectName("savePreset")
        a.triggered.connect(lambda: save_preset(self.store, self.opts, self.window()))
        ren = m.addMenu("Rename Preset")
        dele = m.addMenu("Delete Preset")
        for sub, fn in ((ren, rename_preset), (dele, delete_preset)):
            sub.setEnabled(bool(self.store.user))
            for p in self.store.user:
                sub.addAction(p["name"]).triggered.connect(
                    lambda c=False, n=p["name"], fn=fn: fn(self.store, n, self.window()))


# ------------------------------------------------------------ symmetry
SYM_CHOICES = (("off", "Off", "Off"), ("vertical", "Left ↔ Right", "↔"), ("horizontal", "Top ↕ Bottom", "↕"),
               ("both", "Both (4 ways)", "↔ ↕"), ("radial", "Radial", "Radial"))


class SymmetrySettings(QWidget):
    """The Symmetry drop-down for the Brush, Pencil and Eraser: the mode, how many times round (radial),
    Mirror, and a button to put the axes back in the middle."""
    changed = Signal()

    def __init__(self, opts, recentre, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QButtonGroup, QRadioButton
        self.opts = opts
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(4)
        title = QLabel("Symmetry")
        title.setObjectName("sectionTitle")
        lay.addWidget(title)
        self.group = QButtonGroup(self)
        self.radios = {}
        for key, text, _ in SYM_CHOICES:
            r = QRadioButton(text)
            r.setObjectName("sym_" + key)
            r.setChecked(opts.symmetry == key)
            self.group.addButton(r)
            self.radios[key] = r
            r.toggled.connect(lambda on, k=key: on and self._set(symmetry=k))
            lay.addWidget(r)
        row = QHBoxLayout()
        row.setContentsMargins(22, 0, 0, 0)
        self.count = QSpinBox()
        self.count.setObjectName("sym_count")
        self.count.setRange(2, 32)
        self.count.setValue(int(opts.sym_count))
        self.count.setPrefix("× ")
        self.count.setToolTip("How many times round the centre")
        self.count.valueChanged.connect(lambda v: self._set(sym_count=v))
        row.addWidget(self.count)
        self.mirror = QCheckBox("Mirror")
        self.mirror.setObjectName("sym_mirror")
        self.mirror.setChecked(opts.sym_mirror)
        self.mirror.setToolTip("Mirror each copy too, like a kaleidoscope")
        self.mirror.toggled.connect(lambda v: self._set(sym_mirror=v))
        row.addWidget(self.mirror)
        row.addStretch(1)
        lay.addLayout(row)
        self.centre = QPushButton("Centre the Axes")
        self.centre.setObjectName("sym_centre")
        self.centre.setToolTip("Put the axes back in the middle of the canvas (or Shift+drag the handle)")
        self.centre.clicked.connect(recentre)
        lay.addWidget(self.centre)
        note = QLabel("Drag the round handle on the canvas\nto move the axes.")
        note.setObjectName("mutedLabel")
        lay.addWidget(note)
        self._sync()

    def _set(self, **kw):
        self.opts.set(**kw)
        self._sync()
        self.changed.emit()

    def _sync(self):
        radial = self.opts.symmetry == "radial"
        self.count.setEnabled(radial)
        self.mirror.setEnabled(radial)
        self.centre.setEnabled(self.opts.symmetry != "off")

    def summary(self):
        """The button's text: 'Symmetry: Off', 'Symmetry: ↔', 'Symmetry: Radial × 6'…"""
        o = self.opts
        short = dict((k, s) for k, _, s in SYM_CHOICES).get(o.symmetry, "Off")
        if o.symmetry == "radial":
            short += f" × {int(o.sym_count)}"
        return "Symmetry: " + short
