"""Content-aware fill: fill a selected area with texture from the rest of the image, so the result looks
as if the area had never been there.

How it works (patch-based inpainting, after Wexler et al. and Barnes et al.'s PatchMatch):
1. The image is cropped to the area plus a margin of surroundings to sample from, and made into a pyramid
   by halving until the area is small. On the smallest image the area is filled smoothly from its edges.
2. On each level, from smallest to full size, a few rounds of:
   - matching: for every 7x7 patch that touches the area, find a similar patch entirely outside it
     (PatchMatch: start from a guess, take good matches from neighbours, then try random nearby ones);
   - voting: each pixel in the area becomes the weighted average of what the patches covering it say it
     should be, with closer matches counting more.
   The matches found on one level are scaled up as the starting guess for the next, so large structures
   are settled on the small images and fine texture on the large ones.
3. Pixels outside the area are never changed.
"""
import numpy as np

from .heal import _premul, _straight, dilate, push_pull

HALF = 3                       # patches are 7x7
_DY, _DX = np.mgrid[-HALF:HALF + 1, -HALF:HALF + 1]
_DY, _DX = _DY.ravel(), _DX.ravel()
CHUNK = 16384                  # patches compared at once (keeps memory in check)


def _erode(b, r):
    return ~dilate(~b, r)


def _patches(img, ys, xs):
    """(n, 49, c) patches of img centred on (ys, xs)."""
    return img[ys[:, None] + _DY[None, :], xs[:, None] + _DX[None, :]]


def _dist(img, tp, sy, sx):
    """Squared distance between target patches tp (n, 49, c) and the patches of img at (sy, sx)."""
    out = np.empty(len(sy), np.float32)
    for k in range(0, len(sy), CHUNK):
        d = tp[k:k + CHUNK] - _patches(img, sy[k:k + CHUNK], sx[k:k + CHUNK])
        out[k:k + CHUNK] = np.einsum("npc,npc->n", d, d)
    return out


class _Level:
    def __init__(self, img, hole, sample):
        self.img = img                                   # (H, W, 4) float32 premultiplied, padded by HALF
        self.hole = hole                                 # (H, W) bool
        H, W = hole.shape
        inside = np.zeros_like(hole)
        inside[HALF:H - HALF, HALF:W - HALF] = True
        # a source patch must lie wholly outside the area, inside the image and in the sampling area
        self.src_ok = _erode(sample & ~hole & inside, HALF) & inside
        # every patch that touches the area is a target
        self.tgt = dilate(hole, HALF) & inside
        self.ty, self.tx = np.nonzero(self.tgt)
        sy, sx = np.nonzero(self.src_ok)
        self.sy_all, self.sx_all = sy, sx


def _random_sources(lv, n, rng):
    k = rng.integers(0, len(lv.sy_all), n)
    return lv.sy_all[k], lv.sx_all[k]


