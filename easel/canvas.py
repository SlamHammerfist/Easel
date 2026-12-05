"""The canvas: shows a document zoomed and scrolled, and runs the painting / selection tools."""
import math
import random
import time

import numpy as np

from PySide6.QtCore import QEvent, QLineF, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal, QObject
from PySide6.QtGui import (
    QBrush, QColor, QCursor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
    QRadialGradient, QConicalGradient, QGuiApplication, QTransform, QPainterPathStroker, QInputDevice,
    QTabletEvent,
)
from PySide6.QtWidgets import QAbstractScrollArea, QWidget

from .retouch import LABELS as RETOUCH_LABELS, RETOUCH_TOOLS, STRENGTH_TOOLS, RetouchStroke
from .heal import spot_heal
from .selecttools import QuickSelect
from . import shapes as shapelib
from . import paths as pathlib
from . import brushes
from . import warp as warplib
from . import gradients as gradlib
from . import patterns as patlib
from .brushes import brush_tip
from . import imageops as ops
from . import text as textlib
from . import theme
from .textedit import TextEditor
from .document import mask_to_path, new_image, new_mask, path_to_mask, rect_path
from .imageops import LAYER_FORMAT

PAINT_TOOLS = ("brush", "pencil", "eraser", "clone", "heal") + RETOUCH_TOOLS
SIZE_TOOLS = PAINT_TOOLS + ("quick_select",)
SHAPE_TOOLS = ("rect", "round_rect", "ellipse", "polygon", "star", "line", "arrow", "custom")
SELECT_TOOLS = ("rect_select", "ellipse_select", "lasso", "wand", "object_select")
PATH_TOOLS = ("pen", "path_select", "direct_select")
SYM_TOOLS = ("brush", "pencil", "eraser")        # tools that can paint with symmetry
SYM_MODES = ("off", "vertical", "horizontal", "both", "radial")
NO_LAYER_HINT = "No layer is selected. Click a layer in the Layers panel to work on it."
PATH_DRAGS = ("pen_handle", "pen_convert", "path_handle", "path_move", "path_marquee")
ZOOM_STEPS = [0.02, 0.03, 0.05, 0.0833, 0.125, 0.1667, 0.25, 0.333, 0.5, 0.667, 1, 1.5, 2, 3, 4, 5, 6, 8, 12,
              16, 24, 32, 48, 64]
PAD = 48
RULER = 20                    # ruler thickness (px)
SNAP_PX = 8                   # how close (in screen pixels) something has to come to snap
GUIDE_COLOR = QColor(0, 190, 255)
SNAP_COLOR = QColor(255, 40, 200)
PATH_COLOR = QColor(30, 110, 255)
RULER_STEPS = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000, 20000, 25000, 50000,
               100000]


class ViewPrefs(QObject):
    """View settings shared by every open document: rulers, guides and snapping."""
    changed = Signal()

    def __init__(self, **kw):
        super().__init__()
        self.rulers = False
        self.guides = True             # show guides
        self.lock_guides = False
        self.snap = True
        self.snap_guides = True
        self.snap_canvas = True        # the canvas edges and centre
        self.snap_layers = True        # the edges and centres of other layers' content
        self.set(**kw)

    def set(self, **kw):
        changed = False
        for k, v in kw.items():
            if not hasattr(self, k):
                raise AttributeError(k)
            if getattr(self, k) != v:
                setattr(self, k, v)
                changed = True
        if changed:
            self.changed.emit()


def _nearest(v, targets, thr):
    best = None
    for t in targets:
        if abs(t - v) <= thr and (best is None or abs(t - v) < abs(best - v)):
            best = t
    return best


def _fmt(v):
    return str(int(v)) if float(v).is_integer() else f"{v:.1f}"


