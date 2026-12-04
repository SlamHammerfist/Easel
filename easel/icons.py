"""Icons: UI glyphs from the Windows icon font (Segoe Fluent Icons / MDL2 Assets) and hand-drawn
vector icons for the painting tools."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontDatabase, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
)

from . import theme

GLYPHS = {
    "new": 0xE7C3, "open": 0xE8E5, "save": 0xE74E, "saveas": 0xE792, "export": 0xEDE1,
    "undo": 0xE7A7, "redo": 0xE7A6, "zoom_in": 0xE8A3, "zoom_out": 0xE71F, "fit": 0xE9A6,
    "hand": 0xE7C9, "menu": 0xE700, "close": 0xE711, "moon": 0xE708, "sun": 0xE706,
    "add": 0xE710, "delete": 0xE74D, "copy": 0xE8C8, "up": 0xE70E, "down": 0xE70D,
    "eye": 0xE7B3, "lock": 0xE72E, "merge": 0xF5ED, "layers": 0xE81E, "history": 0xE81C,
    "check": 0xE73E, "cancel": 0xE711, "swap": 0xE8AB, "options": 0xE713, "image": 0xEB9F,
}

_family = None
_cache = {}


def _font_family():
    global _family
    if _family is None:
        fams = set(QFontDatabase.families())
        _family = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), "")
    return _family


def glyph_pixmap(ch, size, color=None):
    color = color or theme.current["icon"]
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    f = QFont(_font_family())
    f.setPixelSize(int(size * 0.78))
    p.setFont(f)
    p.setPen(QColor(color))
    p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, ch)
    p.end()
    return pm


# ---------------------------------------------------------------- tool icons (24 x 24 design grid)
def _pen(p, color, w=1.7):
    p.setPen(QPen(QColor(color), w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)


def _draw_tool(name, p, c):
    _pen(p, c)
    if name == "move":
        p.drawLine(QPointF(12, 3), QPointF(12, 21))
        p.drawLine(QPointF(3, 12), QPointF(21, 12))
        for a, b, d in (((12, 3), (9, 6), (15, 6)), ((12, 21), (9, 18), (15, 18)),
                        ((3, 12), (6, 9), (6, 15)), ((21, 12), (18, 9), (18, 15))):
            p.drawLine(QPointF(*a), QPointF(*b))
            p.drawLine(QPointF(*a), QPointF(*d))
    elif name in ("rect_select", "ellipse_select"):
        pen = QPen(QColor(c), 1.7, Qt.CustomDashLine, Qt.FlatCap)
        pen.setDashPattern([2.2, 1.6])
        p.setPen(pen)
        if name == "rect_select":
            p.drawRect(QRectF(4, 5, 16, 14))
        else:
            p.drawEllipse(QRectF(3.5, 5, 17, 14))
    elif name == "lasso":
        path = QPainterPath(QPointF(8, 17))
        path.cubicTo(1, 13, 4, 4, 13, 4)
        path.cubicTo(22, 4, 23, 13, 15, 15)
        path.cubicTo(11, 16, 8, 15, 8, 17)
        path.cubicTo(8, 19, 10, 20, 9, 22)
        p.drawPath(path)
    elif name == "poly_lasso":
        p.drawPolygon([QPointF(4, 17), QPointF(7, 4), QPointF(20, 7), QPointF(15, 13), QPointF(19, 19)])
        p.setBrush(QColor(c))
        for x, y in ((4, 17), (7, 4), (20, 7), (15, 13), (19, 19)):
            p.drawEllipse(QPointF(x, y), 1.4, 1.4)
    elif name == "quick_select":
        # a brush tip inside a dashed selection blob
        pen = QPen(QColor(c), 1.6, Qt.CustomDashLine, Qt.FlatCap)
        pen.setDashPattern([2.0, 1.6])
        p.setPen(pen)
        p.drawEllipse(QRectF(2.5, 4, 15, 12))
        _pen(p, c, 1.8)
        p.drawLine(QPointF(21, 21), QPointF(14, 14))
        p.setBrush(QColor(c))
        p.drawEllipse(QPointF(12.5, 12.5), 2.6, 2.6)
    elif name == "object_select":
        # a dashed box with a solid shape inside it
        pen = QPen(QColor(c), 1.4, Qt.CustomDashLine, Qt.FlatCap)
        pen.setDashPattern([2.0, 1.6])
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(2.5, 2.5, 19, 19))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c))
        p.drawEllipse(QRectF(8, 5.5, 8, 7.5))
        p.drawRoundedRect(QRectF(6.5, 12.5, 11, 6.5), 3, 3)
    elif name == "wand":
        p.drawLine(QPointF(4, 20), QPointF(14, 10))
        _pen(p, c, 1.4)
        for a, b in (((17, 3), (17, 7)), ((15, 5), (19, 5)), ((20, 9), (20, 12)), ((18.5, 10.5), (21.5, 10.5)),
                     ((10, 4), (10, 6)), ((9, 5), (11, 5))):
            p.drawLine(QPointF(*a), QPointF(*b))
    elif name == "crop":
        p.drawPolyline([QPointF(7, 2), QPointF(7, 17), QPointF(22, 17)])
        p.drawPolyline([QPointF(2, 7), QPointF(17, 7), QPointF(17, 22)])
    elif name == "eyedropper":
        p.drawLine(QPointF(4, 20), QPointF(13, 11))
        p.drawLine(QPointF(4, 20), QPointF(3.5, 20.5))
        p.setBrush(QColor(c))
        path = QPainterPath()
        path.moveTo(11, 9)
        path.lineTo(15, 13)
        path.lineTo(19.5, 8.5)
        path.cubicTo(21.5, 6.5, 17.5, 2.5, 15.5, 4.5)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "brush":
        p.drawLine(QPointF(21, 3), QPointF(11, 13))
        p.setBrush(QColor(c))
        path = QPainterPath(QPointF(9.5, 12.5))
        path.cubicTo(6, 12, 5, 15, 5, 17)
        path.cubicTo(5, 19, 4, 20, 2.5, 21)
        path.cubicTo(7, 21.5, 11.5, 20, 11.5, 15)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "pencil":
        path = QPainterPath(QPointF(4, 20))
        path.lineTo(5, 15.5)
        path.lineTo(16, 4.5)
        path.lineTo(19.5, 8)
        path.lineTo(8.5, 19)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(13.5, 7), QPointF(17, 10.5))
    elif name == "eraser":
        path = QPainterPath(QPointF(9, 20))
        path.lineTo(4, 15)
        path.lineTo(14, 5)
        path.lineTo(20, 11)
        path.lineTo(11, 20)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(8.5, 10.5), QPointF(14.5, 16.5))
        p.drawLine(QPointF(9, 20), QPointF(21, 20))
    elif name in ("bg_eraser", "magic_eraser"):
        # the eraser block, plus scissors-dashes (background) or sparkles (magic)
        path = QPainterPath(QPointF(8, 19))
        path.lineTo(3.5, 14.5)
        path.lineTo(11.5, 6.5)
        path.lineTo(16, 11)
        path.lineTo(8, 19)
        p.drawPath(path)
        p.drawLine(QPointF(7.5, 10.5), QPointF(12, 15))
        if name == "bg_eraser":
            pen = QPen(QColor(c), 1.5, Qt.CustomDashLine, Qt.FlatCap)
            pen.setDashPattern([1.6, 1.4])
            p.setPen(pen)
            p.drawEllipse(QRectF(13, 13, 8, 8))
        else:
            _pen(p, c, 1.4)
            for a, b in (((18, 2.5), (18, 7.5)), ((15.5, 5), (20.5, 5)), ((20.5, 11), (20.5, 15)),
                         ((18.5, 13), (22.5, 13))):
                p.drawLine(QPointF(*a), QPointF(*b))
    elif name == "heal":
        # a sticking plaster, diagonal
        p.save()
        p.translate(12, 12)
        p.rotate(-45)
        p.drawRoundedRect(QRectF(-10, -4, 20, 8), 4, 4)
        p.drawRect(QRectF(-3.5, -4, 7, 8))
        p.setBrush(QColor(c))
        p.setPen(Qt.NoPen)
        for x, y in ((-1.6, -1.5), (1.6, -1.5), (-1.6, 1.5), (1.6, 1.5)):
            p.drawEllipse(QPointF(x, y), 0.7, 0.7)
        p.restore()
    elif name == "fill":
        path = QPainterPath(QPointF(10, 3))
        path.lineTo(18, 11)
        path.lineTo(11, 18)
        path.lineTo(3, 10)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(3, 10), QPointF(18, 10))
        p.setBrush(QColor(c))
        p.setPen(Qt.NoPen)
        drop = QPainterPath(QPointF(20, 13))
        drop.cubicTo(18, 16, 18, 18.5, 20, 18.5)
        drop.cubicTo(22, 18.5, 22, 16, 20, 13)
        p.drawPath(drop)
    elif name == "gradient":
        g = QLinearGradient(4, 0, 20, 0)
        col = QColor(c)
        g.setColorAt(0, col)
        col2 = QColor(c)
        col2.setAlpha(25)
        g.setColorAt(1, col2)
        p.setBrush(QBrush(g))
        p.drawRoundedRect(QRectF(3.5, 5, 17, 14), 2.5, 2.5)
    elif name == "clone":
        p.drawRoundedRect(QRectF(4, 16, 16, 4.5), 1.5, 1.5)
        p.drawLine(QPointF(12, 16), QPointF(12, 11))
        p.drawEllipse(QRectF(8.5, 3, 7, 8))
    elif name == "smudge":
        path = QPainterPath(QPointF(7, 21))
        path.cubicTo(6, 15, 4, 12, 6, 9)
        path.lineTo(9, 4)
        path.lineTo(11, 9)
        path.lineTo(12, 4)
        path.lineTo(14, 9)
        path.lineTo(16, 5)
        path.lineTo(17, 12)
        path.cubicTo(17, 16, 15, 18, 15, 21)
        p.drawPath(path)
    elif name == "blur":
        drop = QPainterPath(QPointF(12, 3))
        drop.cubicTo(6, 11, 5, 14, 5, 15.5)
        drop.cubicTo(5, 19.5, 8.5, 21.5, 12, 21.5)
        drop.cubicTo(15.5, 21.5, 19, 19.5, 19, 15.5)
        drop.cubicTo(19, 14, 18, 11, 12, 3)
        p.drawPath(drop)
    elif name == "sharpen":
        # a sharp cone point
        path = QPainterPath(QPointF(12, 2.5))
        path.lineTo(18.5, 19)
        path.cubicTo(16, 21.5, 8, 21.5, 5.5, 19)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "dodge":
        p.drawEllipse(QRectF(5, 3, 14, 14))
        p.drawLine(QPointF(12, 17), QPointF(12, 22))
    elif name == "burn":
        # a hand pinched into an "O": a ring with a filled lower half
        p.drawEllipse(QRectF(5, 5, 14, 14))
        p.setBrush(QColor(c))
        path = QPainterPath(QPointF(5, 12))
        path.arcTo(QRectF(5, 5, 14, 14), 180, 180)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "sponge":
        p.drawRoundedRect(QRectF(4, 6, 16, 12), 4, 4)
        p.setBrush(QColor(c))
        p.setPen(Qt.NoPen)
        for x, y in ((8.5, 10), (13.5, 9.5), (16, 13.5), (10.5, 14.5)):
            p.drawEllipse(QPointF(x, y), 1.3, 1.3)
    elif name == "text":
        f = QFont("Segoe UI", 1)
        f.setPixelSize(19)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(c))
        p.drawText(QRectF(0, 0, 24, 24), Qt.AlignCenter, "T")
    elif name == "rect":
        p.drawRoundedRect(QRectF(4, 5, 16, 14), 1.5, 1.5)
    elif name == "ellipse":
        p.drawEllipse(QRectF(3.5, 5, 17, 14))
    elif name == "round_rect":
        p.drawRoundedRect(QRectF(4, 5, 16, 14), 4.5, 4.5)
    elif name in ("polygon", "star", "custom"):
        from .shapes import shape_path
        if name == "custom":
            path = shape_path("custom", QRectF(3.5, 4, 17, 16), custom="heart")
        else:
            path = shape_path(name, QRectF(3, 3, 18, 18), sides=6, points=5, inner=0.45)
        p.drawPath(path)
    elif name == "line":
        p.drawLine(QPointF(4, 20), QPointF(20, 4))
    elif name == "arrow":
        p.drawLine(QPointF(4, 20), QPointF(19, 5))
        p.drawPolyline([QPointF(11, 5), QPointF(19, 5), QPointF(19, 13)])
    elif name == "hand":
        for x, top in ((8.5, 6), (11.5, 3.5), (14.5, 4.5), (17.5, 7)):
            p.drawLine(QPointF(x, top), QPointF(x, 12))
        path = QPainterPath(QPointF(17.5, 11))
        path.lineTo(17.5, 15)
        path.cubicTo(17.5, 19, 15, 21, 12, 21)
        path.cubicTo(9, 21, 7.5, 19.5, 6, 17)
        path.lineTo(3.5, 12.5)
        path.cubicTo(3, 11.2, 4.8, 10.4, 5.8, 11.6)
        path.lineTo(8.5, 15)
        path.lineTo(8.5, 11.5)
        p.drawPath(path)
    elif name == "mask":
        # layer mask: a frame with a solid circle cut out of it
        p.drawRoundedRect(QRectF(3.5, 5, 17, 14), 2.5, 2.5)
        p.setBrush(QColor(c))
        p.drawEllipse(QPointF(12, 12), 4, 4)
    elif name == "adjust":
        # adjustment layer: a circle, half dark and half light
        p.drawEllipse(QPointF(12, 12), 8, 8)
        half = QPainterPath(QPointF(12, 4))
        half.arcTo(QRectF(4, 4, 16, 16), 90, 180)
        half.closeSubpath()
        p.setBrush(QColor(c))
        p.drawPath(half)
    elif name == "group":
        # layer group: a folder
        path = QPainterPath(QPointF(3.5, 18.5))
        path.lineTo(3.5, 5.5)
        path.lineTo(9.5, 5.5)
        path.lineTo(11.5, 7.5)
        path.lineTo(20.5, 7.5)
        path.lineTo(20.5, 18.5)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(3.5, 10.5), QPointF(20.5, 10.5))
    elif name == "pen":
        # a fountain-pen nib, point down-left
        nib = QPainterPath(QPointF(3.5, 20.5))
        nib.lineTo(6, 12.5)
        nib.lineTo(13.5, 8)
        nib.lineTo(16, 10.5)
        nib.lineTo(11.5, 18)
        nib.closeSubpath()
        p.drawPath(nib)
        p.drawLine(QPointF(3.5, 20.5), QPointF(9, 15))
        p.drawEllipse(QPointF(9.6, 14.4), 1.2, 1.2)
        p.drawLine(QPointF(13.5, 8), QPointF(17, 4.5))
        p.drawLine(QPointF(16, 10.5), QPointF(19.5, 7))
        p.drawLine(QPointF(17, 4.5), QPointF(19.5, 7))
    elif name in ("path_select", "direct_select"):
        arrow = QPainterPath(QPointF(6, 3))
        arrow.lineTo(6, 19)
        arrow.lineTo(10, 15)
        arrow.lineTo(13, 21.5)
        arrow.lineTo(15.5, 20.5)
        arrow.lineTo(12.5, 14)
        arrow.lineTo(18, 14)
        arrow.closeSubpath()
        if name == "path_select":
            p.setBrush(QColor(c))
        p.drawPath(arrow)
    elif name == "path_sel":
        # load path as selection: a dashed curve with an anchor point
        pen = QPen(QColor(c), 1.6, Qt.CustomDashLine, Qt.FlatCap)
        pen.setDashPattern([2.0, 1.6])
        p.setPen(pen)
        p.drawEllipse(QRectF(3.5, 5, 17, 14))
        _pen(p, c, 1.4)
        p.setBrush(QColor(c))
        p.drawRect(QRectF(10, 2.5, 4, 4))
    elif name == "sel_path":
        # make path from selection: a solid curve with anchor points
        p.drawEllipse(QRectF(3.5, 5, 17, 14))
        p.setBrush(QColor(c))
        for x, y in ((12, 5), (12, 19), (3.5, 12), (20.5, 12)):
            p.drawRect(QRectF(x - 1.8, y - 1.8, 3.6, 3.6))
    elif name == "zoom":
        p.drawEllipse(QRectF(3.5, 3.5, 12, 12))
        _pen(p, c, 2.4)
        p.drawLine(QPointF(14, 14), QPointF(20.5, 20.5))
    else:
        return False
    return True


TOOL_ICONS = {"move", "rect_select", "ellipse_select", "lasso", "poly_lasso", "quick_select", "object_select", "wand", "crop", "eyedropper", "brush",
              "pencil", "eraser", "fill", "gradient", "clone", "smudge", "blur", "sharpen", "dodge",
              "burn", "sponge", "bg_eraser", "magic_eraser", "heal", "text", "rect", "round_rect", "polygon", "star", "custom",
              "ellipse", "line", "arrow", "zoom", "hand", "mask", "adjust", "group", "pen", "path_select",
              "direct_select", "path_sel", "sel_path"}


def tool_pixmap(name, size, color):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    p.scale(size / 24.0, size / 24.0)
    _draw_tool(name, p, color)
    p.end()
    return pm


def icon(name, color=None):
    """Icon in the current theme's colour (or an explicit colour)."""
    color = color or theme.current["icon"]
    disabled = theme.current["icon_disabled"]
    key = (name, color, disabled)
    if key in _cache:
        return _cache[key]
    ic = QIcon()
    if name in TOOL_ICONS:
        for s in (16, 20, 24, 32, 40, 48):
            ic.addPixmap(tool_pixmap(name, s, color))
            ic.addPixmap(tool_pixmap(name, s, disabled), QIcon.Disabled)
    else:
        cp = GLYPHS.get(name)
        if cp and _font_family():
            for s in (16, 20, 24, 32, 40, 48):
                ic.addPixmap(glyph_pixmap(chr(cp), s, color))
                ic.addPixmap(glyph_pixmap(chr(cp), s, disabled), QIcon.Disabled)
    _cache[key] = ic
    return ic


