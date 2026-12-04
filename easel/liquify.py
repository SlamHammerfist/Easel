"""Liquify: push, twirl, pucker and bloat pixels with a brush.

The picture isn't changed directly. A displacement field says, for every output pixel, how far away its colour
is fetched from in the original (output(p) = original(p + D(p))). Each brush dab updates the field inside the
brush circle only, and only that square of the output is redrawn, so it keeps up on large images. Because every
dab resamples the *original* pixels, many strokes over the same place don't blur it the way repeated smudging
would, and Reconstruct can bring any part back exactly.
"""
import math

import numpy as np

TOOLS = ("warp", "reconstruct", "twirl", "pucker", "bloat")
# tools that keep working while the mouse is held still (the others only act as it moves)
CONTINUOUS = ("reconstruct", "twirl", "pucker", "bloat")
TILE = 64


def bilinear(img, x, y):
    """Sample img (h, w, c) float32 at float coordinates x, y (same shape), clamped to the edges."""
    h, w = img.shape[:2]
    x = np.clip(x, 0, w - 1)
    y = np.clip(y, 0, h - 1)
    x0 = np.floor(x).astype(np.int32)
    y0 = np.floor(y).astype(np.int32)
    x1 = np.minimum(x0 + 1, w - 1)
    y1 = np.minimum(y0 + 1, h - 1)
    fx = (x - x0)[..., None]
    fy = (y - y0)[..., None]
    a = img[y0, x0]
    b = img[y0, x1]
    c = img[y1, x0]
    d = img[y1, x1]
    top = a + (b - a) * fx
    bot = c + (d - c) * fx
    return top + (bot - top) * fy


def falloff(t, density):
    """Brush strength from the centre (t = 0) to the edge (t = 1). Density 0 fades all the way from the centre;
    density 1 stays strong until close to the edge."""
    t = np.clip(t, 0.0, 1.0)
    soft = 0.5 * (1.0 + np.cos(np.pi * t))
    edge = 0.25
    hard = np.where(t < 1 - edge, 1.0, 0.5 * (1.0 + np.cos(np.pi * (t - (1 - edge)) / edge)))
    return soft * (1.0 - density) + hard * density


