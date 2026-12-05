"""Pixel operations on numpy arrays: conversions to/from QImage, adjustments, filters and flood fill.

Arrays are (h, w, 4) uint8 RGBA, *not* premultiplied. Layers are kept as premultiplied ARGB QImages
for fast painting, so convert at the edges with `to_array` / `to_qimage`.
"""
import numpy as np
from PySide6.QtGui import QImage

LAYER_FORMAT = QImage.Format_ARGB32_Premultiplied


def to_array(img):
    """QImage -> (h, w, 4) uint8 RGBA copy."""
    img = img.convertToFormat(QImage.Format_RGBA8888)
    w, h = img.width(), img.height()
    if w == 0 or h == 0:
        return np.zeros((h, w, 4), np.uint8)
    buf = np.frombuffer(img.constBits(), np.uint8, count=img.sizeInBytes())
    return buf.reshape(h, img.bytesPerLine())[:, :w * 4].reshape(h, w, 4).copy()


def to_qimage(arr):
    """(h, w, 4) uint8 RGBA -> premultiplied layer QImage (owns its data)."""
    arr = np.ascontiguousarray(arr, dtype=np.uint8)
    h, w = arr.shape[:2]
    img = QImage(arr.data, w, h, w * 4, QImage.Format_RGBA8888)
    return img.convertToFormat(LAYER_FORMAT)  # convert copies, so `arr` may go away


def mask_to_array(img):
    """Grayscale8 QImage -> (h, w) uint8."""
    img = img.convertToFormat(QImage.Format_Grayscale8)
    w, h = img.width(), img.height()
    buf = np.frombuffer(img.constBits(), np.uint8, count=img.sizeInBytes())
    return buf.reshape(h, img.bytesPerLine())[:, :w].copy()


def mask_values(img):
    """Layer-mask image -> (h, w) uint8: brightness times opacity, so white = 255 (shown) and black or
    transparent = 0 (hidden). Reads the premultiplied pixels directly, which already include opacity."""
    if img.format() != LAYER_FORMAT:
        img = img.convertToFormat(LAYER_FORMAT)
    w, h = img.width(), img.height()
    if w == 0 or h == 0:
        return np.zeros((h, w), np.uint8)
    buf = np.frombuffer(img.constBits(), np.uint8, count=img.sizeInBytes())
    px = buf.reshape(h, img.bytesPerLine())[:, :w * 4].reshape(h, w, 4)   # B, G, R, A in memory
    b, g, r = (px[..., i].astype(np.uint16) for i in range(3))
    return ((r * 77 + g * 150 + b * 29 + 128) >> 8).astype(np.uint8)


def gray_image(values):
    """(h, w) uint8 -> opaque grey layer-format image (how layer masks are stored)."""
    v = np.ascontiguousarray(values, dtype=np.uint8)
    h, w = v.shape
    return QImage(v.data, w, h, w, QImage.Format_Grayscale8).convertToFormat(LAYER_FORMAT)


def apply_masked(orig, new, mask):
    """Blend `new` over `orig` by `mask` (h, w uint8 or None = everywhere)."""
    if mask is None:
        return new
    m = (mask.astype(np.float32) / 255.0)[..., None]
    return (orig.astype(np.float32) * (1 - m) + new.astype(np.float32) * m + 0.5).astype(np.uint8)


