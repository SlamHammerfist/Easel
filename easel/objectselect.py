"""Object Selection: find the object inside a box or a lasso drawn around it.

The area outside what you drew (and its very edge) is taken as background; the rest starts as the object. Easel
then repeats: learn the colours of each, decide for every pixel which it looks more like (neighbours of a similar
colour lean the same way, so the answer follows the picture's edges), and learn again from the answer. This runs
on a smaller copy of the picture; the edge is then worked out at full size from the colours, as Select and
Mask's edge detection does."""
import numpy as np

from . import refine as R
from .imageops import connected_mask

WORK_SIZE = 360          # the longest side of the copy the object is found on
BINS = 16                # colour histogram bins per channel


# ---------------------------------------------------------------- colour models
def _bin_index(rgb):
    q = np.clip((rgb * BINS).astype(np.int32), 0, BINS - 1)
    return (q[..., 0] * BINS + q[..., 1]) * BINS + q[..., 2]


def _colour_model(idx, weight):
    """A smoothed colour histogram: how likely each colour bin is, for the weighted pixels."""
    h = np.bincount(idx.ravel(), weights=weight.ravel(), minlength=BINS ** 3).reshape(BINS, BINS, BINS)
    for ax in range(3):                         # blur a little along each axis, so near colours count too
        p = np.pad(h, [(1, 1) if a == ax else (0, 0) for a in range(3)], mode="edge")
        sl = lambda a, b: tuple(slice(a, b if b else None) if k == ax else slice(None) for k in range(3))
        h = 0.25 * p[sl(0, -2)] + 0.5 * p[sl(1, -1)] + 0.25 * p[sl(2, 0)]
    h = h.ravel()
    return h / max(float(h.sum()), 1e-9) + 1e-6


# ---------------------------------------------------------------- reaching across the picture
def edge_costs(rgb):
    """The cost of stepping to each neighbour: how much the colour changes, less what's just noise.
    Returns (cx, cy): (h, w-1) and (h-1, w)."""
    dx = np.sqrt(((rgb[:, 1:] - rgb[:, :-1]) ** 2).sum(-1))
    dy = np.sqrt(((rgb[1:] - rgb[:-1]) ** 2).sum(-1))
    allv = np.concatenate([dx.ravel(), dy.ravel()])
    noise = float(np.median(allv)) * 2.0 + 1e-4
    return np.maximum(dx - noise, 0) + 1e-4, np.maximum(dy - noise, 0) + 1e-4


def geodesic(seeds, cx, cy, sweeps=3):
    """Shortest-path cost from the seed pixels to every pixel, paying the edge costs along the way (sweeps
    up, down, left and right, a few times over so paths can turn)."""
    h, w = seeds.shape
    d = np.where(seeds, 0.0, np.inf).astype(np.float32)
    for _ in range(sweeps):
        for y in range(1, h):
            np.minimum(d[y], d[y - 1] + cy[y - 1], out=d[y])
        for y in range(h - 2, -1, -1):
            np.minimum(d[y], d[y + 1] + cy[y], out=d[y])
        for x in range(1, w):
            np.minimum(d[:, x], d[:, x - 1] + cx[:, x - 1], out=d[:, x])
        for x in range(w - 2, -1, -1):
            np.minimum(d[:, x], d[:, x + 1] + cx[:, x], out=d[:, x])
    return d


# ---------------------------------------------------------------- tidying the answer
def label_parts(m, limit=400):
    """The connected parts of bool mask `m` (4-way), biggest first, as (area, mask) pairs; at most `limit`."""
    left = m.copy()
    parts = []
    while left.any() and len(parts) < limit:
        y = int(np.flatnonzero(left.any(1))[0])
        x = int(np.flatnonzero(left[y])[0])
        part = connected_mask(left, x, y)
        left &= ~part
        parts.append((int(part.sum()), part))
    parts.sort(key=lambda t: -t[0])
    return parts


def _tidy(m, keep_ratio=0.15, hole_ratio=0.02):
    """Drop specks and small stray bits; fill small holes."""
    if not m.any():
        return m
    m = R.dilate(R.erode(m.astype(np.float32), 1), 1) > 0.5         # specks off
    if not m.any():
        return m
    parts = label_parts(m)
    big = parts[0][0]
    out = np.zeros_like(m)
    for area, part in parts:
        if area >= big * keep_ratio:
            out |= part
    # holes: background parts that don't reach the border, and are small
    holes = ~out
    total = int(out.sum())
    border = np.zeros_like(out)
    border[0, :] = border[-1, :] = border[:, 0] = border[:, -1] = True
    for area, part in label_parts(holes, limit=200):
        if area < total * hole_ratio and not (part & border).any():
            out |= part
    return out


