"""Layer effects (a layer style): drop shadow, outer glow, stroke, colour overlay and pattern overlay.

Effects are settings stored on a layer (`Layer.effects`) and drawn when the image is composited, so they
follow the layer's pixels as you paint, move or transform it, and can be changed or turned off at any time.
Everything is worked out from the layer's transparency (its alpha, after its mask):

    drop shadow   the alpha, offset along the light angle, grown by `spread` and blurred by `size`
    outer glow    the alpha, grown by `spread` and blurred by `size`
    stroke        a band `size` wide outside, inside or centred on the edge of the alpha
    colour overlay  the layer's colours replaced by one colour (keeping its alpha)
    pattern overlay the layer's colours covered by a pattern (see patterns.py), lined up with the canvas

They are stacked like Photoshop's defaults: shadow, then glow, under the layer; the pattern overlay, then the
colour overlay, on the layer;
the stroke on top. The shadow and glow are hidden where the layer itself is opaque ("knocked out").
"""
import copy
import json
import math

import numpy as np

from . import patterns as patlib

EFFECTS = ("drop_shadow", "outer_glow", "stroke", "color_overlay", "pattern_overlay")
LABELS = {"drop_shadow": "Drop Shadow", "outer_glow": "Outer Glow", "stroke": "Stroke",
          "color_overlay": "Colour Overlay", "pattern_overlay": "Pattern Overlay"}
DEFAULTS = {
    "drop_shadow": {"on": False, "color": "#000000", "opacity": 0.6, "angle": 120, "distance": 8, "size": 10,
                    "spread": 0},
    "outer_glow": {"on": False, "color": "#ffe08a", "opacity": 0.75, "size": 18, "spread": 0},
    "stroke": {"on": False, "color": "#000000", "opacity": 1.0, "size": 3, "position": "outside"},
    "color_overlay": {"on": False, "color": "#e11d48", "opacity": 1.0},
    "pattern_overlay": {"on": False, "opacity": 1.0, "scale": 100.0, "spec": patlib.default_spec("#303030", "#ffffff")},
}
MAX_SIZE = 250
LIMITS = {"opacity": (0.0, 1.0), "angle": (-360, 360), "distance": (0, MAX_SIZE), "size": (0, MAX_SIZE),
          "spread": (0, 100), "scale": (10.0, 1000.0)}


def default_effects():
    return copy.deepcopy(DEFAULTS)


def normalized(fx):
    """A complete, valid effects dict from a possibly partial or old one (None stays None)."""
    if fx is None:
        return None
    out = default_effects()
    for k in EFFECTS:
        e = fx.get(k) if isinstance(fx.get(k), dict) else {}
        for key, val in e.items():
            if key == "spec":
                out[k][key] = patlib.clean_spec(val)
            elif key in out[k]:
                d = out[k][key]
                try:
                    v = bool(val) if isinstance(d, bool) else type(d)(val)
                except (TypeError, ValueError, OverflowError):
                    continue                     # unreadable: keep the default
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    if not math.isfinite(v):
                        continue
                    lo, hi = LIMITS.get(key, (-1e6, 1e6))
                    v = type(d)(min(hi, max(lo, v)))   # a huge size would take ages (or all the memory)
                out[k][key] = v
    return out


def copy_effects(fx):
    return copy.deepcopy(fx) if fx is not None else None


def active(fx):
    return fx is not None and any(fx[k]["on"] for k in EFFECTS)


def to_json(fx):
    return json.dumps(fx, sort_keys=True)


def from_json(s):
    return normalized(json.loads(s))


def shadow_offset(e):
    """(dx, dy) of the drop shadow: away from the light, which shines from `angle` degrees
    (0 = from the right, 90 = from above)."""
    a = math.radians(e["angle"])
    return -math.cos(a) * e["distance"], math.sin(a) * e["distance"]


def reach(fx):
    """How far (px) the effects can reach beyond the layer's pixels."""
    if not active(fx):
        return 0
    r = 0.0
    e = fx["drop_shadow"]
    if e["on"]:
        dx, dy = shadow_offset(e)
        r = max(r, max(abs(dx), abs(dy)) + e["size"] * 1.5)
    e = fx["outer_glow"]
    if e["on"]:
        r = max(r, e["size"] * 1.5)
    e = fx["stroke"]
    if e["on"] and e["position"] != "inside":
        r = max(r, e["size"])
    return int(math.ceil(r)) + 2


# ------------------------------------------------------------------ alpha operations

