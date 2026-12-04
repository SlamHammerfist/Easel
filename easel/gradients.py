"""Gradients: colour stops and opacity stops along a bar, presets, and Gradient Map.

A gradient is a dict:
    {"name": str,
     "colors": [[position 0–1, colour], ...],    colour: "#rrggbb", or "fg" / "bg" for the current colours
     "alphas": [[position 0–1, opacity 0–1], ...]}
Between stops, colours and opacities change evenly. Before the first stop and after the last, the end stop's
value holds."""
import copy
import json

import numpy as np

MAX_STOPS = 32


def _hex(c):
    c = str(c).strip().lower()
    if c in ("fg", "bg"):
        return c
    if not c.startswith("#"):
        c = "#" + c
    if len(c) == 4:
        c = "#" + "".join(ch * 2 for ch in c[1:])
    if len(c) != 7:
        raise ValueError(c)
    int(c[1:], 16)
    return c


def make(name, colors, alphas=None):
    return normalise({"name": name, "colors": colors, "alphas": alphas or [[0.0, 1.0], [1.0, 1.0]]})


def normalise(g):
    """A checked, tidied copy of gradient `g` (stops sorted, positions and opacities clamped). Raises
    ValueError if it isn't a gradient."""
    if not isinstance(g, dict):
        raise ValueError("not a gradient")
    cols = []
    for pos, col in g.get("colors") or []:
        cols.append([min(1.0, max(0.0, float(pos))), _hex(col)])
    als = []
    for pos, a in g.get("alphas") or []:
        als.append([min(1.0, max(0.0, float(pos))), min(1.0, max(0.0, float(a)))])
    if not cols:
        raise ValueError("a gradient needs a colour")
    if not als:
        als = [[0.0, 1.0], [1.0, 1.0]]
    cols.sort(key=lambda s: s[0])
    als.sort(key=lambda s: s[0])
    return {"name": str(g.get("name") or "Custom"), "colors": cols[:MAX_STOPS], "alphas": als[:MAX_STOPS]}


def copy_gradient(g):
    return copy.deepcopy(g)


def to_json(g):
    return json.dumps(g)


def from_json(s):
    """A gradient from JSON, or None if it isn't one."""
    try:
        return normalise(json.loads(s))
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None


def _rgb(col, fg, bg):
    """(r, g, b) 0–255 for a stop's colour; fg / bg are QColors or "#rrggbb" strings."""
    if col == "fg":
        col = fg
    elif col == "bg":
        col = bg
    if hasattr(col, "red"):
        return col.red(), col.green(), col.blue()
    c = _hex(col)
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def uses_colours(g):
    """Whether the gradient follows the foreground or background colour."""
    return any(c in ("fg", "bg") for _, c in g["colors"])


def resolve(g, fg="#000000", bg="#ffffff"):
    """The gradient with "fg" / "bg" stops turned into fixed colours."""
    out = copy_gradient(g)
    out["colors"] = [[p, "#%02x%02x%02x" % _rgb(c, fg, bg)] for p, c in g["colors"]]
    return out


def flipped(g):
    out = copy_gradient(g)
    out["colors"] = sorted([[1.0 - p, c] for p, c in g["colors"]], key=lambda s: s[0])
    out["alphas"] = sorted([[1.0 - p, a] for p, a in g["alphas"]], key=lambda s: s[0])
    return out


def sample(g, n=256, fg="#000000", bg="#ffffff"):
    """(n, 4) float32: straight R, G, B (0–255) and opacity (0–1) at n even steps from 0 to 1."""
    t = np.linspace(0.0, 1.0, n)
    cp = np.array([p for p, _ in g["colors"]], np.float64)
    cv = np.array([_rgb(c, fg, bg) for _, c in g["colors"]], np.float64)
    ap = np.array([p for p, _ in g["alphas"]], np.float64)
    av = np.array([a for _, a in g["alphas"]], np.float64)
    out = np.empty((n, 4), np.float32)
    for k in range(3):
        out[:, k] = np.interp(t, cp, cv[:, k])
    out[:, 3] = np.interp(t, ap, av)
    return out


def colour_at(g, pos, fg="#000000", bg="#ffffff"):
    """(r, g, b, opacity) at `pos`: what a new stop added there starts as."""
    cp = [p for p, _ in g["colors"]]
    cv = np.array([_rgb(c, fg, bg) for _, c in g["colors"]], np.float64)
    rgb = [int(round(np.interp(pos, cp, cv[:, k]))) for k in range(3)]
    a = float(np.interp(pos, [p for p, _ in g["alphas"]], [a for _, a in g["alphas"]]))
    return rgb[0], rgb[1], rgb[2], a