class Liquify:
    """The displacement field and the warped picture for one image (an (h, w, 4) uint8 RGBA array)."""

    def __init__(self, rgba):
        self.h, self.w = rgba.shape[:2]
        a = rgba.astype(np.float32)
        al = a[..., 3:4] / 255.0
        # premultiplied, so transparent pixels don't bleed dark or coloured fringes when sampled between
        self.src = np.concatenate([a[..., :3] * al, a[..., 3:4]], axis=2)
        self.field = np.zeros((self.h, self.w, 2), np.float32)
        self.out = np.ascontiguousarray(rgba.copy())
        self._undo = []          # each stroke: {(ty, tx): field tile as it was}
        self._stroke = None
        self.max_undo = 40

    # ------------------------------------------------------------ strokes and undo
    def begin_stroke(self):
        self._stroke = {}

    def end_stroke(self):
        if self._stroke:
            self._undo.append(self._stroke)
            del self._undo[:-self.max_undo]
        self._stroke = None

    def can_undo(self):
        return bool(self._undo)

    def undo(self):
        """Take back the last stroke. Returns the area that changed (x0, y0, x1, y1) or None."""
        if not self._undo:
            return None
        tiles = self._undo.pop()
        box = None
        for (ty, tx), old in tiles.items():
            y0, x0 = ty * TILE, tx * TILE
            self.field[y0:y0 + old.shape[0], x0:x0 + old.shape[1]] = old
            r = (x0, y0, x0 + old.shape[1], y0 + old.shape[0])
            box = r if box is None else (min(box[0], r[0]), min(box[1], r[1]), max(box[2], r[2]), max(box[3], r[3]))
        self.render(box)
        return box

    def restore_all(self):
        """Back to the original picture (one undoable step)."""
        if not self.field.any():
            return None
        self.begin_stroke()
        self._backup((0, 0, self.w, self.h))
        self.field[:] = 0
        self.end_stroke()
        box = (0, 0, self.w, self.h)
        self.render(box)
        return box

    def _backup(self, box):
        if self._stroke is None:
            return
        x0, y0, x1, y1 = box
        for ty in range(y0 // TILE, (y1 - 1) // TILE + 1):
            for tx in range(x0 // TILE, (x1 - 1) // TILE + 1):
                if (ty, tx) not in self._stroke:
                    self._stroke[(ty, tx)] = self.field[ty * TILE:(ty + 1) * TILE, tx * TILE:(tx + 1) * TILE].copy()

    def changed(self):
        return bool(self.field.any())

    # ------------------------------------------------------------ dabs
    def _window(self, cx, cy, r):
        x0 = max(0, int(math.floor(cx - r)))
        y0 = max(0, int(math.floor(cy - r)))
        x1 = min(self.w, int(math.ceil(cx + r)) + 1)
        y1 = min(self.h, int(math.ceil(cy + r)) + 1)
        if x0 >= x1 or y0 >= y1:
            return None
        return x0, y0, x1, y1

    def dab(self, tool, cx, cy, radius, density=0.5, rate=0.5, dx=0.0, dy=0.0, reverse=False):
        """One brush dab centred on (cx, cy). For the warp tool (dx, dy) is how far the brush moved.
        Returns the area of the picture that changed (x0, y0, x1, y1), or None."""
        radius = max(1.0, float(radius))
        box = self._window(cx, cy, radius)
        if box is None:
            return None
        x0, y0, x1, y1 = box
        ys, xs = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        rx, ry = xs - cx, ys - cy
        t = np.sqrt(rx * rx + ry * ry) / radius
        inside = t < 1.0
        if not inside.any():
            return None
        wgt = (falloff(t, density) * inside).astype(np.float32) * float(rate)
        f = self.field
        if tool == "warp":
            if dx == 0 and dy == 0:
                return None
            # this pixel now shows what was a little behind it, in the direction of the stroke
            mx, my = wgt * dx, wgt * dy
            new = bilinear(f, xs - mx, ys - my)
            new[..., 0] -= mx
            new[..., 1] -= my
        elif tool == "reconstruct":
            keep = 1.0 - np.clip(wgt * 0.25, 0.0, 1.0)
            new = f[y0:y1, x0:x1] * keep[..., None]
            new[np.abs(new) < 0.01] = 0.0          # all the way back, not almost
        elif tool in ("pucker", "bloat"):
            s = wgt * 0.06 * (1.0 if (tool == "pucker") != reverse else -1.0)
            # pucker: each pixel shows what was a little further out, so everything draws towards the centre
            sx, sy = xs + s * rx, ys + s * ry
            new = bilinear(f, sx, sy)
            new[..., 0] += sx - xs
            new[..., 1] += sy - ys
        elif tool == "twirl":
            # each pixel shows what was a little further round, so the picture turns clockwise on screen
            ang = wgt * 0.12 * (1.0 if reverse else -1.0)
            c, s = np.cos(ang), np.sin(ang)
            qx = cx + c * rx - s * ry
            qy = cy + s * rx + c * ry
            new = bilinear(f, qx, qy)
            new[..., 0] += qx - xs
            new[..., 1] += qy - ys
        else:
            raise ValueError(tool)
        self._backup(box)
        cur = f[y0:y1, x0:x1]
        cur[inside] = new[inside]
        self.render(box)
        return box

    def stroke_to(self, tool, a, b, radius, density=0.5, rate=0.5, reverse=False):
        """Dabs from point a to point b, spaced a quarter of the brush apart. Returns the changed area."""
        (ax, ay), (bx, by) = a, b
        dist = math.hypot(bx - ax, by - ay)
        if dist == 0:
            return None if tool == "warp" else self.dab(tool, bx, by, radius, density, rate, reverse=reverse)
        step = max(1.0, radius * 0.25)
        n = max(1, int(math.ceil(dist / step)))
        box = None
        px, py = ax, ay
        for i in range(1, n + 1):
            qx, qy = ax + (bx - ax) * i / n, ay + (by - ay) * i / n
            r = self.dab(tool, qx, qy, radius, density, rate, qx - px, qy - py, reverse)
            px, py = qx, qy
            if r is not None:
                box = r if box is None else (min(box[0], r[0]), min(box[1], r[1]),
                                             max(box[2], r[2]), max(box[3], r[3]))
        return box

    # ------------------------------------------------------------ output
    def render(self, box=None):
        """Redraw the warped picture inside box (x0, y0, x1, y1), or all of it."""
        x0, y0, x1, y1 = box or (0, 0, self.w, self.h)
        if x0 >= x1 or y0 >= y1:
            return
        f = self.field[y0:y1, x0:x1]
        ys, xs = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        px = bilinear(self.src, xs + f[..., 0], ys + f[..., 1])
        al = px[..., 3:4]
        rgb = np.where(al > 0, px[..., :3] * (255.0 / np.maximum(al, 1e-6)), 0.0)
        res = np.concatenate([rgb, al], axis=2)
        # where nothing moved, keep the original exactly (no rounding drift)
        still = ~f.any(axis=2)
        out = np.clip(res + 0.5, 0, 255).astype(np.uint8)
        if still.any():
            orig = self._original(x0, y0, x1, y1)
            out[still] = orig[still]
        self.out[y0:y1, x0:x1] = out

    def _original(self, x0, y0, x1, y1):
        s = self.src[y0:y1, x0:x1]
        al = s[..., 3:4]
        rgb = np.where(al > 0, s[..., :3] * (255.0 / np.maximum(al, 1e-6)), 0.0)
        return np.clip(np.concatenate([rgb, al], axis=2) + 0.5, 0, 255).astype(np.uint8)

    def result(self):
        return self.out.copy()