# ---------------------------------------------------------------- finding the object
def _find_small(rgb, opaque, region, iterations=5, mf_steps=14, gamma=1.6):
    """On the small copy: (h, w) float 0–1, how much each pixel looks like part of the object."""
    h, w = region.shape
    inside = region > 0.5
    # the background: outside the region, and the region's own rim (a box is drawn just around the object)
    rim = inside & ~(R.erode(inside.astype(np.float32), 1) > 0.5)
    bg_known = ~inside | rim
    if inside.sum() < 4:
        return np.zeros((h, w), np.float32)
    idx = _bin_index(rgb)
    # nearer the middle of what was drawn is more likely the object
    size = max(2.0, np.sqrt(float(inside.sum())))
    near = R.blur(inside.astype(np.float32), size * 0.12)
    prior = 1.2 * (near - 0.6)
    # neighbours of a similar colour lean the same way
    dx = ((rgb[:, 1:] - rgb[:, :-1]) ** 2).sum(-1)
    dy = ((rgb[1:] - rgb[:-1]) ** 2).sum(-1)
    beta = 1.0 / (2.0 * max(1e-6, float(np.concatenate([dx.ravel(), dy.ravel()]).mean())))
    wx, wy = np.exp(-beta * dx), np.exp(-beta * dy)
    norm = np.zeros((h, w), np.float32)
    norm[:, 1:] += wx
    norm[:, :-1] += wx
    norm[1:] += wy
    norm[:-1] += wy
    norm = np.maximum(norm, 1e-6)
    bg_w = bg_known.astype(np.float32)
    pb = _colour_model(idx, bg_w)
    # the first guess at the object's colours: those the region has more of than the background explains
    n_in = float(inside.sum())
    h_in = np.bincount(idx[inside], minlength=BINS ** 3).astype(np.float64)
    excess = np.maximum(h_in - 0.6 * pb * n_in, 0)
    keep = excess / np.maximum(h_in, 1e-9)
    fg_w = keep[idx] * inside
    if fg_w.sum() < 1:
        fg_w = inside.astype(np.float32)
    q = None
    for it in range(iterations):
        pf = _colour_model(idx, fg_w * opaque)
        pb = _colour_model(idx, bg_w)
        data = np.clip(np.log(pf[idx]) - np.log(pb[idx]), -6, 6) + prior
        data = np.where(opaque > 0.5, data, -6.0)
        if q is None:
            # background that can be reached from the rim without crossing an edge is background
            seeds = bg_known & (data < 0.5)
            if not seeds.any():
                seeds = bg_known
            cx, cy = edge_costs(rgb)
            reach = geodesic(seeds, cx, cy)
            geo = -4.0 * np.clip(1.0 - reach / 0.12, 0, 1)
        data = data + geo
        if q is None:
            q = 1.0 / (1.0 + np.exp(-data))
            q[bg_known] = 0
        for _ in range(mf_steps):
            s = 2 * q - 1
            agg = np.zeros((h, w), np.float32)
            agg[:, 1:] += wx * s[:, :-1]
            agg[:, :-1] += wx * s[:, 1:]
            agg[1:] += wy * s[:-1]
            agg[:-1] += wy * s[1:]
            q = 1.0 / (1.0 + np.exp(-(data + gamma * agg * (4.0 / norm) * 0.5)))
            q[bg_known] = 0
        fg = q > 0.5
        if it < iterations - 1:
            if not fg.any():
                break
            fg_w = q * inside
            bg_w = np.maximum(bg_known.astype(np.float32), (1 - q) * inside * 0.5)
    return q


def find_object(arr, region, work_size=WORK_SIZE):
    """The object inside `region`.
    arr: (h, w, 4) uint8 RGBA picture; region: (h, w) bool or 0–1, the box or lasso drawn round it.
    Returns (h, w) float32 0–1 (0 everywhere when nothing could be found)."""
    H, W = region.shape
    reg = region.astype(np.float32) if region.dtype != np.float32 else region
    on = reg > 0.5
    out = np.zeros((H, W), np.float32)
    if on.sum() < 16:
        return out
    ys, xs = np.nonzero(on.any(1))[0], np.nonzero(on.any(0))[0]
    y0, y1, x0, x1 = int(ys[0]), int(ys[-1]) + 1, int(xs[0]), int(xs[-1]) + 1
    pad = max(6, int(0.08 * max(y1 - y0, x1 - x0)))
    cy0, cy1, cx0, cx1 = max(0, y0 - pad), min(H, y1 + pad), max(0, x0 - pad), min(W, x1 + pad)
    crop = arr[cy0:cy1, cx0:cx1]
    creg = reg[cy0:cy1, cx0:cx1]
    rgb = crop[..., :3].astype(np.float32) / 255.0
    opaque = (crop[..., 3] > 16).astype(np.float32)
    ch, cw = creg.shape
    f = int(max(1, np.ceil(max(ch, cw) / float(work_size))))
    s_rgb = R._shrink(rgb, f).astype(np.float32)
    s_reg = R._shrink(creg, f) > 0.5
    s_opq = R._shrink(opaque, f).astype(np.float32)
    q = _find_small(s_rgb, s_opq, s_reg)
    fg = _tidy((q > 0.5) & s_reg)
    if not fg.any():
        return out
    # back to full size: a smooth version of the small answer, then the edge from the colours
    if f > 1:
        big = np.repeat(np.repeat(R.blur(fg.astype(np.float32), 0.6), f, 0), f, 1)[:ch, :cw]
        big = R.blur(big, f * 0.5)
    else:
        big = fg.astype(np.float32)
    hard = ((big >= 0.5) & (creg > 0.5)).astype(np.float32)
    band = R.edge_band(hard, max(2, int(round(f * 1.5)) + 1)) * (creg > 0.5)
    soft = R.detect_edges(hard, rgb, band)
    soft = R.smooth(soft, 10)
    soft = np.where(creg > 0.5, soft, 0) * np.where(opaque > 0, 1.0, 0.0)
    out[cy0:cy1, cx0:cx1] = soft
    return out
