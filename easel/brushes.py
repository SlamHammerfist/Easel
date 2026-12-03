"""Brush tips and where their dabs land: shape (angle, roundness), spacing, scatter and pen pressure.

The canvas and the Brush Settings preview both place dabs with `walk`, so the preview shows what a stroke
will look like.
"""
import math
import random

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QRadialGradient

from .imageops import LAYER_FORMAT

# tools whose dabs are a brush tip: they get the shape settings and pen pressure on size
STAMP_TOOLS = ("brush", "pencil", "eraser", "clone", "heal")
# tools that paint one colour: pen pressure can also set their opacity
OPACITY_TOOLS = ("brush", "pencil", "eraser")

DEFAULTS = {
    "spacing": 0.08,          # distance between dabs, as a share of the brush size
    "angle": 0,               # degrees, counter-clockwise from horizontal
    "roundness": 1.0,         # 1 = round, smaller = flatter
    "scatter": 0.0,           # dabs land up to this share of the brush size to either side of the stroke
    "pressure_size": True,    # a lighter touch paints thinner (pen tablets)
    "min_size": 0.0,          # ... down to this share of the size
    "pressure_opacity": False,  # a lighter touch paints fainter
}
TYPES = {"spacing": float, "angle": int, "roundness": float, "scatter": float, "pressure_size": bool,
         "min_size": float, "pressure_opacity": bool}


def shaped(tool):
    return tool in STAMP_TOOLS


def diameter(o, tool, pressure=1.0):
    """The size of a dab at this pressure."""
    if not shaped(tool) or not o.pressure_size:
        return float(o.size)
    p = min(1.0, max(0.0, pressure))
    d = o.size * (o.min_size + (1.0 - o.min_size) * p)
    return max(1.0 if tool == "pencil" else 0.5, d)


def opacity_cap(o, tool, pressure=1.0):
    """How opaque a dab may build the stroke up to (1 unless pressure sets the opacity)."""
    if tool in OPACITY_TOOLS and o.pressure_opacity:
        return min(1.0, max(0.0, pressure))
    return 1.0


def uses_cap(o, tool):
    return tool in OPACITY_TOOLS and o.pressure_opacity


def spacing(o, tool, dia):
    if tool == "pencil" and o.spacing <= 0.25:
        return min(max(0.5, dia * 0.25), 1.0)      # a pencil line has no gaps
    if o.spacing <= 0.25 and o.roundness < 1.0:
        dia *= max(0.05, o.roundness)              # a flat tip: space by its thin side, for smooth edges
    return max(0.5, o.spacing * dia)


def reach(o, tool):
    """How far from its centre a dab can paint (for redraw rectangles)."""
    r = o.size / 2
    if shaped(tool):
        r += o.scatter * o.size
    return r + 2


def walk(o, tool, a, b, p0, p1, residue, rng, dab, step=None):
    """Place dabs from `a` to `b` (pressure going from p0 to p1), starting `residue` px along.

    Calls dab(point, pressure) for each one and returns the residue for the next segment."""
    dx, dy = b.x() - a.x(), b.y() - a.y()
    dist = math.hypot(dx, dy)
    if dist == 0:
        return residue
    ux, uy = dx / dist, dy / dist
    scatter = o.scatter if shaped(tool) else 0.0
    t = residue
    while t <= dist:
        f = t / dist
        p = p0 + (p1 - p0) * f
        dia = diameter(o, tool, p)
        x, y = a.x() + dx * f, a.y() + dy * f
        if scatter:
            off = rng.uniform(-1.0, 1.0) * scatter * dia
            x, y = x - uy * off, y + ux * off
        dab(QPointF(x, y), p)
        t += step if step is not None else spacing(o, tool, dia)
    return t - dist


# ------------------------------------------------------------ tips
_tip_cache = {}
_alpha_cache = {}


def _key(diameter, hardness, color, aliased, angle, roundness):
    roundness = round(min(1.0, max(0.05, roundness)), 2)
    angle = 0 if roundness >= 1.0 else int(round(angle)) % 180
    return round(diameter, 1), round(hardness, 2), color.rgba(), aliased, angle, roundness


def brush_tip(diameter, hardness, color, aliased=False, angle=0, roundness=1.0):
    """A brush dab (premultiplied ARGB): round, or an ellipse `roundness` as tall as wide turned by `angle`°."""
    key = _key(diameter, hardness, color, aliased, angle, roundness)
    tip = _tip_cache.get(key)
    if tip is not None:
        return tip
    if len(_tip_cache) > 64:
        _tip_cache.clear()
    angle, roundness = key[4], key[5]
    d = max(1, int(math.ceil(diameter)) + 2)
    tip = QImage(d, d, LAYER_FORMAT)
    tip.fill(Qt.transparent)
    p = QPainter(tip)
    c = QPointF(d / 2, d / 2)
    r = diameter / 2
    p.setPen(Qt.NoPen)
    if aliased:
        p.setBrush(color)
        if diameter <= 1.5:
            p.fillRect(QRectF(c.x() - 0.5, c.y() - 0.5, 1, 1).toAlignedRect(), color)
        elif roundness >= 1.0:
            p.drawEllipse(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r).toAlignedRect())
        else:
            p.translate(c)
            p.rotate(-angle)
            p.drawEllipse(QPointF(0, 0), r, max(0.5, r * roundness))
    else:
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(c)
        p.rotate(-angle)
        p.scale(1.0, roundness)
        rr = max(0.5, r)
        g = QRadialGradient(QPointF(0, 0), rr)
        g.setColorAt(0, color)
        g.setColorAt(min(0.999, max(0.0, hardness)), color)
        edge = QColor(color)
        edge.setAlpha(0)
        g.setColorAt(1, edge)
        p.setBrush(QBrush(g))
        p.drawEllipse(QPointF(0, 0), rr, rr)
    p.end()
    _tip_cache[key] = tip
    return tip


