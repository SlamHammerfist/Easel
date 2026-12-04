"""Fill layers: a layer that fills the whole canvas with a solid colour, a gradient or a pattern, and keeps
those settings so they can be changed at any time. Its pixels are redrawn from the settings (like a text
layer's); its mask chooses where the fill shows, and painting on the layer always changes the mask.

A fill is {"kind": "solid" | "gradient" | "pattern", "params": {...}}:
  solid:    {"color": "#rrggbb"}
  gradient: {"gradient": a gradient (gradients.py) with fixed colours, "style": one of STYLES, "angle": degrees
             (0 = left to right, 90 = bottom to top), "scale": percent, "reverse": bool, "dither": bool,
             "offset_x" / "offset_y": percent of the canvas the centre is moved by}
  pattern:  {"pattern": one of PATTERNS, "color1": "#rrggbb" (the shapes), "color2": "#rrggbb" (between them),
             "transparent": bool (nothing between the shapes), "scale": percent (100 = a 32 px tile)}
"""
import copy
import json
import math

import numpy as np
from PySide6.QtGui import QColor

from . import gradients as G

KINDS = {"solid": "Color Fill", "gradient": "Gradient Fill", "pattern": "Pattern Fill"}
STYLES = {"linear": "Linear", "radial": "Radial", "angle": "Angle", "reflected": "Reflected", "diamond": "Diamond"}
PATTERNS = ["Checkerboard", "Stripes", "Diagonal Stripes", "Polka Dots", "Grid", "Bricks", "Diamonds",
            "Triangles", "Waves"]
TILE = 32                 # a pattern tile's size at 100%


def _hex(c, default="#000000"):
    q = QColor(c) if isinstance(c, str) else QColor()
    return q.name() if q.isValid() else default


