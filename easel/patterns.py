"""Patterns: the built-in shape patterns (drawn in two colours you choose) and your own image patterns (Edit >
Define Pattern, or from an image file), kept in a library in the settings.

Everything that fills with a pattern (fill layers, Edit > Fill with Pattern, the Paint Bucket and the Pattern
Overlay layer style) describes it with a *spec*:

    {"pattern": a shape name from SHAPES (used when "image" is None),
     "image": None, or an image pattern {"name", "png": base64 PNG},
     "color1": "#rrggbb" (a shape pattern's shapes), "color2": "#rrggbb" (between them),
     "transparent": bool (nothing between the shapes)}

An image pattern carries its pixels, so a document that uses one keeps working without the library.
Patterns repeat from the canvas's top-left corner, so neighbouring fills line up.
"""
import base64
import hashlib
import json
import math

import numpy as np
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QColor, QImage

SHAPES = ["Checkerboard", "Stripes", "Diagonal Stripes", "Polka Dots", "Grid", "Bricks", "Diamonds",
          "Triangles", "Waves"]
TILE = 32                 # a shape pattern's tile at 100%
MAX_SIDE = 1024           # the biggest image pattern


def _hex(c, default="#000000"):
    q = QColor(c) if isinstance(c, (str, QColor)) else QColor()
    return q.name() if q.isValid() else default


# ------------------------------------------------------------ image patterns
def make_image(name, arr):
    """An image pattern from (h, w, 4) uint8 straight RGBA."""
    from .imageops import to_qimage
    img = to_qimage(arr).convertToFormat(QImage.Format_RGBA8888)
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return {"name": str(name) or "Pattern", "png": base64.b64encode(bytes(buf.data())).decode("ascii")}


def clean_image(p):
    """A valid image pattern, or None."""
    if not isinstance(p, dict) or not isinstance(p.get("png"), str):
        return None
    if image_array(p) is None:
        return None
    return {"name": str(p.get("name") or "Pattern"), "png": p["png"]}


_decoded = {}


def _key(p):
    return hashlib.sha1(p["png"].encode("ascii", "replace")).hexdigest()


def image_array(p):
    """(h, w, 4) uint8 straight RGBA of an image pattern (decoded once), or None if it can't be read."""
    k = _key(p)
    if k not in _decoded:
        from .imageops import to_array
        img = QImage()
        try:
            ok = img.loadFromData(QByteArray(base64.b64decode(p["png"], validate=True)), "PNG")
        except (ValueError, TypeError):
            ok = False
        arr = to_array(img) if ok and not img.isNull() else None
        if arr is not None and (arr.shape[0] > MAX_SIDE * 2 or arr.shape[1] > MAX_SIDE * 2):
            arr = None
        if len(_decoded) > 32:
            _decoded.clear()
        _decoded[k] = arr
    return _decoded[k]


def same_image(a, b):
    return a is not None and b is not None and a.get("png") == b.get("png")


# ------------------------------------------------------------ specs
def default_spec(fg="#000000", bg="#ffffff"):
    return {"pattern": SHAPES[0], "image": None, "color1": _hex(fg), "color2": _hex(bg, "#ffffff"),
            "transparent": False}


def clean_spec(s):
    """`s` checked and completed (missing or bad values get their defaults)."""
    s = s if isinstance(s, dict) else {}
    d = default_spec()
    return {"pattern": s.get("pattern") if s.get("pattern") in SHAPES else d["pattern"],
            "image": clean_image(s.get("image")),
            "color1": _hex(s.get("color1"), d["color1"]), "color2": _hex(s.get("color2"), "#ffffff"),
            "transparent": bool(s.get("transparent", False))}


def spec_name(s):
    return s["image"]["name"] if s.get("image") else s["pattern"]


# ------------------------------------------------------------ drawing
def _shape(name, u, v):
    """Coverage (bool) of the shapes in one tile; u, v in 0..1 across and down it."""
    if name == "Checkerboard":
        return (u < 0.5) ^ (v < 0.5)
    if name == "Stripes":
        return u < 0.5
    if name == "Diagonal Stripes":
        return ((u + v) % 0.5) < 0.25
    if name == "Polka Dots":
        return (u - 0.5) ** 2 + (v - 0.5) ** 2 < 0.3 ** 2
    if name == "Grid":
        return (u < 0.1) | (v < 0.1)
    if name == "Bricks":
        row = v >= 0.5
        uu = (u + np.where(row, 0.5, 0.0)) % 1.0
        return (uu < 0.06) | ((v % 0.5) < 0.06)
    if name == "Diamonds":
        return np.abs(u - 0.5) + np.abs(v - 0.5) < 0.4
    if name == "Triangles":
        return v > np.abs(2 * u - 1) * 0.9 + 0.05
    if name == "Waves":
        return np.abs(v - 0.5 - 0.22 * np.sin(2 * math.pi * u)) < 0.14
    return np.zeros(np.broadcast(u, v).shape, bool)


