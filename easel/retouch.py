"""Retouch brushes: Blur, Sharpen, Smudge, Dodge, Burn, Sponge, and the Background Eraser.

Unlike the paint brushes, these change the pixels already under the brush. A stroke keeps a float copy of
the layer (premultiplied, padded so the brush never runs off the edge) and each dab changes it in place
inside the brush's footprint, weighted by the round brush tip, the strength and the selection. The float
copy is filled in tile by tile, only where the brush goes, so big images start a stroke quickly.
"""
import math

import numpy as np

from . import imageops as ops

RETOUCH_TOOLS = ("blur", "sharpen", "smudge", "dodge", "burn", "sponge", "bg_eraser")
STRENGTH_TOOLS = RETOUCH_TOOLS[:6]          # the ones with a Strength setting
LABELS = {"blur": "Blur", "sharpen": "Sharpen", "smudge": "Smudge", "dodge": "Dodge", "burn": "Burn",
          "sponge": "Sponge", "bg_eraser": "Background Eraser"}
TILE = 64
# how much one dab does at 100% strength (dabs overlap, so these add up along a stroke)
RATE = {"blur": 0.5, "sharpen": 0.12, "smudge": 1.0, "dodge": 0.12, "burn": 0.12, "sponge": 0.12,
        "bg_eraser": 1.0}


def tip_weights(diameter, hardness):
    """(n, n) float32 weights for a round tip: 1 inside the hard core, fading to 0 at the edge."""
    n = max(1, int(math.ceil(diameter)) + 2)
    r = max(0.5, diameter / 2)
    c = n / 2
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32) + 0.5
    dist = np.hypot(xx - c, yy - c) / r
    h = min(0.999, max(0.0, hardness))
    w = np.clip((1.0 - dist) / (1.0 - h), 0.0, 1.0)
    return w.astype(np.float32)


def _box_blur(a, radius):
    """Separable box blur of an (h, w, c) float array, edges clamped."""
    if radius < 1:
        return a
    k = 2 * radius + 1
    for axis in (0, 1):
        pad = [(0, 0)] * a.ndim
        pad[axis] = (radius + 1, radius)
        p = np.pad(a, pad, mode="edge")
        c = np.cumsum(p, axis=axis, dtype=np.float32)
        hi = np.take(c, range(k, c.shape[axis]), axis=axis)
        lo = np.take(c, range(0, c.shape[axis] - k), axis=axis)
        a = (hi - lo) / k
    return a


def _luma(rgb):
    return rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114


