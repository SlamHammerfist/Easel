"""The canvas: shows a document zoomed and scrolled, and runs the painting / selection tools."""
import math

from PySide6.QtCore import QEvent, QLineF, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal, QObject
from PySide6.QtGui import (
    QBrush, QColor, QCursor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
    QRadialGradient, QConicalGradient, QTransform,
)
from PySide6.QtWidgets import QAbstractScrollArea

from . import imageops as ops
from . import theme
from .document import mask_to_path, new_image, new_mask, rect_path
from .imageops import LAYER_FORMAT

PAINT_TOOLS = ("brush", "pencil", "eraser", "clone")
SIZE_TOOLS = PAINT_TOOLS
SHAPE_TOOLS = ("rect", "ellipse", "line", "arrow")
SELECT_TOOLS = ("rect_select", "ellipse_select", "lasso", "wand")
ZOOM_STEPS = [0.02, 0.03, 0.05, 0.0833, 0.125, 0.1667, 0.25, 0.333, 0.5, 0.667, 1, 1.5, 2, 3, 4, 5, 6, 8, 12,
              16, 24, 32, 48, 64]
PAD = 48


class ToolOptions(QObject):
    """Tool settings shared by every open document."""
    changed = Signal()
    colors_changed = Signal()

    def __init__(self):
        super().__init__()
        self.primary = QColor("#000000")
        self.secondary = QColor("#ffffff")
        self.size = 20
        self.hardness = 0.8
        self.opacity = 1.0
        self.tolerance = 32
        self.contiguous = True
        self.sample_merged = False
        self.sel_mode = "new"
        self.shape_mode = "stroke"      # stroke | fill | both
        self.line_width = 4
        self.gradient = "linear"        # linear | radial | conical | reflected
        self.gradient_transparent = False
        self.antialias = True

    def set(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)
        self.changed.emit()

    def set_color(self, color, secondary=False):
        if secondary:
            self.secondary = QColor(color)
        else:
            self.primary = QColor(color)
        self.colors_changed.emit()

    def swap(self):
        self.primary, self.secondary = self.secondary, self.primary
        self.colors_changed.emit()

    def reset_colors(self):
        self.primary, self.secondary = QColor("#000000"), QColor("#ffffff")
        self.colors_changed.emit()


_tip_cache = {}


def brush_tip(diameter, hardness, color, aliased=False):
    """A round brush dab (premultiplied ARGB)."""
    key = (round(diameter, 1), round(hardness, 2), color.rgba(), aliased)
    tip = _tip_cache.get(key)
    if tip is not None:
        return tip
    if len(_tip_cache) > 64:
        _tip_cache.clear()
    d = max(1, int(math.ceil(diameter)) + 2)
    tip = QImage(d, d, LAYER_FORMAT)
    tip.fill(Qt.transparent)
    p = QPainter(tip)
    c = QPointF(d / 2, d / 2)
    r = diameter / 2
    if aliased:
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        if diameter <= 1.5:
            p.fillRect(QRectF(c.x() - 0.5, c.y() - 0.5, 1, 1).toAlignedRect(), color)
        else:
            p.drawEllipse(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r).toAlignedRect())
    else:
        p.setRenderHint(QPainter.Antialiasing)
        g = QRadialGradient(c, max(0.5, r))
        g.setColorAt(0, color)
        g.setColorAt(min(0.999, max(0.0, hardness)), color)
        edge = QColor(color)
        edge.setAlpha(0)
        g.setColorAt(1, edge)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(c, max(0.5, r), max(0.5, r))
    p.end()
    _tip_cache[key] = tip
    return tip


