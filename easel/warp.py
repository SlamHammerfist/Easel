"""Warp: bending pixels with a 4 × 4 grid of control points (one bicubic Bézier patch, shown as a 3 × 3 grid).

The patch maps the unit square (u across, v down) of the source box onto the canvas. With the control points
evenly spaced it is the box itself; any straight-line transform of them is that same transform, exactly."""
import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QImage, QPainterPath, QPolygonF

from .imageops import LAYER_FORMAT

STYLES = ["Custom", "Arc", "Arch", "Bulge", "Flag", "Rise", "Squeeze"]


def bern(t):
    t = np.asarray(t, np.float64)
    s = 1.0 - t
    return np.stack([s * s * s, 3 * t * s * s, 3 * t * t * s, t * t * t], -1)


def dbern(t):
    t = np.asarray(t, np.float64)
    s = 1.0 - t
    return 3 * np.stack([-s * s, s * s - 2 * t * s, 2 * t * s - t * t, t * t], -1)


def evaluate(ctrl, u, v):
    """Points of the patch at parameters u, v (arrays of one shape) -> (..., 2)."""
    return np.einsum("...j,...i,jik->...k", bern(v), bern(u), ctrl)


def grid_from_transform(rect, m=None):
    """Control points for the box `rect` moved by QTransform `m` (none: the box itself)."""
    ctrl = np.zeros((4, 4, 2))
    for j in range(4):
        for i in range(4):
            p = QPointF(rect.x() + rect.width() * i / 3, rect.y() + rect.height() * j / 3)
            if m is not None:
                p = m.map(p)
            ctrl[j, i] = (p.x(), p.y())
    return ctrl


def corners(ctrl):
    return [QPointF(*ctrl[0, 0]), QPointF(*ctrl[0, 3]), QPointF(*ctrl[3, 3]), QPointF(*ctrl[3, 0])]


def bounds(ctrl):
    """A box round the whole patch (it never leaves its control points' hull)."""
    lo, hi = ctrl.reshape(-1, 2).min(0), ctrl.reshape(-1, 2).max(0)
    return QRectF(lo[0], lo[1], hi[0] - lo[0], hi[1] - lo[1])


# ---------------------------------------------------------------- preset shapes
def styled(base, style, bend):
    """Control points for a preset warp of the grid `base`; bend is -100…100 (%)."""
    b = max(-100.0, min(100.0, float(bend))) / 100.0
    off = np.zeros((4, 4, 2))           # (ds, dt) offsets in units of the box's width / height
    k = 4.0 / 3.0 * 0.5 * b             # a cubic's middle points sit 4/3 further out than the bulge they make
    if style == "Arc":                  # the top bows; the bottom stays put
        for j in range(4):
            off[j, 1:3, 1] = -k * (3 - j) / 3
    elif style == "Arch":               # the whole thing bows
        off[:, 1:3, 1] = -k
    elif style == "Bulge":              # top and bottom bow apart
        for j in range(4):
            off[j, 1:3, 1] = -k * (3 - 2 * j) / 3
    elif style == "Flag":               # a wave across
        off[:, 1, 1] = -k * 1.5
        off[:, 2, 1] = k * 1.5
    elif style == "Rise":               # the left end low, the right end high
        off[:, 0:2, 1] = k * 0.75
        off[:, 2:4, 1] = -k * 0.75
    elif style == "Squeeze":            # the middle pinched in
        off[1:3, 0, 0] = k
        off[1:3, 3, 0] = -k
    c00, c30, c33, c03 = base[0, 0], base[0, 3], base[3, 3], base[3, 0]
    out = np.zeros_like(base)
    for j in range(4):
        for i in range(4):
            s, t = i / 3 + off[j, i, 0], j / 3 + off[j, i, 1]
            # bilinear across the base box, so the shape follows a turned or skewed box
            out[j, i] = ((1 - s) * (1 - t) * c00 + s * (1 - t) * c30 + s * t * c33 + (1 - s) * t * c03
                         + (base[j, i] - _bilinear(base, i / 3, j / 3)))
    return out


def _bilinear(base, s, t):
    return ((1 - s) * (1 - t) * base[0, 0] + s * (1 - t) * base[0, 3] + s * t * base[3, 3]
            + (1 - s) * t * base[3, 0])


