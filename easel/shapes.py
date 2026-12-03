"""Shape outlines for the Shape tools: rounded rectangles, polygons, stars and a set of custom shapes.

Every shape is built to fill a rectangle (the box you drag out on the canvas), so the same code draws a
preview, the final shape, and the little picture in the options bar.
"""
import math

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainterPath, QPolygonF, QTransform

BOX_SHAPES = ("rect", "round_rect", "ellipse", "polygon", "star", "custom")
LABELS = {"rect": "Rectangle", "round_rect": "Rounded Rectangle", "ellipse": "Ellipse", "polygon": "Polygon",
          "star": "Star", "custom": "Custom Shape", "line": "Line", "arrow": "Arrow"}

# custom shapes, each drawn in a 100 x 100 box
CUSTOM_SHAPES = [
    ("heart", "Heart"), ("speech", "Speech bubble"), ("check", "Check mark"), ("cross", "Cross"),
    ("plus", "Plus"), ("block_arrow", "Block arrow"), ("lightning", "Lightning bolt"), ("cloud", "Cloud"),
    ("drop", "Drop"), ("ribbon", "Banner"),
]


def _poly(*pts):
    path = QPainterPath()
    path.addPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
    path.closeSubpath()
    return path


def _custom_unit(name):
    """The custom shape in a 100 x 100 box."""
    p = QPainterPath()
    if name == "heart":
        p.moveTo(50, 92)
        p.cubicTo(20, 70, 0, 52, 0, 30)
        p.cubicTo(0, 12, 13, 2, 27, 2)
        p.cubicTo(38, 2, 46, 9, 50, 18)
        p.cubicTo(54, 9, 62, 2, 73, 2)
        p.cubicTo(87, 2, 100, 12, 100, 30)
        p.cubicTo(100, 52, 80, 70, 50, 92)
        p.closeSubpath()
    elif name == "speech":
        p.addRoundedRect(QRectF(0, 0, 100, 72), 16, 16)
        p = p.united(_poly((22, 66), (40, 66), (14, 98)))
    elif name == "check":
        p = _poly((0, 52), (14, 38), (36, 60), (86, 6), (100, 20), (36, 88))
    elif name == "cross":
        p = _poly((0, 16), (16, 0), (50, 34), (84, 0), (100, 16), (66, 50), (100, 84), (84, 100), (50, 66),
                  (16, 100), (0, 84), (34, 50))
    elif name == "plus":
        p = _poly((35, 0), (65, 0), (65, 35), (100, 35), (100, 65), (65, 65), (65, 100), (35, 100), (35, 65),
                  (0, 65), (0, 35), (35, 35))
    elif name == "block_arrow":
        p = _poly((0, 30), (58, 30), (58, 0), (100, 50), (58, 100), (58, 70), (0, 70))
    elif name == "lightning":
        p = _poly((58, 0), (14, 56), (44, 56), (32, 100), (86, 38), (54, 38), (72, 0))
    elif name == "cloud":
        for cx, cy, r in ((28, 62, 22), (50, 42, 28), (74, 56, 24)):
            c = QPainterPath()
            c.addEllipse(QPointF(cx, cy), r, r)
            p = p.united(c)
        base = QPainterPath()
        base.addRoundedRect(QRectF(6, 56, 90, 30), 15, 15)
        p = p.united(base)
    elif name == "drop":
        p.moveTo(50, 0)
        p.cubicTo(50, 0, 14, 44, 14, 64)
        p.cubicTo(14, 84, 30, 100, 50, 100)
        p.cubicTo(70, 100, 86, 84, 86, 64)
        p.cubicTo(86, 44, 50, 0, 50, 0)
        p.closeSubpath()
    elif name == "ribbon":
        p = _poly((0, 22), (100, 22), (86, 50), (100, 78), (0, 78), (14, 50))
    return p.simplified()


def regular_points(rect, n, star=False, inner=0.5, rotation=-90.0):
    """Corner points of a regular polygon (or a star with `n` points) fitted to `rect`."""
    cx, cy = rect.center().x(), rect.center().y()
    rx, ry = rect.width() / 2, rect.height() / 2
    count = n * 2 if star else n
    pts = []
    for i in range(count):
        a = math.radians(rotation + 360.0 * i / count)
        k = inner if (star and i % 2) else 1.0
        pts.append(QPointF(cx + math.cos(a) * rx * k, cy + math.sin(a) * ry * k))
    return pts


def shape_path(kind, rect, radius=16, sides=6, points=5, inner=0.5, custom="heart"):
    """The outline of a box shape filling `rect` (QRectF)."""
    r = QRectF(rect).normalized()
    path = QPainterPath()
    if kind == "rect":
        path.addRect(r)
    elif kind == "round_rect":
        rad = max(0.0, min(radius, r.width() / 2, r.height() / 2))
        path.addRoundedRect(r, rad, rad)
    elif kind == "ellipse":
        path.addEllipse(r)
    elif kind in ("polygon", "star"):
        pts = regular_points(r, max(3, sides) if kind == "polygon" else max(3, points), kind == "star",
                             max(0.05, min(0.95, inner)))
        path.addPolygon(QPolygonF(pts))
        path.closeSubpath()
    elif kind == "custom":
        unit = _custom_unit(custom)
        t = QTransform()
        t.translate(r.left(), r.top())
        t.scale(r.width() / 100.0, r.height() / 100.0)
        path = t.map(unit)
    return path