def _num(v, lo, hi, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return default if math.isnan(v) else min(hi, max(lo, v))


def default_params(kind, fg="#000000", bg="#ffffff"):
    if kind == "solid":
        return {"color": _hex(fg)}
    if kind == "gradient":
        g = G.resolve(G.builtin(G.DEFAULT), fg, bg)
        return {"gradient": g, "style": "linear", "angle": 90.0, "scale": 100.0, "reverse": False, "dither": True,
                "offset_x": 0.0, "offset_y": 0.0}
    if kind == "pattern":
        return {"pattern": PATTERNS[0], "color1": _hex(fg), "color2": _hex(bg, "#ffffff"), "transparent": False,
                "scale": 100.0}
    raise ValueError(f"unknown fill kind {kind!r}")


def clean_params(kind, params):
    """`params` checked and completed (missing or bad values get their defaults)."""
    d = default_params(kind)
    p = params if isinstance(params, dict) else {}
    if kind == "solid":
        return {"color": _hex(p.get("color"), d["color"])}
    if kind == "gradient":
        try:
            g = G.normalise(p.get("gradient"))
        except (ValueError, TypeError, KeyError, AttributeError):
            g = d["gradient"]
        style = p.get("style") if p.get("style") in STYLES else d["style"]
        return {"gradient": G.resolve(g), "style": style, "angle": _num(p.get("angle"), -360, 360, d["angle"]),
                "scale": _num(p.get("scale"), 10, 1000, 100.0), "reverse": bool(p.get("reverse", False)),
                "dither": bool(p.get("dither", True)), "offset_x": _num(p.get("offset_x"), -100, 100, 0.0),
                "offset_y": _num(p.get("offset_y"), -100, 100, 0.0)}
    pat = p.get("pattern") if p.get("pattern") in PATTERNS else d["pattern"]
    return {"pattern": pat, "color1": _hex(p.get("color1"), d["color1"]), "color2": _hex(p.get("color2"), "#ffffff"),
            "transparent": bool(p.get("transparent", False)), "scale": _num(p.get("scale"), 10, 1000, 100.0)}


def new(kind, params=None, fg="#000000", bg="#ffffff"):
    if kind not in KINDS:
        raise ValueError(f"unknown fill kind {kind!r}")
    return {"kind": kind, "params": clean_params(kind, params if params is not None else default_params(kind, fg, bg))}


def copy_fill(f):
    return copy.deepcopy(f) if f is not None else None


def to_json(f):
    return json.dumps(f, sort_keys=True)


def from_json(s):
    """A fill from its JSON, or None if it can't be read."""
    try:
        d = json.loads(s) if isinstance(s, str) else s
        if not isinstance(d, dict) or d.get("kind") not in KINDS:
            return None
        return new(d["kind"], d.get("params"))
    except (ValueError, TypeError):
        return None


def title(f):
    return KINDS.get(f["kind"], "Fill") if f else "Fill"


def summary(f):
    """A few words on what it fills with (for tooltips and the Properties panel)."""
    p = f["params"]
    if f["kind"] == "solid":
        return p["color"]
    if f["kind"] == "gradient":
        return f"{p['gradient']['name']}, {STYLES[p['style']].lower()}"
    return p["pattern"]


# ------------------------------------------------------------ drawing
def render_array(f, w, h):
    """(h, w, 4) uint8 straight RGBA of the fill over a w x h canvas."""
    kind, p = f["kind"], f["params"]
    if kind == "solid":
        c = QColor(p["color"])
        out = np.empty((h, w, 4), np.uint8)
        out[...] = (c.red(), c.green(), c.blue(), 255)
        return out
    if kind == "gradient":
        return _gradient(p, w, h)
    return _pattern(p, w, h)


def render(f, w, h):
    from .imageops import to_qimage
    return to_qimage(render_array(f, w, h))


def gradient_t(style, w, h, angle=90.0, scale=100.0, offset_x=0.0, offset_y=0.0):
    """(h, w) float32 position along the gradient (0..1) of each pixel."""
    cx = w / 2 + offset_x * w / 100
    cy = h / 2 + offset_y * h / 100
    a = math.radians(angle)
    ca, sa = math.cos(a), math.sin(a)
    s = max(scale, 1e-3) / 100
    x = (np.arange(w, dtype=np.float32) + 0.5 - cx)[None, :]
    y = (cy - np.arange(h, dtype=np.float32) - 0.5)[:, None]       # y up, so 90° runs bottom to top
    u = x * ca + y * sa                                             # along the gradient's direction
    if style in ("linear", "reflected"):
        half = max((abs(w * ca) + abs(h * sa)) / 2 * s, 0.5)       # the canvas's extent in that direction
        t = (u + half) / (2 * half) if style == "linear" else np.abs(u) / half
    elif style in ("radial", "diamond"):
        v = -x * sa + y * ca
        r = max(math.hypot(w, h) / 2 * s, 0.5)
        t = np.sqrt(u * u + v * v) / r if style == "radial" else (np.abs(u) + np.abs(v)) / r
    else:                                                           # angle: once round, starting at `angle`
        t = (np.arctan2(y, x) - a) % (2 * math.pi) / (2 * math.pi)
        t = np.broadcast_to(t, (h, w))
    return np.clip(t, 0.0, 1.0).astype(np.float32)


def _gradient(p, w, h):
    g = G.flipped(p["gradient"]) if p["reverse"] else p["gradient"]
    n = 1024
    lut = G.sample(g, n)
    lut[:, 3] *= 255.0
    t = gradient_t(p["style"], w, h, p["angle"], p["scale"], p["offset_x"], p["offset_y"])
    out = lut[np.rint(t * (n - 1)).astype(np.int32)]
    if p.get("dither", True):
        # a little noise keeps smooth gradients from showing bands (the same each time)
        out += np.random.default_rng(1).random((h, w, 1), np.float32) - 0.5
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


def _tile_shape(name, u, v):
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


def pattern_tile(name, size, ss=4):
    """(size, size) float32 coverage of one tile, anti-aliased by sampling each pixel ss x ss times."""
    k = size * ss
    c = (np.arange(k, dtype=np.float32) + 0.5) / k
    cov = _tile_shape(name, c[None, :], c[:, None]).astype(np.float32)
    cov = np.broadcast_to(cov, (k, k))
    return cov.reshape(size, ss, size, ss).mean(axis=(1, 3))


def _pattern(p, w, h):
    size = max(4, int(round(TILE * p["scale"] / 100)))
    tile = pattern_tile(p["pattern"], size)
    cov = np.tile(tile, (h // size + 1, w // size + 1))[:h, :w][..., None]
    c1 = QColor(p["color1"])
    c2 = QColor(p["color2"])
    a = np.array([c1.red(), c1.green(), c1.blue()], np.float32)
    b = np.array([c2.red(), c2.green(), c2.blue()], np.float32)
    out = np.empty((h, w, 4), np.float32)
    if p["transparent"]:
        out[..., :3] = a
        out[..., 3:] = cov * 255
    else:
        out[..., :3] = a * cov + b * (1 - cov)
        out[..., 3] = 255
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)