# ---------------------------------------------------------------- finding a point on the patch
def locate(ctrl, x, y, tol=2.0):
    """(u, v) of the patch point at canvas (x, y), or None if it isn't on the patch."""
    n = 32
    t = np.linspace(0, 1, n + 1)
    uu, vv = np.meshgrid(t, t)
    pts = evaluate(ctrl, uu, vv)
    d = ((pts[..., 0] - x) ** 2 + (pts[..., 1] - y) ** 2)
    j, i = np.unravel_index(np.argmin(d), d.shape)
    u, v = float(uu[j, i]), float(vv[j, i])
    for _ in range(12):
        bu, bv, du, dv = bern(u), bern(v), dbern(u), dbern(v)
        p = np.einsum("j,i,jik->k", bv, bu, ctrl)
        pu = np.einsum("j,i,jik->k", bv, du, ctrl)
        pv = np.einsum("j,i,jik->k", dv, bu, ctrl)
        r = p - (x, y)
        det = pu[0] * pv[1] - pu[1] * pv[0]
        if abs(det) < 1e-12:
            break
        du_ = (r[0] * pv[1] - r[1] * pv[0]) / det
        dv_ = (pu[0] * r[1] - pu[1] * r[0]) / det
        u, v = u - du_, v - dv_
        if abs(du_) < 1e-7 and abs(dv_) < 1e-7:
            break
    if not (-1e-3 <= u <= 1 + 1e-3 and -1e-3 <= v <= 1 + 1e-3):
        return None
    p = evaluate(ctrl, np.array(u), np.array(v))
    if math.hypot(p[0] - x, p[1] - y) > tol:
        return None
    return min(1.0, max(0.0, u)), min(1.0, max(0.0, v))


def drag_surface(ctrl0, u, v, delta):
    """Move the control points so the patch point at (u, v) moves by `delta`, the nearest ones most."""
    w = np.outer(bern(v), bern(u))
    return ctrl0 + (w / (w * w).sum())[..., None] * np.asarray(delta, np.float64)


# ---------------------------------------------------------------- rendering
def _premul_array(img):
    img = img.convertToFormat(QImage.Format_RGBA8888_Premultiplied)
    w, h = img.width(), img.height()
    buf = np.frombuffer(img.constBits(), np.uint8, count=img.sizeInBytes())
    return buf.reshape(h, img.bytesPerLine())[:, :w * 4].reshape(h, w, 4).copy()


def _to_image(arr):
    arr = np.ascontiguousarray(np.clip(arr + 0.5, 0, 255).astype(np.uint8))
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, w * 4, QImage.Format_RGBA8888_Premultiplied).convertToFormat(LAYER_FORMAT)


def _sample(pad, sx, sy, smooth):
    """Pixels at source positions from `pad`, the source (h, w, 4 float) with a transparent pixel all round."""
    h, w = pad.shape[0] - 2, pad.shape[1] - 2
    if not smooth:
        ix = np.clip(np.floor(sx).astype(np.int64) + 1, 0, w + 1)
        iy = np.clip(np.floor(sy).astype(np.int64) + 1, 0, h + 1)
        return pad[iy, ix]
    fx, fy = sx - 0.5, sy - 0.5
    x0, y0 = np.floor(fx).astype(np.int64), np.floor(fy).astype(np.int64)
    ax, ay = (fx - x0)[..., None].astype(np.float32), (fy - y0)[..., None].astype(np.float32)
    x0c, y0c = np.clip(x0 + 1, 0, w + 1), np.clip(y0 + 1, 0, h + 1)
    x1c, y1c = np.clip(x0 + 2, 0, w + 1), np.clip(y0 + 2, 0, h + 1)
    top = pad[y0c, x0c] * (1 - ax) + pad[y0c, x1c] * ax
    bot = pad[y1c, x0c] * (1 - ax) + pad[y1c, x1c] * ax
    return top * (1 - ay) + bot * ay


def mesh_size(ctrl):
    """Enough cells that each is a few pixels across at most, within reason."""
    b = bounds(ctrl)
    return int(max(8, min(64, max(b.width(), b.height()) / 24)))


def warp_over(piece, src, ctrl, base, smooth=True, n=None):
    """`base` (a canvas-sized image) with `piece` (the pixels of box `src`) drawn bent by `ctrl` over it."""
    if n is None:
        n = mesh_size(ctrl)
    w, h = piece.width(), piece.height()
    if w == 0 or h == 0:
        return QImage(base)
    # reach a pixel past the box (the patch carries on smoothly), so smooth edges fade out rather than cut off
    mu, mv = (1.5 / w, 1.5 / h) if smooth else (0.0, 0.0)
    uu, vv = np.meshgrid(np.linspace(-mu, 1 + mu, n + 1), np.linspace(-mv, 1 + mv, n + 1))
    D = evaluate(ctrl, uu, vv)                           # canvas positions of the mesh
    S = np.stack([uu * w, vv * h], -1)                   # their places in the piece
    return draw_mesh(piece, S, D, base, smooth)