def tip_alpha(diameter, hardness, aliased=False, angle=0, roundness=1.0):
    """The tip's coverage as a float32 (h, w) array in 0..1."""
    key = _key(diameter, hardness, QColor(0, 0, 0), aliased, angle, roundness)
    a = _alpha_cache.get(key)
    if a is not None:
        return a
    if len(_alpha_cache) > 64:
        _alpha_cache.clear()
    tip = brush_tip(diameter, hardness, QColor(0, 0, 0), aliased, angle, roundness)
    buf = np.frombuffer(tip.constBits(), np.uint8, count=tip.sizeInBytes())
    px = buf.reshape(tip.height(), tip.bytesPerLine())[:, :tip.width() * 4].reshape(tip.height(), tip.width(), 4)
    a = px[..., 3].astype(np.float32) / 255.0
    _alpha_cache[key] = a
    return a


def tip_origin(pt, w, h):
    """Top-left pixel where a w x h tip centred on `pt` is drawn."""
    return int(math.floor(pt.x() - w / 2 + 0.5)), int(math.floor(pt.y() - h / 2 + 0.5))


class CappedStroke:
    """Stroke coverage where each dab builds up only to its own ceiling (pen pressure on opacity).

    A dab with coverage t and ceiling c raises coverage a to a + (c - a)·t, never lowering it. With c = 1
    that is ordinary painting over, so a full-pressure stroke looks the same as one made with the mouse."""

    def __init__(self, w, h):
        self.a = np.zeros((h, w), np.float32)

    def dab(self, alpha, x0, y0, cap):
        h, w = self.a.shape
        th, tw = alpha.shape
        x1, y1 = max(0, x0), max(0, y0)
        x2, y2 = min(w, x0 + tw), min(h, y0 + th)
        if x1 >= x2 or y1 >= y2:
            return
        sub = self.a[y1:y2, x1:x2]
        t = alpha[y1 - y0:y2 - y0, x1 - x0:x2 - x0]
        np.maximum(sub, sub + (cap - sub) * t, out=sub)

    def paint(self, img, rect, color):
        """Write the coverage inside `rect` into `img` (premultiplied ARGB) in one colour."""
        h, w = self.a.shape
        x1, y1 = max(0, rect.left()), max(0, rect.top())
        x2, y2 = min(w, rect.right() + 1), min(h, rect.bottom() + 1)
        if x1 >= x2 or y1 >= y2:
            return
        a = self.a[y1:y2, x1:x2]
        buf = np.frombuffer(img.bits(), np.uint8, count=img.sizeInBytes())
        px = buf.reshape(img.height(), img.bytesPerLine())[y1:y2, x1 * 4:x2 * 4].reshape(y2 - y1, x2 - x1, 4)
        # Format_ARGB32_Premultiplied is B, G, R, A in memory on little-endian machines
        for ch, v in ((0, color.blue()), (1, color.green()), (2, color.red()), (3, 255)):
            px[..., ch] = (a * v + 0.5).astype(np.uint8)


# ------------------------------------------------------------ preview
def preview(o, tool, w, h, color):
    """A sample stroke with the current settings, fading in and out as with a pen, on transparency."""
    img = QImage(w, h, LAYER_FORMAT)
    img.fill(Qt.transparent)
    stroke = QImage(w, h, LAYER_FORMAT)
    stroke.fill(Qt.transparent)
    tool = tool if shaped(tool) else "brush"
    aliased = tool == "pencil"
    col = QColor(color)
    col.setAlpha(255)
    capped = CappedStroke(w, h) if uses_cap(o, tool) else None
    # the brush size as it would be, scaled to fit the preview
    o2 = _Scaled(o, max(2.0, min(o.size, h * 0.55)))
    p = QPainter(stroke)

    def dab(q, pr):
        dia = diameter(o2, tool, pr)
        if capped is not None:
            al = tip_alpha(dia, 1.0 if aliased else o.hardness, aliased, o.angle, o.roundness)
            x0, y0 = tip_origin(q, al.shape[1], al.shape[0])
            capped.dab(al, x0, y0, opacity_cap(o, tool, pr))
            return
        tip = brush_tip(dia, 1.0 if aliased else o.hardness, col, aliased, o.angle, o.roundness)
        x0, y0 = tip_origin(q, tip.width(), tip.height())
        p.drawImage(x0, y0, tip)

    margin = o2.size / 2 + 4
    n = 48
    pts = []
    for i in range(n + 1):
        f = i / n
        x = margin + (w - 2 * margin) * f
        y = h / 2 + math.sin(f * 2 * math.pi) * (h / 2 - margin) * 0.5
        pts.append((QPointF(x, y), max(0.05, math.sin(math.pi * f))))
    rng = random.Random(7)
    dab(*pts[0])
    residue = spacing(o2, tool, diameter(o2, tool, pts[0][1]))
    for (a, pa), (b, pb) in zip(pts, pts[1:]):
        residue = walk(o2, tool, a, b, pa, pb, residue, rng, dab)
    p.end()
    if capped is not None:
        capped.paint(stroke, stroke.rect(), col)
    q = QPainter(img)
    q.setOpacity(o.opacity if tool != "heal" else 1.0)
    q.drawImage(0, 0, stroke)
    q.end()
    return img


class _Scaled:
    """The options with another size (for the preview)."""

    def __init__(self, o, size):
        self._o = o
        self.size = size

    def __getattr__(self, k):
        return getattr(self._o, k)