def _patchmatch(lv, ny, nx, rng, iters, reach=None):
    """Improve the matches (ny, nx: source centre for each target patch) on level lv. reach: how far the
    search looks around each match (None: the whole level, for the first level, which starts from random)."""
    img, ok = lv.img, lv.src_ok
    H, W = ok.shape
    ty, tx = lv.ty, lv.tx
    tp = _patches(img, ty, tx)
    best = _dist(img, tp, ny, nx)
    # where each target's match is stored, so neighbours can be looked up
    idx = np.full((H, W), -1, np.int64)
    idx[ty, tx] = np.arange(len(ty))

    def consider(cy, cx, mask):
        cy, cx = cy[mask], cx[mask]
        sel = np.nonzero(mask)[0]
        good = (cy >= 0) & (cy < H) & (cx >= 0) & (cx < W)
        sel, cy, cx = sel[good], cy[good], cx[good]
        good = ok[cy, cx]
        sel, cy, cx = sel[good], cy[good], cx[good]
        if not len(sel):
            return
        d = _dist(img, tp[sel], cy, cx)
        better = d < best[sel]
        s = sel[better]
        ny[s], nx[s], best[s] = cy[better], cx[better], d[better]

    span = max(H, W)
    jumps = [j for j in ((8, 4, 2, 1) if reach is None else (2, 1)) if j < span]
    for it in range(iters):
        # propagation: a neighbour's match, shifted by the same step, is often a good match here too
        # (done for all pixels at once, with jumps so good matches spread across the area quickly)
        for j in jumps:
            for dy, dx in ((0, -j), (-j, 0), (0, j), (j, 0)) if it % 2 == 0 else ((0, j), (j, 0), (0, -j), (-j, 0)):
                qy, qx = ty + dy, tx + dx
                inb = (qy >= 0) & (qy < H) & (qx >= 0) & (qx < W)
                q = np.full(len(ty), -1, np.int64)
                q[inb] = idx[qy[inb], qx[inb]]
                has = q >= 0
                cy = np.where(has, ny[np.maximum(q, 0)] - dy, -1)
                cx = np.where(has, nx[np.maximum(q, 0)] - dx, -1)
                consider(cy, cx, has)
        # random search around the current match, in shrinking windows
        r = span if reach is None else min(span, reach)
        while r >= 1:
            cy = ny + rng.integers(-r, r + 1, len(ny))
            cx = nx + rng.integers(-r, r + 1, len(nx))
            consider(cy, cx, np.ones(len(ny), bool))
            r //= 2
        # and a few fresh random guesses, so nothing stays stuck in a poor match
        cy, cx = _random_sources(lv, len(ny), rng)
        consider(cy, cx, np.ones(len(ny), bool))
    return best


def _vote(lv, ny, nx, best):
    """Rebuild the area's pixels from the patches that cover them."""
    img, hole = lv.img, lv.hole
    sigma2 = max(float(np.percentile(best, 75)), 1e-3)
    w = np.exp(-best / (2 * sigma2)).astype(np.float32)[:, None]
    acc = np.zeros_like(img)
    wsum = np.zeros(hole.shape, np.float32)
    ty, tx = lv.ty, lv.tx
    for dy, dx in zip(_DY, _DX):
        py, px = ty + dy, tx + dx
        acc[py, px] += img[ny + dy, nx + dx] * w      # (py, px) are distinct for one offset
        wsum[py, px] += w[:, 0]
    fill = hole & (wsum > 0)
    img[fill] = acc[fill] / wsum[fill][:, None]


def _down(img, hole, sample):
    H, W = hole.shape
    h2, w2 = H // 2, W // 2
    i = img[:h2 * 2, :w2 * 2]
    a = i.reshape(h2, 2, w2, 2, -1).mean((1, 3))
    hl = hole[:h2 * 2, :w2 * 2].reshape(h2, 2, w2, 2).any((1, 3))
    sm = sample[:h2 * 2, :w2 * 2].reshape(h2, 2, w2, 2).all((1, 3))
    return a.astype(np.float32), hl, sm