class Ruler(QWidget):
    """A ruler along the top ("h") or left ("v") of the canvas, in image pixels; None is the corner square.
    Dragging from a ruler onto the image adds a guide."""

    def __init__(self, view, orient):
        super().__init__(view)
        self.view, self.orient = view, orient
        self._dragging = False
        if orient is not None:
            self.setCursor(Qt.SplitVCursor if orient == "h" else Qt.SplitHCursor)
            self.setToolTip("Drag onto the image to add a guide")
        self.hide()

    def paintEvent(self, e):
        t = theme.current
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(t["panel"]))
        p.setPen(QColor(t["border"]))
        w, h = self.width(), self.height()
        if self.orient is None:
            p.drawLine(w - 1, 0, w - 1, h)
            p.drawLine(0, h - 1, w, h - 1)
            return
        horiz = self.orient == "h"
        if horiz:
            p.drawLine(0, h - 1, w, h - 1)
        else:
            p.drawLine(w - 1, 0, w - 1, h)
        v = self.view
        o, z = v.origin(), v.zoom
        off = o.x() if horiz else o.y()
        length = w if horiz else h
        step = next((s for s in RULER_STEPS if s * z >= 50), RULER_STEPS[-1])
        sub = next((n for n in (10, 5, 2) if step % n == 0 and step * z / n >= 6), 1)
        minor = step / sub
        k0 = math.floor((0 - off) / z / minor)
        k1 = math.ceil((length - off) / z / minor)
        f = p.font()
        f.setPixelSize(9)
        p.setFont(f)
        p.setPen(QColor(t["muted"]))
        for k in range(k0, k1 + 1):
            val = k * minor
            at = round(off + val * z) + 0.5
            if k % sub == 0:
                ln = RULER - 1
            elif sub % 2 == 0 and k % (sub // 2) == 0:
                ln = RULER * 0.45
            else:
                ln = RULER * 0.25
            if horiz:
                p.drawLine(QPointF(at, RULER - ln), QPointF(at, RULER))
                if k % sub == 0:
                    p.drawText(QPointF(at + 3, 9), _fmt(val))
            else:
                p.drawLine(QPointF(RULER - ln, at), QPointF(RULER, at))
                if k % sub == 0:
                    p.save()
                    p.translate(9, at + 3)
                    p.rotate(-90)
                    p.drawText(QPointF(-p.fontMetrics().horizontalAdvance(_fmt(val)) - 3, 0), _fmt(val))
                    p.restore()
        m = v.mouse_doc
        if m is not None:
            at = round(off + (m.x() if horiz else m.y()) * z) + 0.5
            p.setPen(QPen(QColor(t["accent"]), 1))
            if horiz:
                p.drawLine(QPointF(at, 0), QPointF(at, RULER))
            else:
                p.drawLine(QPointF(0, at), QPointF(RULER, at))

    def _vpos(self, e):
        return QPointF(self.view.viewport().mapFromGlobal(e.globalPosition().toPoint()))

    def mousePressEvent(self, e):
        if self.orient is not None and e.button() == Qt.LeftButton:
            self._dragging = self.view.begin_guide_drag(self.orient)

    def mouseMoveEvent(self, e):
        if self._dragging:
            self.view.guide_drag_to(self._vpos(e))

    def mouseReleaseEvent(self, e):
        if self._dragging and e.button() == Qt.LeftButton:
            self._dragging = False
            self.view.end_guide_drag(self._vpos(e))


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
        self.object_mode = "rect"       # Object Selection: drag a "rect" or a "lasso" round the object
        self.sel_mode = "new"
        self.shape_mode = "stroke"      # stroke | fill | both
        self.line_width = 4
        self.gradient = "linear"        # linear | radial | conical | reflected
        self.gradient_transparent = False   # (before 0.33: now the Foreground to Transparent preset)
        self.gradient_def = gradlib.builtin(gradlib.DEFAULT)    # the Gradient tool's gradient (see gradients.py)
        self.gradient_reverse = False
        self.fill_source = "fg"         # Paint Bucket: "fg" (the foreground colour) or "pattern"
        self.fill_pattern = {"pattern": "Checkerboard", "image": None}   # (see patterns.py; shapes use fg / bg)
        self.antialias = True
        self.show_controls = False      # Move tool: box with transform handles around the content
        self.keep_aspect = False        # Free Transform: width and height scale together (Shift flips it)
        self.text_family = ""           # new text ("" = the system font)
        self.text_size = 48
        self.text_bold = False
        self.text_italic = False
        self.text_align = "left"
        self.text_aa = True
        self.strength = 0.5             # retouch brushes (blur, sharpen, smudge, dodge, burn, sponge)
        self.tone = "midtones"          # dodge / burn: shadows | midtones | highlights
        self.sponge = "desaturate"      # sponge: desaturate | saturate
        self.corner_radius = 20          # rounded rectangle
        self.sides = 6                   # polygon
        self.star_points = 5
        self.star_inner = 0.5            # star: inner radius as a share of the outer one
        self.custom_shape = "heart"
        self.bg_sampling = "continuous"  # background eraser: continuous | once
        self.bg_limits = "contiguous"    # background eraser: contiguous | discontiguous
        self.bg_tolerance = 50
        self.protect_fg = False          # background eraser: never erase the foreground colour
        self.pen_auto = True             # Pen: click a curve to add a point, click a point to delete it
        self.symmetry = "off"            # Brush, Pencil, Eraser: off | vertical | horizontal | both | radial
        self.sym_count = 6               # radial symmetry: how many times round
        self.sym_mirror = False          # radial symmetry: each copy mirrored too (a kaleidoscope)
        for k, v in brushes.DEFAULTS.items():   # brush shape and pen pressure (see brushes.py)
            setattr(self, k, v)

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


class CanvasView(QAbstractScrollArea):
    zoom_changed = Signal(float)
    brush_size_wheeled = Signal()    # Alt + wheel changed the brush size
    cursor_info = Signal(str)
    tool_hint = Signal(str)
    crop_state = Signal(bool)
    transform_state = Signal(bool)    # free transform started / ended
    warp_changed = Signal()           # warp switched on or off, or its shape changed by hand
    text_state = Signal(bool)         # typing on the canvas started / ended

    def __init__(self, doc, opts, prefs=None):
        super().__init__()
        self.doc = doc
        self.opts = opts
        self._pressure = 1.0          # pen pressure of the input being handled (1 for a mouse)
        self._tablet_pressure = 1.0   # from the latest tablet event
        self._tablet_time = -1.0
        self.prefs = prefs or ViewPrefs()
        self._snap_hits = []          # [("h", y) | ("v", x)]: what the drag in progress snapped to
        self._bounds_cache = {}       # image cacheKey -> its content's bounds (for snapping to layers)
        self.zoom = 1.0
        self.tool = "brush"
        self._saved_tool = None
        self._space_held = False
        self.comp = None
        self.override = None
        self.drag = None              # state of the tool interaction in progress
        self.mouse_doc = None
        self.crop_rect = None
        self.poly = None              # polygonal lasso in progress: {"points": [...], "mode": ...}
        self.clone_src = None
        self.clone_offset = None
        self.ants = 0
        self.pixel_grid = True
        self.text_edit = None         # TextEditor while typing on the canvas (see begin_text)
        self._text_internal = False
        self._caret_on = True
        self.caret_timer = QTimer(self, interval=530, timeout=self._blink)
        self.xform = None             # free transform in progress (see begin_transform)
        self.pen_sub = None           # Pen: index (in the active path) of the open shape being drawn
        self.path_sel = set()         # {(subpath, node)}: selected anchor points of the active path
        self._xform_internal = False
        self._controls_cache = None   # (key, doc rect) of the Move tool's transform controls
        self.setFrameShape(QAbstractScrollArea.NoFrame)
        self.viewport().setMouseTracking(True)
        self.viewport().setAttribute(Qt.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAcceptDrops(False)
        self.ant_timer = QTimer(self, interval=140, timeout=self._tick_ants)
        doc.changed.connect(self._doc_changed)
        doc.size_changed.connect(self._doc_resized)
        doc.layers_changed.connect(self._layers_changed)
        doc.selection_changed.connect(self._selection_changed)
        opts.changed.connect(self.viewport().update)
        opts.changed.connect(self._brush_cursor_changed)
        opts.colors_changed.connect(self._text_color_from_palette)
        doc.guides_changed.connect(self.viewport().update)
        doc.paths_changed.connect(self._paths_changed)
        self.ruler_h, self.ruler_v, self.ruler_corner = Ruler(self, "h"), Ruler(self, "v"), Ruler(self, None)
        self.prefs.changed.connect(self._prefs_changed)
        self._rebuild()
        self._prefs_changed()

    # ------------------------------------------------------------ geometry
    def _rebuild(self):
        self.comp = self.doc.composite(override=self.override)
        self._update_bars()
        self.viewport().update()

    def _layers_changed(self):
        self._controls_cache = None
        ed = self.text_edit
        if ed is not None and not self._text_internal and ed.index is not None and (
                ed.index >= len(self.doc.layers) or self.doc.layers[ed.index].text is None):
            self.cancel_text()
        x = self.xform
        if x is not None and not self._xform_internal and x.get("kind") != "path" and (
                x["layer"] >= len(self.doc.layers) or self.doc.active != x["layer"]
                or self.doc.editing_mask != x["editing_mask"]):
            self.cancel_transform("Free Transform was cancelled because the layer changed.")

    def _doc_changed(self, rect):
        self._controls_cache = None
        if self.text_edit is not None and not self._text_internal:
            self.cancel_text("Typing was finished because the image changed.")
        if self.xform is not None and not self._xform_internal:
            # the document changed underneath (undo, history, another command): the preview is stale
            self.cancel_transform("Free Transform was cancelled because the image changed.")
        if self.drag is None and self.xform is None:
            self.override = None
        if rect.isNull() or self.comp is None or self.comp.size() != QSize(self.doc.width, self.doc.height):
            self.comp = self.doc.composite(override=self.override)
        else:
            self.doc.composite(rect, self.override, self.comp)
        self.viewport().update()

    def _doc_resized(self):
        if self.xform is not None and not self._xform_internal:
            self.cancel_transform()
        self.crop_rect = None
        self.crop_state.emit(False)
        self._rebuild()
        self.fit()

    def _selection_changed(self):
        self._controls_cache = None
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
        self._place_rulers()

    # ------------------------------------------------------------ rulers
    def _prefs_changed(self):
        m = RULER if self.prefs.rulers else 0
        if self.viewportMargins().left() != m:
            self.setViewportMargins(m, m, 0, 0)
            self._update_bars()
        self._place_rulers()
        self.viewport().update()

    def _place_rulers(self):
        on = self.prefs.rulers
        for r in (self.ruler_h, self.ruler_v, self.ruler_corner):
            r.setVisible(on)
        if not on:
            return
        g = self.viewport().geometry()
        self.ruler_h.setGeometry(g.x(), g.y() - RULER, g.width(), RULER)
        self.ruler_v.setGeometry(g.x() - RULER, g.y(), RULER, g.height())
        self.ruler_corner.setGeometry(g.x() - RULER, g.y() - RULER, RULER, RULER)

    def _update_rulers(self):
        if self.prefs.rulers:
            self.ruler_h.update()
            self.ruler_v.update()

    # ------------------------------------------------------------ guides
    def _guide_hit(self, pos):
        """Index of the guide under a view position (for dragging it with the Move tool), or None."""
        if not self.prefs.guides or self.prefs.lock_guides:
            return None
        best, bd = None, 4.5
        for i, (o, v) in enumerate(self.doc.guides):
            vp = self.to_view(QPointF(v, v))
            dist = abs(pos.x() - vp.x()) if o == "v" else abs(pos.y() - vp.y())
            if dist < bd:
                best, bd = i, dist
        return best

    def begin_guide_drag(self, orient, index=None):
        """Start dragging a new guide out of a ruler (index None) or an existing guide."""
        if self.drag is not None:
            return False
        if not self.prefs.guides:
            self.prefs.set(guides=True)
        pos = self.doc.guides[index][1] if index is not None else None
        self.drag = {"kind": "guide", "orient": orient, "index": index, "pos": pos, "inside": index is not None}
        return True

    def guide_drag_to(self, pos):
        d = self.drag
        if d is None or d["kind"] != "guide":
            return
        pt = self.to_doc(pos)
        horiz = d["orient"] == "h"
        v = float(round(pt.y() if horiz else pt.x()))
        self._snap_hits = []
        if self.prefs.snap:
            xs, ys = self._snap_targets(guides=False)
            t = _nearest(v, ys if horiz else xs, SNAP_PX / self.zoom)
            if t is not None:
                v = float(t)
                self._snap_hits = [(d["orient"], v)]
        d["pos"] = v
        d["inside"] = QRectF(self.viewport().rect()).contains(pos)
        self.mouse_doc = pt
        self.viewport().update()
        self._update_rulers()

    def end_guide_drag(self, pos):
        d = self.drag
        if d is None or d["kind"] != "guide":
            return
        self.guide_drag_to(pos)
        self.drag = None
        self._snap_hits = []
        if d["inside"]:
            if d["index"] is None:
                self.doc.add_guide(d["orient"], d["pos"])
            else:
                self.doc.move_guide(d["index"], d["pos"])
        elif d["index"] is not None:
            self.doc.delete_guide(d["index"])       # dragged off the image (back onto a ruler)
        self._update_cursor()
        self.viewport().update()

    def _paint_guides(self, p):
        d = self.drag or {}
        vw, vh = self.viewport().width(), self.viewport().height()
        dragging = d.get("kind") == "guide"
        moving = d.get("index") if dragging else None

        def line(o, v, pen):
            p.setPen(pen)
            vp = self.to_view(QPointF(v, v))
            if o == "v":
                x = math.floor(vp.x()) + 0.5
                p.drawLine(QPointF(x, 0), QPointF(x, vh))
            else:
                y = math.floor(vp.y()) + 0.5
                p.drawLine(QPointF(0, y), QPointF(vw, y))
        if self.prefs.guides:
            pen = QPen(GUIDE_COLOR, 1)
            for i, (o, v) in enumerate(self.doc.guides):
                if i != moving:
                    line(o, v, pen)
        if dragging and d.get("pos") is not None and d.get("inside"):
            line(d["orient"], d["pos"], QPen(GUIDE_COLOR, 1))
        if self.drag is not None and self._snap_hits:
            pen = QPen(SNAP_COLOR, 1, Qt.DashLine)
            for o, v in self._snap_hits:
                line(o, v, pen)
        if dragging and d.get("pos") is not None and d.get("inside") and self.mouse_doc is not None:
            self._label(p, self.to_view(self.mouse_doc) + QPointF(14, 14),
                        f"{'Y' if d['orient'] == 'h' else 'X'} {_fmt(d['pos'])} px")

    # ------------------------------------------------------------ snapping
    def _layer_bounds(self, i):
        img = self.doc.layers[i].image
        key = img.cacheKey()
        if key not in self._bounds_cache:
            if len(self._bounds_cache) > 64:
                self._bounds_cache.clear()
            b = ops.bbox(ops.to_array(img)[..., 3] > 0)
            self._bounds_cache[key] = QRectF(QRect(*b)) if b is not None else None
        return self._bounds_cache[key]

    def _snap_targets(self, exclude=(), guides=True):
        """x and y positions things snap to: guides, the canvas edges and centre, other layers' edges and
        centres (as each option allows)."""
        p, doc = self.prefs, self.doc
        xs, ys = [], []
        if guides and p.guides and p.snap_guides:
            for o, v in doc.guides:
                (xs if o == "v" else ys).append(v)
        if p.snap_canvas:
            xs += [0, doc.width / 2, doc.width]
            ys += [0, doc.height / 2, doc.height]
        if p.snap_layers:
            for i, l in enumerate(doc.layers):
                if i in exclude or l.is_group or l.adjust is not None or not doc.shown(i):
                    continue
                r = self._layer_bounds(i)
                if r is not None:
                    xs += [r.left(), r.center().x(), r.right()]
                    ys += [r.top(), r.center().y(), r.bottom()]
        return xs, ys

    def snap_point(self, pt, exclude=()):
        """pt pulled onto a guide / edge / centre within reach (when snapping is on)."""
        self._snap_hits = []
        if not self.prefs.snap:
            return pt
        xs, ys = self._snap_targets(exclude)
        thr = SNAP_PX / self.zoom
        x, y = pt.x(), pt.y()
        tx, ty = _nearest(x, xs, thr), _nearest(y, ys, thr)
        if tx is not None:
            x = tx
            self._snap_hits.append(("v", tx))
        if ty is not None:
            y = ty
            self._snap_hits.append(("h", ty))
        return QPointF(x, y)

    def snap_box(self, rect, exclude=(), axes="xy"):
        """How far to shift a box being moved so its nearest edge or centre lands on something."""
        self._snap_hits = []
        if not self.prefs.snap or rect is None or rect.isEmpty():
            return QPointF()
        xs, ys = self._snap_targets(exclude)
        thr = SNAP_PX / self.zoom
        shift = [0.0, 0.0]
        for ax, cands, targets, o in ((0, (rect.left(), rect.center().x(), rect.right()), xs, "v"),
                                      (1, (rect.top(), rect.center().y(), rect.bottom()), ys, "h")):
            if "xy"[ax] not in axes:
                continue
            best = None
            for c in cands:
                t = _nearest(c, targets, thr)
                if t is not None and (best is None or abs(t - c) < abs(best[0] - best[1])):
                    best = (t, c)
            if best is not None:
                shift[ax] = best[0] - best[1]
                self._snap_hits.append((o, best[0]))
        return QPointF(*shift)

    def _move_box(self, d):
        """The bounds of what a Move tool drag is moving (None: nothing to snap)."""
        if "box" not in d:
            doc = self.doc
            if "group" in d:
                box = None
                for j in d["group"]:
                    r = self._layer_bounds(j)
                    if r is not None:
                        box = r if box is None else box.united(r)
            elif doc.selection is not None:
                box = QRectF(doc.selection_bounds())
            elif doc.editing_mask:
                box = None
            else:
                box = self._layer_bounds(doc.active)
            d["box"] = box
        return d["box"]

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
        self._brush_cursor_changed()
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
        if e.modifiers() & Qt.AltModifier and not e.modifiers() & Qt.ControlModifier and self.tool in SIZE_TOOLS:
            # Alt + wheel sizes the brush (Windows turns Alt + wheel sideways, so take either direction)
            d = e.angleDelta().y() or e.angleDelta().x()
            self._size_wheel = getattr(self, "_size_wheel", 0) + d
            notches = int(self._size_wheel / 120) if abs(self._size_wheel) >= 120 else 0
            if notches == 0 and abs(d) >= 120:
                notches = 1 if d > 0 else -1
            if notches:
                self._size_wheel -= notches * 120
                s = self.opts.size
                new = int(round(s * 1.1 ** notches))
                if new == s:
                    new = s + (1 if notches > 0 else -1)
                new = max(1, min(2000, new))
                if new != s:
                    self.opts.set(size=new)
                    self.brush_size_wheeled.emit()
            e.accept()
            return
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
            z = self.zoom
            if z < 1:
                # zoomed out: a properly downscaled copy (averages pixels instead of skipping them), made
                # once per change of the image or zoom
                img = self._scaled_comp(z)
                dpr = img.devicePixelRatio()
                p.drawImage(vis, img, QRectF((vis.left() - o.x()) * dpr, (vis.top() - o.y()) * dpr,
                                             vis.width() * dpr, vis.height() * dpr))
            elif z < 3 and abs(z - round(z)) > 1e-6:
                # in-between zooms (105%, 150%…): nearest-pixel would make some pixels wider than others
                p.setRenderHint(QPainter.SmoothPixmapTransform, True)
                p.drawImage(vis, self.comp, src)
            else:
                # exact multiples and close-ups: crisp, whole source pixels so pixel edges line up exactly
                s = src.toAlignedRect().intersected(self.doc.rect)
                tgt = QRectF(o.x() + s.x() * z, o.y() + s.y() * z, s.width() * z, s.height() * z)
                p.drawImage(tgt, self.comp, QRectF(s))
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        ed = self.text_edit
        if ed is not None and ed.index is None and ed.text:
            p.save()
            p.setTransform(ed.info["matrix"] * self.view_transform())
            textlib.draw(p, ed.info)
            p.restore()
        if self.pixel_grid and self.zoom >= 12:
            self._paint_grid(p, vis, o)
        self._paint_guides(p)
        self._paint_paths(p)
        self._paint_overlays(p)
        p.end()
        self._update_rulers()

    def _scaled_comp(self, z):
        """The composite smoothly scaled to the zoom (at the screen's pixel density), cached."""
        dpr = self.viewport().devicePixelRatioF()
        key = (self.comp.cacheKey(), round(z, 6), dpr)
        cached = getattr(self, "_scaled_cache", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        w = max(1, round(self.doc.width * z * dpr))
        h = max(1, round(self.doc.height * z * dpr))
        img = self.comp.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        img.setDevicePixelRatio(dpr)
        self._scaled_cache = (key, img)
        return img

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
            if self.xform is not None and self.xform["sel"] is not None:
                if self.xform.get("warp") is not None:
                    sel = self.xform["warp"].get("sel_preview") or sel
                else:
                    m = self.transform_matrix()
                    sel = m.map(sel) if m is not None else sel
            path = tr.map(sel.translated(off) if off else sel)
            self._ants(p, path)
        if self.text_edit is not None:
            self._paint_text_edit(p)
        if self.xform is not None:
            self._paint_transform_box(p)
        else:
            q = self._controls_quad()
            if q is not None:
                self._paint_box(p, q, centre=False)
        # selection being drawn
        if d.get("kind") == "select" and d.get("path") is not None:
            self._ants(p, tr.map(d["path"]))
        if self.poly is not None:
            self._paint_poly(p, tr)
        if d.get("kind") == "quick" and d.get("overlay") is not None:
            p.save()
            p.setTransform(tr, True)
            p.setOpacity(0.45)
            p.drawImage(0, 0, d["overlay"])
            p.restore()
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
        # symmetry axes
        if self.symmetry_on() and self.xform is None:
            self._paint_symmetry(p, tr)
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
        if self.tool in SIZE_TOOLS and self.mouse_doc is not None and self.underMouse() and self.xform is None                 and self.opts.size * self.zoom > BRUSH_CURSOR_MAX:
            r = self.opts.size * self.zoom / 2
            c = tr.map(self.mouse_doc)
            if self.tool == "pencil":
                c = tr.map(QPointF(math.floor(self.mouse_doc.x()) + 0.5, math.floor(self.mouse_doc.y()) + 0.5))
            p.setRenderHint(QPainter.Antialiasing)
            p.setBrush(Qt.NoBrush)
            o = self.opts
            flat = brushes.shaped(self.tool) and o.roundness < 1.0
            for rr, col in ((r + 0.5, QColor(0, 0, 0, 150)), (max(0.5, r - 0.5), QColor(255, 255, 255, 200))):
                p.setPen(QPen(col, 1))
                if flat:
                    outline = QPainterPath()
                    outline.addEllipse(QPointF(0, 0), rr, max(0.5, rr * o.roundness))
                    p.drawPath(QTransform().translate(c.x(), c.y()).rotate(-o.angle).map(outline))
                else:
                    p.drawEllipse(c, rr, rr)

    def _paint_text_edit(self, p):
        ed = self.text_edit
        m = ed.info["matrix"] * self.view_transform()
        lay = ed.layout()
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        box = m.map(QPolygonF(lay.box))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 200), 1))
        p.drawPolygon(box)
        pen = QPen(QColor(theme.current["accent"]), 1, Qt.DashLine)
        p.setPen(pen)
        p.drawPolygon(box)
        sel = QColor(theme.current["accent"])
        sel.setAlpha(90)
        p.setPen(Qt.NoPen)
        p.setBrush(sel)
        for r in ed.selection_rects():
            p.drawPolygon(m.map(QPolygonF(r)))
        if self._caret_on and not ed.has_selection():
            a, b = ed.caret_line()
            a, b = m.map(a), m.map(b)
            p.setPen(QPen(QColor(255, 255, 255, 220), 3))
            p.drawLine(a, b)
            p.setPen(QPen(QColor("black"), 1.4))
            p.drawLine(a, b)
        p.restore()

    def _paint_transform_box(self, p):
        if self.xform.get("warp") is not None:
            self._paint_warp(p)
            return
        self._paint_box(p, self._xform_view_quad())
        if self.drag is not None and self.drag.get("kind") == "xform" and self.mouse_doc is not None:
            self._label(p, self.view_transform().map(self.mouse_doc) + QPointF(16, 16), self.transform_info())

    def _paint_warp(self, p):
        """The warp: its outline and grid lines as they bend, and the 16 points that bend them."""
        ctrl = self.xform["warp"]["ctrl"]
        tr = self.view_transform()
        t = np.linspace(0, 1, 33)
        lines = []
        for k in range(4):                      # lines across and down, at 0, 1/3, 2/3 and 1
            f = np.full_like(t, k / 3)
            lines.append(warplib.evaluate(ctrl, t, f))
            lines.append(warplib.evaluate(ctrl, f, t))
        accent = QColor(theme.current["accent"])
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(Qt.NoBrush)
        polys = [tr.map(QPolygonF([QPointF(x, y) for x, y in ln])) for ln in lines]
        inner = QColor(accent)
        inner.setAlpha(150)
        for k, poly in enumerate(polys):
            if k // 2 in (0, 3):            # the outline
                p.setPen(QPen(QColor(0, 0, 0, 120), 3))
                p.drawPolyline(poly)
                p.setPen(QPen(accent, 1.4))
            else:                           # the grid inside, lighter so the picture shows through
                p.setPen(QPen(inner, 1))
            p.drawPolyline(poly)
        pts = [[tr.map(QPointF(*ctrl[j, i])) for i in range(4)] for j in range(4)]
        # each corner's two handles hang off it, like a curve's handles
        p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 170), 1))
        for (j, i), nbrs in WARP_HANDLE_LINKS:
            for (jj, ii) in nbrs[:2]:       # the two along its edges (the inner one just comes along)
                p.drawLine(pts[j][i], pts[jj][ii])
        for j in range(4):
            for i in range(4):
                c = pts[j][i]
                p.setPen(QPen(accent, 1.4))
                p.setBrush(QColor("white"))
                if (j, i) in WARP_CORNERS:
                    p.drawRect(QRectF(c.x() - 4.5, c.y() - 4.5, 9, 9))
                else:
                    p.drawEllipse(c, 3.5, 3.5)
        p.restore()

    def _paint_box(self, p, quad, centre=True):
        """A transform box with its eight handles; `quad` is in view coordinates."""
        q = QPolygonF(quad)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 140), 3))
        p.drawPolygon(q)
        p.setPen(QPen(QColor(theme.current["accent"]), 1.4))
        p.drawPolygon(q)
        for h in _quad_handles(quad):
            r = QRectF(h.x() - 4.5, h.y() - 4.5, 9, 9)
            p.setPen(QPen(QColor(theme.current["accent"]), 1.4))
            p.setBrush(QColor("white"))
            p.drawRect(r)
        if centre:
            c = sum(quad, QPointF()) / 4
            p.setPen(QPen(QColor(0, 0, 0, 140), 3))
            p.drawEllipse(c, 3.5, 3.5)
            p.setPen(QPen(QColor("white"), 1.2))
            p.drawEllipse(c, 3.5, 3.5)
        p.restore()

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


    # ------------------------------------------------------------ paths (Pen, Path Selection, Direct Selection)
    def _paths_changed(self):
        """Keep the drawing state and the selected points valid after any change (undo, panel, file)."""
        x = self.xform
        if x is not None and x.get("kind") == "path" and not self._xform_internal:
            self.cancel_transform("Transforming the path was cancelled because the path changed.")
        vp = self.doc.vpath
        if vp is None:
            self.pen_sub = None
            self.path_sel = set()
        else:
            subs = vp["subs"]
            if self.pen_sub is not None and (self.pen_sub >= len(subs) or subs[self.pen_sub]["closed"]
                                             or not subs[self.pen_sub]["nodes"]):
                self.pen_sub = None
            self.path_sel = {(s, n) for s, n in self.path_sel if s < len(subs) and n < len(subs[s]["nodes"])}
        self.viewport().update()

    def finish_pen(self):
        """End the open shape being drawn (it stays open; a lone point is dropped)."""
        if self.pen_sub is not None:
            s, self.pen_sub = self.pen_sub, None
            vp = self.doc.vpath
            if vp is not None and s < len(vp["subs"]) and len(vp["subs"][s]["nodes"]) < 2:
                del vp["subs"][s]
                self.path_sel = set()
                self.doc.paths_changed.emit()
            self.viewport().update()

    def _visible_handles(self):
        """[(s, n, "in" | "out")]: the handles shown (and draggable): those of the selected points and the
        neighbouring handles on the curves next to them."""
        vp = self.doc.vpath
        if vp is None or self.tool == "path_select":
            return []
        out = set()
        for s, n in self.path_sel:
            sub = vp["subs"][s]
            k = len(sub["nodes"])
            nd = sub["nodes"][n]
            if pathlib.has_in(nd) and (n > 0 or sub["closed"]):
                out.add((s, n, "in"))
            if pathlib.has_out(nd) and (n < k - 1 or sub["closed"] or (s == self.pen_sub and n == k - 1)):
                out.add((s, n, "out"))
            if n > 0 or sub["closed"]:
                q = (n - 1) % k
                if pathlib.has_out(sub["nodes"][q]):
                    out.add((s, q, "out"))
            if n < k - 1 or sub["closed"]:
                q = (n + 1) % k
                if pathlib.has_in(sub["nodes"][q]):
                    out.add((s, q, "in"))
        return sorted(out)

    def _path_hit(self, pos):
        """What's under pos (view coordinates) on the active path: ("handle", s, n, which),
        ("anchor", s, n), ("segment", s, i, j, t) or None."""
        vp = self.doc.vpath
        if vp is None:
            return None
        tr = self.view_transform()
        for s, n, which in self._visible_handles():
            nd = vp["subs"][s]["nodes"][n]
            h = tr.map(pathlib.h_in(nd) if which == "in" else pathlib.h_out(nd))
            if QLineF(h, pos).length() <= 6:
                return ("handle", s, n, which)
        best = None
        for s, sub in enumerate(vp["subs"]):
            for n, nd in enumerate(sub["nodes"]):
                dd = QLineF(tr.map(pathlib.anchor(nd)), pos).length()
                if dd <= 6 and (best is None or dd < best[0]):
                    best = (dd, s, n)
        if best is not None:
            return ("anchor", best[1], best[2])
        pt = self.to_doc(pos)
        tol = 5 / self.zoom
        best = None
        for s, sub in enumerate(vp["subs"]):
            for i, j in pathlib.segments(sub):
                t, dd = pathlib.nearest(sub, i, j, pt)
                if dd <= tol and (best is None or dd < best[0]):
                    best = (dd, s, i, j, t)
        if best is not None:
            return ("segment",) + best[1:]
        return None

    def _sub_at(self, pt, path):
        """The subpath of `path` at document point pt: on its outline or inside it."""
        st = QPainterPathStroker()
        st.setWidth(10 / self.zoom)
        for s in range(len(path["subs"]) - 1, -1, -1):
            sub = path["subs"][s]
            if len(sub["nodes"]) < 2:
                continue
            if st.createStroke(pathlib.sub_qpath(sub)).contains(pt):
                return s
            if pathlib.sub_qpath({"nodes": sub["nodes"], "closed": True}).contains(pt):
                return s
        return None

    def _path_press(self, pos, pt, mods):
        tool = self.tool
        if tool == "pen" and mods & Qt.ControlModifier:
            tool = "direct_select"        # Ctrl: adjust points without leaving the Pen
        if tool == "pen":
            self._pen_press(pos, pt, mods)
        else:
            self._path_select_press(tool, pos, pt, mods)
        self.viewport().update()

    def _pen_press(self, pos, pt, mods):
        doc = self.doc
        vp = doc.vpath
        hit = self._path_hit(pos)
        alt, shift = bool(mods & Qt.AltModifier), bool(mods & Qt.ShiftModifier)
        if hit is not None and hit[0] == "handle":
            self.drag = {"kind": "path_handle", "s": hit[1], "n": hit[2], "which": hit[3], "break": alt,
                         "pending": "Move Handle"}
            return
        if alt and hit is not None and hit[0] == "anchor":
            # convert point: dragging pulls out new smooth handles, a click makes it a corner
            self.path_sel = {(hit[1], hit[2])}
            self.drag = {"kind": "pen_convert", "s": hit[1], "n": hit[2], "pending": "Convert Point"}
            return
        if self.pen_sub is not None:
            s = self.pen_sub
            sub = vp["subs"][s]
            nodes = sub["nodes"]
            if hit is not None and hit[0] == "anchor" and hit[1] == s:
                if hit[2] == 0 and len(nodes) >= 2:
                    doc.path_edit("Close Path")
                    sub["closed"] = True
                    self.pen_sub = None
                    self.path_sel = {(s, 0)}
                    self.drag = {"kind": "pen_handle", "s": s, "n": 0}
                    doc.paths_changed.emit()
                    self.tool_hint.emit("Shape closed. Click to start another, or press Esc to put the path away.")
                    return
                if hit[2] == len(nodes) - 1:
                    # drag from the last point: a new direction for the next curve only
                    self.drag = {"kind": "pen_handle", "s": s, "n": hit[2], "out_only": True, "pending": "Pen"}
                    return
            last = pathlib.anchor(nodes[-1])
            pt = _snap45(last, pt) if shift else self.snap_point(pt)
            if QLineF(last, pt).length() * self.zoom < 1:
                return
            doc.path_edit("Add Anchor Point")
            nodes.append(pathlib.node(pt.x(), pt.y()))
            n = len(nodes) - 1
            self.path_sel = {(s, n)}
            self.drag = {"kind": "pen_handle", "s": s, "n": n}
            doc.paths_changed.emit()
            return
        if vp is not None and hit is not None:
            sub = vp["subs"][hit[1]]
            if hit[0] == "anchor":
                s, n = hit[1], hit[2]
                k = len(sub["nodes"])
                if not sub["closed"] and (n == k - 1 or n == 0):
                    if n == 0 and k > 1:
                        pathlib.reverse(sub)
                    self.pen_sub = s
                    self.path_sel = {(s, len(sub["nodes"]) - 1)}
                    self.tool_hint.emit("Carrying on from the end of the shape.")
                    return
                if self.opts.pen_auto:
                    doc.path_edit("Delete Anchor Point")
                    del sub["nodes"][n]
                    if len(sub["nodes"]) < 2:
                        del vp["subs"][s]
                    self.path_sel = set()
                    doc.paths_changed.emit()
                    return
            elif hit[0] == "segment" and self.opts.pen_auto:
                _, s, i, j, t = hit
                doc.path_edit("Add Anchor Point")
                k = pathlib.split(sub, i, j, t)
                self.path_sel = {(s, k)}
                doc.paths_changed.emit()
                return
        # a new shape: another subpath of the active path (or a new path)
        pt = self.snap_point(pt)
        if vp is None:
            doc.add_path(label="Pen")
            vp = doc.vpath
        else:
            doc.path_edit("Pen")
        vp["subs"].append({"nodes": [pathlib.node(pt.x(), pt.y())], "closed": False})
        self.pen_sub = len(vp["subs"]) - 1
        self.path_sel = {(self.pen_sub, 0)}
        self.drag = {"kind": "pen_handle", "s": self.pen_sub, "n": 0}
        doc.paths_changed.emit()
        self.tool_hint.emit("Click to add corners, drag to make curves. Click the first point to close; Enter or "
                            "double-click finishes an open shape.")

    def _path_select_press(self, tool, pos, pt, mods):
        doc = self.doc
        shift, alt = bool(mods & Qt.ShiftModifier), bool(mods & Qt.AltModifier)
        vp = doc.vpath
        hit = self._path_hit(pos)
        if hit is None:
            # a shape (of this path, or of another one) under the mouse?
            order = ([doc.active_path] if vp is not None else []) + \
                [k for k in range(len(doc.paths) - 1, -1, -1) if k != doc.active_path]
            for k in order:
                s = self._sub_at(pt, doc.paths[k])
                if s is not None:
                    if k != doc.active_path:
                        doc.set_active_path(k)
                        self.path_sel = set()
                    vp = doc.vpath
                    hit = ("sub", s)
                    break
        if hit is None:
            self.drag = {"kind": "path_marquee", "start": pt, "end": pt, "shift": shift,
                         "base": set(self.path_sel)}
            return
        if hit[0] == "handle" and tool == "direct_select":
            self.drag = {"kind": "path_handle", "s": hit[1], "n": hit[2], "which": hit[3], "break": alt,
                         "pending": "Move Handle"}
            return
        s = hit[1]
        if tool == "path_select" or hit[0] == "sub":
            grab = {(s, n) for n in range(len(vp["subs"][s]["nodes"]))}
        elif hit[0] == "segment":
            grab = {(s, hit[2]), (s, hit[3])}
        else:
            grab = {(s, hit[2])}
        if shift:
            if grab <= self.path_sel:
                self.path_sel -= grab
                return
            self.path_sel |= grab
        elif not grab <= self.path_sel:
            self.path_sel = set(grab)
        pending = "Move Anchor Points" if tool == "direct_select" else "Move Path"
        if alt and tool == "path_select":
            # Alt+drag: copies of the selected shapes
            doc.path_edit("Duplicate Shape")
            new = set()
            for a in sorted({a for a, _ in self.path_sel}):
                c = pathlib.copy_path({"name": "", "subs": [vp["subs"][a]]})["subs"][0]
                vp["subs"].append(c)
                new |= {(len(vp["subs"]) - 1, n) for n in range(len(c["nodes"]))}
            self.path_sel = new
            pending = None
            doc.paths_changed.emit()
        self._begin_path_move(pt, pending)

    def _begin_path_move(self, pt, pending):
        vp = self.doc.vpath
        pts = [pathlib.anchor(vp["subs"][s]["nodes"][n]) for s, n in self.path_sel]
        box = None
        if pts:
            xs, ys = [q.x() for q in pts], [q.y() for q in pts]
            box = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
        self.drag = {"kind": "path_move", "start": pt, "orig": pathlib.copy_path(vp), "box": box,
                     "pending": pending, "moved": False}

    def _record(self, d):
        """Take the undo step a path drag holds back until something actually changes."""
        label = d.pop("pending", None)
        if label:
            self.doc.path_edit(label)

    def _path_drag(self, d, pt, mods):
        doc = self.doc
        vp = doc.vpath
        if vp is None:
            return
        kind = d["kind"]
        shift = bool(mods & Qt.ShiftModifier)
        if kind in ("pen_handle", "pen_convert"):
            nd = vp["subs"][d["s"]]["nodes"][d["n"]]
            a = pathlib.anchor(nd)
            q = _snap45(a, pt) if shift else pt
            if not d.get("moved") and QLineF(a, q).length() * self.zoom < 3:
                return
            self._record(d)
            d["moved"] = True
            if d.get("out_only"):
                nd[pathlib.OX], nd[pathlib.OY] = q.x(), q.y()
                nd[pathlib.SMOOTH] = 0
            else:
                pathlib.set_out(nd, q)
        elif kind == "path_handle":
            nd = vp["subs"][d["s"]]["nodes"][d["n"]]
            a = pathlib.anchor(nd)
            q = _snap45(a, pt) if shift else pt
            self._record(d)
            pathlib.move_handle(nd, d["which"], q, keep_smooth=not d["break"])
        elif kind == "path_move":
            delta = pt - d["start"]
            if not d["moved"] and QLineF(QPointF(), delta).length() * self.zoom < 2:
                return
            axes = "xy"
            if shift:
                delta = QPointF(delta.x(), 0) if abs(delta.x()) >= abs(delta.y()) else QPointF(0, delta.y())
                axes = "x" if delta.y() == 0 else "y"
            box = d["box"]
            if box is not None and self.prefs.snap:
                m = box.translated(delta)
                delta += self.snap_box(QRectF(m.x(), m.y(), max(m.width(), 1e-6), max(m.height(), 1e-6)),
                                       (), axes)
            self._record(d)
            d["moved"] = True
            orig = d["orig"]
            for s, n in self.path_sel:
                if s >= len(orig["subs"]) or n >= len(orig["subs"][s]["nodes"]):
                    continue
                nd = list(orig["subs"][s]["nodes"][n])
                pathlib.translate_node(nd, delta.x(), delta.y())
                vp["subs"][s]["nodes"][n] = nd
        elif kind == "path_marquee":
            d["end"] = pt
            self.viewport().update()
            return
        doc.paths_changed.emit()

    def _path_release(self, d):
        doc = self.doc
        vp = doc.vpath
        kind = d["kind"]
        if vp is None:
            return
        if kind == "pen_convert" and not d.get("moved"):
            nd = vp["subs"][d["s"]]["nodes"][d["n"]]
            if pathlib.has_in(nd) or pathlib.has_out(nd):
                self._record(d)
                pathlib.make_corner(nd)
                doc.paths_changed.emit()
        elif kind == "path_marquee":
            r = QRectF(d["start"], d["end"]).normalized()
            if r.width() * self.zoom < 2 and r.height() * self.zoom < 2:
                if not d["shift"]:
                    self.path_sel = set()
            else:
                got = set()
                for s, sub in enumerate(vp["subs"]):
                    inside = [n for n, nd in enumerate(sub["nodes"]) if r.contains(pathlib.anchor(nd))]
                    if inside:
                        got |= ({(s, n) for n in range(len(sub["nodes"]))} if self.tool == "path_select"
                                else {(s, n) for n in inside})
                self.path_sel = (d["base"] | got) if d["shift"] else got
        self.viewport().update()

    def _path_key(self, e):
        """Keys for the path tools. Returns whether the key was used."""
        k = e.key()
        doc = self.doc
        vp = doc.vpath
        if e.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
            return False
        if k in (Qt.Key_Return, Qt.Key_Enter):
            if self.pen_sub is not None:
                self.finish_pen()
                return True
            return False
        if k == Qt.Key_Escape:
            if self.pen_sub is not None:
                self.finish_pen()
            elif self.path_sel:
                self.path_sel = set()
                self.viewport().update()
            elif vp is not None:
                doc.set_active_path(None)
            else:
                return False
            return True
        if vp is None:
            return False
        if k in (Qt.Key_Backspace, Qt.Key_Delete):
            if self.pen_sub is not None and self.tool == "pen":
                nodes = vp["subs"][self.pen_sub]["nodes"]
                doc.path_edit("Delete Anchor Point")
                nodes.pop()
                if not nodes:
                    del vp["subs"][self.pen_sub]
                    self.pen_sub = None
                    self.path_sel = set()
                else:
                    self.path_sel = {(self.pen_sub, len(nodes) - 1)}
                doc.paths_changed.emit()
                return True
            if self.path_sel:
                self.delete_path_points()
                return True
            return False
        if k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and self.path_sel:
            step = 10 if e.modifiers() & Qt.ShiftModifier else 1
            dx = {Qt.Key_Left: -step, Qt.Key_Right: step}.get(k, 0)
            dy = {Qt.Key_Up: -step, Qt.Key_Down: step}.get(k, 0)
            doc.path_edit("Nudge Anchor Points")
            for s, n in self.path_sel:
                pathlib.translate_node(vp["subs"][s]["nodes"][n], dx, dy)
            doc.paths_changed.emit()
            return True
        return False

    def delete_path_points(self):
        """Delete the selected anchor points (a shape left with fewer than two points goes)."""
        vp = self.doc.vpath
        if vp is None or not self.path_sel:
            return
        self.doc.path_edit("Delete Anchor Points" if len(self.path_sel) > 1 else "Delete Anchor Point")
        for s in sorted({s for s, _ in self.path_sel}, reverse=True):
            gone = {n for a, n in self.path_sel if a == s}
            sub = vp["subs"][s]
            sub["nodes"] = [nd for n, nd in enumerate(sub["nodes"]) if n not in gone]
            if len(sub["nodes"]) < 2:
                del vp["subs"][s]
        self.path_sel = set()
        self.pen_sub = None
        self.doc.paths_changed.emit()

    def _paint_paths(self, p):
        x = self.xform
        transforming = x is not None and x.get("kind") == "path"
        vp = x["preview"] if transforming else self.doc.vpath
        if vp is None:
            return
        tr = self.view_transform()
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(Qt.NoBrush)
        qp = tr.map(pathlib.to_qpath(vp))
        p.setPen(QPen(QColor(255, 255, 255, 150), 3))
        p.drawPath(qp)
        p.setPen(QPen(PATH_COLOR, 1.2))
        p.drawPath(qp)
        if self.tool not in PATH_TOOLS or transforming:
            if transforming:      # show which points are moving
                for s, n in x["nodes"]:
                    a = tr.map(pathlib.anchor(vp["subs"][s]["nodes"][n]))
                    p.setPen(QPen(PATH_COLOR, 1.2))
                    p.setBrush(PATH_COLOR)
                    p.drawRect(QRectF(a.x() - 3, a.y() - 3, 6, 6))
            p.restore()
            return
        # the next curve, following the mouse
        if self.tool == "pen" and self.pen_sub is not None and self.drag is None and self.mouse_doc is not None \
                and self.underMouse():
            nd = vp["subs"][self.pen_sub]["nodes"][-1]
            m = self.mouse_doc
            if QGuiApplication.keyboardModifiers() & Qt.ShiftModifier:
                m = _snap45(pathlib.anchor(nd), m)
            band = QPainterPath(tr.map(pathlib.anchor(nd)))
            band.cubicTo(tr.map(pathlib.h_out(nd)), tr.map(m), tr.map(m))
            p.setPen(QPen(PATH_COLOR, 1, Qt.DashLine))
            p.drawPath(band)
        # handles
        for s, n, which in self._visible_handles():
            nd = vp["subs"][s]["nodes"][n]
            a = tr.map(pathlib.anchor(nd))
            h = tr.map(pathlib.h_in(nd) if which == "in" else pathlib.h_out(nd))
            p.setPen(QPen(PATH_COLOR, 1))
            p.drawLine(a, h)
            p.setBrush(PATH_COLOR)
            p.drawEllipse(h, 3, 3)
            p.setBrush(Qt.NoBrush)
        # anchor points
        for s, sub in enumerate(vp["subs"]):
            for n, nd in enumerate(sub["nodes"]):
                a = tr.map(pathlib.anchor(nd))
                p.setPen(QPen(PATH_COLOR, 1.2))
                p.setBrush(PATH_COLOR if (s, n) in self.path_sel else QColor("white"))
                p.drawRect(QRectF(a.x() - 3.5, a.y() - 3.5, 7, 7))
        d = self.drag or {}
        if d.get("kind") == "path_marquee":
            r = tr.mapRect(QRectF(d["start"], d["end"]).normalized())
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(255, 255, 255, 200), 1))
            p.drawRect(r)
            p.setPen(QPen(QColor(0, 0, 0, 200), 1, Qt.DashLine))
            p.drawRect(r)
        p.restore()

    def _path_target_ok(self, what):
        doc = self.doc
        layer = doc.layer
        if layer.is_group:
            self.tool_hint.emit(f"“{layer.name}” is a group. Choose one of its layers to {what} on.")
            return False
        if layer.adjust is not None and not doc.editing_mask:
            self.tool_hint.emit(f"“{layer.name}” is an adjustment layer. Choose a pixel layer to {what} on.")
            return False
        if not doc.shown(doc.active):
            self.tool_hint.emit(f"The current layer is hidden. Show it to {what} on it.")
            return False
        return True

    def fill_path(self, color=None):
        """Fill the active path's shapes on the current layer with the foreground colour."""
        vp = self.doc.vpath
        if vp is None or pathlib.is_empty(vp):
            self.tool_hint.emit("Draw a path with the Pen tool first, or choose one in the Paths panel.")
            return False
        if not self._path_target_ok("fill"):
            return False
        if self.text_edit is not None:
            self.commit_text()
        d = self.doc
        img = QImage(d.target)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing, self.opts.antialias)
        if d.selection is not None:
            p.setClipPath(d.selection)
        if d.target_locked:
            p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
        p.fillPath(pathlib.fill_qpath(vp), QColor(color) if color is not None else self.opts.primary)
        p.end()
        d.checkpoint("Fill Path")
        d.set_layer_image(img)
        return True

    def stroke_path(self, tool="brush", size=None, simulate=False):
        """Paint along the active path with the Brush, Pencil or Eraser and its current settings.

        `simulate` tapers each shape at both ends, as if drawn with a pen (thin, full, thin)."""
        vp = self.doc.vpath
        lines = pathlib.polylines(vp) if vp is not None else []
        if not lines:
            self.tool_hint.emit("Draw a path with the Pen tool first, or choose one in the Paths panel.")
            return False
        if not self._path_target_ok("paint"):
            return False
        if self.text_edit is not None:
            self.commit_text()
        if self.drag is not None:
            self._cancel_drag()
        o = self.opts
        saved = self.tool, o.size, o.pressure_size
        self.tool = tool
        if size is not None:
            o.size = size         # just for this stroke (no `changed` signal)
        if simulate and not o.pressure_opacity:
            o.pressure_size = True
        try:
            for k, (pts, closed) in enumerate(lines):
                if simulate:      # short pieces, so the pressure can rise and fall along long straight lines
                    fine = [pts[0]]
                    for a, b in zip(pts, pts[1:]):
                        n = max(1, int(QLineF(a, b).length() / 4))
                        fine.extend(a + (b - a) * (i / n) for i in range(1, n + 1))
                    pts = fine
                cum = [0.0]
                for a, b in zip(pts, pts[1:]):
                    cum.append(cum[-1] + QLineF(a, b).length())
                total = cum[-1] or 1.0
                prs = [max(0.02, math.sin(math.pi * c / total)) if simulate else 1.0 for c in cum]
                if k == 0:
                    self._begin_stroke(pts[0], False, pressure=prs[0])
                else:
                    d = self.drag
                    d["last"] = pts[0] if tool != "pencil" else QPointF(math.floor(pts[0].x()) + 0.5,
                                                                         math.floor(pts[0].y()) + 0.5)
                    d["residue"] = 0.0
                    d["p_last"] = prs[0]
                    self._dab(d["last"], prs[0])
                for q, pr in zip(pts[1:], prs[1:]):
                    self._stroke_to(q, pressure=pr)
            d, self.drag = self.drag, None
            label = {"brush": "Stroke Path", "pencil": "Stroke Path", "eraser": "Erase Along Path"}[tool]
            self._commit(label, d["img"] if d else None, d.get("bounds") if d else None)
        finally:
            self.tool, o.size, o.pressure_size = saved
            self._last_stroke_end = None
        return True

    # ------------------------------------------------------------ tool switching
    def set_tool(self, tool):
        if self.text_edit is not None:
            self.commit_text()
        if self.xform is not None:
            self.apply_transform()
        if self.drag is not None:
            self._cancel_drag()
        if tool != "crop" and self.crop_rect is not None:
            self.cancel_crop()
        if self.poly is not None:
            self.cancel_poly()
        if tool != "pen":
            self.finish_pen()
        self.tool = tool
        self._update_cursor()
        self.viewport().update()

    def _update_cursor(self, pressed=False):
        if self.xform is not None and self.tool != "hand":
            pos = self.viewport().mapFromGlobal(QCursor.pos())
            self.viewport().setCursor(self._xform_cursor(QPointF(pos)))
            return
        tool = self.tool
        if tool == "move" and not pressed:
            pos = QPointF(self.viewport().mapFromGlobal(QCursor.pos()))
            hit = self._controls_hit(pos) if self.opts.show_controls else None
            if hit is not None:
                q = self._controls_quad()
                self.viewport().setCursor(_rotate_cursor() if hit == "rotate" else
                                          _handle_cursor(_quad_handles(q)[hit], q))
                return
            g = self._guide_hit(pos)
            if g is not None and self.text_edit is None:
                self.viewport().setCursor(Qt.SplitVCursor if self.doc.guides[g][0] == "h" else Qt.SplitHCursor)
                return
        if self.text_edit is not None:
            self.viewport().setCursor(Qt.IBeamCursor)
            return
        cur = {
            "hand": Qt.ClosedHandCursor if pressed else Qt.OpenHandCursor,
            "move": Qt.SizeAllCursor,
            "text": Qt.IBeamCursor,
            "eyedropper": Qt.CrossCursor,
            "path_select": Qt.ArrowCursor,
            "direct_select": Qt.PointingHandCursor,
        }.get(tool, Qt.CrossCursor)
        if tool in SIZE_TOOLS:
            cur = self.brush_cursor()
            if self.drag is not None and self.drag.get("kind") == "sym" or \
                    self.drag is None and self._sym_hit(QPointF(self.viewport().mapFromGlobal(QCursor.pos()))):
                cur = Qt.SizeAllCursor
        self.viewport().setCursor(cur)

    def brush_cursor(self):
        """The pointer for painting tools: the brush's own outline at its size on screen. Brushes too big for a
        pointer hide it and have their outline drawn on the canvas instead."""
        o = self.opts
        d = o.size * self.zoom
        if d > BRUSH_CURSOR_MAX:
            return QCursor(Qt.BlankCursor)
        flat = brushes.shaped(self.tool) and o.roundness < 1.0
        return _outline_cursor(d, o.roundness if flat else 1.0, o.angle if flat else 0,
                               self.viewport().devicePixelRatioF())

    def _brush_cursor_changed(self):
        if self.tool in SIZE_TOOLS and self.xform is None and self.text_edit is None:
            self.viewport().setCursor(self.brush_cursor())

    # ------------------------------------------------------------ input
    def event(self, e):
        if e.type() == QEvent.ShortcutOverride and self.text_edit is not None and self._text_wants(e):
            e.accept()
            return True
        if e.type() == QEvent.ShortcutOverride and self.poly is not None and \
                e.key() in (Qt.Key_Backspace, Qt.Key_Delete, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape):
            e.accept()
            return True
        if e.type() == QEvent.ShortcutOverride and self.tool in PATH_TOOLS and self.xform is None and \
                not e.modifiers() & (Qt.ControlModifier | Qt.AltModifier) and \
                (self.pen_sub is not None or self.path_sel) and \
                e.key() in (Qt.Key_Backspace, Qt.Key_Delete, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape,
                            Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            e.accept()
            return True
        return super().event(e)

    def _text_wants(self, e):
        """Whether a key belongs to the text being typed rather than to a menu shortcut."""
        mods = e.modifiers() & ~(Qt.KeypadModifier | Qt.ShiftModifier)
        k = e.key()
        if Qt.Key_F1 <= k <= Qt.Key_F35:
            return False
        if mods == Qt.NoModifier:
            return True
        if mods == Qt.ControlModifier:
            return k in (Qt.Key_A, Qt.Key_C, Qt.Key_X, Qt.Key_V, Qt.Key_Z, Qt.Key_Y, Qt.Key_Left, Qt.Key_Right,
                         Qt.Key_Home, Qt.Key_End, Qt.Key_Backspace, Qt.Key_Delete, Qt.Key_Return, Qt.Key_Enter)
        return False

    def keyPressEvent(self, e):
        k = e.key()
        ed = self.text_edit
        if ed is not None:
            if k == Qt.Key_Escape or k == Qt.Key_Enter or (k == Qt.Key_Return and e.modifiers() & Qt.ControlModifier):
                self.commit_text()
                return
            if ed.key(e):
                self._text_updated()
                return
            return super().keyPressEvent(e)
        if k == Qt.Key_Space and not e.isAutoRepeat() and self.drag is None and self.tool != "hand":
            self._space_held = True
            self._saved_tool = self.tool
            self.tool = "hand"
            self._update_cursor()
            return
        if self.crop_rect is not None and k in (Qt.Key_Return, Qt.Key_Enter):
            self.apply_crop()
            return
        if self.poly is not None:
            if k in (Qt.Key_Return, Qt.Key_Enter):
                self.finish_poly()
                return
            if k == Qt.Key_Escape:
                self.cancel_poly()
                return
            if k in (Qt.Key_Backspace, Qt.Key_Delete):
                self.poly["points"].pop()
                if not self.poly["points"]:
                    self.cancel_poly()
                self.viewport().update()
                return
        if self.xform is not None:
            if k in (Qt.Key_Return, Qt.Key_Enter):
                self.apply_transform()
                return
            if k == Qt.Key_Escape:
                self.cancel_transform()
                return
            if k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and self.drag is None:
                step = 10 if e.modifiers() & Qt.ShiftModifier else 1
                self.nudge_transform({Qt.Key_Left: -step, Qt.Key_Right: step}.get(k, 0),
                                     {Qt.Key_Up: -step, Qt.Key_Down: step}.get(k, 0))
                return
        if self.tool in PATH_TOOLS and self.drag is None and self.xform is None and self._path_key(e):
            return
        if k == Qt.Key_Escape:
            if self.drag is not None:
                self._cancel_drag()
            elif self.crop_rect is not None:
                self.cancel_crop()
            return
        if self.tool == "move" and k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and self.drag is None:
            if not self.doc.layer_selected:
                self.tool_hint.emit(NO_LAYER_HINT)
                return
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

    def _event_pressure(self, e):
        """Pen pressure for a mouse event: Qt turns pen input into mouse events after the tablet event."""
        if isinstance(e, QTabletEvent):
            return e.pressure()
        dev = e.pointingDevice()
        if dev is not None and dev.type() in (QInputDevice.DeviceType.Stylus, QInputDevice.DeviceType.Airbrush):
            return self._tablet_pressure
        if e.source() != Qt.MouseEventNotSynthesized and time.monotonic() - self._tablet_time < 0.25:
            return self._tablet_pressure
        return 1.0

    def viewportEvent(self, e):
        et = e.type()
        if et in (QEvent.TabletPress, QEvent.TabletMove, QEvent.TabletRelease):
            # note the pressure, and let Qt turn it into the mouse event that does the painting
            if et != QEvent.TabletRelease:
                self._tablet_pressure = e.pressure()
            self._tablet_time = time.monotonic()
            e.ignore()
            return False
        if et in (QEvent.MouseButtonPress, QEvent.MouseMove):
            self._pressure = self._event_pressure(e)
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
            if self.text_edit is not None and e.button() == Qt.LeftButton:
                i = self._text_hit(self.to_doc(e.position()))
                if i is not None:
                    self.text_edit.select_word(i)
                    self._text_updated(redraw=False)
                return True
            if self.xform is not None and e.button() == Qt.LeftButton and self.tool != "hand":
                if self._xform_hit(e.position())[0] in ("move", "surface"):
                    self.apply_transform()
                return True
            if self.tool == "crop" and self.crop_rect is not None:
                self.apply_crop()
            elif self.tool == "poly_lasso" and self.poly is not None:
                self.finish_poly()
            elif self.tool == "pen":
                self.finish_pen()     # (the first click already placed the point)
            else:
                self._press(e)
            return True
        if et == QEvent.Leave:
            if not (self.drag and self.drag.get("kind") == "guide"):
                self.mouse_doc = None
            self.viewport().update()
        if et == QEvent.Resize:
            self._place_rulers()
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
        if self.xform is not None:
            self._xform_press(pos, pt, mods)
            return
        if self._sym_hit(pos):
            self.drag = {"kind": "sym"}
            return
        if self.text_edit is not None:
            i = self._text_hit(pt)
            if i is None:            # clicking outside the text finishes it
                self.commit_text()
                return
            self.text_edit.set_cursor(i, bool(mods & Qt.ShiftModifier))
            self.drag = {"kind": "text_select"}
            self._text_updated(redraw=False)
            return
        if tool == "move" and self._controls_hit(pos) is None:
            g = self._guide_hit(pos)
            if g is not None:
                self.begin_guide_drag(self.doc.guides[g][0], g)
                return
        if tool == "zoom":
            (self.zoom_out if alt else self.zoom_in)(pos)
            return
        if tool in PATH_TOOLS:
            self._path_press(pos, pt, mods)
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
        if tool in PAINT_TOOLS + ("fill", "gradient", "magic_eraser", "bg_eraser") + SHAPE_TOOLS + ("move",) \
                and not self.doc.layer_selected:
            self.tool_hint.emit(NO_LAYER_HINT)
            return
        if tool in PAINT_TOOLS + ("fill", "gradient", "magic_eraser") + SHAPE_TOOLS and layer.is_group:
            self.tool_hint.emit(f"“{layer.name}” is a group. Choose one of its layers to paint on.")
            return
        if tool in PAINT_TOOLS + ("fill", "gradient", "magic_eraser") + SHAPE_TOOLS + ("move",) and \
                not self.doc.shown(self.doc.active):
            self.tool_hint.emit("The current layer is hidden. Show it to paint on it.")
            return
        if tool in PAINT_TOOLS:
            if tool == "clone" and self.clone_src is None:
                self.tool_hint.emit("Alt+click to choose where to clone from first.")
                return
            self._begin_stroke(pt, bool(mods & Qt.ShiftModifier), alt)
        elif tool in ("rect_select", "ellipse_select", "lasso", "object_select"):
            shape = self._sel_shape()
            if shape != "lasso":
                pt = self.snap_point(pt)
            path = QPainterPath(pt) if shape == "lasso" else None
            self.drag = {"kind": "select", "start": pt, "end": pt, "path": path,
                         "mode": self._sel_mode(mods), "points": [pt]}
        elif tool == "poly_lasso":
            self._poly_click(self.snap_point(pt), pos, mods)
            self._snap_hits = []
        elif tool == "quick_select":
            self._begin_quick(pt, mods)
        elif tool == "wand":
            self._wand(pt, self._sel_mode(mods))
        elif tool == "fill":
            self._fill(pt)
        elif tool == "magic_eraser":
            self._magic_erase(pt)
        elif tool == "gradient":
            pt = self.snap_point(pt)
            self.drag = {"kind": "gradient", "start": pt, "end": pt, "base": QImage(self.doc.target)}
        elif tool in SHAPE_TOOLS:
            pt = self.snap_point(pt)
            self.drag = {"kind": "shape", "start": pt, "end": pt, "base": QImage(self.doc.target)}
        elif tool == "move" and layer.is_group:
            self._begin_group_move(pt)
        elif tool == "move":
            if self._controls_hit(pos) is not None and self.begin_transform():
                self._xform_press(pos, pt, mods)
            else:
                self._begin_move(pt)
        elif tool == "crop":
            self.drag = {"kind": "crop", "start": self._clamp(self.snap_point(pt))}
            self.crop_rect = None
        elif tool == "text":
            i = self.text_layer_at(pt)
            self.begin_text(pt, i)

    def _move(self, e):
        pos = e.position()
        pt = self.to_doc(pos)
        self.mouse_doc = pt
        d = self.drag
        self._update_rulers()
        if d is not None and d["kind"] == "guide":
            self.guide_drag_to(pos)
            return
        if 0 <= pt.x() < self.doc.width and 0 <= pt.y() < self.doc.height:
            c = self.comp.pixelColor(int(pt.x()), int(pt.y()))
            info = f"{int(pt.x())}, {int(pt.y())} px    RGB {c.red()}, {c.green()}, {c.blue()}"
            if c.alpha() < 255:
                info += f"  A {c.alpha()}"
            self.cursor_info.emit(info)
        else:
            self.cursor_info.emit(f"{int(math.floor(pt.x()))}, {int(math.floor(pt.y()))} px")
        if d is None:
            if self.xform is not None and self.tool != "hand":
                self.viewport().setCursor(self._xform_cursor(pos))
            elif self.tool == "move":
                self._update_cursor()
            elif self.tool in SIZE_TOOLS or self.tool == "clone" or self.poly is not None or \
                    (self.tool == "pen" and self.pen_sub is not None):
                if self.tool in SYM_TOOLS:
                    self._update_cursor()
                self.viewport().update()
            return
        if d["kind"] == "sym":
            self._sym_drag(pos, e.modifiers())
            return
        if d["kind"] in PATH_DRAGS:
            self._path_drag(d, pt, e.modifiers())
            return
        if d["kind"] == "xform":
            self._xform_drag(pt, e.modifiers())
            return
        if d["kind"] == "text_select":
            i = self._text_hit(pt, clamp=True)
            if i is not None:
                self.text_edit.set_cursor(i, True)
                self._text_updated(redraw=False)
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
        elif kind == "quick":
            self._quick_to(pt)
        elif kind == "select":
            shape = self._sel_shape()
            if shape != "lasso":
                pt = self.snap_point(pt)
            d["end"] = pt
            if shape == "lasso":
                d["path"].lineTo(pt)
            else:
                d["path"] = self._shape_path(shape, d["start"], pt, shift)
            self.viewport().update()
        elif kind == "gradient":
            end = pt
            if shift:
                end = _snap45(d["start"], pt)
                self._snap_hits = []
            else:
                end = self.snap_point(pt)
            d["end"] = end
            self._preview_gradient()
        elif kind == "shape":
            d["end"] = self.snap_point(pt)
            d["shift"] = shift
            d["centre"] = bool(e.modifiers() & Qt.AltModifier)
            self._preview_shape()
        elif kind == "move":
            delta = pt - d["start"]
            axes = "xy"
            if shift:
                delta = QPointF(delta.x(), 0) if abs(delta.x()) >= abs(delta.y()) else QPointF(0, delta.y())
                axes = "x" if delta.y() == 0 else "y"
            if self.prefs.snap:
                box = self._move_box(d)
                if box is not None:
                    exclude = set(d["group"]) | {self.doc.active} if "group" in d else {self.doc.active}
                    delta += self.snap_box(box.translated(delta), exclude, axes)
            self._preview_move(QPoint(round(delta.x()), round(delta.y())))
        elif kind == "crop":
            a, b = d["start"], self._clamp(self.snap_point(pt))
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
        if kind == "guide":
            if e.button() == Qt.LeftButton:
                self.end_guide_drag(e.position())
            return
        self._snap_hits = []
        if kind == "pan":
            self.drag = None
            if self._saved_tool is not None and not self._space_down():
                self.tool = self._saved_tool
                self._saved_tool = None
            self._update_cursor()
            return
        self.drag = None
        if kind == "xform":
            self._preview_transform()     # full quality now the drag is over
            if self.xform is not None and self.xform.get("warp") is not None:
                self.warp_changed.emit()
            return
        if kind in PATH_DRAGS:
            self._path_release(d)
            return
        if kind == "stroke":
            if self.tool == "heal" and "retouch" not in d:
                self._finish_heal(d)
            else:
                self._commit(d["label"], d["img"], d.get("bounds"))
        elif kind == "select":
            self._finish_select(d)
        elif kind == "quick":
            self._finish_quick(d)
        elif kind == "gradient":
            if QLineF(d["start"], d["end"]).length() >= 1:
                self._commit("Gradient", self.override[self.doc.active] if self.override else None)
            else:
                self._cancel_preview()
        elif kind == "shape":
            if self.override and QLineF(d["start"], d["end"]).length() >= 1:
                self._commit(shapelib.LABELS.get(self.tool, self.tool.capitalize()), self.override[self.doc.active])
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
        self._snap_hits = []
        if d and d.get("kind") in ("stroke", "gradient", "shape", "move"):
            self._cancel_preview()
        self.viewport().update()

    def _cancel_preview(self):
        self.override = None
        self.comp = self.doc.composite()
        self.viewport().update()

    def _commit(self, label, img, rect=None):
        """`rect`: the only part that changed (a brush stroke's area), so only that is drawn again."""
        if img is None:
            self._cancel_preview()
            return
        self.doc.checkpoint(label)
        self.override = None
        self.doc.set_layer_image(img, rect)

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

    # ------------------------------------------------------------ symmetry
    def symmetry_on(self):
        return self.opts.symmetry in SYM_MODES[1:] and self.tool in SYM_TOOLS

    def sym_centre(self):
        """Where the axes cross, in pixels. Kept as a share of the canvas, so resizing keeps it in place."""
        fx, fy = getattr(self.doc, "sym_pos", (0.5, 0.5))
        return QPointF(fx * self.doc.width, fy * self.doc.height)

    def set_sym_centre(self, pt):
        w, h = max(1, self.doc.width), max(1, self.doc.height)
        self.doc.sym_pos = (min(1.0, max(0.0, pt.x() / w)), min(1.0, max(0.0, pt.y() / h)))
        self.viewport().update()

    def sym_transforms(self):
        """Each place a dab is copied to, as transforms of the canvas (the first leaves it where it is)."""
        c, mode = self.sym_centre(), self.opts.symmetry

        def about(t):
            return QTransform.fromTranslate(-c.x(), -c.y()) * t * QTransform.fromTranslate(c.x(), c.y())

        out = [QTransform()]
        if mode in ("vertical", "both"):
            out.append(about(QTransform.fromScale(-1, 1)))
        if mode in ("horizontal", "both"):
            out.append(about(QTransform.fromScale(1, -1)))
        if mode == "both":
            out.append(about(QTransform.fromScale(-1, -1)))
        if mode == "radial":
            n = max(2, min(32, int(self.opts.sym_count)))
            out = [about(QTransform().rotate(360.0 * k / n)) for k in range(n)]
            if self.opts.sym_mirror:
                out += [about(QTransform.fromScale(-1, 1) * QTransform().rotate(360.0 * k / n)) for k in range(n)]
        return out

    def _sym_hit(self, pos):
        """Whether a view position is on the axes' centre handle."""
        if not self.symmetry_on() or self.xform is not None:
            return False
        c = self.view_transform().map(self.sym_centre())
        return abs(c.x() - pos.x()) <= 8 and abs(c.y() - pos.y()) <= 8

    def _sym_drag(self, pos, mods):
        pt = self.to_doc(pos)
        mode = self.opts.symmetry
        c = self.sym_centre()
        mid = QPointF(self.doc.width / 2, self.doc.height / 2)
        snap = 8 / max(self.zoom, 1e-9)
        x = c.x() if mode == "horizontal" else pt.x()
        y = c.y() if mode == "vertical" else pt.y()
        if mods & Qt.ShiftModifier or abs(x - mid.x()) <= snap:
            x = mid.x()
        if mods & Qt.ShiftModifier or abs(y - mid.y()) <= snap:
            y = mid.y()
        self.set_sym_centre(QPointF(round(x * 2) / 2, round(y * 2) / 2))

    def _paint_symmetry(self, p, tr):
        """The mirror lines (or the spokes) across the canvas, and the handle where they meet."""
        c = self.sym_centre()
        w, h = self.doc.width, self.doc.height
        mode = self.opts.symmetry
        lines = []
        if mode in ("vertical", "both"):
            lines.append((QPointF(c.x(), 0), QPointF(c.x(), h)))
        if mode in ("horizontal", "both"):
            lines.append((QPointF(0, c.y()), QPointF(w, c.y())))
        if mode == "radial":
            n = max(2, min(32, int(self.opts.sym_count)))
            reach = math.hypot(w, h)
            for k in range(n):
                a = math.radians(-90 + 360.0 * k / n)
                end = QPointF(c.x() + math.cos(a) * reach, c.y() + math.sin(a) * reach)
                lines.append((c, end))
        accent = QColor(theme.current["accent"])
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setClipRect(tr.mapRect(QRectF(0, 0, w, h)))
        for a, b in lines:
            p.setPen(QPen(QColor(255, 255, 255, 160), 3))
            p.drawLine(tr.map(a), tr.map(b))
            p.setPen(QPen(accent, 1.2, Qt.DashLine))
            p.drawLine(tr.map(a), tr.map(b))
        p.setClipping(False)
        cv = tr.map(c)
        p.setPen(QPen(accent, 1.6))
        p.setBrush(QColor("white"))
        p.drawEllipse(cv, 5.5, 5.5)
        p.setBrush(accent)
        p.setPen(Qt.NoPen)
        p.drawEllipse(cv, 2, 2)
        p.restore()

    # ------------------------------------------------------------ brush strokes
    def _stroke_color(self):
        tool, o = self.tool, self.opts
        if tool == "heal":
            color = QColor(0, 0, 0)
        elif tool != "eraser":
            color = QColor(o.primary)
        elif self.doc.editing_mask:
            color = QColor(o.secondary)
        else:
            color = QColor(0, 0, 0)
        color.setAlpha(255)
        return color

    def _begin_stroke(self, pt, line_from_last, alt=False, pressure=None):
        tool = self.tool
        if tool in RETOUCH_TOOLS:
            return self._begin_retouch(pt, line_from_last, alt)
        if pressure is None:
            pressure = self._pressure
        label = {"brush": "Brush", "pencil": "Pencil", "eraser": "Eraser", "clone": "Clone Stamp",
                 "heal": "Spot Healing Brush"}[tool]
        base = QImage(self.doc.target)
        stroke = new_image(self.doc.width, self.doc.height)
        if tool == "pencil":
            pt = QPointF(math.floor(pt.x()) + 0.5, math.floor(pt.y()) + 0.5)
        self.drag = {"kind": "stroke", "label": label, "base": base, "stroke": stroke, "img": base.copy(),
                     "last": pt, "residue": 0.0, "p_last": pressure, "rng": random.Random(),
                     "color": self._stroke_color(),
                     "sym": self.sym_transforms() if self.symmetry_on() else None}
        if brushes.uses_cap(self.opts, tool):
            self.drag["capped"] = brushes.CappedStroke(self.doc.width, self.doc.height)
        if tool == "clone" and self.clone_offset is None:
            self.clone_offset = self.clone_src - pt
        last = getattr(self, "_last_stroke_end", None)
        if line_from_last and last is not None:
            self.drag["last"] = last
            self._stroke_to(pt, first=True, pressure=pressure)
        else:
            self._dab(pt, pressure)
            self._apply_stroke(self._sym_rect(self._dab_rect(pt)))

    def _begin_retouch(self, pt, line_from_last, alt=False):
        o, d = self.opts, self.doc
        base = QImage(d.target)
        bg = self.tool == "bg_eraser"
        rs = RetouchStroke(self.tool, base, o.size, o.hardness, 1.0 if bg else o.strength, d.selection_mask(),
                           d.target_locked, o.tone, o.sponge, tolerance=o.bg_tolerance, sampling=o.bg_sampling,
                           limits=o.bg_limits,
                           protect=o.primary.getRgb() if bg and o.protect_fg else None)
        self.drag = {"kind": "stroke", "label": RETOUCH_LABELS[self.tool], "base": base, "img": base.copy(),
                     "last": pt, "residue": 0.0, "retouch": rs, "invert": alt}
        last = getattr(self, "_last_stroke_end", None)
        if line_from_last and last is not None:
            self.drag["last"] = last
            self._stroke_to(pt, first=True)
        else:
            self._dab(pt)
            self._apply_stroke(self._dab_rect(pt))

    def _dab_rect(self, pt):
        r = brushes.reach(self.opts, self.tool)
        return QRectF(pt.x() - r, pt.y() - r, 2 * r, 2 * r).toAlignedRect()

    def _dab(self, pt, pressure=1.0):
        d = self.drag
        if "retouch" in d:
            d["retouch"].dab(pt.x(), pt.y(), d["invert"])
            return
        sym = d.get("sym")
        if not sym:
            self._dab_one(pt, pressure)
            return
        a = math.radians(self.opts.angle)
        for t in sym:            # the same dab at each mirrored / turned place, its tip turned to match
            q = t.map(pt)
            if self.tool == "pencil":
                q = QPointF(math.floor(q.x()) + 0.5, math.floor(q.y()) + 0.5)
            v = t.map(QPointF(math.cos(a), -math.sin(a))) - t.map(QPointF(0, 0))
            self._dab_one(q, pressure, math.degrees(math.atan2(-v.y(), v.x())))

    def _sym_rect(self, rect):
        """A stroke's dirty rectangle, plus its mirrored copies."""
        sym = self.drag.get("sym") if self.drag else None
        if not sym:
            return rect
        out = QRectF(rect)
        for t in sym:
            out = out.united(t.mapRect(QRectF(rect)))
        return out.toAlignedRect().adjusted(-1, -1, 1, 1)

    def _dab_one(self, pt, pressure=1.0, angle=None):
        d = self.drag
        o = self.opts
        tool = self.tool
        angle = o.angle if angle is None else angle
        dia = brushes.diameter(o, tool, pressure)
        aliased = tool == "pencil"
        if "capped" in d:
            al = brushes.tip_alpha(dia, 1.0 if aliased else o.hardness, aliased, angle, o.roundness)
            x0, y0 = brushes.tip_origin(pt, al.shape[1], al.shape[0])
            d["capped"].dab(al, x0, y0, brushes.opacity_cap(o, tool, pressure))
            return
        p = QPainter(d["stroke"])
        if tool == "clone":
            tip = brush_tip(dia, o.hardness, QColor(0, 0, 0), False, angle, o.roundness)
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
            tip = brush_tip(max(1.0, dia) if aliased else dia, 1.0 if aliased else o.hardness, d["color"], aliased,
                            angle, o.roundness)
            if aliased:
                p.drawImage(QPoint(int(math.floor(pt.x() - tip.width() / 2 + 0.5)),
                                   int(math.floor(pt.y() - tip.height() / 2 + 0.5))), tip)
            else:
                p.drawImage(QPointF(pt.x() - tip.width() / 2, pt.y() - tip.height() / 2), tip)
        p.end()

    def _stroke_to(self, pt, first=False, pressure=None):
        d = self.drag
        if self.tool == "pencil":
            pt = QPointF(math.floor(pt.x()) + 0.5, math.floor(pt.y()) + 0.5)
        if pressure is None:
            pressure = self._pressure
        last = d["last"]
        p0 = d.get("p_last", pressure)
        dist = QLineF(last, pt).length()
        dirty = self._sym_rect(self._dab_rect(last).united(self._dab_rect(pt)))
        if dist == 0:
            if first:
                self._dab(pt, pressure)
            d["p_last"] = pressure
            return
        step = d["retouch"].spacing() if "retouch" in d else None
        d["residue"] = brushes.walk(self.opts, self.tool, last, pt, p0, pressure, d["residue"],
                                    d.get("rng") or random, self._dab, step)
        d["last"] = pt
        d["p_last"] = pressure
        self._last_stroke_end = pt
        self._apply_stroke(dirty)

    def _apply_stroke(self, rect):
        d = self.drag
        rect = rect.intersected(self.doc.rect)
        if rect.isEmpty():
            return
        self._last_stroke_end = d["last"]
        img = d["img"]
        if "retouch" in d:
            rs = d["retouch"]
            r = rs.image_rect(rect.left(), rect.top(), rect.right() + 1, rect.bottom() + 1)
            if r is None:
                return
            p = QPainter(img)
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.drawImage(r[0], r[1], ops.to_qimage(rs.straight(*r)))
            p.end()
            d.setdefault("bounds", rect)
            d["bounds"] = d["bounds"].united(rect)
            self._set_preview(img, rect)
            return
        if "capped" in d:
            d["capped"].paint(d["stroke"], rect, d["color"])
        p = QPainter(img)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawImage(rect.topLeft(), d["base"], rect)
        if self.doc.selection is not None:
            p.setClipPath(self.doc.selection)
        p.setOpacity(self.opts.opacity)
        if self.tool == "heal":
            p.setOpacity(0.4)       # show where will be healed; the healing happens on release
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        elif self.tool == "eraser" and not self.doc.editing_mask:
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

    # ------------------------------------------------------------ spot healing
    def _finish_heal(self, d):
        """Replace the painted-over area with texture from nearby (see heal.py)."""
        mask = ops.to_array(d["stroke"])[..., 3].astype(np.float32) / 255.0
        painted = mask > 0.02
        sel = self.doc.selection_mask()
        if sel is not None:
            mask *= sel.astype(np.float32) / 255.0
        if not (mask > 0.02).any():
            self._cancel_preview()
            return
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            out = spot_heal(ops.to_array(d["base"]), mask, keep_alpha=self.doc.target_locked, avoid=painted)
        finally:
            QGuiApplication.restoreOverrideCursor()
        self._commit("Spot Healing Brush", ops.to_qimage(out))

    # ------------------------------------------------------------ magic eraser
    def _magic_erase(self, pt):
        """Erase the area of similar colour around the click (like the Paint Bucket, but erasing)."""
        x, y = int(pt.x()), int(pt.y())
        d, o = self.doc, self.opts
        if not (0 <= x < d.width and 0 <= y < d.height):
            return
        src = d.composite() if o.sample_merged else d.target
        mask = ops.flood_mask(ops.to_array(src), x, y, o.tolerance, o.contiguous)
        if not mask.any():
            return
        alpha = mask.astype(np.float32)
        if o.antialias:
            # soften the edge by a pixel
            p = np.pad(alpha, 1, mode="edge")
            alpha = sum(p[dy:dy + d.height, dx:dx + d.width] for dy in range(3) for dx in range(3)) / 9.0
        a = np.zeros((d.height, d.width, 4), np.uint8)
        a[..., 3] = np.clip(alpha * 255 + 0.5, 0, 255).astype(np.uint8)
        stamp = ops.to_qimage(a)
        out = QImage(d.target).copy()
        p = QPainter(out)
        if d.selection is not None:
            p.setClipPath(d.selection)
        p.setOpacity(o.opacity)
        if d.editing_mask or d.target_locked:
            # can't make pixels transparent here: paint the background colour instead
            col = new_image(d.width, d.height)
            col.fill(o.secondary if not d.editing_mask else QColor(0, 0, 0))
            q = QPainter(col)
            q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            q.drawImage(0, 0, stamp)
            q.end()
            p.setCompositionMode(QPainter.CompositionMode_SourceAtop if d.target_locked
                                 else QPainter.CompositionMode_SourceOver)
            p.drawImage(0, 0, col)
        else:
            p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
            p.drawImage(0, 0, stamp)
        p.end()
        self._commit("Magic Eraser", out)

    # ------------------------------------------------------------ fill
    def _fill(self, pt):
        x, y = int(pt.x()), int(pt.y())
        if not (0 <= x < self.doc.width and 0 <= y < self.doc.height):
            return
        src = self.doc.composite() if self.opts.sample_merged else self.doc.target
        arr = ops.to_array(src)
        mask = ops.flood_mask(arr, x, y, self.opts.tolerance, self.opts.contiguous)
        h, w = mask.shape
        o = self.opts
        if o.fill_source == "pattern":
            spec = patlib.clean_spec(dict(o.fill_pattern, color1=o.primary.name(), color2=o.secondary.name()))
            fill = patlib.render(spec, w, h).copy()
            fill[..., 3] = (fill[..., 3].astype("uint16") * mask).astype("uint8")
        else:
            fill = arr.copy()
            c = o.primary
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
        kind = o.gradient
        stops = gradlib.qt_stops(o.gradient_def, o.primary, o.secondary, o.gradient_reverse, kind == "reflected")
        if kind == "radial":
            g = QRadialGradient(a, max(1.0, QLineF(a, b).length()))
        elif kind == "conical":
            g = QConicalGradient(a, QLineF(a, b).angle())
        elif kind == "reflected":
            g = QLinearGradient(a - (b - a), b)
        else:
            g = QLinearGradient(a, b)
        g.setStops(stops)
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
    def _shape_path(self, tool, a, b, constrain=False, centre=False):
        if centre:
            a = a - (b - a)          # Alt: the drag starts at the centre
        if constrain and tool in shapelib.BOX_SHAPES + ("rect_select", "ellipse_select"):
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
        elif tool in shapelib.BOX_SHAPES:
            o = self.opts
            path = shapelib.shape_path(tool, r, o.corner_radius, o.sides, o.star_points, o.star_inner,
                                       o.custom_shape)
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
            path = self._shape_path(tool, a, b, shift, d.get("centre", False))
            if o.shape_mode in ("fill", "both"):
                p.fillPath(path, o.primary)
            if o.shape_mode in ("stroke", "both"):
                p.strokePath(path, pen)
        p.end()
        self._set_preview(out)

    # ------------------------------------------------------------ selection tools
    def _sel_shape(self):
        """The shape a selection drag draws: Object Selection draws a box or a lasso."""
        if self.tool == "object_select":
            return "lasso" if self.opts.object_mode == "lasso" else "rect_select"
        return self.tool

    def _finish_select(self, d):
        mode = d["mode"]
        tool = self._sel_shape()
        if tool == "lasso":
            path = d["path"]
            path.closeSubpath()
            if path.boundingRect().width() < 2 and path.boundingRect().height() < 2:
                path = None
        else:
            r = QRectF(d["start"], d["end"]).normalized()
            path = d["path"] if (r.width() >= 1 and r.height() >= 1) else None
        if self.tool == "object_select":
            self._find_object(path, mode)
            return
        if path is None:
            if mode == "new":
                self.doc.deselect()
            self.viewport().update()
            return
        self.doc.combine_selection(path, mode, {"rect_select": "Rectangular Marquee", "ellipse_select": "Elliptical Marquee",
                                                "lasso": "Lasso"}[tool])
        self.viewport().update()

    def _find_object(self, path, mode):
        """Object Selection: select the object inside the box or lasso `path`."""
        from .objectselect import find_object
        doc = self.doc
        region = None
        if path is not None:
            region = path_to_mask(path, doc.width, doc.height) >= 128
        if region is None or region.sum() < 16:
            self.tool_hint.emit("Drag a box round the object you want to select.")
            self.viewport().update()
            return
        self.viewport().setCursor(Qt.WaitCursor)
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            src = doc.composite() if self.opts.sample_merged else doc.target
            found = find_object(ops.to_array(src), region) >= 0.5
            obj = mask_to_path(found) if found.any() else None
        finally:
            QGuiApplication.restoreOverrideCursor()
            self._update_cursor()
        if obj is None:
            self.tool_hint.emit("No object found there. Try a box that takes in all of it, with a little "
                                "background round the edge.")
            self.viewport().update()
            return
        doc.combine_selection(obj, mode, "Object Selection")
        self.viewport().update()

    # ------------------------------------------------------------ polygonal lasso
    def _poly_click(self, pt, pos, mods):
        pt = QPointF(max(0.0, min(float(self.doc.width), pt.x())), max(0.0, min(float(self.doc.height), pt.y())))
        if self.poly is None:
            self.poly = {"points": [pt], "mode": self._sel_mode(mods)}
            self.tool_hint.emit("Click to add corners. Click the first point, double-click or press Enter to "
                                "close; Backspace removes the last corner, Esc cancels.")
            self.viewport().update()
            return
        pts = self.poly["points"]
        if len(pts) >= 3 and QLineF(self.view_transform().map(pts[0]), pos).length() <= 8:
            self.finish_poly()
            return
        if mods & Qt.ShiftModifier:
            pt = _snap45(pts[-1], pt)
        if QLineF(pts[-1], pt).length() >= 0.5:
            pts.append(pt)
        self.viewport().update()

    def finish_poly(self):
        poly, self.poly = self.poly, None
        if poly is None:
            return
        pts = poly["points"]
        if len(pts) >= 3:
            path = QPainterPath()
            path.addPolygon(QPolygonF(pts))
            path.closeSubpath()
            r = path.boundingRect()
            if r.width() >= 1 and r.height() >= 1:
                self.doc.combine_selection(path, poly["mode"], "Polygonal Lasso")
        elif poly["mode"] == "new":
            self.doc.deselect()
        self.viewport().update()

    def cancel_poly(self):
        self.poly = None
        self.viewport().update()

    def _paint_poly(self, p, tr):
        pts = [tr.map(q) for q in self.poly["points"]]
        path = QPainterPath(pts[0])
        for q in pts[1:]:
            path.lineTo(q)
        if self.mouse_doc is not None:
            m = self.mouse_doc
            if QGuiApplication.keyboardModifiers() & Qt.ShiftModifier:
                m = _snap45(self.poly["points"][-1], m)
            path.lineTo(tr.map(m))
        self._ants(p, path)
        if len(pts) >= 3:
            # the first point: click it to close
            p.setPen(QPen(QColor(0, 0, 0, 200), 1))
            p.setBrush(QColor("white"))
            p.drawEllipse(pts[0], 4, 4)

    # ------------------------------------------------------------ quick selection
    def _begin_quick(self, pt, mods):
        mode = self._sel_mode(mods)
        if mode == "new" and self.doc.selection is not None:
            mode = "add"            # after the first stroke, painting adds (Alt subtracts)
        src = self.doc.composite() if self.opts.sample_merged else self.doc.target
        qs = QuickSelect(ops.to_array(src), self.opts.size)
        overlay = QImage(self.doc.width, self.doc.height, QImage.Format_ARGB32_Premultiplied)
        overlay.fill(Qt.transparent)
        self.drag = {"kind": "quick", "qs": qs, "mode": mode, "last": pt, "residue": 0.0, "overlay": overlay}
        self._quick_dab(pt)

    def _quick_dab(self, pt):
        d = self.drag
        r = d["qs"].dab(pt.x(), pt.y())
        if r is None:
            return
        x0, y0, x1, y1 = r
        m = d["qs"].mask[y0:y1, x0:x1]
        a = np.zeros(m.shape + (4,), np.uint8)
        col = (220, 60, 60) if d["mode"] == "subtract" else (40, 120, 255)
        a[m] = col + (255,)
        p = QPainter(d["overlay"])
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawImage(x0, y0, ops.to_qimage(a))
        p.end()
        self.viewport().update()

    def _quick_to(self, pt):
        d = self.drag
        last = d["last"]
        dist = QLineF(last, pt).length()
        if dist == 0:
            return
        spacing = max(1.0, self.opts.size * 0.25)
        t = spacing - d["residue"]
        while t <= dist:
            self._quick_dab(last + (pt - last) * (t / dist))
            t += spacing
        d["residue"] = dist - (t - spacing)
        d["last"] = pt

    def _finish_quick(self, d):
        mask = d["qs"].result()
        if mask.any():
            self.viewport().setCursor(Qt.WaitCursor)
            try:
                path = mask_to_path(mask)
            finally:
                self._update_cursor()
            self.doc.combine_selection(path, d["mode"], "Quick Selection")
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
    def _begin_group_move(self, pt):
        """Dragging a group with the Move tool moves all of its layers (and their masks)."""
        d = self.doc
        g = d.active
        parts = {j: (d.layers[j].image, d.layers[j].mask) for j in range(d.block_start(g), g)
                 if not d.layers[j].is_group}
        self.drag = {"kind": "move", "group": parts, "start": pt, "delta": QPoint(0, 0)}

    def _preview_group_move(self, delta):
        d = self.drag
        d["delta"] = delta
        ov = {}
        for j, (img, mask) in d["group"].items():
            l = self.doc.layers[j]
            moved = []
            for src, blank in ((img, new_image), (mask, new_mask)):
                if src is None:
                    moved.append(None)
                    continue
                out = blank(self.doc.width, self.doc.height)
                p = QPainter(out)
                p.drawImage(delta, src)
                p.end()
                moved.append(out)
            if l.adjust is not None or l.fill is not None:
                ov[j] = moved[1]                       # its mask is what's being edited
            elif moved[1] is not None:
                ov[j] = (moved[0], moved[1])
            else:
                ov[j] = moved[0]
        self.override = ov
        self.doc.composite(self.doc.rect, self.override, self.comp)
        self.viewport().update()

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
        if "group" in d:
            self._preview_group_move(delta)
            return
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
        if "group" in d:
            self.override = None
            self.doc.transform_layer(QTransform.fromTranslate(delta.x(), delta.y()), "Move", smooth=False)
            return
        l = self.doc.layer
        if (l.text is not None or l.smart is not None) and not l.editing_mask and self.doc.selection is None:
            # a whole text layer moves its text, so it stays editable (a smart object: redrawn from its source)
            self.override = None
            self.doc.transform_layer(QTransform.fromTranslate(delta.x(), delta.y()), "Move")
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
        if not self.doc.shown(self.doc.active):
            return
        if self.doc.layer.is_group:
            self._begin_group_move(QPointF(0, 0))
        else:
            self._begin_move(QPointF(0, 0))
        d = self.drag
        self._preview_move(QPoint(dx, dy))
        self.drag = None
        self._finish_move(d)

    # ------------------------------------------------------------ text on the canvas
    # Typing goes into a TextEditor. An existing text layer is previewed through `override`, so its blend
    # mode, opacity, mask and the layers above it still apply; new text is drawn on top until it's committed.
    def text_layer_at(self, pt):
        """The text layer a Text tool click at `pt` edits: the active layer if it's text under the click,
        otherwise the topmost visible text layer there, or None."""
        doc = self.doc
        order = [doc.active] + [i for i in reversed(range(len(doc.layers))) if i != doc.active]
        for i in order:
            l = doc.layers[i]
            if l.text is not None and l.visible and textlib.hit(l.text, pt):
                return i
        return None

    def new_text_info(self, pt=None):
        o = self.opts
        info = textlib.default_info(o.primary, o.text_family or None, o.text_size)
        info.update(bold=o.text_bold, italic=o.text_italic, align=o.text_align, aa=o.text_aa)
        if pt is not None:
            lay = textlib.Layout(info)
            # the first line is centred on the click, the caret just right of it
            info["matrix"] = QTransform.fromTranslate(round(pt.x() - textlib.PAD),
                                                      round(pt.y() - textlib.PAD - lay.ls / 2))
        return info

    def begin_text(self, pt=None, index=None, select_all=False):
        """Start typing: into text layer `index`, or new text at `pt`."""
        if self.text_edit is not None:
            self.commit_text()
        if self.xform is not None:
            self.apply_transform()
        if self.drag is not None:
            self._cancel_drag()
        doc = self.doc
        self._text_internal = True
        try:
            if index is not None:
                if doc.active != index:
                    doc.set_active(index)
                if doc.editing_mask:
                    doc.set_edit_mask(False)
                ed = TextEditor(doc.layers[index].text, index, select_all)
                if pt is not None and not select_all:
                    i = textlib.Layout(ed.info).hit(_local(ed.info, pt))
                    ed.set_cursor(i)
            else:
                ed = TextEditor(self.new_text_info(pt))
        finally:
            self._text_internal = False
        self.text_edit = ed
        self._caret_on = True
        self.caret_timer.start()
        self._text_updated()
        self.setFocus()
        self.text_state.emit(True)
        self.tool_hint.emit("Type your text. Esc or a click outside finishes it; Ctrl+Z undoes typing.")
        return True

    def _text_hit(self, pt, clamp=False):
        """Character index for a document point, or None when it's outside the text's box."""
        ed = self.text_edit
        lay = ed.layout()
        local = _local(ed.info, pt)
        if local is None:
            return None
        if not clamp and not lay.box.adjusted(-6, -6, 6, 6).contains(local):
            return None
        return lay.hit(local)

    def _text_updated(self, redraw=True):
        """Show the text as it is now: re-render an existing layer's preview, restart the caret blink."""
        ed = self.text_edit
        self._caret_on = True
        self.caret_timer.start()
        if redraw and ed.index is not None:
            doc = self.doc
            self.override = {ed.index: textlib.render_layer(ed.info, doc.width, doc.height)}
            self.comp = doc.composite(override=self.override)
        self.viewport().update()

    def _blink(self):
        if self.text_edit is None:
            self.caret_timer.stop()
            return
        self._caret_on = not self._caret_on
        self.viewport().update()

    def set_text_style(self, **kw):
        """Change the font, size, style, alignment, colour or smoothing of the text being typed."""
        ed = self.text_edit
        if ed is None:
            return
        ed.info.update(kw)
        self._text_updated()

    def _text_color_from_palette(self):
        if self.text_edit is not None:
            self.set_text_style(color=self.opts.primary.name(QColor.HexArgb))

    def commit_text(self):
        ed = self.text_edit
        if ed is None:
            return
        self._end_text()
        doc = self.doc
        self._text_internal = True
        try:
            if ed.index is None:
                if ed.text.strip():
                    doc.add_text_layer(ed.info)
            elif ed.index < len(doc.layers) and doc.layers[ed.index].text is not None:
                if not ed.text.strip():
                    # emptied: the layer goes, as in Photoshop
                    doc.set_active(ed.index)
                    if not doc.delete_layer():
                        doc.set_text(ed.info, ed.index)
                elif ed.changed():
                    doc.set_text(ed.info, ed.index)
        finally:
            self._text_internal = False
        self.comp = doc.composite()
        self.viewport().update()

    def cancel_text(self, why=None):
        if self.text_edit is None:
            return
        self._end_text()
        self.comp = self.doc.composite()
        self.viewport().update()
        if why:
            self.tool_hint.emit(why)

    def _end_text(self):
        self.text_edit = None
        self.caret_timer.stop()
        if self.drag is not None and self.drag.get("kind") == "text_select":
            self.drag = None
        self.override = None
        self.text_state.emit(False)

    def hideEvent(self, e):
        # switching to another document's tab finishes the text here
        if self.text_edit is not None:
            self.commit_text()
        super().hideEvent(e)

    # ------------------------------------------------------------ free transform
    # The content keeps its pixels until Apply; meanwhile `xform["quad"]` (where the four corners of the
    # source box go: top-left, top-right, bottom-right, bottom-left) drives a preview.
    HANDLE_PARAMS = [(0, 0), (1, 0), (1, 1), (0, 1), (0.5, 0), (1, 0.5), (0.5, 1), (0, 0.5)]

    def transforming_path(self):
        """Whether Ctrl+T would transform the path (a path tool with a drawn path) rather than pixels."""
        vp = self.doc.vpath
        return self.tool in PATH_TOOLS and vp is not None and not pathlib.is_empty(vp)

    def begin_transform(self, whole=False):
        """Free Transform. `whole`: the whole layer even when there's a selection (straight after Place)."""
        if self.xform is not None:
            return True
        if self.drag is not None:
            self._cancel_drag()
        if self.crop_rect is not None:
            self.cancel_crop()
        if self.transforming_path():
            return self._begin_path_transform()
        doc = self.doc
        layer = doc.layer
        if layer.is_group:
            self.tool_hint.emit("Free Transform works on one layer at a time. Drag with the Move tool to move "
                                "the whole group.")
            return False
        if not layer.visible:
            self.tool_hint.emit("The current layer is hidden. Show it to transform it.")
            return False
        base = QImage(doc.target)
        sel = None if whole else doc.selection
        if sel is not None:
            src = doc.selection_bounds()
            piece = new_image(doc.width, doc.height)
            p = QPainter(piece)
            p.setClipPath(sel)
            p.drawImage(0, 0, base)
            p.end()
            hole = base.copy()
            p = QPainter(hole)
            p.setClipPath(sel)
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.fillRect(doc.rect, Qt.transparent)
            p.end()
        else:
            if layer.editing_mask:
                src = doc.rect
                hole = new_mask(doc.width, doc.height)
            else:
                b = ops.bbox(ops.to_array(base)[..., 3] > 0)
                if b is None:
                    self.tool_hint.emit("The layer is empty: there's nothing to transform.")
                    return False
                src = QRect(*b)
                hole = new_image(doc.width, doc.height)
            piece = base
        if src.isEmpty():
            return False
        r = QRectF(src)
        # crop the moving piece to its box so each preview only draws what moves
        self.xform = {
            "src": r, "quad": [r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft()],
            "piece": piece.copy(src), "hole": hole, "sel": sel, "angle": 0.0, "smooth": True,
            "mask": layer.mask if (sel is None and not layer.editing_mask) else None,
            "layer": doc.active, "editing_mask": layer.editing_mask, "dirty": QRectF(doc.rect), "warp": None,
        }
        self.transform_state.emit(True)
        self._preview_transform()
        self._update_cursor()
        self.tool_hint.emit("Drag a handle to resize, outside the box to rotate, inside to move. "
                            "Enter applies, Esc cancels.")
        return True

    def _begin_path_transform(self):
        """Free Transform for the active path: the selected points (with their handles), or all of it."""
        self.finish_pen()
        doc = self.doc
        vp = doc.vpath
        subs = vp["subs"]
        nodes = sorted(self.path_sel) or [(s, n) for s, sub in enumerate(subs) for n in range(len(sub["nodes"]))]
        some = bool(self.path_sel) and len(nodes) < sum(len(sub["nodes"]) for sub in subs)
        if some:      # the box goes round the chosen points; their handles come along
            pts = [pathlib.anchor(subs[s]["nodes"][n]) for s, n in nodes]
            r = QPolygonF(pts).boundingRect()
        else:         # round the curve itself, not its handles
            r = pathlib.to_qpath(vp).boundingRect()
        if r.isNull() and r.width() == 0 and r.height() == 0 and not nodes:
            return False
        # a straight line (or one point) has no height or width: give the box some so it can turn and grow
        if r.width() < 1:
            r.adjust(-0.5, 0, 0.5, 0)
        if r.height() < 1:
            r.adjust(0, -0.5, 0, 0.5)
        self.xform = {
            "kind": "path", "src": r, "quad": [r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft()],
            "path0": pathlib.copy_path(vp), "preview": pathlib.copy_path(vp), "nodes": nodes,
            "index": doc.active_path, "points": some, "sel": None, "angle": 0.0, "smooth": True,
            "layer": None, "editing_mask": doc.editing_mask, "dirty": QRectF(r),
        }
        self.transform_state.emit(True)
        self._preview_transform()
        self._update_cursor()
        self.tool_hint.emit(("Transforming the selected points. " if some else "Transforming the path. ") +
                            "Drag a handle to resize, outside the box to rotate, inside to move. "
                            "Enter applies, Esc cancels.")
        return True

    def _transformed_path(self, m):
        x = self.xform
        out = pathlib.copy_path(x["path0"])
        for s, n in x["nodes"]:
            nd = out["subs"][s]["nodes"][n]
            for k in (0, 2, 4):
                q = m.map(QPointF(nd[k], nd[k + 1]))
                nd[k], nd[k + 1] = q.x(), q.y()
        return out

    def transform_matrix(self, quad=None):
        x = self.xform
        quad = quad or x["quad"]
        r = x["src"]
        t = QTransform()
        ok = QTransform.quadToQuad(QPolygonF([r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft()]),
                                   QPolygonF(quad), t)
        return t if ok else None

    def _render_transform(self, m, smooth):
        """(pixels, carried mask or None) with the transform applied."""
        x = self.xform
        src = x["src"]
        out = x["hole"].copy()
        p = QPainter(out)
        p.setRenderHint(QPainter.SmoothPixmapTransform, smooth)
        p.setTransform(QTransform.fromTranslate(src.x(), src.y()) * m)
        p.drawImage(0, 0, x["piece"])
        p.end()
        mask = None
        if x["mask"] is not None:
            mask = new_mask(self.doc.width, self.doc.height)
            p = QPainter(mask)
            p.setRenderHint(QPainter.SmoothPixmapTransform, smooth)
            p.setTransform(m)
            p.drawImage(0, 0, x["mask"])
            p.end()
        return out, mask

    def _preview_transform(self):
        x = self.xform
        m = self.transform_matrix()
        if m is None and x.get("warp") is None:
            return
        if x.get("kind") == "path":
            x["preview"] = self._transformed_path(m)
            self.viewport().update()
            return
        dragging = self.drag is not None
        if x.get("warp") is not None:
            w = x["warp"]
            big = x["piece"].width() * x["piece"].height() > 1_000_000
            n = min(warplib.mesh_size(w["ctrl"]), 20) if dragging else None
            out, mask = self._render_warp(x["smooth"] and not (big and dragging), n)
            x["quad"] = warplib.corners(w["ctrl"])
            if x["sel"] is not None:
                w["sel_preview"] = warplib.warp_path(x["sel"], x["src"], w["ctrl"])
            now = warplib.bounds(w["ctrl"])
        else:
            big = x["piece"].width() * x["piece"].height() > 4_000_000
            out, mask = self._render_transform(m, x["smooth"] and not (big and dragging))
            now = QPolygonF(x["quad"]).boundingRect()
        self.override = {x["layer"]: (out, mask) if mask is not None else out}
        # redraw only what changed: where the content was, was last frame, and is now
        rect = x["dirty"].united(now).united(x["src"]).toAlignedRect().adjusted(-2, -2, 2, 2)
        x["dirty"] = now
        if mask is not None:
            rect = self.doc.rect
        self.doc.composite(rect, self.override, self.comp)
        self.viewport().update()

    def set_transform_smooth(self, on):
        if self.xform is not None:
            self.xform["smooth"] = on
            self._preview_transform()

    def apply_transform(self):
        x = self.xform
        if x is None:
            return
        if self.drag is not None and self.drag.get("kind") == "xform":
            self.drag = None
        m = self.transform_matrix()
        r = x["src"]
        if x.get("warp") is not None:
            if np.abs(x["warp"]["ctrl"] - warplib.grid_from_transform(r)).max() < 1e-6:
                self.cancel_transform()
            else:
                self._apply_warp()
            return
        unchanged = all(QLineF(a, b).length() < 1e-6 for a, b in
                        zip(x["quad"], [r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft()]))
        if m is None or unchanged:
            self.cancel_transform()
            return
        if x.get("kind") == "path":
            doc = self.doc
            self._xform_internal = True
            try:
                if x["index"] == doc.active_path and x["index"] is not None:
                    doc.path_edit("Transform Points" if x["points"] else "Transform Path")
                    new = self._transformed_path(m)
                    new["name"] = doc.paths[x["index"]]["name"]
                    doc.paths[x["index"]] = new
                    self.xform = None
                    doc.paths_changed.emit()
                else:
                    self.xform = None
            finally:
                self._xform_internal = False
                self.transform_state.emit(False)
                self._update_cursor()
                self.viewport().update()
            return
        out, mask = self._render_transform(m, x["smooth"])
        doc = self.doc
        self._xform_internal = True
        try:
            l = doc.layers[x["layer"]]
            if (l.text is not None or l.smart is not None) and x["sel"] is None and not x["editing_mask"]:
                # a whole text layer: the text is redrawn through the transform, sharp and still editable
                # (a smart object: redrawn from its original pixels)
                self.xform = None
                self.override = None
                doc.transform_layer(m, "Free Transform", x["smooth"])
                return
            doc.checkpoint("Free Transform")
            self.xform = None
            self.override = None
            if mask is not None:
                doc.layer.mask = mask
            if x["sel"] is not None:
                doc.set_selection(m.map(x["sel"]), record=False)
            doc.set_layer_image(out)
        finally:
            self._xform_internal = False
            if self.xform is None:
                self.transform_state.emit(False)
                self._update_cursor()
                self.viewport().update()

    def cancel_transform(self, why=None):
        x = self.xform
        if x is None:
            return
        self.xform = None
        if self.drag is not None and self.drag.get("kind") == "xform":
            self.drag = None
        if x.get("kind") != "path":
            self.override = None
            self.comp = self.doc.composite()
        self.transform_state.emit(False)
        self._update_cursor()
        self.viewport().update()
        if why:
            self.tool_hint.emit(why)

    def _xform_view_quad(self):
        tr = self.view_transform()
        return [tr.map(q) for q in self.xform["quad"]]

    def _xform_handles(self):
        """Handle positions in view coordinates, in HANDLE_PARAMS order."""
        return _quad_handles(self._xform_view_quad())

    # The Move tool's "Show Transform Controls": a box around what Free Transform would take. Dragging one of
    # its handles (or just outside a corner, to rotate) starts Free Transform there; inside it moves as usual.
    def _controls_rect(self):
        if not (self.tool == "move" and self.opts.show_controls and self.xform is None
                and self.crop_rect is None):
            return None
        d = self.drag
        if d is not None and d.get("kind") != "move":
            return None
        doc = self.doc
        if not doc.layer.visible:
            return None
        key = (doc.active, doc.editing_mask, doc.selection is not None)
        if self._controls_cache is None or self._controls_cache[0] != key:
            if doc.selection is not None:
                r = QRectF(doc.selection_bounds())
            elif doc.editing_mask:
                r = QRectF(doc.rect)
            else:
                b = ops.bbox(ops.to_array(doc.target)[..., 3] > 0)
                r = QRectF(QRect(*b)) if b is not None else QRectF()
            self._controls_cache = (key, r)
        r = self._controls_cache[1]
        if r.isEmpty():
            return None
        if d is not None:
            r = r.translated(QPointF(d["delta"]))
        return r

    def _controls_quad(self):
        if self.doc.layer.is_group:
            return None
        r = self._controls_rect()
        if r is None:
            return None
        tr = self.view_transform()
        return [tr.map(c) for c in (r.topLeft(), r.topRight(), r.bottomRight(), r.bottomLeft())]

    def _controls_hit(self, pos):
        """Handle index, 'rotate' (just outside a corner) or None for a view position."""
        if self.drag is not None:
            return None
        q = self._controls_quad()
        if q is None:
            return None
        for i, h in enumerate(_quad_handles(q)):
            if abs(h.x() - pos.x()) <= 7 and abs(h.y() - pos.y()) <= 7:
                return i
        if not QPolygonF(q).containsPoint(pos, Qt.OddEvenFill) and \
                any(QLineF(c, pos).length() <= 22 for c in q):
            return "rotate"
        return None

    def _xform_hit(self, pos):
        """'handle', index | 'move' | 'rotate' for a view position. Warping: 'point', (row, col) |
        'surface', (u, v) | 'none'."""
        w = self.xform.get("warp")
        if w is not None:
            tr = self.view_transform()
            best = None
            for j in range(4):
                for i in range(4):
                    c = tr.map(QPointF(*w["ctrl"][j, i]))
                    d = max(abs(c.x() - pos.x()), abs(c.y() - pos.y()))
                    if d <= 7 and (best is None or d < best[0]):
                        best = (d, (j, i))
            if best is not None:
                return "point", best[1]
            pt = self.to_doc(pos)
            uv = warplib.locate(w["ctrl"], pt.x(), pt.y(), tol=2.0 / max(self.zoom, 1e-9))
            return ("surface", uv) if uv is not None else ("none", None)
        for i, h in enumerate(self._xform_handles()):
            if abs(h.x() - pos.x()) <= 7 and abs(h.y() - pos.y()) <= 7:
                return "handle", i
        if QPolygonF(self._xform_view_quad()).containsPoint(pos, Qt.OddEvenFill):
            return "move", None
        return "rotate", None

    def _xform_cursor(self, pos):
        kind, i = self._xform_hit(pos)
        if kind == "point":
            return Qt.PointingHandCursor
        if kind == "none":
            return Qt.ArrowCursor
        if kind in ("move", "surface"):
            return Qt.SizeAllCursor
        if kind == "rotate":
            return _rotate_cursor()
        return _handle_cursor(self._xform_handles()[i], self._xform_view_quad())

    def _xform_press(self, pos, pt, mods):
        x = self.xform
        kind, i = self._xform_hit(pos)
        self.drag = {"kind": "xform", "mode": kind, "handle": i, "start": pt, "quad0": list(x["quad"]),
                     "angle0": x["angle"]}
        if x.get("warp") is not None:
            self.drag["ctrl0"] = x["warp"]["ctrl"].copy()

    def _xform_drag(self, pt, mods):
        d = self.drag
        x = self.xform
        q0 = d["quad0"]
        shift, alt, ctrl = (bool(mods & Qt.ShiftModifier), bool(mods & Qt.AltModifier),
                            bool(mods & Qt.ControlModifier))
        delta = pt - d["start"]
        self._snap_hits = []
        w = x.get("warp")
        if w is not None:
            if d["mode"] == "none":
                return
            dv = np.array([delta.x(), delta.y()])
            if d["mode"] == "point":
                j, i = d["handle"]
                ctrl = d["ctrl0"].copy()
                ctrl[j, i] += dv
                if (j, i) in WARP_CORNERS and not alt:
                    # a corner brings its handles along, as a curve's point does (Alt: just the corner)
                    for (jj, ii) in dict(WARP_HANDLE_LINKS)[(j, i)]:
                        ctrl[jj, ii] += dv
            else:
                ctrl = warplib.drag_surface(d["ctrl0"], *d["handle"], dv)
            w["ctrl"] = ctrl
            w["style"] = "Custom"
            self._preview_transform()
            return
        if d["mode"] == "move":
            axes = "xy"
            if shift:
                delta = QPointF(delta.x(), 0) if abs(delta.x()) >= abs(delta.y()) else QPointF(0, delta.y())
                axes = "x" if delta.y() == 0 else "y"
            if self.prefs.snap:
                delta += self.snap_box(QPolygonF(q0).boundingRect().translated(delta), {x["layer"]}, axes)
            x["quad"] = [q + delta for q in q0]
        elif d["mode"] == "rotate":
            c = sum(q0, QPointF()) / 4
            a0 = math.atan2(d["start"].y() - c.y(), d["start"].x() - c.x())
            a1 = math.atan2(pt.y() - c.y(), pt.x() - c.x())
            total = d["angle0"] + math.degrees(a1 - a0)
            if shift:
                total = round(total / 15) * 15
            x["angle"] = total
            rot = QTransform().translate(c.x(), c.y()).rotate(total - d["angle0"]).translate(-c.x(), -c.y())
            x["quad"] = [rot.map(q) for q in q0]
        else:
            i = d["handle"]
            if self.prefs.snap:
                # snap where the handle itself would go, not the mouse (which grabbed it a little off-centre)
                h0 = _quad_handles(q0)[i]
                h = self.snap_point(h0 + delta, {x["layer"]})
                delta = h - h0
                pt = d["start"] + delta
            if ctrl:   # distort: a corner moves on its own; an edge moves both its corners (skew)
                quad = list(q0)
                for k in ((i,) if i < 4 else ((i - 4), (i - 3) % 4)):
                    quad[k] = q0[k] + delta
                x["quad"] = quad
            else:
                keep = shift != self.opts.keep_aspect
                x["quad"] = _scale_quad(q0, self.HANDLE_PARAMS[i], d["start"], pt, keep, alt) or q0
        self._preview_transform()

    # ------------------------------------------------------------ warp (part of free transform)
    def can_warp(self):
        return self.xform is not None and self.xform.get("kind") != "path"

    def set_warp(self, on):
        """Switch Free Transform to warping (a grid of points that bend the pixels) and back. The warp
        starts from the box as it is; switching back keeps its corners but drops the bend."""
        x = self.xform
        if not self.can_warp() or bool(on) == (x.get("warp") is not None):
            return
        if self.drag is not None and self.drag.get("kind") == "xform":
            self.drag = None
        if on:
            base = warplib.grid_from_transform(x["src"], self.transform_matrix())
            x["warp"] = {"ctrl": base.copy(), "base": base, "style": "Custom", "bend": 50}
            self.tool_hint.emit("Drag the points or the picture itself to bend it. Drag a corner to bring its "
                                "handles along (Alt: the corner alone). Enter applies, Esc cancels.")
        else:
            x["warp"] = None
            # straight sides between the warp's corners
            x["angle"] = -QLineF(x["quad"][0], x["quad"][1]).angle()
        self._preview_transform()
        self._update_cursor()
        self.viewport().update()
        self.warp_changed.emit()

    def set_warp_style(self, style, bend=None):
        """A preset bend (Arc, Arch, Bulge, Flag, Rise, Squeeze) of the box the warp started from."""
        x = self.xform
        if x is None or x.get("warp") is None:
            return
        w = x["warp"]
        if bend is not None:
            w["bend"] = bend
        w["style"] = style
        if style != "Custom":
            w["ctrl"] = warplib.styled(w["base"], style, w["bend"])
        self._preview_transform()
        self.viewport().update()

    def reset_warp(self):
        x = self.xform
        if x is None or x.get("warp") is None:
            return
        x["warp"]["ctrl"] = x["warp"]["base"].copy()
        x["warp"]["style"] = "Custom"
        self._preview_transform()
        self.viewport().update()
        self.warp_changed.emit()

    def _render_warp(self, smooth, n=None):
        """(pixels, carried mask or None) bent by the warp."""
        x = self.xform
        ctrl = x["warp"]["ctrl"]
        out = warplib.warp_over(x["piece"], x["src"], ctrl, x["hole"], smooth, n)
        mask = None
        if x["mask"] is not None:
            mask = warplib.warp_over(x["mask"].copy(x["src"].toAlignedRect()), x["src"], ctrl,
                                     new_mask(self.doc.width, self.doc.height), smooth, n)
        return out, mask

    def _apply_warp(self):
        x = self.xform
        out, mask = self._render_warp(x["smooth"])
        doc = self.doc
        self._xform_internal = True
        try:
            l = doc.layers[x["layer"]]
            if l.smart is not None and x["sel"] is None and not x["editing_mask"]:
                # a smart object keeps the warp and redraws from its source
                self.xform = None
                self.override = None
                doc.warp_smart(x["src"], x["warp"]["ctrl"], x["layer"], mask)
                return
            doc.checkpoint("Warp")
            if l.text is not None and not x["editing_mask"]:
                l.text = None                   # bent text is pixels from now on
            self.xform = None
            self.override = None
            if mask is not None:
                l.mask = mask
            if x["sel"] is not None:
                doc.set_selection(warplib.warp_path(x["sel"], x["src"], x["warp"]["ctrl"]), record=False)
            doc.set_layer_image(out)
            doc.layers_changed.emit()
        finally:
            self._xform_internal = False
            self.transform_state.emit(False)
            self._update_cursor()
            self.viewport().update()

    def flip_transform(self, horizontal=True):
        """Mirror what's being transformed across the middle of its box."""
        x = self.xform
        if x is None:
            return
        if x.get("warp") is not None:
            w = x["warp"]
            for k in ("ctrl", "base"):
                w[k] = w[k][:, ::-1].copy() if horizontal else w[k][::-1].copy()
            self._preview_transform()
            self.viewport().update()
            return
        q = x["quad"]
        x["quad"] = [q[1], q[0], q[3], q[2]] if horizontal else [q[3], q[2], q[1], q[0]]
        self._preview_transform()
        self.viewport().update()

    def rotate_transform(self, degrees):
        """Turn the box about its centre (90 for a quarter turn clockwise)."""
        x = self.xform
        if x is None:
            return
        c = sum(x["quad"], QPointF()) / 4
        rot = QTransform().translate(c.x(), c.y()).rotate(degrees).translate(-c.x(), -c.y())
        if x.get("warp") is not None:
            a = math.radians(degrees)
            m = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
            cc = np.array([c.x(), c.y()])
            for k in ("ctrl", "base"):
                x["warp"][k] = (x["warp"][k] - cc) @ m.T + cc
            self._preview_transform()
            self.viewport().update()
            return
        x["quad"] = [rot.map(q) for q in x["quad"]]
        x["angle"] += degrees
        self._preview_transform()
        self.viewport().update()

    def nudge_transform(self, dx, dy):
        x = self.xform
        if x.get("warp") is not None:
            for k in ("ctrl", "base"):
                x["warp"][k] = x["warp"][k] + (dx, dy)
            self._preview_transform()
            return
        x["quad"] = [q + QPointF(dx, dy) for q in x["quad"]]
        self._preview_transform()

    def transform_info(self):
        """'W 120%  H 80%  15°' for the label next to the box."""
        x = self.xform
        q, r = x["quad"], x["src"]
        w = QLineF(q[0], q[1]).length() / max(1e-9, r.width()) * 100
        h = QLineF(q[0], q[3]).length() / max(1e-9, r.height()) * 100
        ang = -QLineF(q[0], q[1]).angle()
        ang = (ang + 180) % 360 - 180
        return f"W {w:.0f}%   H {h:.0f}%   {ang:.1f}°".replace("-0.0°", "0.0°")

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


def _scale_quad(q0, handle, start, pt, keep_aspect, from_centre):
    """Scale the box `q0` by dragging the handle at `handle` (0..1 box coordinates) from `start` to `pt`.
    Works in the box's own axes, so it also scales a rotated or skewed box along its sides."""
    o, u, v = q0[0], q0[1] - q0[0], q0[3] - q0[0]
    det = u.x() * v.y() - u.y() * v.x()
    if abs(det) < 1e-9:
        return None

    def to_box(p):
        d = p - o
        return (d.x() * v.y() - d.y() * v.x()) / det, (u.x() * d.y() - u.y() * d.x()) / det

    hs, ht = handle
    ms, mt = to_box(pt)
    s0, t0 = to_box(start)
    ns, nt = hs + (ms - s0), ht + (mt - t0)
    ax, ay = (0.5, 0.5) if from_centre else (1 - hs, 1 - ht)
    fx = (ns - ax) / (hs - ax) if hs != ax else 1.0
    fy = (nt - ay) / (ht - ay) if ht != ay else 1.0
    if keep_aspect:
        if hs == ax:      # top / bottom edge: the width follows, centred
            fx, ax = fy, 0.5
        elif ht == ay:    # left / right edge: the height follows, centred
            fy, ay = fx, 0.5
        else:
            fx = fy = fx if abs(fx) >= abs(fy) else fy
    if abs(fx) < 1e-3 or abs(fy) < 1e-3:
        return None
    out = []
    for q in q0:
        s, t = to_box(q)
        s, t = ax + (s - ax) * fx, ay + (t - ay) * fy
        out.append(o + u * s + v * t)
    return out


_rot_cursor = []
WARP_CORNERS = {(0, 0), (0, 3), (3, 0), (3, 3)}
# each corner of the warp grid and the points that act as its handles (the two along its edges and the
# inner one diagonally in)
WARP_HANDLE_LINKS = [((0, 0), [(0, 1), (1, 0), (1, 1)]), ((0, 3), [(0, 2), (1, 3), (1, 2)]),
                     ((3, 0), [(3, 1), (2, 0), (2, 1)]), ((3, 3), [(3, 2), (2, 3), (2, 2)])]
_outline_cursors = {}
BRUSH_CURSOR_MAX = 300          # screen pixels; bigger brushes draw their outline on the canvas
BRUSH_CURSOR_MIN = 5            # tiny brushes still show a small, visible circle


def _outline_cursor(d, roundness=1.0, angle=0, dpr=1.0):
    """A pointer that is the brush's outline: a black and a white ring, so it shows on any colour."""
    d = max(BRUSH_CURSOR_MIN, round(d * 2) / 2)
    key = (d, round(roundness, 2), round(angle), round(dpr, 2))
    cur = _outline_cursors.get(key)
    if cur is None:
        if len(_outline_cursors) > 64:
            _outline_cursors.clear()
        side = int(math.ceil(d)) + 4
        side += side % 2 == 0           # odd, so the hotspot is the centre pixel
        pm = QPixmap(int(math.ceil(side * dpr)), int(math.ceil(side * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(Qt.NoBrush)
        c = QPointF(side / 2, side / 2)
        r = d / 2
        for rr, col in ((r + 0.5, QColor(0, 0, 0, 170)), (max(0.5, r - 0.5), QColor(255, 255, 255, 220))):
            p.setPen(QPen(col, 1))
            path = QPainterPath()
            path.addEllipse(QPointF(0, 0), rr, max(0.5, rr * roundness))
            p.drawPath(QTransform().translate(c.x(), c.y()).rotate(-angle).map(path))
        p.end()
        cur = QCursor(pm, side // 2, side // 2)
        _outline_cursors[key] = cur
    return cur


def _local(info, pt):
    """A document point in a text's own coordinates (None if its matrix can't be inverted)."""
    inv, ok = info["matrix"].inverted()
    return inv.map(QPointF(pt)) if ok else None


def _quad_handles(q):
    """Corners then edge midpoints (HANDLE_PARAMS order) of a four-point quad."""
    return list(q) + [(q[0] + q[1]) / 2, (q[1] + q[2]) / 2, (q[2] + q[3]) / 2, (q[3] + q[0]) / 2]


def _handle_cursor(h, quad):
    c = QPolygonF(quad).boundingRect().center()
    ang = math.degrees(math.atan2(-(h.y() - c.y()), h.x() - c.x())) % 180
    return [Qt.SizeHorCursor, Qt.SizeBDiagCursor, Qt.SizeVerCursor, Qt.SizeFDiagCursor][int(((ang + 22.5) % 180) // 45)]


def _rotate_cursor():
    """A curved double arrow, for rotating with Free Transform."""
    if not _rot_cursor:
        pm = QPixmap(26, 26)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.moveTo(6, 18)
        path.quadTo(6, 6, 18, 6)
        for pen in (QPen(QColor("white"), 4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin),
                    QPen(QColor("black"), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)):
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
            p.drawPolyline(QPolygonF([QPointF(2.5, 14.5), QPointF(6, 19), QPointF(9.5, 14.5)]))
            p.drawPolyline(QPolygonF([QPointF(14.5, 2.5), QPointF(19, 6), QPointF(14.5, 9.5)]))
        p.end()
        _rot_cursor.append(QCursor(pm, 12, 12))
    return _rot_cursor[0]