def app_icon_pixmap(s):
    """A palette with three paint dabs on a rounded square."""
    pm = QPixmap(s, s)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    m = s * 0.06
    r = QRectF(m, m, s - 2 * m, s - 2 * m)
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    g.setColorAt(0, QColor("#8b5cf6"))
    g.setColorAt(1, QColor("#ec4899"))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(g))
    p.drawRoundedRect(r, s * 0.22, s * 0.22)
    # palette blob
    cx, cy, rad = s * 0.5, s * 0.52, s * 0.3
    pal = QPainterPath()
    pal.addEllipse(QPointF(cx, cy), rad, rad * 0.86)
    hole = QPainterPath()
    hole.addEllipse(QPointF(cx + rad * 0.38, cy + rad * 0.36), rad * 0.17, rad * 0.17)
    p.setBrush(QColor("white"))
    p.drawPath(pal.subtracted(hole))
    for ang, col in ((200, "#f59e0b"), (250, "#10b981"), (300, "#3b82f6"), (150, "#ef4444")):
        a = math.radians(ang)
        p.setBrush(QColor(col))
        p.drawEllipse(QPointF(cx + math.cos(a) * rad * 0.55, cy + math.sin(a) * rad * 0.5), rad * 0.15, rad * 0.15)
    p.end()
    return pm


def app_icon():
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(app_icon_pixmap(s))
    return ic
