"""Editable text layers.

A text layer keeps its text settings in `Layer.text`, a dict:

    text, family, size (px), bold, italic, align ("left" | "center" | "right"), aa (smooth edges),
    color (QColor name with alpha, "#aarrggbb"), matrix (QTransform: the text's own box -> document)

Its pixels are always redrawn from these, so the text stays sharp and editable while it's moved, resized
or rotated. Painting, filters and other pixel edits turn it into an ordinary pixel layer.
"""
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


def box(info):
    """The text's own box (before `matrix`), with a small margin."""
    fm = QFontMetricsF(font(info))
    lines = info["text"].split("\n")
    w = max(fm.horizontalAdvance(l) for l in lines) + fm.averageCharWidth()
    h = fm.lineSpacing() * len(lines) + fm.descent()
    return QRectF(0, 0, int(w + 2 * PAD), int(h + 2 * PAD))


def draw(p, info):
    """Draw the text in its own coordinates (the caller sets the painter's transform)."""
    b = box(info)
    p.setRenderHint(QPainter.TextAntialiasing, info["aa"])
    p.setRenderHint(QPainter.Antialiasing, info["aa"])
    p.setFont(font(info))
    p.setPen(QColor(info["color"]))
    p.drawText(b.adjusted(PAD, PAD, -PAD, -PAD), ALIGN.get(info["align"], Qt.AlignLeft) | Qt.AlignTop,
               info["text"])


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
            info[k] = type(info[k])(d[k]) if not isinstance(info[k], str) else str(d[k])
    m = d.get("matrix")
    if isinstance(m, list) and len(m) == 9:
        info["matrix"] = QTransform(*[float(x) for x in m])
    return info