def content_aware_fill(arr, mask, sample=None, margin=None, seed=1, progress=None):
    """arr: (h, w, 4) uint8 straight RGBA. mask: (h, w) float 0..1 or bool, the area to fill (soft edges
    blend the fill over the original). sample: optional (h, w) bool of where texture may come from (default:
    anywhere around the area). margin: how far around the area to sample (default: scaled to its size).
    progress: optional callback(fraction) -> False to cancel. Returns a new array, arr itself if there is
    nothing to fill, or None if cancelled."""
    soft = mask.astype(np.float32) if mask.dtype != np.bool_ else mask.astype(np.float32)
    hole_full = soft > 0.02
    if not hole_full.any():
        return arr
    h, w = hole_full.shape
    ys, xs = np.nonzero(hole_full)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    size = max(y1 - y0, x1 - x0)
    if margin is None:
        margin = int(min(600, max(48, size * 1.2)))
    cy0, cy1 = max(0, y0 - margin), min(h, y1 + margin)
    cx0, cx1 = max(0, x0 - margin), min(w, x1 + margin)

    crop = _premul(arr[cy0:cy1, cx0:cx1])
    hole = hole_full[cy0:cy1, cx0:cx1]
    smp = np.ones_like(hole) if sample is None else sample[cy0:cy1, cx0:cx1].astype(bool)
    pad = ((HALF, HALF), (HALF, HALF))
    img0 = np.pad(crop, pad + ((0, 0),), mode="edge")
    hole0 = np.pad(hole, pad)
    smp0 = np.pad(smp, pad)

    # the pyramid: halve until the area's thickness is a few patches across
    levels = [(img0, hole0, smp0)]
    hsize = size
    while hsize > 24 and min(levels[-1][1].shape) > 48:
        levels.append(_down(*levels[-1]))
        hsize //= 2
    rng = np.random.default_rng(seed)

    total = sum(len(np.nonzero(dilate(lv[1], HALF))[0]) for lv in levels) or 1
    done = 0
    ny = nx = prev = None
    for li in range(len(levels) - 1, -1, -1):
        img, hl, sm = levels[li]
        img = img.copy()
        if prev is not None:
            # start from the smaller level: its pixels, scaled up, and its matches, doubled
            pimg, plv, pny, pnx = prev
            up = np.repeat(np.repeat(pimg, 2, 0), 2, 1)
            uh, uw = min(up.shape[0], img.shape[0]), min(up.shape[1], img.shape[1])
            region = np.zeros(hl.shape, bool)
            region[:uh, :uw] = hl[:uh, :uw]
            img[region] = up[:uh, :uw][region[:uh, :uw]]
        lv = _Level(img, hl, sm)
        if not len(lv.sy_all):                         # nothing to sample from: a smooth fill
            known = ~hl
            lv.img[:] = push_pull(img, known) if known.any() else img
            prev = (lv.img, lv, None, None)
            continue
        if prev is None:
            lv.img[:] = push_pull(img, ~hl)
            ny, nx = _random_sources(lv, len(lv.ty), rng)
        else:
            pimg, plv, pny, pnx = prev
            ny, nx = _random_sources(lv, len(lv.ty), rng)
            if pny is not None:
                pidx = np.full(plv.tgt.shape, -1, np.int64)
                pidx[plv.ty, plv.tx] = np.arange(len(plv.ty))
                qy = np.minimum(lv.ty // 2, pidx.shape[0] - 1)
                qx = np.minimum(lv.tx // 2, pidx.shape[1] - 1)
                q = pidx[qy, qx]
                has = q >= 0
                cy = np.where(has, pny[np.maximum(q, 0)] * 2 + lv.ty % 2, -1)
                cx = np.where(has, pnx[np.maximum(q, 0)] * 2 + lv.tx % 2, -1)
                H, W = hl.shape
                good = has & (cy >= 0) & (cy < H) & (cx >= 0) & (cx < W)
                good[good] = lv.src_ok[cy[good], cx[good]]
                ny[good], nx[good] = cy[good], cx[good]
        coarse = li == len(levels) - 1
        rounds = 6 if coarse else 2
        for r in range(rounds):
            best = _patchmatch(lv, ny, nx, rng, (3 if r == 0 else 2) if coarse else 1,
                               None if coarse else 24)
            _vote(lv, ny, nx, best)
            if progress is not None:
                frac = (done + len(lv.ty) * (r + 1) / rounds) / total
                if progress(min(1.0, frac)) is False:
                    return None
        done += len(lv.ty)
        prev = (lv.img, lv, ny, nx)

    filled = levels[0][0].copy()
    filled[hole0] = prev[0][hole0]
    filled = filled[HALF:-HALF, HALF:-HALF]
    filled[..., 3] = np.clip(filled[..., 3], 0, 255)
    filled[..., :3] = np.clip(filled[..., :3], 0, filled[..., 3:4])
    m = soft[cy0:cy1, cx0:cx1, None]
    out_f = crop * (1 - m) + filled * m
    out = arr.copy()
    out[cy0:cy1, cx0:cx1] = _straight(out_f)
    return out