# ---------------------------------------------------------------- colour helpers
def _rgb_to_hsl(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    l = (mx + mn) / 2
    d = mx - mn
    s = np.where(d == 0, 0, d / np.maximum(1e-6, 1 - np.abs(2 * l - 1)))
    h = np.zeros_like(l)
    nz = d > 1e-6
    rc = nz & (mx == r)
    gc = nz & (mx == g) & ~rc
    bc = nz & ~rc & ~gc
    dd = np.where(nz, d, 1)
    h = np.where(rc, ((g - b) / dd) % 6, h)
    h = np.where(gc, (b - r) / dd + 2, h)
    h = np.where(bc, (r - g) / dd + 4, h)
    return h * 60, s, l


def _hsl_to_rgb(h, s, l):
    c = (1 - np.abs(2 * l - 1)) * s
    hp = (h % 360) / 60
    x = c * (1 - np.abs(hp % 2 - 1))
    z = np.zeros_like(h)
    conds = [hp < 1, hp < 2, hp < 3, hp < 4, hp < 5]
    r = np.select(conds, [c, x, z, z, x], c)
    g = np.select(conds, [x, c, c, x, z], z)
    b = np.select(conds, [z, z, x, c, c], x)
    m = l - c / 2
    return np.stack([r + m, g + m, b + m], axis=-1)


def _finish(arr, rgb):
    out = arr.copy()
    out[..., :3] = np.clip(rgb * 255 + 0.5, 0, 255).astype(np.uint8)
    return out


def _rgbf(arr):
    return arr[..., :3].astype(np.float32) / 255.0


# ---------------------------------------------------------------- adjustments
def brightness_contrast(arr, brightness=0, contrast=0):
    """brightness, contrast in -100..100."""
    rgb = _rgbf(arr) + brightness / 200.0
    k = np.tan((contrast / 100.0 + 1) * np.pi / 4)  # 0 -> 1, -100 -> 0, 100 -> very steep
    rgb = (rgb - 0.5) * k + 0.5
    return _finish(arr, np.clip(rgb, 0, 1))


def hue_saturation(arr, hue=0, saturation=0, lightness=0, colorize=False):
    """hue -180..180, saturation -100..100, lightness -100..100."""
    h, s, l = _rgb_to_hsl(_rgbf(arr))
    if colorize:
        h = np.full_like(h, hue % 360)
        s = np.full_like(s, (saturation + 100) / 200.0)
    else:
        h = h + hue
        s = np.clip(s * (1 + saturation / 100.0), 0, 1)
    if lightness > 0:
        l = l + (1 - l) * lightness / 100.0
    elif lightness < 0:
        l = l * (1 + lightness / 100.0)
    return _finish(arr, np.clip(_hsl_to_rgb(h, s, np.clip(l, 0, 1)), 0, 1))


def levels(arr, in_black=0, in_white=255, gamma=1.0, out_black=0, out_white=255):
    x = np.arange(256, dtype=np.float32)
    t = np.clip((x - in_black) / max(1, in_white - in_black), 0, 1) ** (1.0 / max(0.01, gamma))
    lut = np.clip(out_black + t * (out_white - out_black) + 0.5, 0, 255).astype(np.uint8)
    out = arr.copy()
    out[..., :3] = lut[arr[..., :3]]
    return out


IDENTITY_CURVE = [(0, 0), (255, 255)]


def curve_values(points):
    """A smooth curve through `points` [(in, out)] 0..255 -> 256 float outputs.

    Monotone cubic (Fritsch-Carlson) interpolation: smooth like Photoshop's curves, but it never overshoots
    between points, so a gentle S-curve can't bend past black or white. Left of the first point and right
    of the last the output stays flat."""
    pts = sorted((float(x), float(y)) for x, y in points)
    xs, ys = [], []
    for x, y in pts:          # one point per input value
        if xs and x <= xs[-1]:
            ys[-1] = y
            continue
        xs.append(x)
        ys.append(y)
    xs, ys = np.array(xs), np.array(ys)
    x = np.arange(256, dtype=np.float64)
    if len(xs) == 1:
        return np.full(256, ys[0])
    h = np.diff(xs)
    d = np.diff(ys) / h
    n = len(xs)
    m = np.empty(n)
    m[0], m[-1] = d[0], d[-1]
    for k in range(1, n - 1):
        if d[k - 1] * d[k] <= 0:
            m[k] = 0.0
        else:
            w1, w2 = 2 * h[k] + h[k - 1], h[k] + 2 * h[k - 1]
            m[k] = (w1 + w2) / (w1 / d[k - 1] + w2 / d[k])
    xc = np.clip(x, xs[0], xs[-1])
    i = np.clip(np.searchsorted(xs, xc, side="right") - 1, 0, n - 2)
    t = (xc - xs[i]) / h[i]
    t2, t3 = t * t, t * t * t
    return ((2 * t3 - 3 * t2 + 1) * ys[i] + (t3 - 2 * t2 + t) * h[i] * m[i]
            + (-2 * t3 + 3 * t2) * ys[i + 1] + (t3 - t2) * h[i] * m[i + 1])


def curve_lut(points):
    return np.clip(curve_values(points) + 0.5, 0, 255).astype(np.uint8)


def curves(arr, rgb=None, red=None, green=None, blue=None):
    """Tone curves: `rgb` applies to all three channels, then `red` / `green` / `blue` to their own.
    Each is a list of (in, out) points 0..255 (None = unchanged)."""
    base = curve_lut(rgb or IDENTITY_CURVE)
    out = arr.copy()
    for c, pts in enumerate((red, green, blue)):
        lut = base if not pts else curve_lut(pts)[base]
        out[..., c] = lut[arr[..., c]]
    return out


def color_balance(arr, cyan_red=0, magenta_green=0, yellow_blue=0):
    rgb = _rgbf(arr)
    shift = np.array([cyan_red, magenta_green, yellow_blue], np.float32) / 300.0
    # strongest in the midtones, like the usual colour-balance tool
    w = 1 - np.abs(rgb.mean(axis=-1, keepdims=True) * 2 - 1) * 0.6
    return _finish(arr, np.clip(rgb + shift * w, 0, 1))


def vibrance(arr, amount=0):
    rgb = _rgbf(arr)
    mx = rgb.max(axis=-1, keepdims=True)
    avg = rgb.mean(axis=-1, keepdims=True)
    k = (1 - (mx - avg) * 3).clip(0, 1) * amount / 100.0
    return _finish(arr, np.clip(rgb + (rgb - avg) * k, 0, 1))


def exposure(arr, stops=0.0, gamma=1.0):
    rgb = _rgbf(arr) ** 2.2 * (2.0 ** stops)
    rgb = np.clip(rgb, 0, 1) ** (1 / 2.2)
    return _finish(arr, np.clip(rgb ** (1.0 / max(0.01, gamma)), 0, 1))


def invert(arr):
    out = arr.copy()
    out[..., :3] = 255 - arr[..., :3]
    return out


def luminance(arr):
    return (arr[..., 0] * 0.299 + arr[..., 1] * 0.587 + arr[..., 2] * 0.114)


def desaturate(arr):
    out = arr.copy()
    out[..., :3] = (luminance(arr) + 0.5).astype(np.uint8)[..., None]
    return out


def sepia(arr):
    rgb = _rgbf(arr)
    m = np.array([[0.393, 0.769, 0.189], [0.349, 0.686, 0.168], [0.272, 0.534, 0.131]], np.float32)
    return _finish(arr, np.clip(rgb @ m.T, 0, 1))


def threshold(arr, level=128):
    out = arr.copy()
    out[..., :3] = np.where(luminance(arr) >= level, 255, 0).astype(np.uint8)[..., None]
    return out


def posterize(arr, levels_=4):
    n = max(2, int(levels_))
    rgb = _rgbf(arr)
    return _finish(arr, np.round(rgb * (n - 1)) / (n - 1))


def auto_levels(arr):
    """Stretch each channel so its 0.5% / 99.5% percentiles reach black / white."""
    out = arr.copy()
    vis = arr[..., 3] > 0
    for c in range(3):
        ch = arr[..., c][vis] if vis.any() else arr[..., c].ravel()
        lo, hi = np.percentile(ch, [0.5, 99.5]) if ch.size else (0, 255)
        if hi - lo < 1:
            continue
        out[..., c] = np.clip((arr[..., c].astype(np.float32) - lo) * 255 / (hi - lo) + 0.5, 0, 255).astype(np.uint8)
    return out


# ---------------------------------------------------------------- filters
def _premul(arr):
    f = arr.astype(np.float32)
    a = f[..., 3:4] / 255.0
    f[..., :3] *= a
    return f


def _unpremul(f):
    a = np.clip(f[..., 3:4], 0, 255)
    rgb = np.where(a > 0, f[..., :3] * 255.0 / np.maximum(a, 1e-6), 0)
    out = np.concatenate([rgb, a], axis=-1)
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def _box_1d(f, r, axis):
    """Box blur of radius r along axis, edges clamped."""
    if r < 1:
        return f
    n = f.shape[axis]
    pad = [(0, 0)] * f.ndim
    pad[axis] = (r + 1, r)
    p = np.pad(f, pad, mode="edge")
    c = np.cumsum(p, axis=axis, dtype=np.float64)
    hi = np.take(c, np.arange(2 * r + 1, 2 * r + 1 + n), axis=axis)
    lo = np.take(c, np.arange(0, n), axis=axis)
    return ((hi - lo) / (2 * r + 1)).astype(np.float32)


def _box_radii(sigma, n=3):
    """Box sizes whose n passes approximate a Gaussian of `sigma`."""
    w_ideal = np.sqrt(12 * sigma * sigma / n + 1)
    wl = int(np.floor(w_ideal))
    if wl % 2 == 0:
        wl -= 1
    wu = wl + 2
    m = round((12 * sigma * sigma - n * wl * wl - 4 * n * wl - 3 * n) / (-4 * wl - 4))
    return [((wl if i < m else wu) - 1) // 2 for i in range(n)]


def gaussian_blur_f(f, radius):
    if radius <= 0:
        return f
    for r in _box_radii(radius / 2.0 + 0.0001):
        f = _box_1d(f, r, 0)
        f = _box_1d(f, r, 1)
    return f


def gaussian_blur(arr, radius=4):
    return _unpremul(gaussian_blur_f(_premul(arr), radius))


def box_blur(arr, radius=4):
    f = _premul(arr)
    r = int(radius)
    return _unpremul(_box_1d(_box_1d(f, r, 0), r, 1))


def motion_blur(arr, distance=20, angle=0.0):
    f = _premul(arr)
    n = max(1, int(distance))
    acc = np.zeros_like(f)
    dx, dy = np.cos(np.radians(angle)), -np.sin(np.radians(angle))
    h, w = f.shape[:2]
    for i in range(n):
        t = i - (n - 1) / 2
        ox, oy = int(round(dx * t)), int(round(dy * t))
        ys = np.clip(np.arange(h) - oy, 0, h - 1)
        xs = np.clip(np.arange(w) - ox, 0, w - 1)
        acc += f[ys][:, xs]
    return _unpremul(acc / n)


def unsharp(arr, radius=2, amount=100, thresh=0):
    base = arr.astype(np.float32)
    blur = gaussian_blur(arr, radius).astype(np.float32)
    diff = base[..., :3] - blur[..., :3]
    if thresh > 0:
        diff = np.where(np.abs(diff) >= thresh, diff, 0)
    out = arr.copy()
    out[..., :3] = np.clip(base[..., :3] + diff * amount / 100.0 + 0.5, 0, 255).astype(np.uint8)
    return out


def sharpen(arr):
    return unsharp(arr, 1, 80)


def add_noise(arr, amount=10, mono=True, seed=None):
    rng = np.random.default_rng(seed)
    h, w = arr.shape[:2]
    sd = amount * 2.55
    n = rng.normal(0, sd, (h, w, 1) if mono else (h, w, 3)).astype(np.float32)
    out = arr.copy()
    out[..., :3] = np.clip(arr[..., :3].astype(np.float32) + n, 0, 255).astype(np.uint8)
    return out


def median(arr, radius=1):
    r = int(radius)
    h, w = arr.shape[:2]
    p = np.pad(arr, ((r, r), (r, r), (0, 0)), mode="edge")
    stack = [p[dy:dy + h, dx:dx + w] for dy in range(2 * r + 1) for dx in range(2 * r + 1)]
    return np.median(np.stack(stack), axis=0).astype(np.uint8)


def pixelate(arr, size=8):
    s = max(1, int(size))
    h, w = arr.shape[:2]
    f = _premul(arr)
    hb, wb = -(-h // s), -(-w // s)
    p = np.pad(f, ((0, hb * s - h), (0, wb * s - w), (0, 0)), mode="edge")
    blocks = p.reshape(hb, s, wb, s, 4).mean(axis=(1, 3))
    big = np.repeat(np.repeat(blocks, s, axis=0), s, axis=1)[:h, :w]
    return _unpremul(big)


def _convolve(arr, k, bias=0.0, keep_alpha=True):
    h, w = arr.shape[:2]
    kh, kw = k.shape
    ry, rx = kh // 2, kw // 2
    f = arr[..., :3].astype(np.float32)
    p = np.pad(f, ((ry, ry), (rx, rx), (0, 0)), mode="edge")
    acc = np.zeros_like(f)
    for y in range(kh):
        for x in range(kw):
            if k[y, x]:
                acc += p[y:y + h, x:x + w] * k[y, x]
    out = arr.copy()
    out[..., :3] = np.clip(acc + bias + 0.5, 0, 255).astype(np.uint8)
    return out


def emboss(arr):
    k = np.array([[-2, -1, 0], [-1, 1, 1], [0, 1, 2]], np.float32)
    return desaturate(_convolve(arr, k, 0))


def find_edges(arr):
    g = luminance(arr).astype(np.float32)
    p = np.pad(g, 1, mode="edge")
    gx = (p[1:-1, 2:] - p[1:-1, :-2]) * 2 + (p[:-2, 2:] - p[:-2, :-2]) + (p[2:, 2:] - p[2:, :-2])
    gy = (p[2:, 1:-1] - p[:-2, 1:-1]) * 2 + (p[2:, :-2] - p[:-2, :-2]) + (p[2:, 2:] - p[:-2, 2:])
    mag = np.clip(255 - np.hypot(gx, gy) / 2, 0, 255).astype(np.uint8)
    out = arr.copy()
    out[..., :3] = mag[..., None]
    return out


def vignette(arr, amount=50, size=60):
    h, w = arr.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d = np.hypot((xx - w / 2) / (w / 2), (yy - h / 2) / (h / 2)) / np.sqrt(2)
    start = size / 100.0
    t = np.clip((d - start * 0.7) / max(0.05, 1 - start * 0.7), 0, 1) ** 2
    k = 1 - t * amount / 100.0
    out = arr.copy()
    out[..., :3] = np.clip(arr[..., :3] * k[..., None] + 0.5, 0, 255).astype(np.uint8)
    return out


# ---------------------------------------------------------------- selection helpers
def similar_mask(arr, x, y, tolerance):
    """Pixels whose RGBA all lie within `tolerance` of the pixel at (x, y)."""
    ref = arr[y, x].astype(np.int16)
    d = np.abs(arr.astype(np.int16) - ref).max(axis=-1)
    return d <= tolerance


def flood_mask(arr, x, y, tolerance, contiguous=True):
    """(h, w) bool: the region a fill / magic wand click at (x, y) selects. Scanline fill over runs."""
    sim = similar_mask(arr, x, y, tolerance)
    if not contiguous:
        return sim
    return connected_mask(sim, x, y)


def connected_mask(sim, x, y):
    """(h, w) bool: the part of `sim` (bool) connected to (x, y), 4-way. Scanline fill over runs."""
    h, w = sim.shape
    padded = np.zeros((h, w + 2), np.int8)
    padded[:, 1:-1] = sim
    d = np.diff(padded, axis=1)
    run_cache = {}

    def runs(r):
        v = run_cache.get(r)
        if v is None:
            v = (np.flatnonzero(d[r] == 1), np.flatnonzero(d[r] == -1))
            run_cache[r] = v
        return v

    out = np.zeros((h, w), bool)
    starts, ends = runs(y)
    i = int(np.searchsorted(ends, x, side="right"))
    if i >= len(starts) or starts[i] > x:
        return out
    seen = {(y, i)}
    stack = [(y, i)]
    while stack:
        r, i = stack.pop()
        s, e = runs(r)
        s, e = int(s[i]), int(e[i])
        out[r, s:e] = True
        for nr in (r - 1, r + 1):
            if 0 <= nr < h:
                ns, ne = runs(nr)
                i0 = int(np.searchsorted(ne, s, side="right"))
                i1 = int(np.searchsorted(ns, e, side="left"))
                for j in range(i0, i1):
                    if (nr, j) not in seen:
                        seen.add((nr, j))
                        stack.append((nr, j))
    return out


def diff_rect(a, b):
    """(x, y, w, h) of where two same-size images differ (None: nowhere). Compares the stored pixels
    directly, without converting them. Images of different sizes or formats differ everywhere."""
    w, h = a.width(), a.height()
    if (b.width(), b.height()) != (w, h) or a.format() != b.format() or a.bytesPerLine() != b.bytesPerLine():
        return 0, 0, max(w, b.width()), max(h, b.height())
    if a.cacheKey() == b.cacheKey() or w == 0 or h == 0:
        return None
    n = a.bytesPerLine() * h
    pa = np.frombuffer(a.constBits(), np.uint8, count=n).reshape(h, -1)
    pb = np.frombuffer(b.constBits(), np.uint8, count=n).reshape(h, -1)
    r = bbox(pa != pb)
    if r is None:
        return None
    px = max(1, a.depth() // 8)                 # bytes per pixel: columns of bytes -> pixels
    x0, x1 = r[0] // px, (r[0] + r[2] - 1) // px
    return x0, r[1], x1 - x0 + 1, r[3]


def bbox(mask):
    """(x, y, w, h) of the True / non-zero pixels, or None."""
    ys = np.flatnonzero(mask.any(axis=1))
    if not len(ys):
        return None
    xs = np.flatnonzero(mask.any(axis=0))
    return int(xs[0]), int(ys[0]), int(xs[-1] - xs[0] + 1), int(ys[-1] - ys[0] + 1)