class CanvasView(QAbstractScrollArea):
    zoom_changed = Signal(float)
    cursor_info = Signal(str)
    tool_hint = Signal(str)
    crop_state = Signal(bool)
    text_requested = Signal(QPointF)

    def __init__(self, doc, opts):
        super().__init__()
        self.doc = doc
        self.opts = opts
        self.zoom = 1.0
        self.tool = "brush"
        self._saved_tool = None
        self._space_held = False
        self.comp = None
        self.override = None
        self.drag = None              # state of the tool interaction in progress
        self.mouse_doc = None
        self.crop_rect = None
        self.clone_src = None
        self.clone_offset = None
        self.ants = 0
        self.pixel_grid = True
        self.text_preview = None      # (QImage, QPointF) while the Text dialog is open
        self.setFrameShape(QAbstractScrollArea.NoFrame)
        self.viewport().setMouseTracking(True)
        self.viewport().setAttribute(Qt.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAcceptDrops(False)
        self.ant_timer = QTimer(self, interval=140, timeout=self._tick_ants)
        doc.changed.connect(self._doc_changed)
        doc.size_changed.connect(self._doc_resized)
        doc.selection_changed.connect(self._selection_changed)
        opts.changed.connect(self.viewport().update)
        self._rebuild()

    # ------------------------------------------------------------ geometry
    def _rebuild(self):
        self.comp = self.doc.composite(override=self.override)
        self._update_bars()
        self.viewport().update()

    def _doc_changed(self, rect):
        if self.drag is None:
            self.override = None
        if rect.isNull() or self.comp is None or self.comp.size() != QSize(self.doc.width, self.doc.height):
            self.comp = self.doc.composite(override=self.override)
        else:
            self.doc.composite(rect, self.override, self.comp)
        self.viewport().update()

    def _doc_resized(self):
        self.crop_rect = None
        self.crop_state.emit(False)
        self._rebuild()
        self.fit()

    def _selection_changed(self):
        if self.doc.selection is not None:
            if not self.ant_timer.isActive():
                self.ant_timer.start()
        else:
            self.ant_timer.stop()
        self.viewport().update()

    def _tick_ants(self):
        self.ants = (self.ants + 1) % 8
        self.viewport().update()

    def content_size(self):
        return self.doc.width * self.zoom, self.doc.height * self.zoom

    def _update_bars(self):
        cw, ch = self.content_size()
        vw, vh = self.viewport().width(), self.viewport().height()
        for bar, c, v in ((self.horizontalScrollBar(), cw, vw), (self.verticalScrollBar(), ch, vh)):
            span = int(c + 2 * PAD - v)
            bar.setRange(0, max(0, span))
            bar.setPageStep(v)
            bar.setSingleStep(max(1, v // 12))

    def origin(self):
        cw, ch = self.content_size()
        vw, vh = self.viewport().width(), self.viewport().height()
        hb, vb = self.horizontalScrollBar(), self.verticalScrollBar()
        x = (vw - cw) / 2 if hb.maximum() == 0 else PAD - hb.value()
        y = (vh - ch) / 2 if vb.maximum() == 0 else PAD - vb.value()
        return QPointF(round(x), round(y))

    def to_doc(self, pos):
        o = self.origin()
        return QPointF((pos.x() - o.x()) / self.zoom, (pos.y() - o.y()) / self.zoom)

    def to_view(self, pt):
        o = self.origin()
        return QPointF(o.x() + pt.x() * self.zoom, o.y() + pt.y() * self.zoom)

    def view_transform(self):
        o = self.origin()
        return QTransform(self.zoom, 0, 0, self.zoom, o.x(), o.y())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._update_bars()

    def scrollContentsBy(self, dx, dy):
        self.viewport().update()

    # ------------------------------------------------------------ zoom
    def set_zoom(self, z, anchor=None):
        z = max(ZOOM_STEPS[0], min(ZOOM_STEPS[-1], z))
        if anchor is None:
            anchor = QPointF(self.viewport().width() / 2, self.viewport().height() / 2)
        docpt = self.to_doc(anchor)
        self.zoom = z
        self._update_bars()
        hb, vb = self.horizontalScrollBar(), self.verticalScrollBar()
        hb.setValue(int(round(PAD + docpt.x() * z - anchor.x())))
        vb.setValue(int(round(PAD + docpt.y() * z - anchor.y())))
        self.viewport().update()
        self.zoom_changed.emit(z)

    def zoom_in(self, anchor=None):
        nxt = next((s for s in ZOOM_STEPS if s > self.zoom * 1.001), ZOOM_STEPS[-1])
        self.set_zoom(nxt, anchor)

    def zoom_out(self, anchor=None):
        prev = next((s for s in reversed(ZOOM_STEPS) if s < self.zoom / 1.001), ZOOM_STEPS[0])
        self.set_zoom(prev, anchor)

    def fit(self, cap=None):
        vw, vh = max(50, self.viewport().width() - 2 * PAD), max(50, self.viewport().height() - 2 * PAD)
        z = min(vw / self.doc.width, vh / self.doc.height)
        if cap:
            z = min(z, cap)
        self.set_zoom(z)
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().maximum() // 2)
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum() // 2)

    def wheelEvent(self, e):
        if e.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
            d = e.angleDelta().y() or e.angleDelta().x()
            f = 1.0015 ** d
            self.set_zoom(self.zoom * f, e.position())
            return
        if e.modifiers() & Qt.ShiftModifier:
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - (e.angleDelta().y() or e.angleDelta().x()))
            return
        super().wheelEvent(e)

    # ------------------------------------------------------------ painting the view
    def paintEvent(self, e):
        t = theme.current
        p = QPainter(self.viewport())
        p.fillRect(self.viewport().rect(), QColor(t["canvas"]))
        o = self.origin()
        cw, ch = self.content_size()
        page = QRectF(o.x(), o.y(), cw, ch)
        # shadow
        p.setPen(Qt.NoPen)
        for k in range(6, 0, -1):
            p.setBrush(QColor(0, 0, 0, int(t["page_shadow"] / (k * 3))))
            p.drawRect(page.adjusted(-k, -k + 2, k, k + 2))
        # transparency checkerboard
        p.setBrush(QBrush(_checker()))
        p.setBrushOrigin(page.topLeft())
        p.drawRect(page)
        # pixels
        vis = page.intersected(QRectF(self.viewport().rect()))
        if not vis.isEmpty():
            src = QRectF((vis.left() - o.x()) / self.zoom, (vis.top() - o.y()) / self.zoom,
                         vis.width() / self.zoom, vis.height() / self.zoom)
            p.setRenderHint(QPainter.SmoothPixmapTransform, self.zoom < 1)
            if self.zoom >= 1:
                # whole source pixels so pixel edges line up exactly
                s = src.toAlignedRect().intersected(self.doc.rect)
                tgt = QRectF(o.x() + s.x() * self.zoom, o.y() + s.y() * self.zoom, s.width() * self.zoom,
                             s.height() * self.zoom)
                p.drawImage(tgt, self.comp, QRectF(s))
            else:
                p.drawImage(vis, self.comp, src)
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        if self.text_preview is not None:
            img, at = self.text_preview
            p.save()
            p.setTransform(self.view_transform())
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.drawImage(at, img)
            p.restore()
        if self.pixel_grid and self.zoom >= 12:
            self._paint_grid(p, vis, o)
        self._paint_overlays(p)
        p.end()

    def _paint_grid(self, p, vis, o):
        p.setPen(QPen(QColor(128, 128, 128, 60), 1))
        x0 = math.floor((vis.left() - o.x()) / self.zoom)
        x1 = math.ceil((vis.right() - o.x()) / self.zoom)
        y0 = math.floor((vis.top() - o.y()) / self.zoom)
        y1 = math.ceil((vis.bottom() - o.y()) / self.zoom)
        for x in range(x0, x1 + 1):
            vx = o.x() + x * self.zoom
            p.drawLine(QPointF(vx, vis.top()), QPointF(vx, vis.bottom()))
        for y in range(y0, y1 + 1):
            vy = o.y() + y * self.zoom
            p.drawLine(QPointF(vis.left(), vy), QPointF(vis.right(), vy))

    def _ants(self, p, path):
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("white"), 1))
        p.drawPath(path)
        pen = QPen(QColor("black"), 1, Qt.CustomDashLine)
        pen.setDashPattern([4, 4])
        pen.setDashOffset(self.ants)
        p.setPen(pen)
        p.drawPath(path)

    def _paint_overlays(self, p):
        tr = self.view_transform()
        d = self.drag or {}
        # selection
        sel = self.doc.selection
        if sel is not None:
            off = d.get("sel_offset")
            path = tr.map(sel.translated(off) if off else sel)
            self._ants(p, path)
        # selection being drawn
        if d.get("kind") == "select" and d.get("path") is not None:
            self._ants(p, tr.map(d["path"]))
        # crop
        if self.crop_rect is not None:
            r = tr.mapRect(QRectF(self.crop_rect))
            outer = QPainterPath()
            outer.addRect(QRectF(self.viewport().rect()))
            inner = QPainterPath()
            inner.addRect(r)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 120))
            p.drawPath(outer.subtracted(inner))
            p.setPen(QPen(QColor("white"), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r)
            p.setPen(QPen(QColor(255, 255, 255, 90), 1))
            for k in (1, 2):
                p.drawLine(QPointF(r.left() + r.width() * k / 3, r.top()), QPointF(r.left() + r.width() * k / 3, r.bottom()))
                p.drawLine(QPointF(r.left(), r.top() + r.height() * k / 3), QPointF(r.right(), r.top() + r.height() * k / 3))
            self._label(p, r.bottomRight() + QPointF(8, 8), f"{self.crop_rect.width()} × {self.crop_rect.height()}")
        # gradient guide
        if d.get("kind") == "gradient":
            a, b = tr.map(d["start"]), tr.map(d["end"])
            p.setPen(QPen(QColor(0, 0, 0, 160), 3, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(a, b)
            p.setPen(QPen(QColor("white"), 1.5, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(a, b)
            for pt in (a, b):
                p.setBrush(QColor("white"))
                p.drawEllipse(pt, 3.5, 3.5)
        # shape size label
        if d.get("kind") in ("shape", "select") and d.get("start") is not None and d.get("end") is not None:
            r = QRectF(d["start"], d["end"]).normalized()
            if r.width() >= 1 or r.height() >= 1:
                self._label(p, tr.map(d["end"]) + QPointF(14, 14), f"{int(r.width())} × {int(r.height())}")
        # clone source
        if self.tool == "clone" and self.clone_src is not None:
            src = self.clone_src
            if self.drag and self.clone_offset is not None and self.mouse_doc is not None:
                src = self.mouse_doc + self.clone_offset
            c = tr.map(src)
            p.setPen(QPen(QColor(0, 0, 0, 180), 2.5))
            p.drawLine(c + QPointF(-7, 0), c + QPointF(7, 0))
            p.drawLine(c + QPointF(0, -7), c + QPointF(0, 7))
            p.setPen(QPen(QColor("white"), 1))
            p.drawLine(c + QPointF(-7, 0), c + QPointF(7, 0))
            p.drawLine(c + QPointF(0, -7), c + QPointF(0, 7))
        # brush outline
        if self.tool in SIZE_TOOLS and self.mouse_doc is not None and self.underMouse():
            r = self.opts.size * self.zoom / 2
            c = tr.map(self.mouse_doc)
            if self.tool == "pencil":
                c = tr.map(QPointF(math.floor(self.mouse_doc.x()) + 0.5, math.floor(self.mouse_doc.y()) + 0.5))
            p.setRenderHint(QPainter.Antialiasing)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(0, 0, 0, 150), 1))
            p.drawEllipse(c, r + 0.5, r + 0.5)
            p.setPen(QPen(QColor(255, 255, 255, 200), 1))
            p.drawEllipse(c, r - 0.5, r - 0.5)
            if r < 6:
                p.setPen(QPen(QColor(0, 0, 0, 160), 1))
                p.drawLine(c + QPointF(-8, 0), c + QPointF(-3, 0))
                p.drawLine(c + QPointF(3, 0), c + QPointF(8, 0))
                p.drawLine(c + QPointF(0, -8), c + QPointF(0, -3))
                p.drawLine(c + QPointF(0, 3), c + QPointF(0, 8))

    def _label(self, p, at, text):
        f = p.font()
        f.setPixelSize(11)
        p.setFont(f)
        r = p.fontMetrics().boundingRect(text).adjusted(-6, -3, 6, 3)
        r.moveTopLeft(at.toPoint())
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(20, 20, 24, 210))
        p.drawRoundedRect(QRectF(r), 4, 4)
        p.setPen(QColor("white"))
        p.drawText(QRectF(r), Qt.AlignCenter, text)

    # ------------------------------------------------------------ tool switching
    def set_tool(self, tool):
        if self.drag is not None:
            self._cancel_drag()
        if tool != "crop" and self.crop_rect is not None:
            self.cancel_crop()
        self.tool = tool
        self._update_cursor()
        self.viewport().update()

    def _update_cursor(self, pressed=False):
        tool = self.tool
        cur = {
            "hand": Qt.ClosedHandCursor if pressed else Qt.OpenHandCursor,
            "move": Qt.SizeAllCursor,
            "text": Qt.IBeamCursor,
            "eyedropper": Qt.CrossCursor,
        }.get(tool, Qt.CrossCursor)
        if tool in SIZE_TOOLS:
            cur = Qt.BlankCursor if self.opts.size * self.zoom >= 6 else Qt.CrossCursor
        self.viewport().setCursor(cur)

    # ------------------------------------------------------------ input
    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Space and not e.isAutoRepeat() and self.drag is None and self.tool != "hand":
            self._space_held = True
            self._saved_tool = self.tool
            self.tool = "hand"
            self._update_cursor()
            return
        if self.crop_rect is not None and k in (Qt.Key_Return, Qt.Key_Enter):
            self.apply_crop()
            return
        if k == Qt.Key_Escape:
            if self.drag is not None:
                self._cancel_drag()
            elif self.crop_rect is not None:
                self.cancel_crop()
            return
        if self.tool == "move" and k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and self.drag is None:
            step = 10 if e.modifiers() & Qt.ShiftModifier else 1
            dx = {Qt.Key_Left: -step, Qt.Key_Right: step}.get(k, 0)
            dy = {Qt.Key_Up: -step, Qt.Key_Down: step}.get(k, 0)
            self.nudge(dx, dy)
            return
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space_held = False
        if e.key() == Qt.Key_Space and not e.isAutoRepeat() and self._saved_tool is not None:
            if self.drag is None:
                self.tool = self._saved_tool
                self._saved_tool = None
                self._update_cursor()
                self.viewport().update()
            return
        super().keyReleaseEvent(e)

    def viewportEvent(self, e):
        et = e.type()
        if et == QEvent.MouseButtonPress:
            self._press(e)
            return True
        if et == QEvent.MouseMove:
            self._move(e)
            return True
        if et == QEvent.MouseButtonRelease:
            self._release(e)
            return True
        if et == QEvent.MouseButtonDblClick:
            if self.tool == "crop" and self.crop_rect is not None:
                self.apply_crop()
            else:
                self._press(e)
            return True
        if et == QEvent.Leave:
            self.mouse_doc = None
            self.viewport().update()
        return super().viewportEvent(e)

    def _press(self, e):
        self.setFocus()
        pos = e.position()
        pt = self.to_doc(pos)
        if self.drag is not None:
            return
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and self.tool == "hand"):
            self.drag = {"kind": "pan", "pos": pos, "h": self.horizontalScrollBar().value(),
                         "v": self.verticalScrollBar().value()}
            self.viewport().setCursor(Qt.ClosedHandCursor)
            return
        if e.button() == Qt.RightButton:
            return
        if e.button() != Qt.LeftButton:
            return
        mods = e.modifiers()
        tool = self.tool
        alt = bool(mods & Qt.AltModifier)
        if tool == "zoom":
            (self.zoom_out if alt else self.zoom_in)(pos)
            return
        if tool == "eyedropper" or (alt and tool in ("brush", "pencil", "fill", "gradient") + SHAPE_TOOLS):
            self._pick(pt, secondary=(tool == "eyedropper" and alt))
            self.drag = {"kind": "pick", "secondary": tool == "eyedropper" and alt}
            return
        if tool == "clone" and alt:
            self.clone_src = pt
            self.clone_offset = None
            self.tool_hint.emit("Clone source set. Paint to copy from it.")
            self.viewport().update()
            return
        layer = self.doc.layer
        if tool in PAINT_TOOLS + ("fill", "gradient") + SHAPE_TOOLS + ("move",) and not layer.visible:
            self.tool_hint.emit("The current layer is hidden. Show it to paint on it.")
            return
        if tool in PAINT_TOOLS:
            if tool == "clone" and self.clone_src is None:
                self.tool_hint.emit("Alt+click to choose where to clone from first.")
                return
            self._begin_stroke(pt, bool(mods & Qt.ShiftModifier))
        elif tool in ("rect_select", "ellipse_select", "lasso"):
            path = QPainterPath(pt) if tool == "lasso" else None
            self.drag = {"kind": "select", "start": pt, "end": pt, "path": path,
                         "mode": self._sel_mode(mods), "points": [pt]}
        elif tool == "wand":
            self._wand(pt, self._sel_mode(mods))
        elif tool == "fill":
            self._fill(pt)
        elif tool == "gradient":
            self.drag = {"kind": "gradient", "start": pt, "end": pt, "base": QImage(self.doc.target)}
        elif tool in SHAPE_TOOLS:
            self.drag = {"kind": "shape", "start": pt, "end": pt, "base": QImage(self.doc.target)}
        elif tool == "move":
            self._begin_move(pt)
        elif tool == "crop":
            self.drag = {"kind": "crop", "start": self._clamp(pt)}
            self.crop_rect = None
        elif tool == "text":
            self.text_requested.emit(pt)

    def _move(self, e):
        pos = e.position()
        pt = self.to_doc(pos)
        self.mouse_doc = pt
        d = self.drag
        if 0 <= pt.x() < self.doc.width and 0 <= pt.y() < self.doc.height:
            c = self.comp.pixelColor(int(pt.x()), int(pt.y()))
            info = f"{int(pt.x())}, {int(pt.y())} px    RGB {c.red()}, {c.green()}, {c.blue()}"
            if c.alpha() < 255:
                info += f"  A {c.alpha()}"
            self.cursor_info.emit(info)
        else:
            self.cursor_info.emit(f"{int(math.floor(pt.x()))}, {int(math.floor(pt.y()))} px")
        if d is None:
            if self.tool in SIZE_TOOLS or self.tool == "clone":
                self.viewport().update()
            return
        kind = d["kind"]
        shift = bool(e.modifiers() & Qt.ShiftModifier)
        if kind == "pan":
            delta = pos - d["pos"]
            self.horizontalScrollBar().setValue(int(d["h"] - delta.x()))
            self.verticalScrollBar().setValue(int(d["v"] - delta.y()))
        elif kind == "pick":
            self._pick(pt, d["secondary"])
        elif kind == "stroke":
            self._stroke_to(pt)
        elif kind == "select":
            d["end"] = pt
            if self.tool == "lasso":
                d["path"].lineTo(pt)
            else:
                d["path"] = self._shape_path(self.tool, d["start"], pt, shift)
            self.viewport().update()
        elif kind == "gradient":
            end = pt
            if shift:
                end = _snap45(d["start"], pt)
            d["end"] = end
            self._preview_gradient()
        elif kind == "shape":
            d["end"] = pt
            d["shift"] = shift
            self._preview_shape()
        elif kind == "move":
            delta = pt - d["start"]
            if shift:
                delta = QPointF(delta.x(), 0) if abs(delta.x()) >= abs(delta.y()) else QPointF(0, delta.y())
            self._preview_move(QPoint(round(delta.x()), round(delta.y())))
        elif kind == "crop":
            a, b = d["start"], self._clamp(pt)
            if shift:
                s = max(abs(b.x() - a.x()), abs(b.y() - a.y()))
                b = QPointF(a.x() + math.copysign(s, b.x() - a.x()), a.y() + math.copysign(s, b.y() - a.y()))
                b = self._clamp(b)
            self.crop_rect = QRectF(a, b).normalized().toAlignedRect().intersected(self.doc.rect)
            self.viewport().update()

    def _release(self, e):
        d = self.drag
        if d is None or (e.button() not in (Qt.LeftButton, Qt.MiddleButton)):
            return
        kind = d["kind"]
        if kind == "pan":
            self.drag = None
            if self._saved_tool is not None and not self._space_down():
                self.tool = self._saved_tool
                self._saved_tool = None
            self._update_cursor()
            return
        self.drag = None
        if kind == "stroke":
            self._commit(d["label"], d["img"])
        elif kind == "select":
            self._finish_select(d)
        elif kind == "gradient":
            if QLineF(d["start"], d["end"]).length() >= 1:
                self._commit("Gradient", self.override[self.doc.active] if self.override else None)
            else:
                self._cancel_preview()
        elif kind == "shape":
            if self.override and QLineF(d["start"], d["end"]).length() >= 1:
                self._commit(self.tool.capitalize() if self.tool != "rect" else "Rectangle",
                             self.override[self.doc.active])
            else:
                self._cancel_preview()
        elif kind == "move":
            self._finish_move(d)
        elif kind == "crop":
            if self.crop_rect is not None and (self.crop_rect.width() < 2 or self.crop_rect.height() < 2):
                self.crop_rect = None
            self.crop_state.emit(self.crop_rect is not None)
            if self.crop_rect is not None:
                self.tool_hint.emit("Press Enter (or double-click) to crop, Esc to cancel.")
            self.viewport().update()

    def _space_down(self):
        return self._space_held

    def _cancel_drag(self):
        d, self.drag = self.drag, None
        if d and d.get("kind") in ("stroke", "gradient", "shape", "move"):
            self._cancel_preview()
        self.viewport().update()

    def _cancel_preview(self):
        self.override = None
        self.comp = self.doc.composite()
        self.viewport().update()

    def _commit(self, label, img):
        if img is None:
            self._cancel_preview()
            return
        self.doc.checkpoint(label)
        self.override = None
        self.doc.set_layer_image(img)

    def _set_preview(self, img, rect=None):
        self.override = {self.doc.active: img}
        self.doc.composite(rect or self.doc.rect, self.override, self.comp)
        self.viewport().update()

    def _clamp(self, pt):
        return QPointF(max(0, min(self.doc.width, round(pt.x()))), max(0, min(self.doc.height, round(pt.y()))))

    def _sel_mode(self, mods):
        shift, alt = bool(mods & Qt.ShiftModifier), bool(mods & Qt.AltModifier)
        if shift and alt:
            return "intersect"
        if shift:
            return "add"
        if alt:
            return "subtract"
        return self.opts.sel_mode

    # ------------------------------------------------------------ colour picking
    def _pick(self, pt, secondary=False):
        x, y = int(pt.x()), int(pt.y())
        if 0 <= x < self.doc.width and 0 <= y < self.doc.height:
            c = self.comp.pixelColor(x, y)
            if c.alpha() == 0:
                return
            c.setAlpha(255)
            self.opts.set_color(c, secondary)

    # ------------------------------------------------------------ brush strokes
    def _begin_stroke(self, pt, line_from_last):
        tool = self.tool
        label = {"brush": "Brush", "pencil": "Pencil", "eraser": "Eraser", "clone": "Clone Stamp"}[tool]
        base = QImage(self.doc.target)
        stroke = new_image(self.doc.width, self.doc.height)
        if tool == "pencil":
            pt = QPointF(math.floor(pt.x()) + 0.5, math.floor(pt.y()) + 0.5)
        self.drag = {"kind": "stroke", "label": label, "base": base, "stroke": stroke, "img": base.copy(),
                     "last": pt, "residue": 0.0}
        if tool == "clone" and self.clone_offset is None:
            self.clone_offset = self.clone_src - pt
        last = getattr(self, "_last_stroke_end", None)
        if line_from_last and last is not None:
            self.drag["last"] = last
            self._stroke_to(pt, first=True)
        else:
            self._dab(pt)
            self._apply_stroke(self._dab_rect(pt))

    def _dab_rect(self, pt):
        r = self.opts.size / 2 + 2
        return QRectF(pt.x() - r, pt.y() - r, 2 * r, 2 * r).toAlignedRect()

    def _dab(self, pt):
        d = self.drag
        o = self.opts
        tool = self.tool
        p = QPainter(d["stroke"])
        if tool == "clone":
            tip = brush_tip(o.size, o.hardness, QColor(0, 0, 0))
            piece = QImage(tip.size(), LAYER_FORMAT)
            piece.fill(Qt.transparent)
            q = QPainter(piece)
            src = pt + self.clone_offset
            q.drawImage(QPointF(-(src.x() - tip.width() / 2), -(src.y() - tip.height() / 2)), d["base"])
            q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            q.drawImage(0, 0, tip)
            q.end()
            p.drawImage(QPointF(pt.x() - tip.width() / 2, pt.y() - tip.height() / 2), piece)
        else:
            if tool != "eraser":
                color = QColor(o.primary)
            elif self.doc.editing_mask:
                color = QColor(o.secondary)
            else:
                color = QColor(0, 0, 0)
            color.setAlpha(255)
            aliased = tool == "pencil"
            tip = brush_tip(max(1, o.size), 1.0 if aliased else o.hardness, color, aliased)
            if aliased:
                p.drawImage(QPoint(int(math.floor(pt.x() - tip.width() / 2 + 0.5)),
                                   int(math.floor(pt.y() - tip.height() / 2 + 0.5))), tip)
            else:
                p.drawImage(QPointF(pt.x() - tip.width() / 2, pt.y() - tip.height() / 2), tip)
        p.end()

    def _stroke_to(self, pt, first=False):
        d = self.drag
        if self.tool == "pencil":
            pt = QPointF(math.floor(pt.x()) + 0.5, math.floor(pt.y()) + 0.5)
        last = d["last"]
        dist = QLineF(last, pt).length()
        spacing = max(0.5, self.opts.size * (0.08 if self.tool != "pencil" else 0.25))
        if self.tool == "pencil":
            spacing = min(spacing, 1.0)
        dirty = self._dab_rect(last).united(self._dab_rect(pt))
        if dist == 0:
            if first:
                self._dab(pt)
            return
        t = d["residue"]
        steps = 0
        while t <= dist:
            q = last + (pt - last) * (t / dist)
            self._dab(q)
            t += spacing
            steps += 1
        d["residue"] = t - dist
        d["last"] = pt
        self._last_stroke_end = pt
        self._apply_stroke(dirty)

    def _apply_stroke(self, rect):
        d = self.drag
        rect = rect.intersected(self.doc.rect)
        if rect.isEmpty():
            return
        self._last_stroke_end = d["last"]
        img = d["img"]
        p = QPainter(img)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawImage(rect.topLeft(), d["base"], rect)
        if self.doc.selection is not None:
            p.setClipPath(self.doc.selection)
        p.setOpacity(self.opts.opacity)
        if self.tool == "eraser" and not self.doc.editing_mask:
            p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
        elif self.doc.target_locked:
            p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
        else:
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.drawImage(rect.topLeft(), d["stroke"], rect)
        p.end()
        d.setdefault("bounds", rect)
        d["bounds"] = d["bounds"].united(rect)
        self._set_preview(img, rect)

    # ------------------------------------------------------------ fill
    def _fill(self, pt):
        x, y = int(pt.x()), int(pt.y())
        if not (0 <= x < self.doc.width and 0 <= y < self.doc.height):
            return
        src = self.doc.composite() if self.opts.sample_merged else self.doc.target
        arr = ops.to_array(src)
        mask = ops.flood_mask(arr, x, y, self.opts.tolerance, self.opts.contiguous)
        h, w = mask.shape
        fill = arr.copy()
        c = self.opts.primary
        fill[...] = (c.red(), c.green(), c.blue(), 0)
        fill[..., 3] = mask.astype("uint8") * 255
        fimg = ops.to_qimage(fill)
        out = QImage(self.doc.target).copy()
        p = QPainter(out)
        if self.doc.selection is not None:
            p.setClipPath(self.doc.selection)
        p.setOpacity(self.opts.opacity)
        if self.doc.target_locked:
            p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
        p.drawImage(0, 0, fimg)
        p.end()
        self._commit("Paint Bucket", out)

    # ------------------------------------------------------------ gradient
    def _preview_gradient(self):
        d = self.drag
        a, b = d["start"], d["end"]
        o = self.opts
        c1 = QColor(o.primary)
        c2 = QColor(o.secondary)
        if o.gradient_transparent:
            c2 = QColor(o.primary)
            c2.setAlpha(0)
        kind = o.gradient
        if kind == "radial":
            g = QRadialGradient(a, max(1.0, QLineF(a, b).length()))
        elif kind == "conical":
            g = QConicalGradient(a, QLineF(a, b).angle())
        elif kind == "reflected":
            g = QLinearGradient(a - (b - a), b)
        else:
            g = QLinearGradient(a, b)
        if kind == "reflected":
            g.setColorAt(0, c2)
            g.setColorAt(0.5, c1)
            g.setColorAt(1, c2)
        else:
            g.setColorAt(0, c1)
            g.setColorAt(1, c2)
        out = d["base"].copy()
        p = QPainter(out)
        if self.doc.selection is not None:
            p.setClipPath(self.doc.selection)
        p.setOpacity(o.opacity)
        if self.doc.target_locked:
            p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
        p.fillRect(self.doc.rect, QBrush(g))
        p.end()
        self._set_preview(out)

    # ------------------------------------------------------------ shapes
    def _shape_path(self, tool, a, b, constrain=False):
        if constrain and tool in ("rect", "ellipse", "rect_select", "ellipse_select"):
            s = max(abs(b.x() - a.x()), abs(b.y() - a.y()))
            b = QPointF(a.x() + math.copysign(s, b.x() - a.x() or 1), a.y() + math.copysign(s, b.y() - a.y() or 1))
        path = QPainterPath()
        r = QRectF(a, b).normalized()
        if tool in ("rect", "rect_select"):
            if tool == "rect_select":
                r = QRectF(r.toRect())   # whole pixels
            path.addRect(r)
        elif tool in ("ellipse", "ellipse_select"):
            path.addEllipse(r)
        return path

    def _preview_shape(self):
        d = self.drag
        o = self.opts
        a, b = d["start"], d["end"]
        shift = d.get("shift", False)
        tool = self.tool
        out = d["base"].copy()
        p = QPainter(out)
        p.setRenderHint(QPainter.Antialiasing, o.antialias)
        if self.doc.selection is not None:
            p.setClipPath(self.doc.selection)
        p.setOpacity(o.opacity)
        if self.doc.target_locked:
            p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
        stroke_col = o.primary if o.shape_mode == "stroke" else o.secondary
        pen = QPen(stroke_col, o.line_width, Qt.SolidLine, Qt.RoundCap, Qt.MiterJoin)
        if tool in ("line", "arrow"):
            if shift:
                b = _snap45(a, b)
            p.setPen(QPen(o.primary, o.line_width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            if tool == "arrow" and QLineF(a, b).length() > 0:
                ln = QLineF(a, b)
                head = max(8.0, o.line_width * 3.5)
                ang = math.radians(ln.angle())
                back = QPointF(b.x() - math.cos(ang) * head * 0.8, b.y() + math.sin(ang) * head * 0.8)
                p.drawLine(a, back)
                left = QPointF(b.x() - head * math.cos(ang - 0.45), b.y() + head * math.sin(ang - 0.45))
                right = QPointF(b.x() - head * math.cos(ang + 0.45), b.y() + head * math.sin(ang + 0.45))
                p.setPen(Qt.NoPen)
                p.setBrush(o.primary)
                p.drawPolygon(QPolygonF([b, left, right]))
            else:
                p.drawLine(a, b)
        else:
            path = self._shape_path(tool, a, b, shift)
            if o.shape_mode in ("fill", "both"):
                p.fillPath(path, o.primary)
            if o.shape_mode in ("stroke", "both"):
                p.strokePath(path, pen)
        p.end()
        self._set_preview(out)

    # ------------------------------------------------------------ selection tools
    def _finish_select(self, d):
        mode = d["mode"]
        tool = self.tool
        if tool == "lasso":
            path = d["path"]
            path.closeSubpath()
            if path.boundingRect().width() < 2 and path.boundingRect().height() < 2:
                path = None
        else:
            r = QRectF(d["start"], d["end"]).normalized()
            path = d["path"] if (r.width() >= 1 and r.height() >= 1) else None
        if path is None:
            if mode == "new":
                self.doc.deselect()
            self.viewport().update()
            return
        self.doc.combine_selection(path, mode, {"rect_select": "Rectangular Marquee", "ellipse_select": "Elliptical Marquee",
                                                "lasso": "Lasso"}[tool])
        self.viewport().update()

    def _wand(self, pt, mode):
        x, y = int(pt.x()), int(pt.y())
        if not (0 <= x < self.doc.width and 0 <= y < self.doc.height):
            if mode == "new":
                self.doc.deselect()
            return
        src = self.doc.composite() if self.opts.sample_merged else self.doc.target
        mask = ops.flood_mask(ops.to_array(src), x, y, self.opts.tolerance, self.opts.contiguous)
        self.viewport().setCursor(Qt.WaitCursor)
        try:
            path = mask_to_path(mask)
        finally:
            self._update_cursor()
        self.doc.combine_selection(path, mode, "Magic Wand")

    # ------------------------------------------------------------ move
    def _begin_move(self, pt):
        layer = self.doc.layer
        base = QImage(self.doc.target)
        sel = self.doc.selection
        if sel is not None:
            piece = new_image(self.doc.width, self.doc.height)
            p = QPainter(piece)
            p.setClipPath(sel)
            p.drawImage(0, 0, base)
            p.end()
            hole = base.copy()
            p = QPainter(hole)
            p.setClipPath(sel)
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.fillRect(self.doc.rect, Qt.transparent)
            p.end()
        elif layer.editing_mask:
            piece, hole = base, new_mask(self.doc.width, self.doc.height)
        else:
            piece, hole = base, new_image(self.doc.width, self.doc.height)
        # moving all of a layer's pixels takes its mask along (Photoshop's linked mask)
        carry = layer.mask if (sel is None and not layer.editing_mask) else None
        self.drag = {"kind": "move", "start": pt, "piece": piece, "hole": hole, "delta": QPoint(0, 0),
                     "mask": carry}

    def _preview_move(self, delta):
        d = self.drag
        d["delta"] = delta
        out = d["hole"].copy()
        p = QPainter(out)
        p.drawImage(delta, d["piece"])
        p.end()
        if self.doc.selection is not None:
            d["sel_offset"] = QPointF(delta)
        if d.get("mask") is not None:
            m = new_mask(self.doc.width, self.doc.height)
            p = QPainter(m)
            p.drawImage(delta, d["mask"])
            p.end()
            d["moved_mask"] = m
            self.override = {self.doc.active: (out, m)}
            self.doc.composite(self.doc.rect, self.override, self.comp)
            self.viewport().update()
        else:
            self._set_preview(out)

    def _finish_move(self, d):
        delta = d["delta"]
        if delta.isNull():
            self._cancel_preview()
            return
        ov = self.override[self.doc.active]
        if isinstance(ov, tuple):
            self.doc.checkpoint("Move")
            self.override = None
            self.doc.layer.mask = d["moved_mask"]
            self.doc.set_layer_image(ov[0])
        else:
            self._commit("Move", ov)
        if self.doc.selection is not None:
            self.doc.set_selection(self.doc.selection.translated(QPointF(delta)), record=False)

    def nudge(self, dx, dy):
        if not self.doc.layer.visible:
            return
        self._begin_move(QPointF(0, 0))
        d = self.drag
        self._preview_move(QPoint(dx, dy))
        self.drag = None
        self._finish_move(d)

    # ------------------------------------------------------------ crop
    def apply_crop(self):
        r = self.crop_rect
        self.crop_rect = None
        self.crop_state.emit(False)
        if r is not None and r.width() > 0 and r.height() > 0 and r != self.doc.rect:
            self.doc.crop(r)
        self.viewport().update()

    def cancel_crop(self):
        self.crop_rect = None
        self.crop_state.emit(False)
        self.viewport().update()


def _snap45(a, b):
    ln = QLineF(a, b)
    ang = round(ln.angle() / 45) * 45
    ln.setAngle(ang)
    return ln.p2()


_checker_pm = {}


def _checker():
    t = theme.current["name"]
    pm = _checker_pm.get(t)
    if pm is None:
        s = 8
        pm = QPixmap(2 * s, 2 * s)
        light, dark = ("#ffffff", "#e6e6e6") if t == "light" else ("#5a5a5f", "#4a4a4f")
        pm.fill(QColor(light))
        p = QPainter(pm)
        p.fillRect(0, 0, s, s, QColor(dark))
        p.fillRect(s, s, s, s, QColor(dark))
        p.end()
        _checker_pm[t] = pm
    return pm