def shape_tile(name, size, ss=4):
    """(size, size) float32 coverage of one tile, anti-aliased by sampling each pixel ss x ss times."""
    k = size * ss
    c = (np.arange(k, dtype=np.float32) + 0.5) / k
    cov = np.broadcast_to(_shape(name, c[None, :], c[:, None]).astype(np.float32), (k, k))
    return cov.reshape(size, ss, size, ss).mean(axis=(1, 3))


_tiles = {}


def tile(spec, scale=100.0):
    """(th, tw, 4) uint8 straight RGBA of one tile of the pattern at `scale` percent."""
    s = max(scale, 1.0) / 100
    img = spec.get("image")
    if img is not None:
        arr = image_array(img)
        if arr is not None:
            h, w = arr.shape[:2]
            th, tw = max(1, int(round(h * s))), max(1, int(round(w * s)))
            if (th, tw) == (h, w):
                return arr
            k = (_key(img), th, tw)
            if k not in _tiles:
                from .imageops import to_array, to_qimage
                if len(_tiles) > 16:
                    _tiles.clear()
                _tiles[k] = to_array(to_qimage(arr).scaled(tw, th, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
            return _tiles[k]
    size = max(4, int(round(TILE * s)))
    cov = shape_tile(spec["pattern"], size)[..., None]
    c1, c2 = QColor(spec["color1"]), QColor(spec["color2"])
    a = np.array([c1.red(), c1.green(), c1.blue()], np.float32)
    b = np.array([c2.red(), c2.green(), c2.blue()], np.float32)
    out = np.empty((size, size, 4), np.float32)
    if spec.get("transparent"):
        out[..., :3] = a
        out[..., 3:] = cov * 255
    else:
        out[..., :3] = a * cov + b * (1 - cov)
        out[..., 3] = 255
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


def render(spec, w, h, scale=100.0, origin=(0, 0)):
    """(h, w, 4) uint8 straight RGBA: the pattern repeated over a w x h area whose top-left corner is at
    `origin` on the canvas."""
    t = tile(spec, scale)
    th, tw = t.shape[:2]
    ys = (np.arange(h) + int(origin[1])) % th
    xs = (np.arange(w) + int(origin[0])) % tw
    return t[ys[:, None], xs[None, :]]


def render_image(spec, w, h, scale=100.0, origin=(0, 0)):
    from .imageops import to_qimage
    return to_qimage(render(spec, w, h, scale, origin))


# ------------------------------------------------------------ the library
class PatternStore:
    """Your own image patterns, kept in the settings (the shape patterns are always there too)."""
    KEY = "patterns/library"

    def __init__(self, settings):
        self.settings = settings
        self.items = []
        self.load()

    def load(self):
        self.items = []
        raw = self.settings.value(self.KEY) if self.settings is not None else None
        if not raw:
            return
        try:
            items = json.loads(raw)
        except (TypeError, ValueError):
            return
        for it in items if isinstance(items, list) else []:
            p = clean_image(it)
            if p is not None:
                self.items.append(p)

    def save(self):
        if self.settings is not None:
            self.settings.setValue(self.KEY, json.dumps(self.items))

    def all(self):
        return [dict(p) for p in self.items]

    def unique_name(self, base="Pattern"):
        names = {p["name"] for p in self.items}
        n = 1
        while f"{base} {n}" in names:
            n += 1
        return f"{base} {n}"

    def add(self, p):
        p = clean_image(p)
        if p is None:
            return None
        for i, q in enumerate(self.items):
            if same_image(p, q):            # already there: don't keep two copies
                return i
        self.items.append(p)
        self.save()
        return len(self.items) - 1

    def remove(self, i):
        if 0 <= i < len(self.items):
            del self.items[i]
            self.save()

    def rename(self, i, name):
        name = (name or "").strip()
        if 0 <= i < len(self.items) and name:
            self.items[i]["name"] = name
            self.save()
