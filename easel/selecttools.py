"""Selection helpers: Quick Selection (paint to grow a selection) and Select > Color Range."""
import numpy as np

from .imageops import connected_mask

# ------------------------------------------------------------------ colour range

COLOR_RANGES = [
    ("sampled", "Sampled colour"),
    ("reds", "Reds"), ("yellows", "Yellows"), ("greens", "Greens"),
    ("cyans", "Cyans"), ("blues", "Blues"), ("magentas", "Magentas"),
    ("highlights", "Highlights"), ("midtones", "Midtones"), ("shadows", "Shadows"),
]
_HUES = {"reds": 0, "yellows": 60, "greens": 120, "cyans": 180, "blues": 240, "magentas": 300}


def _hsv(rgb):
    """rgb float 0..255 (..., 3) -> hue degrees, saturation 0..1, value 0..1."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = rgb.max(-1)
    mn = rgb.min(-1)
    d = mx - mn
    safe = np.where(d > 0, d, 1)
    h = np.where(mx == r, (g - b) / safe % 6, np.where(mx == g, (b - r) / safe + 2, (r - g) / safe + 4)) * 60
    h = np.where(d > 0, h, 0)
    s = np.where(mx > 0, d / np.where(mx > 0, mx, 1), 0)
    return h, s, mx / 255.0


def color_range(arr, kind="sampled", color=(0, 0, 0), fuzziness=40):
    """How strongly each pixel of `arr` ((h, w, 4) uint8 RGBA) belongs to the range: (h, w) float 0..1.
    A pixel is selected when the value is at least 0.5."""
    rgb = arr[..., :3].astype(np.float32)
    alpha = arr[..., 3] > 0
    f = max(0.0, float(fuzziness))
    if kind == "sampled":
        d = np.sqrt(((rgb - np.array(color[:3], np.float32)) ** 2).sum(-1))
        # within fuzziness / 2: fully in; fading out to fuzziness
        w = np.clip(1.0 - d / (f + 1.0), 0.0, 1.0)
    elif kind in _HUES:
        h, s, v = _hsv(rgb)
        dh = np.abs((h - _HUES[kind] + 180) % 360 - 180)
        # fully in within half a span of the hue, fading out by 1.5 spans (a span is 30 degrees, widened a
        # little by fuzziness); greys and near-blacks have no hue, so they need some colour to count
        span = 30 + f / 8
        w = np.clip((1.5 * span - dh) / span, 0, 1) * np.clip((s - 0.12) / 0.15, 0, 1) * np.clip((v - 0.06) / 0.1, 0, 1)
    else:
        luma = (rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114) / 255.0
        centre = {"highlights": 1.0, "midtones": 0.5, "shadows": 0.0}[kind]
        reach = 0.25 + f / 800             # the band's half-width (where it crosses 0.5)
        w = np.clip(1.0 - np.abs(luma - centre) / (2 * reach), 0, 1)
    return np.where(alpha, w, 0.0).astype(np.float32)


# ------------------------------------------------------------------ quick selection

def _disc(r):
    n = int(np.ceil(r))
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1]
    return (xx * xx + yy * yy) <= r * r, n


class QuickSelect:
    """A Quick Selection stroke: every dab grows the selection from the pixels under the brush into
    connected pixels of similar colour nearby. `mask` is the (h, w) bool result so far."""

    def __init__(self, arr, size):
        self.arr = arr[..., :3].astype(np.int16)
        self.alpha = arr[..., 3]
        self.h, self.w = arr.shape[:2]
        self.r = max(1.0, size / 2)
        self.reach = int(self.r * 2.5 + 12)           # how far one dab can grow past the brush
        self.mask = np.zeros((self.h, self.w), bool)
        self.touched = None                           # (x0, y0, x1, y1) of the last dab's window

    def dab(self, x, y):
        cx, cy = int(round(x)), int(round(y))
        disc, n = _disc(self.r)
        R = n + self.reach
        x0, y0, x1, y1 = max(0, cx - R), max(0, cy - R), min(self.w, cx + R + 1), min(self.h, cy + R + 1)
        if x1 <= x0 or y1 <= y0:
            return None
        win = self.arr[y0:y1, x0:x1]
        # the brush disc inside the window
        bx0, by0 = cx - n - x0, cy - n - y0
        brush = np.zeros(win.shape[:2], bool)
        sx0, sy0 = max(0, bx0), max(0, by0)
        sx1, sy1 = min(brush.shape[1], bx0 + disc.shape[1]), min(brush.shape[0], by0 + disc.shape[0])
        if sx1 <= sx0 or sy1 <= sy0:
            return None
        brush[sy0:sy1, sx0:sx1] = disc[sy0 - by0:sy1 - by0, sx0 - bx0:sx1 - bx0]
        brush &= self.alpha[y0:y1, x0:x1] > 0
        if not brush.any():
            return None
        # the colours under the brush: a handful of representatives, so textured areas grow too
        cols = win[brush]
        if len(cols) > 6:
            idx = np.linspace(0, len(cols) - 1, 6).astype(int)
            order = np.argsort(cols.astype(np.int32).sum(-1))
            reps = cols[order[idx]]
        else:
            reps = cols
        spread = float(cols.std(0).mean()) if len(cols) > 1 else 0.0
        tol = 22.0 + min(30.0, spread * 1.5)
        d = np.full(win.shape[:2], 1e9, np.float32)
        for c in reps:
            d = np.minimum(d, np.abs(win - c).max(-1))
        sim = (d <= tol) & (self.alpha[y0:y1, x0:x1] > 0)
        sim |= brush
        # keep only what is connected to the brush
        grown = np.zeros_like(sim)
        seeds = brush.copy()
        while seeds.any():
            ys, xs = np.nonzero(seeds)
            part = connected_mask(sim, int(xs[0]), int(ys[0]))
            grown |= part
            seeds &= ~part
        self.mask[y0:y1, x0:x1] |= grown
        self.touched = (x0, y0, x1, y1)
        return self.touched

    def result(self):
        """The final mask, with single-pixel speckle and pinholes smoothed away."""
        m = self.mask.astype(np.float32)
        p = np.pad(m, 1, mode="edge")
        avg = sum(p[dy:dy + self.h, dx:dx + self.w] for dy in range(3) for dx in range(3)) / 9.0
        return avg >= 0.5