def qt_stops(g, fg="#000000", bg="#ffffff", reversed_=False, reflected=False, n=64):
    """Stops for a QGradient: [(position, QColor)]. Reflected: the gradient runs out both ways from the
    middle."""
    from PySide6.QtGui import QColor
    if reversed_:
        g = flipped(g)
    # every stop's own position, plus even steps, so colour and opacity stops between each other come out right
    pos = sorted(set([p for p, _ in g["colors"]] + [p for p, _ in g["alphas"]] + list(np.linspace(0, 1, n))))
    s = sample(g, 1025, fg, bg)
    out = []
    for p in pos:
        r, gg, b, a = s[int(round(p * 1024))]
        out.append((float(p), QColor(int(round(r)), int(round(gg)), int(round(b)), int(round(a * 255)))))
    if reflected:
        half = [(0.5 + 0.5 * p, c) for p, c in out]
        out = [(0.5 - 0.5 * p, c) for p, c in reversed(out)] + half[1:]
    # Qt wants strictly increasing positions
    clean = []
    for p, c in out:
        if clean and p <= clean[-1][0]:
            p = min(1.0, clean[-1][0] + 1e-6)
            if p <= clean[-1][0]:
                continue
        clean.append((p, c))
    return clean


# ---------------------------------------------------------------- presets
def _p(name, colors, alphas=None):
    return make(name, colors, alphas)


BUILTIN = [
    _p("Foreground to Background", [[0, "fg"], [1, "bg"]]),
    _p("Foreground to Transparent", [[0, "fg"], [1, "fg"]], [[0, 1.0], [1, 0.0]]),
    _p("Black to White", [[0, "#000000"], [1, "#ffffff"]]),
    _p("Spectrum", [[0, "#ff0000"], [1 / 6, "#ffff00"], [2 / 6, "#00ff00"], [3 / 6, "#00ffff"],
                    [4 / 6, "#0000ff"], [5 / 6, "#ff00ff"], [1, "#ff0000"]]),
    _p("Sunset", [[0, "#2b1055"], [0.45, "#d53369"], [0.75, "#f98c3c"], [1, "#fdd77a"]]),
    _p("Ocean", [[0, "#022c43"], [0.5, "#0f7c90"], [1, "#a8eddc"]]),
    _p("Copper", [[0, "#97461f"], [0.3, "#fbd8c0"], [0.65, "#6f2f12"], [1, "#e9a27a"]]),
    _p("Chrome", [[0, "#2a2f36"], [0.45, "#e8ecf0"], [0.5, "#4f5864"], [0.7, "#9aa4ae"], [1, "#ffffff"]]),
    _p("Violet to Orange", [[0, "#3a0ca3"], [0.5, "#f72585"], [1, "#ff9e00"]]),
    _p("Sepia Tone", [[0, "#1e130a"], [0.5, "#8a6a45"], [1, "#f5ead6"]]),
    _p("Duotone Blue", [[0, "#0b1d51"], [1, "#9fd8ff"]]),
]


def builtin(name):
    for g in BUILTIN:
        if g["name"] == name:
            return copy_gradient(g)
    return None


DEFAULT = "Foreground to Background"


class GradientStore:
    """Your own gradient presets, kept in the settings (with the built-in ones always there first)."""
    KEY = "gradients/presets"

    def __init__(self, settings):
        self.settings = settings
        self.custom = []
        self.load()

    def load(self):
        self.custom = []
        raw = self.settings.value(self.KEY) if self.settings is not None else None
        if not raw:
            return
        try:
            items = json.loads(raw)
        except (TypeError, ValueError):
            return
        for it in items if isinstance(items, list) else []:
            try:
                self.custom.append(normalise(it))
            except (ValueError, TypeError):
                pass

    def save(self):
        if self.settings is not None:
            self.settings.setValue(self.KEY, json.dumps(self.custom))

    def all(self):
        return [copy_gradient(g) for g in BUILTIN] + [copy_gradient(g) for g in self.custom]

    def is_builtin(self, i):
        return i < len(BUILTIN)

    def add(self, g, name=None):
        g = normalise(g)
        if name:
            g["name"] = name
        self.custom.append(g)
        self.save()
        return len(BUILTIN) + len(self.custom) - 1

    def remove(self, i):
        j = i - len(BUILTIN)
        if 0 <= j < len(self.custom):
            del self.custom[j]
            self.save()

    def rename(self, i, name):
        j = i - len(BUILTIN)
        if 0 <= j < len(self.custom) and name:
            self.custom[j]["name"] = name
            self.save()


# ---------------------------------------------------------------- Gradient Map
def gradient_map(arr, gradient=None, reverse=False):
    """Image > Adjustments > Gradient Map: each pixel's brightness picks a colour along the gradient (dark at
    the left end, light at the right). Where the gradient is see-through, the picture shows through.
    arr: (h, w, 4) uint8 RGBA."""
    g = normalise(gradient) if gradient else builtin("Black to White")
    if reverse:
        g = flipped(g)
    lut = sample(g, 256)
    rgb = arr[..., :3].astype(np.float32)
    lum = np.clip(rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114 + 0.5, 0, 255).astype(np.uint8)
    m = lut[lum]
    a = m[..., 3:4]
    out = arr.copy()
    out[..., :3] = np.clip(m[..., :3] * a + rgb * (1 - a) + 0.5, 0, 255).astype(np.uint8)
    return out
