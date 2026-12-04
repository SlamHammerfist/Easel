"""Select and Mask: refining a selection's edge.

Masks are (h, w) float32 arrays from 0 (not selected) to 1 (selected). The steps run in this order, as in the
window: edge detection (working out see-through edges such as hair from the colours), Smooth, Feather,
Contrast and Shift Edge."""
import numpy as np

from .imageops import gaussian_blur_f


# ---------------------------------------------------------------- building blocks
def _max_1d(f, r, axis):
    """Largest value within r pixels along one axis (edges clamped), by doubling windows."""
    if r < 1:
        return f
    n = f.shape[axis]
    w = 2 * r + 1
    pad = [(0, 0)] * f.ndim
    pad[axis] = (r, r + w)
    g = np.pad(f, pad, mode="edge")
    span = 1
    while span * 2 <= w:
        sl_a = [slice(None)] * f.ndim
        sl_b = [slice(None)] * f.ndim
        sl_a[axis] = slice(0, g.shape[axis] - span)
        sl_b[axis] = slice(span, g.shape[axis])
        g = np.maximum(g[tuple(sl_a)], g[tuple(sl_b)])
        span *= 2
    # g[i] is now the max of [i, i + span); two overlapping windows cover [i, i + w)
    s1 = [slice(None)] * f.ndim
    s2 = [slice(None)] * f.ndim
    s1[axis] = slice(0, n)
    s2[axis] = slice(w - span, w - span + n)
    return np.maximum(g[tuple(s1)], g[tuple(s2)])


def dilate(m, r):
    r = int(round(r))
    return _max_1d(_max_1d(m, r, 0), r, 1) if r > 0 else m


def erode(m, r):
    r = int(round(r))
    return 1.0 - dilate(1.0 - m, r) if r > 0 else m


def blur(m, sigma):
    """A Gaussian blur of a 2-D float array (sigma in pixels)."""
    if sigma <= 0:
        return m
    return gaussian_blur_f(m[..., None].astype(np.float32), sigma * 2)[..., 0]


def _local_mean(rgb, weight, s):
    """Average colour of the weighted pixels near each pixel (and how much weight there was)."""
    w = blur(weight, s)
    c = gaussian_blur_f((rgb * weight[..., None]).astype(np.float32), s * 2)
    return c / np.maximum(w, 1e-6)[..., None], w


def _shrink(a, f):
    """Average f × f blocks (the edges padded)."""
    if f <= 1:
        return a
    h, w = a.shape[:2]
    ph, pw = (-h) % f, (-w) % f
    if ph or pw:
        pad = [(0, ph), (0, pw)] + [(0, 0)] * (a.ndim - 2)
        a = np.pad(a, pad, mode="edge")
    H, W = a.shape[0] // f, a.shape[1] // f
    return a.reshape(H, f, W, f, *a.shape[2:]).mean(axis=(1, 3))


def _sample(a, ys, xs, f):
    """Values of the shrunk array `a` (made by _shrink(…, f)) at full-size pixels ys, xs, bilinearly."""
    if f <= 1:
        return a[ys, xs]
    H, W = a.shape[:2]
    fy = np.clip((ys + 0.5) / f - 0.5, 0, H - 1)
    fx = np.clip((xs + 0.5) / f - 0.5, 0, W - 1)
    y0, x0 = np.floor(fy).astype(np.int64), np.floor(fx).astype(np.int64)
    y1, x1 = np.minimum(y0 + 1, H - 1), np.minimum(x0 + 1, W - 1)
    ty, tx = fy - y0, fx - x0
    if a.ndim == 3:
        ty, tx = ty[:, None], tx[:, None]
    top = a[y0, x0] * (1 - tx) + a[y0, x1] * tx
    bot = a[y1, x0] * (1 - tx) + a[y1, x1] * tx
    return top * (1 - ty) + bot * ty