def draw_mesh(piece, S, D, base, smooth=True):
    """`base` with `piece` drawn through a mesh: grid points S (positions in the piece, (n+1, n+1, 2)) land at
    D (positions on the canvas, same shape); each cell is two flat triangles."""
    from PySide6.QtGui import QPainter
    W, H = base.width(), base.height()
    srcarr = _premul_array(piece).astype(np.float32)
    h, w = srcarr.shape[:2]
    n = S.shape[0] - 1
    if w == 0 or h == 0 or n < 1:
        return QImage(base)
    # only the part of the canvas the patch can reach
    rx0 = max(0, int(math.floor(D[..., 0].min())) - 1)
    ry0 = max(0, int(math.floor(D[..., 1].min())) - 1)
    rx1 = min(W, int(math.ceil(D[..., 0].max())) + 1)
    ry1 = min(H, int(math.ceil(D[..., 1].max())) + 1)
    out = QImage(base)
    if rx0 >= rx1 or ry0 >= ry1:
        return out
    ys_all, xs_all, sx_all, sy_all = [], [], [], []
    for j in range(n):
        for i in range(n):
            for tri in (((j, i), (j, i + 1), (j + 1, i + 1)), ((j, i), (j + 1, i + 1), (j + 1, i))):
                a, b, c = D[tri[0]], D[tri[1]], D[tri[2]]
                x0 = max(rx0, int(math.floor(min(a[0], b[0], c[0]) - 0.5)))
                x1 = min(rx1, int(math.ceil(max(a[0], b[0], c[0]) + 0.5)))
                y0 = max(ry0, int(math.floor(min(a[1], b[1], c[1]) - 0.5)))
                y1 = min(ry1, int(math.ceil(max(a[1], b[1], c[1]) + 0.5)))
                if x0 >= x1 or y0 >= y1:
                    continue
                e1x, e1y, e2x, e2y = b[0] - a[0], b[1] - a[1], c[0] - a[0], c[1] - a[1]
                det = e1x * e2y - e1y * e2x
                if abs(det) < 1e-12:
                    continue
                gx, gy = np.meshgrid(np.arange(x0, x1) + (0.5 - a[0]), np.arange(y0, y1) + (0.5 - a[1]))
                l1 = (gx * e2y - gy * e2x) / det
                l2 = (e1x * gy - e1y * gx) / det
                inside = (l1 >= -1e-6) & (l2 >= -1e-6) & (l1 + l2 <= 1 + 1e-6)
                ys, xs = np.nonzero(inside)
                if not len(ys):
                    continue
                l1, l2 = l1[ys, xs], l2[ys, xs]
                l0 = 1 - l1 - l2
                sa, sb, sc = S[tri[0]], S[tri[1]], S[tri[2]]
                sx_all.append(l0 * sa[0] + l1 * sb[0] + l2 * sc[0])
                sy_all.append(l0 * sa[1] + l1 * sb[1] + l2 * sc[1])
                ys_all.append(ys + (y0 - ry0))
                xs_all.append(xs + (x0 - rx0))
    if not ys_all:
        return out
    pad = np.zeros((h + 2, w + 2, 4), np.float32)
    pad[1:-1, 1:-1] = srcarr
    ys, xs = np.concatenate(ys_all), np.concatenate(xs_all)
    vals = _sample(pad, np.concatenate(sx_all), np.concatenate(sy_all), smooth)
    rw, rh = rx1 - rx0, ry1 - ry0
    region = _premul_array(base.copy(rx0, ry0, rw, rh)).astype(np.float32)
    layer = np.zeros((rh, rw, 4), np.float32)
    done = np.zeros((rh, rw), bool)
    layer[ys, xs] = vals                                 # where the patch folds over itself, the later part wins
    done[ys, xs] = True
    a = layer[..., 3:4] / 255.0
    region = np.where(done[..., None], layer + region * (1 - a), region)
    p = QPainter(out)
    p.setCompositionMode(QPainter.CompositionMode_Source)
    p.drawImage(rx0, ry0, _to_image(region))
    p.end()
    return out


# ---------------------------------------------------------------- shapes
def warp_path(path, src, ctrl, step=3.0):
    """A QPainterPath (a selection's outline) bent like the pixels in box `src`."""
    out = QPainterPath()
    w, h = max(src.width(), 1e-9), max(src.height(), 1e-9)
    for poly in path.toSubpathPolygons():
        pts = []
        n = poly.count()
        for k in range(n):
            a = poly.at(k)
            pts.append((a.x(), a.y()))
            if k + 1 < n:
                b = poly.at(k + 1)
                m = int(math.hypot(b.x() - a.x(), b.y() - a.y()) // step)
                for s in range(1, m):
                    t = s / m
                    pts.append((a.x() + (b.x() - a.x()) * t, a.y() + (b.y() - a.y()) * t))
        if len(pts) < 3:
            continue
        arr = np.array(pts)
        p = evaluate(ctrl, (arr[:, 0] - src.x()) / w, (arr[:, 1] - src.y()) / h)
        out.addPolygon(QPolygonF([QPointF(x, y) for x, y in p]))
        out.closeSubpath()
    return out
