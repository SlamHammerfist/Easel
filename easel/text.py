"""Editable text layers.

A text layer keeps its text settings in `Layer.text`, a dict:

    text, family, size (px), bold, italic, align ("left" | "center" | "right"), aa (smooth edges),
    color (QColor name with alpha, "#aarrggbb"), matrix (QTransform: the text's own box -> document)

Its pixels are always redrawn from these, so the text stays sharp and editable while it's moved, resized
or rotated. Painting, filters and other pixel edits turn it into an ordinary pixel layer.
"""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QTransform

from .imageops import LAYER_FORMAT

ALIGN = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight}
PAD = 2


def default_info(color="#000000", family=None, size=48):
    return {"text": "", "family": family or QFont().family(), "size": int(size), "bold": False,
            "italic": False, "align": "left", "aa": True, "color": QColor(color).name(QColor.HexArgb),
            "matrix": QTransform()}


def copy_info(info):
    return None if info is None else dict(info, matrix=QTransform(info["matrix"]))


def font(info):
    f = QFont(info["family"])
    f.setPixelSize(max(1, int(info["size"])))
    f.setBold(bool(info["bold"]))
    f.setItalic(bool(info["italic"]))
    if not info["aa"]:
        f.setStyleStrategy(QFont.NoAntialias)
    return f


class Layout:
    """Where each line of a text sits in the text's own coordinates. Drawing, the caret, selections and
    clicks all use this, so they line up exactly."""

    def __init__(self, info):
        self.fm = fm = QFontMetricsF(font(info))
        self.lines = info["text"].split("\n")
        self.advs = [fm.horizontalAdvance(l) for l in self.lines]
        self.widest = max(self.advs)
        self.ls = fm.lineSpacing()
        a = info["align"]
        self.xs = [PAD + ((self.widest - w) / 2 if a == "center" else self.widest - w if a == "right" else 0)
                   for w in self.advs]
        # room for italic overhang and the caret at the end of the longest line
        w = self.widest + fm.averageCharWidth()
        h = self.ls * len(self.lines) + fm.descent()
        self.box = QRectF(0, 0, int(w + 2 * PAD), int(h + 2 * PAD))

    def top(self, line):
        return PAD + line * self.ls

    def x_at(self, line, col):
        """x of the caret before character `col` of `line`."""
        return self.xs[line] + self.fm.horizontalAdvance(self.lines[line][:col])

    def line_col(self, index):
        """Character index in the whole text -> (line, column)."""
        for i, l in enumerate(self.lines):
            if index <= len(l):
                return i, index
            index -= len(l) + 1
        return len(self.lines) - 1, len(self.lines[-1])

    def index(self, line, col):
        return sum(len(l) + 1 for l in self.lines[:line]) + col

    def hit(self, pt):
        """Character index nearest a point in the text's coordinates."""
        line = max(0, min(len(self.lines) - 1, int((pt.y() - PAD) // self.ls)))
        text = self.lines[line]
        best, best_d = 0, None
        for col in range(len(text) + 1):
            d = abs(self.x_at(line, col) - pt.x())
            if best_d is None or d < best_d:
                best, best_d = col, d
        return self.index(line, best)


def box(info):
    """The text's own box (before `matrix`), with a small margin."""
    return Layout(info).box


def draw(p, info):
    """Draw the text in its own coordinates (the caller sets the painter's transform)."""
    lay = Layout(info)
    p.setRenderHint(QPainter.TextAntialiasing, info["aa"])
    p.setRenderHint(QPainter.Antialiasing, info["aa"])
    p.setFont(font(info))
    p.setPen(QColor(info["color"]))
    for i, line in enumerate(lay.lines):
        if line:
            p.drawText(QPointF(lay.xs[i], lay.top(i) + lay.fm.ascent()), line)


def render(info):
    """Just the text, as an image the size of its box (for previews)."""
    if not info["text"].strip():
        return None
    b = box(info)
    img = QImage(max(1, int(b.width())), max(1, int(b.height())), LAYER_FORMAT)
    img.fill(Qt.transparent)
    p = QPainter(img)
    draw(p, info)
    p.end()
    return img


def render_layer(info, w, h):
    """The text layer's pixels: the text drawn through its matrix onto a w x h transparent image."""
    img = QImage(w, h, LAYER_FORMAT)
    img.fill(Qt.transparent)
    if info["text"].strip():
        p = QPainter(img)
        p.setTransform(info["matrix"])
        p.setRenderHint(QPainter.SmoothPixmapTransform, info["aa"])
        draw(p, info)
        p.end()
    return img


def bounds(info):
    """Where the text's box lands in the document."""
    return info["matrix"].mapRect(box(info))


def hit(info, pt):
    """Whether a document point falls inside the text's (possibly rotated) box."""
    inv, ok = info["matrix"].inverted()
    if not ok:
        return False
    return box(info).contains(inv.map(QPointF(pt)))


def summary(info, n=24):
    t = info["text"].strip().replace("\n", " ")
    return t[:n] + ("…" if len(t) > n else "")


# ------------------------------------------------------------ saving
def to_json(info):
    m = info["matrix"]
    d = {k: v for k, v in info.items() if k != "matrix"}
    d["matrix"] = [m.m11(), m.m12(), m.m13(), m.m21(), m.m22(), m.m23(), m.m31(), m.m32(), m.m33()]
    return d


def from_json(d):
    info = default_info()
    for k in info:
        if k in d and k != "matrix":
            try:
                info[k] = type(info[k])(d[k]) if not isinstance(info[k], str) else str(d[k])
            except (TypeError, ValueError, OverflowError):
                pass                                   # unreadable: keep the default
    info["size"] = min(2000, max(1, info["size"]))     # the Size box's range
    m = d.get("matrix")
    if isinstance(m, list) and len(m) == 9:
        vals = [float(x) for x in m]
        if all(math.isfinite(v) for v in vals):
            info["matrix"] = QTransform(*vals)
    return info