def _near_colour(rgb, weight, s, ys, xs):
    """At pixels ys, xs: the average colour of the weighted pixels around them (about s pixels away), and how
    much weight was found. Worked out on a smaller copy, since it changes slowly across the picture."""
    f = int(max(1, s // 3))
    sw = _shrink(weight, f).astype(np.float32)
    sc = _shrink(rgb * weight[..., None], f).astype(np.float32)
    bw = blur(sw, s / f)
    bc = gaussian_blur_f(sc, 2 * s / f)
    col = bc / np.maximum(bw, 1e-6)[..., None]
    return _sample(col, ys, xs, f), _sample(bw, ys, xs, f)


# ---------------------------------------------------------------- the steps
def edge_band(m, radius):
    """Where edge detection works: within `radius` pixels of the selection's edge."""
    if radius <= 0:
        return np.zeros_like(m)
    hard = (m >= 0.5).astype(np.float32)
    return np.clip(dilate(hard, radius) - erode(hard, radius), 0, 1)


def detect_edges(m, rgb, band):
    """Re-estimate the mask inside `band` from the colours: each pixel there is taken as a mix of the
    foreground colour nearby and the background colour nearby, and its share of foreground is its alpha.
    Pixels where the two colours are too alike keep the mask they had."""
    unknown = band > 0.02
    if not unknown.any():
        return m
    hard = m >= 0.5
    fg = (hard & ~unknown).astype(np.float32)
    bg = (~hard & ~unknown).astype(np.float32)
    ys, xs = np.nonzero(unknown)
    # sample from about as far as the band is wide (its area over its length, roughly)
    width = float(unknown.sum()) / max(1.0, float(np.sqrt(len(ys))) * 2)
    s = min(40.0, max(4.0, width))
    F, wf = _near_colour(rgb, fg, s, ys, xs)
    B, wb = _near_colour(rgb, bg, s, ys, xs)
    # where one side is out of reach, look further
    lost = (wf < 0.01) | (wb < 0.01)
    if lost.any():
        F2, wf2 = _near_colour(rgb, fg, s * 4, ys, xs)
        B2, wb2 = _near_colour(rgb, bg, s * 4, ys, xs)
        F = np.where((wf < 0.01)[:, None], F2, F)
        B = np.where((wb < 0.01)[:, None], B2, B)
        wf, wb = np.maximum(wf, wf2), np.maximum(wb, wb2)
    px = rgb[ys, xs]
    d = F - B
    denom = (d * d).sum(-1)
    a = np.clip(((px - B) * d).sum(-1) / np.maximum(denom, 1e-6), 0, 1)
    ok = (denom > (0.12 ** 2)) & (wf > 1e-3) & (wb > 1e-3)
    old = m[ys, xs]
    bw = band[ys, xs]
    out = m.astype(np.float32).copy()
    out[ys, xs] = old * (1 - bw) + np.where(ok, a, old) * bw
    return out


def smooth(m, amount):
    """Rounds off jagged edges (amount 0–100) and keeps them crisp."""
    if amount <= 0:
        return m
    s = amount / 10.0
    return np.clip((blur(m, s) - 0.5) * max(1.0, 2.5 * s) + 0.5, 0, 1)


def feather(m, px):
    return np.clip(blur(m, px / 2.0), 0, 1) if px > 0 else m


def contrast(m, amount):
    """Sharpens soft edges (amount 0–100 %)."""
    if amount <= 0:
        return m
    if amount >= 100:
        return np.where(m > 0.5, 1.0, np.where(m < 0.5, 0.0, 0.5)).astype(np.float32)
    g = 1.0 / (1.0 - amount / 100.0)
    return np.clip((m - 0.5) * g + 0.5, 0, 1)


def shift_edge(m, px):
    """Moves the edge out (positive) or in (negative) by px pixels."""
    if px > 0:
        return dilate(m, px)
    if px < 0:
        return erode(m, -px)
    return m


def margin(params):
    """How far outside the selection the steps can reach, in pixels."""
    return int(params.get("radius", 0) + params.get("feather", 0) * 1.5 + abs(params.get("shift", 0))
               + params.get("smooth", 0) / 3 + 8)


def refine(m, rgb, params, band_extra=None):
    """All the steps. rgb: (h, w, 3) float 0–1 (needed for edge detection); params: radius, smooth, feather,
    contrast, shift (see the window); band_extra: (h, w) 0–1, where the Refine Edge brush has painted."""
    m = m.astype(np.float32)
    band = edge_band(m, params.get("radius", 0))
    if band_extra is not None:
        band = np.maximum(band, band_extra)
    if rgb is not None:
        m = detect_edges(m, rgb, band)
    m = smooth(m, params.get("smooth", 0))
    m = feather(m, params.get("feather", 0))
    m = contrast(m, params.get("contrast", 0))
    m = shift_edge(m, params.get("shift", 0))
    return m


def decontaminate(rgb, alpha, amount=1.0, radius=6.0):
    """Edge colours with the background's colour taken out: partly selected pixels take on the colour of the
    fully selected pixels nearby. amount 0–1."""
    if amount <= 0:
        return rgb
    solid = (alpha > 0.95).astype(np.float32)
    edge = (alpha > 0.004) & (alpha <= 0.95)
    if not solid.any() or not edge.any():
        return rgb
    ys, xs = np.nonzero(edge)
    s = max(4.0, radius)
    F, w = _near_colour(rgb, solid, s, ys, xs)
    lost = w < 0.01
    if lost.any():
        F2, _ = _near_colour(rgb, solid, s * 6, ys, xs)
        F = np.where(lost[:, None], F2, F)
    t = (amount * (1.0 - alpha[ys, xs]))[:, None]
    out = rgb.copy()
    out[ys, xs] = rgb[ys, xs] * (1 - t) + F * t
    return out