def _shift(a, dx, dy):
    dx, dy = int(round(dx)), int(round(dy))
    out = np.zeros_like(a)
    h, w = a.shape
    if abs(dx) >= w or abs(dy) >= h:
        return out
    ys = slice(max(0, dy), h + min(0, dy))
    xs = slice(max(0, dx), w + min(0, dx))
    ys0 = slice(max(0, -dy), h + min(0, -dy))
    xs0 = slice(max(0, -dx), w + min(0, -dx))
    out[ys, xs] = a[ys0, xs0]
    return out


def dilate(a, r):
    """Grow an alpha map by r pixels (an octagon close to a circle), keeping soft edges."""
    r = int(round(r))
    for i in range(r):
        p = np.pad(a, 1)
        m = np.maximum(np.maximum(p[:-2, 1:-1], p[2:, 1:-1]), np.maximum(p[1:-1, :-2], p[1:-1, 2:]))
        if i % 2:
            m = np.maximum(m, np.maximum(np.maximum(p[:-2, :-2], p[:-2, 2:]), np.maximum(p[2:, :-2], p[2:, 2:])))
        a = np.maximum(a, m)
    return a


def erode(a, r):
    return 1.0 - dilate(1.0 - a, r)


def _box(a, r, axis):
    if r < 1:
        return a
    k = 2 * r + 1
    pad = [(0, 0), (0, 0)]
    pad[axis] = (r + 1, r)
    c = np.cumsum(np.pad(a, pad), axis=axis, dtype=np.float32)
    n = a.shape[axis]
    hi = np.take(c, range(k, k + n), axis=axis)
    lo = np.take(c, range(0, n), axis=axis)
    return (hi - lo) / k


def blur(a, size):
    """A soft blur about `size` pixels wide (three box blurs, close to a Gaussian)."""
    r = int(round(size / 3))
    for _ in range(3):
        a = _box(_box(a, r, 0), r, 1)
    return a


def _rgb(hexcolor):
    h = hexcolor.lstrip("#")
    if len(h) == 8:
        h = h[2:]
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], np.float32) / 255.0


# ------------------------------------------------------------------ rendering

def render(arr, fx, origin=(0, 0)):
    """Apply the effects to (h, w, 4) uint8 straight RGBA pixels (which should include a margin of
    `reach(fx)` around the area you need), whose top-left corner is at `origin` on the canvas (so patterns
    line up). Returns the styled pixels, same shape."""
    if not active(fx):
        return arr
    A = arr[..., 3].astype(np.float32) / 255.0
    out = np.zeros(arr.shape, np.float32)                   # premultiplied, 0..1

    def over(rgb, alpha):
        nonlocal out
        alpha = np.clip(alpha, 0.0, 1.0)
        src = np.empty_like(out)
        src[..., :3] = rgb * alpha[..., None]
        src[..., 3] = alpha
        out = src + out * (1.0 - alpha[..., None])

    e = fx["drop_shadow"]
    if e["on"]:
        dx, dy = shadow_offset(e)
        spread = e["size"] * e["spread"] / 100.0
        s = dilate(_shift(A, dx, dy), spread)
        s = blur(s, e["size"] - spread)
        over(_rgb(e["color"]), s * e["opacity"] * (1.0 - A))
    e = fx["outer_glow"]
    if e["on"]:
        spread = e["size"] * e["spread"] / 100.0
        g = blur(dilate(A, spread), e["size"] - spread)
        over(_rgb(e["color"]), g * e["opacity"] * (1.0 - A))
    # the layer itself
    rgb = arr[..., :3].astype(np.float32) / 255.0
    e = fx["pattern_overlay"]
    if e["on"]:
        pat = patlib.render(e["spec"], arr.shape[1], arr.shape[0], e["scale"], origin).astype(np.float32) / 255.0
        k = pat[..., 3:4] * e["opacity"]
        rgb = rgb * (1.0 - k) + pat[..., :3] * k
    e = fx["color_overlay"]
    if e["on"]:
        rgb = rgb * (1.0 - e["opacity"]) + _rgb(e["color"]) * e["opacity"]
    over(rgb, A)
    e = fx["stroke"]
    if e["on"] and e["size"] > 0:
        sz = e["size"]
        if e["position"] == "outside":
            band = np.clip(dilate(A, sz) - A, 0, 1)
        elif e["position"] == "inside":
            band = np.clip(A - erode(A, sz), 0, 1)
        else:
            band = np.clip(dilate(A, sz / 2) - erode(A, sz / 2), 0, 1)
        over(_rgb(e["color"]), band * e["opacity"])
    a = out[..., 3:4]
    res = np.empty_like(out)
    res[..., :3] = np.where(a > 0, out[..., :3] / np.where(a > 0, a, 1.0), 0)
    res[..., 3:4] = a
    return np.clip(res * 255.0 + 0.5, 0, 255).astype(np.uint8)
