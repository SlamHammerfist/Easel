"""Smart objects: a layer that keeps its original pixels and redraws itself from them.

A smart object is {"source": QImage (the original pixels), "ops": [...], "filters": [...]}:

  ops      how the source is placed on the canvas, in order. Each is {"m": the 9 numbers of a QTransform}
           (moves, scaling, rotating, skewing, perspective) or {"warp": {"src": [x, y, w, h], "ctrl": 4 x 4 x 2}}
           (a Warp: the box `src` on the canvas bent by the control points, see warp.py). Transforms one after
           another are kept as one, so the pixels are only ever resampled once from the source.
  filters  smart filters, applied after placing, in order: {"kind": an adjustment or filter key (see
           adjustments.py), "params": its settings, "on": bool}. They can be changed, hidden or removed later.

So scaling down and back up, or rotating many times, loses nothing: each change redraws from the source.
"""
import copy
import json
import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QTransform

from . import adjustments as adjlib
from . import warp as warplib
from .imageops import LAYER_FORMAT


def matrix_op(t):
    return {"m": [t.m11(), t.m12(), t.m13(), t.m21(), t.m22(), t.m23(), t.m31(), t.m32(), t.m33()]}


def to_transform(op):
    return QTransform(*op["m"])


def new(source, placement=None):
    """A smart object of `source` (a QImage), drawn on the canvas by QTransform `placement` (default: at 0, 0)."""
    return {"source": source.convertToFormat(LAYER_FORMAT),
            "ops": [matrix_op(placement if placement is not None else QTransform())], "filters": []}


def copy_smart(s):
    if s is None:
        return None
    return {"source": s["source"], "ops": copy.deepcopy(s["ops"]), "filters": copy.deepcopy(s["filters"])}


def same(a, b):
    return (a is None) == (b is None) and (a is None or (a["source"].cacheKey() == b["source"].cacheKey()
                                                         and a["ops"] == b["ops"] and a["filters"] == b["filters"]))


# ------------------------------------------------------------ changing it
def add_transform(s, t):
    """Place it further by QTransform `t` (canvas coordinates)."""
    if s["ops"] and "m" in s["ops"][-1]:
        s["ops"][-1] = matrix_op(to_transform(s["ops"][-1]) * t)
    else:
        s["ops"].append(matrix_op(t))


def add_warp(s, src, ctrl):
    """Bend it like Warp: the canvas box `src` (QRectF) onto the control points `ctrl` (4 x 4 x 2)."""
    s["ops"].append({"warp": {"src": [src.x(), src.y(), src.width(), src.height()],
                              "ctrl": np.asarray(ctrl, np.float64).tolist()}})


def is_flat(s):
    """Whether it's placed by transforms alone (no warp), so it can be drawn in one go."""
    return all("m" in op for op in s["ops"])


def placement(s):
    """The QTransform that places it, when is_flat."""
    t = QTransform()
    for op in s["ops"]:
        t = t * to_transform(op)
    return t


def map_points(s, pts):
    """Canvas positions of source positions `pts` ((..., 2) array)."""
    p = np.asarray(pts, np.float64)
    for op in s["ops"]:
        if "m" in op:
            m = op["m"]
            x, y = p[..., 0], p[..., 1]
            w = x * m[2] + y * m[5] + m[8]
            w = np.where(np.abs(w) < 1e-12, 1e-12, w)
            p = np.stack([(x * m[0] + y * m[3] + m[6]) / w, (x * m[1] + y * m[4] + m[7]) / w], -1)
        else:
            sx, sy, sw, sh = op["warp"]["src"]
            ctrl = np.asarray(op["warp"]["ctrl"], np.float64)
            p = warplib.evaluate(ctrl, (p[..., 0] - sx) / max(sw, 1e-9), (p[..., 1] - sy) / max(sh, 1e-9))
    return p


