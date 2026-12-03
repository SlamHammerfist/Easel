"""Spot healing: replace a painted-over area with texture from nearby, blended so it matches its edges.

How it works:
1. A thin ring of pixels just outside the painted area is what the result has to fit in with.
2. Nearby patches (in rings of directions around the area) are compared on that ring, and the one whose
   surroundings look most like the target's surroundings is the texture source.
3. That texture is copied in, plus a smooth colour correction: the difference between target and source on
   the ring, filled across the inside with a push-pull (pyramid) interpolation. So the texture comes from
   the source and the colour and brightness come from the edges.
4. The painted mask's soft edges blend the result over the original.
"""
import math

import numpy as np


def _box_sum(a, r):
    """Sum over a (2r+1) square around each pixel of a 2-D array (zeros outside)."""
    k = 2 * r + 1
    p = np.pad(a, ((r + 1, r), (r + 1, r)))
    c = p.cumsum(0).cumsum(1)
    return c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]


def dilate(b, r):
    return _box_sum(b.astype(np.float32), r) > 0.5


def push_pull(v, known):
    """Fill the unknown pixels of v (h, w, c) smoothly from the known ones (h, w bool)."""
    h, w = known.shape
    if known.all() or not known.any():
        return v
    H, W = h + (h & 1), w + (w & 1)
    vv = np.zeros((H, W, v.shape[2]), np.float32)
    kk = np.zeros((H, W), np.float32)
    vv[:h, :w] = v * known[..., None]
    kk[:h, :w] = known
    vs = vv.reshape(H // 2, 2, W // 2, 2, -1).sum((1, 3))
    ks = kk.reshape(H // 2, 2, W // 2, 2).sum((1, 3))
    cv = np.where(ks[..., None] > 0, vs / np.maximum(ks, 1e-6)[..., None], 0)
    cv = push_pull(cv, ks > 0)
    out = np.repeat(np.repeat(cv, 2, 0), 2, 1)[:h, :w]
    out = np.where(known[..., None], v, out)
    # relax towards a smooth (harmonic) fill: a few neighbour-averaging passes at every level, with the
    # known pixels held fixed (a multigrid cascade, so a few passes are enough)
    k = known[..., None]
    for _ in range(8):
        p = np.pad(out, ((1, 1), (1, 1), (0, 0)), mode="edge")
        avg = (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]) * 0.25
        out = np.where(k, v, avg)
    return out


def _premul(arr):
    f = arr.astype(np.float32)
    f[..., :3] *= f[..., 3:4] / 255.0
    return f


def _straight(f):
    a = f[..., 3:4]
    out = np.empty_like(f)
    out[..., :3] = np.where(a > 0, f[..., :3] * 255.0 / np.where(a > 0, a, 1.0), 0)
    out[..., 3:4] = a
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def spot_heal(arr, mask, keep_alpha=False, avoid=None):
    """arr: (h, w, 4) uint8 straight RGBA. mask: (h, w) float 0..1, how much each pixel is healed.
    avoid: optional (h, w) bool of pixels that are blemishes too (painted over but outside the selection):
    they aren't used as the edge to match or as texture. Returns a new (h, w, 4) uint8 array (arr itself
    if there is nothing to heal)."""
    h, w = mask.shape
    hard = mask > 0.02
    if not hard.any():
        return arr
    ys, xs = np.nonzero(hard)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    size = max(y1 - y0, x1 - x0)
    R = int(min(12, max(3, round(size * 0.15))))
    # the window: the area, its ring, and a margin
    wy0, wy1 = max(0, y0 - R - 1), min(h, y1 + R + 1)
    wx0, wx1 = max(0, x0 - R - 1), min(w, x1 + R + 1)
    hw = hard[wy0:wy1, wx0:wx1]
    bad = hard if avoid is None else (hard | avoid)
    ring = dilate(hw, R) & ~bad[wy0:wy1, wx0:wx1]
    tgt = _premul(arr[wy0:wy1, wx0:wx1])
    full = None

    best, best_off = None, None
    if ring.any():
        rv = tgt[ring]
        dil = dilate(hw, R)
        for scale in (1.0, 1.4, 2.0, 3.0):
            dist = size * scale + R
            for k in range(16):
                ang = 2 * math.pi * k / 16
                dy, dx = int(round(dist * math.sin(ang))), int(round(dist * math.cos(ang)))
                sy0, sx0 = wy0 + dy, wx0 + dx
                sy1, sx1 = wy1 + dy, wx1 + dx
                if sy0 < 0 or sx0 < 0 or sy1 > h or sx1 > w:
                    continue
                # the source must not reach into the area being healed
                if bad[sy0:sy1, sx0:sx1][dil].any():
                    continue
                if full is None:
                    full = _premul(arr)
                src = full[sy0:sy1, sx0:sx1]
                d = src[ring] - rv
                score = float((d * d).mean()) * (1.0 + 0.05 * scale)
                if best is None or score < best:
                    best, best_off = score, (dy, dx)
            if best_off is not None and scale >= 1.4:
                break

    if best_off is not None:
        dy, dx = best_off
        src = full[wy0 + dy:wy1 + dy, wx0 + dx:wx1 + dx].copy()
        corr = push_pull(tgt - src, ring)
        healed = src + corr
    else:
        # nowhere to take texture from (a tiny image, or the area covers most of it): smooth fill
        known = ~bad[wy0:wy1, wx0:wx1]
        healed = push_pull(tgt, known) if known.any() else tgt
    healed[..., 3] = np.clip(healed[..., 3], 0, 255)
    healed[..., :3] = np.clip(healed[..., :3], 0, healed[..., 3:4])
    m = mask[wy0:wy1, wx0:wx1, None].astype(np.float32)
    out_f = tgt * (1 - m) + healed * m
    if keep_alpha:
        oa = tgt[..., 3:4]
        na = out_f[..., 3:4]
        out_f[..., :3] = np.where(na > 0, out_f[..., :3] * oa / np.where(na > 0, na, 1.0), 0)
        out_f[..., 3:4] = oa
    out = arr.copy()
    out[wy0:wy1, wx0:wx1] = _straight(out_f)
    return out