class RetouchStroke:
    """One stroke of a retouch tool over a layer image."""

    def __init__(self, tool, image, size, hardness, strength, selection=None, locked=False,
                 tone="midtones", sponge="desaturate", tolerance=32, sampling="continuous",
                 limits="contiguous", protect=None):
        self.tool = tool
        # background eraser: erase colours near the one under the brush centre
        self.tolerance = tolerance
        self.sampling = sampling           # continuous | once
        self.limits = limits               # contiguous | discontiguous
        self.protect = None if protect is None else np.array(protect[:3], np.float32)   # RGB never erased
        self.ref = None                    # the colour being erased
        self.size = max(1, size)
        self.strength = max(0.0, min(1.0, strength))
        self.tone = tone
        self.sponge = sponge
        self.locked = locked
        self.tip = tip_weights(self.size, hardness)
        self.n = self.tip.shape[0]
        self.blur_r = max(1, int(round(self.size / 14)))
        self.pad = self.n + self.blur_r + 2
        self.src = ops.to_array(image)                      # straight RGBA uint8, the stroke's starting point
        self.h, self.w = self.src.shape[:2]
        P = self.pad
        H, W = self.h + 2 * P, self.w + 2 * P
        self.work = np.empty((H, W, 4), np.float32)          # filled lazily (see _ensure)
        self.ready = np.zeros((-(-H // TILE), -(-W // TILE)), bool)
        self.selection = selection                           # (h, w) uint8 or None
        self.carry = None          # smudge: the paint picked up so far

    def _ensure(self, y0, y1, x0, x1):
        """Fill the float copy for padded rows y0:y1, columns x0:x1 from the source (edge pixels repeat
        into the padding)."""
        ty0, ty1 = max(0, y0 // TILE), min(self.ready.shape[0], -(-y1 // TILE))
        tx0, tx1 = max(0, x0 // TILE), min(self.ready.shape[1], -(-x1 // TILE))
        sub = self.ready[ty0:ty1, tx0:tx1]
        if sub.all():
            return
        P = self.pad
        for ty, tx in zip(*np.nonzero(~sub)):
            ty += ty0
            tx += tx0
            ya, xa = ty * TILE, tx * TILE
            yb, xb = min(ya + TILE, self.work.shape[0]), min(xa + TILE, self.work.shape[1])
            ys = np.clip(np.arange(ya, yb) - P, 0, self.h - 1)
            xs = np.clip(np.arange(xa, xb) - P, 0, self.w - 1)
            t = self.src[np.ix_(ys, xs)].astype(np.float32)
            t[..., :3] *= t[..., 3:4] / 255.0                # premultiply
            self.work[ya:yb, xa:xb] = t
            self.ready[ty, tx] = True

    def _weights_mask(self, sy0, sx0):
        """Selection weight (n, n) for the dab at padded (sy0, sx0): 0 outside the image or the selection."""
        P, n = self.pad, self.n
        m = np.zeros((n, n), np.float32)
        y0, x0 = sy0 - P, sx0 - P
        ya, xa = max(0, y0), max(0, x0)
        yb, xb = min(self.h, y0 + n), min(self.w, x0 + n)
        if yb <= ya or xb <= xa:
            return m
        if self.selection is None:
            m[ya - y0:yb - y0, xa - x0:xb - x0] = 1.0
        else:
            m[ya - y0:yb - y0, xa - x0:xb - x0] = self.selection[ya:yb, xa:xb] / 255.0
        return m

    def spacing(self):
        # smudge needs close dabs to drag a smooth trail; the others build up evenly at 20%
        return max(1.0, self.size * {"smudge": 0.05, "bg_eraser": 0.1}.get(self.tool, 0.2))

    def dab_rect(self, x, y):
        """(x0, y0, x1, y1) of the dab centred at (x, y), in image pixels (may run past the edges)."""
        x0 = int(math.floor(x - self.n / 2 + 0.5))
        y0 = int(math.floor(y - self.n / 2 + 0.5))
        return x0, y0, x0 + self.n, y0 + self.n

    def dab(self, x, y, invert=False):
        """Apply one dab centred at image point (x, y). invert swaps Dodge and Burn (Alt)."""
        x0, y0, x1, y1 = self.dab_rect(x, y)
        if x1 <= 0 or y1 <= 0 or x0 >= self.w or y0 >= self.h:
            return None
        P = self.pad
        sx0, sy0 = x0 + P, y0 + P
        r = self.blur_r
        self._ensure(sy0 - r - 1, sy0 + self.n + r + 1, sx0 - r - 1, sx0 + self.n + r + 1)
        sl = (slice(sy0, sy0 + self.n), slice(sx0, sx0 + self.n))
        region = self.work[sl]
        wgt = self.tip * self._weights_mask(sy0, sx0) * (self.strength * RATE[self.tool])
        if not wgt.any():
            if self.tool == "smudge":
                self.carry = region.copy()
            return None
        tool = self.tool
        if invert and tool in ("dodge", "burn"):
            tool = "burn" if tool == "dodge" else "dodge"
        if tool == "bg_eraser":
            new = self._bg_erase(region, wgt)
            if new is None:
                return None
        elif tool in ("blur", "sharpen"):
            big = self.work[sy0 - r - 1:sy0 + self.n + r + 1, sx0 - r - 1:sx0 + self.n + r + 1]
            blurred = _box_blur(big, r)[r + 1:r + 1 + self.n, r + 1:r + 1 + self.n]
            if tool == "blur":
                target = blurred
            else:
                target = region + (region - blurred) * 2.0
                target[..., 3] = np.clip(target[..., 3], 0, 255)
                target[..., :3] = np.clip(target[..., :3], 0, target[..., 3:4])
            new = region + (target - region) * wgt[..., None]
        elif tool == "smudge":
            if self.carry is None:
                self.carry = region.copy()
                return None
            new = region + (self.carry - region) * wgt[..., None]
            self.carry = new.copy()
        else:
            a = region[..., 3:4]
            safe = np.where(a > 0, a, 1.0)
            rgb = np.clip(region[..., :3] * 255.0 / safe, 0, 255)          # straight colour
            if tool in ("dodge", "burn"):
                l = _luma(rgb) / 255.0
                if self.tone == "shadows":
                    rng = (1.0 - l) ** 2
                elif self.tone == "highlights":
                    rng = l ** 2
                else:
                    rng = 1.0 - (2.0 * l - 1.0) ** 2
                e = (wgt * (0.25 + 0.75 * rng))[..., None]
                if tool == "dodge":
                    rgb = rgb + (255.0 - rgb) * e
                else:
                    rgb = rgb * (1.0 - e)
            else:
                grey = _luma(rgb)[..., None]
                e = wgt[..., None]
                if self.sponge == "saturate":
                    rgb = np.clip(rgb + (rgb - grey) * e * 2.0, 0, 255)
                else:
                    rgb = rgb + (grey - rgb) * e
            new = region.copy()
            new[..., :3] = rgb * a / 255.0
        if self.locked:
            # keep each pixel's opacity: rescale the colour to the original alpha
            ys = np.clip(np.arange(sy0, sy0 + self.n) - P, 0, self.h - 1)
            xs = np.clip(np.arange(sx0, sx0 + self.n) - P, 0, self.w - 1)
            oa = self.src[np.ix_(ys, xs)][..., 3:4].astype(np.float32)
            na = new[..., 3:4]
            safe = np.where(na > 0, na, 1.0)
            new[..., :3] = np.where(na > 0, new[..., :3] * oa / safe, 0)
            new[..., 3:4] = oa
        self.work[sl] = new
        return x0, y0, x1, y1

    def _bg_erase(self, region, wgt):
        n = self.n
        a = region[..., 3]
        rgb = region[..., :3] * 255.0 / np.where(a > 0, a, 1.0)[..., None]
        c = n // 2
        first = not getattr(self, "_sampled", False)
        self._sampled = True
        if first or self.sampling == "continuous":
            # Once: only the colour where the stroke starts (if that is already transparent, the stroke
            # erases nothing). Continuous: the colour under the centre now, or the last one over a hole.
            if a[c, c] >= 1:
                self.ref = rgb[c, c].copy()
        if self.ref is None:
            return None
        return self._erase_with(region, rgb, a, wgt, c)

    def _erase_with(self, region, rgb, a, wgt, c):
        tol = float(self.tolerance)
        soft = max(2.0, tol * 0.25)
        d = np.abs(rgb - self.ref).max(-1)
        match = np.clip((tol + soft - d) / soft, 0.0, 1.0)
        match[a <= 0] = 0.0
        if self.limits == "contiguous":
            match *= ops.connected_mask(match > 0, c, c) if match[c, c] > 0 else 0.0
        if self.protect is not None:
            dp = np.abs(rgb - self.protect).max(-1)
            match *= np.clip((dp - 8.0) / 8.0, 0.0, 1.0)
        keep = 1.0 - wgt * match
        return region * keep[..., None]

    def image_rect(self, x0, y0, x1, y1):
        """Clip a rect to the image; returns (x0, y0, x1, y1) or None."""
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(self.w, x1), min(self.h, y1)
        if x1 <= x0 or y1 <= y0:
            return None
        return x0, y0, x1, y1

    def straight(self, x0, y0, x1, y1):
        """(h, w, 4) uint8 straight RGBA for an image rect."""
        P = self.pad
        self._ensure(y0 + P, y1 + P, x0 + P, x1 + P)
        reg = self.work[y0 + P:y1 + P, x0 + P:x1 + P]
        a = reg[..., 3:4]
        safe = np.where(a > 0, a, 1.0)
        out = np.empty(reg.shape, np.float32)
        out[..., :3] = np.where(a > 0, reg[..., :3] * 255.0 / safe, 0)
        out[..., 3:4] = a
        return np.clip(out + 0.5, 0, 255).astype(np.uint8)