def bounds(s):
    """Roughly where it lands on the canvas (QRectF)."""
    sw, sh = s["source"].width(), s["source"].height()
    g = np.stack(np.meshgrid(np.linspace(0, sw, 9), np.linspace(0, sh, 9)), -1)
    d = map_points(s, g)
    lo, hi = d.reshape(-1, 2).min(0), d.reshape(-1, 2).max(0)
    return QRectF(lo[0], lo[1], hi[0] - lo[0], hi[1] - lo[1])


# ------------------------------------------------------------ drawing
def render_placed(s, w, h, smooth=True):
    """The source placed on a w x h canvas (before smart filters)."""
    out = QImage(w, h, LAYER_FORMAT)
    out.fill(Qt.transparent)
    src = s["source"]
    if src.isNull() or src.width() == 0 or src.height() == 0:
        return out
    if is_flat(s):
        p = QPainter(out)
        p.setRenderHint(QPainter.SmoothPixmapTransform, smooth)
        p.setTransform(placement(s))
        p.drawImage(0, 0, src)
        p.end()
        return out
    sw, sh = src.width(), src.height()
    b = bounds(s)
    n = int(max(8, min(96, max(b.width(), b.height()) / 12)))
    mu, mv = (1.5 / sw, 1.5 / sh) if smooth else (0.0, 0.0)
    uu, vv = np.meshgrid(np.linspace(-mu, 1 + mu, n + 1), np.linspace(-mv, 1 + mv, n + 1))
    S = np.stack([uu * sw, vv * sh], -1)
    return warplib.draw_mesh(src, S, map_points(s, S), out, smooth)


def filter_title(f):
    if f["kind"] in adjlib.ADJUSTMENTS:
        return adjlib.ADJUSTMENTS[f["kind"]][0]
    if f["kind"] in adjlib.INSTANT:
        return adjlib.INSTANT[f["kind"]][0]
    return f["kind"]


def new_filter(kind, params=None):
    f = adjlib.new(kind, params)
    if kind in adjlib.INSTANT:
        f["params"] = {}
    f["on"] = True
    return f


def apply_filters(img, filters):
    """`img` with the smart filters that are on applied, in order."""
    on = [f for f in filters if f.get("on", True)]
    if not on:
        return img
    from .imageops import to_array, to_qimage
    arr = to_array(img)
    for f in on:
        arr = adjlib.apply({"kind": f["kind"], "params": f.get("params") or {}}, arr)
    return to_qimage(arr)


def render(s, w, h, smooth=True):
    return apply_filters(render_placed(s, w, h, smooth), s["filters"])


# ------------------------------------------------------------ saving
def to_json(s):
    """Everything but the source pixels (saved as an image next to it)."""
    return json.dumps({"ops": s["ops"], "filters": s["filters"]}, sort_keys=True)


def from_json(text, source):
    """A smart object from its JSON and source image, or None if they can't be read."""
    try:
        d = json.loads(text)
        ops, filters = d["ops"], d.get("filters") or []
        clean = []
        for op in ops:
            if "m" in op:
                m = [float(v) for v in op["m"]]
                if len(m) != 9 or not all(math.isfinite(v) for v in m):
                    return None
                clean.append({"m": m})
            else:
                src = [float(v) for v in op["warp"]["src"]]
                ctrl = np.asarray(op["warp"]["ctrl"], np.float64)
                if len(src) != 4 or ctrl.shape != (4, 4, 2) or not np.isfinite(ctrl).all():
                    return None
                clean.append({"warp": {"src": src, "ctrl": ctrl.tolist()}})
        fl = []
        for f in filters:
            if f.get("kind") in adjlib.ADJUSTMENTS or f.get("kind") in adjlib.INSTANT:
                fl.append({"kind": f["kind"], "params": adjlib.clean_params(f["kind"], f.get("params")),
                           "on": bool(f.get("on", True))})
        if source is None or source.isNull() or not clean:
            return None
        return {"source": source.convertToFormat(LAYER_FORMAT), "ops": clean, "filters": fl}
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
