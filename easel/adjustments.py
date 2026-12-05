"""Adjustments and filters (the Image > Adjustments and Filter menus), and adjustment layers.

An adjustment layer keeps one colour adjustment and its settings, and changes how every layer below it
looks, without changing their pixels. Its mask chooses where (and how strongly) the adjustment shows.
Only adjustments that work on each pixel by itself can be layers, so any part of the image can be redrawn
on its own.
"""
import copy
import json
import math

from . import imageops as ops
from . import gradients as gradlib

ADJUSTMENTS = {
    # key: (title, fn, params, checks)
    "brightness": ("Brightness / Contrast", ops.brightness_contrast,
                   [("brightness", "Brightness", -100, 100, 0, 0), ("contrast", "Contrast", -100, 100, 0, 0)], []),
    "levels": ("Levels", ops.levels,
               [("in_black", "Input black", 0, 254, 0, 0), ("in_white", "Input white", 1, 255, 255, 0),
                ("gamma", "Midtones (gamma)", 0.1, 5.0, 1.0, 2), ("out_black", "Output black", 0, 255, 0, 0),
                ("out_white", "Output white", 0, 255, 255, 0)], []),
    "curves": ("Curves", ops.curves, None, None),          # its own dialog (dialogs.CurvesDialog)
    "exposure": ("Exposure", ops.exposure,
                 [("stops", "Exposure (stops)", -5.0, 5.0, 0.0, 2), ("gamma", "Gamma", 0.1, 5.0, 1.0, 2)], []),
    "hue": ("Hue / Saturation", ops.hue_saturation,
            [("hue", "Hue", -180, 180, 0, 0), ("saturation", "Saturation", -100, 100, 0, 0),
             ("lightness", "Lightness", -100, 100, 0, 0)], [("colorize", "Colorize", False)]),
    "balance": ("Color Balance", ops.color_balance,
                [("cyan_red", "Cyan ↔ Red", -100, 100, 0, 0), ("magenta_green", "Magenta ↔ Green", -100, 100, 0, 0),
                 ("yellow_blue", "Yellow ↔ Blue", -100, 100, 0, 0)], []),
    "vibrance": ("Vibrance", ops.vibrance, [("amount", "Vibrance", -100, 100, 30, 0)], []),
    "threshold": ("Threshold", ops.threshold, [("level", "Level", 1, 255, 128, 0)], []),
    "posterize": ("Posterize", ops.posterize, [("levels_", "Levels", 2, 64, 4, 0)], []),
    "gaussian": ("Gaussian Blur", ops.gaussian_blur, [("radius", "Radius (px)", 0.0, 250.0, 4.0, 1)], []),
    "box": ("Box Blur", ops.box_blur, [("radius", "Radius (px)", 0, 250, 4, 0)], []),
    "motion": ("Motion Blur", ops.motion_blur,
               [("distance", "Distance (px)", 1, 200, 20, 0), ("angle", "Angle (°)", -180, 180, 0, 0)], []),
    "unsharp": ("Unsharp Mask", ops.unsharp,
                [("amount", "Amount (%)", 1, 500, 100, 0), ("radius", "Radius (px)", 0.1, 100.0, 2.0, 1),
                 ("thresh", "Threshold", 0, 255, 0, 0)], []),
    "noise": ("Add Noise", ops.add_noise, [("amount", "Amount (%)", 0, 100, 10, 0)], [("mono", "Monochromatic", True)]),
    "median": ("Median (Reduce Noise)", ops.median, [("radius", "Radius (px)", 1, 5, 1, 0)], []),
    "pixelate": ("Pixelate", ops.pixelate, [("size", "Cell size (px)", 2, 200, 10, 0)], []),
    "vignette": ("Vignette", ops.vignette,
                 [("amount", "Amount (%)", 0, 100, 50, 0), ("size", "Size", 0, 100, 60, 0)], []),
    "gradient_map": ("Gradient Map", gradlib.gradient_map, None, None),   # its own dialog (GradientMapDialog)
}
INSTANT = {
    "invert": ("Invert", ops.invert), "desaturate": ("Desaturate", ops.desaturate), "sepia": ("Sepia", ops.sepia),
    "auto_levels": ("Auto Levels", ops.auto_levels), "sharpen": ("Sharpen", ops.sharpen),
    "emboss": ("Emboss", ops.emboss), "edges": ("Find Edges", ops.find_edges),
}


# adjustment layers: key -> title (all from ADJUSTMENTS / INSTANT, in menu order)
LAYER_KINDS = {
    "brightness": "Brightness / Contrast",
    "levels": "Levels",
    "curves": "Curves",
    "exposure": "Exposure",
    "vibrance": "Vibrance",
    "hue": "Hue / Saturation",
    "balance": "Color Balance",
    "desaturate": "Black & White",
    "sepia": "Sepia",
    "invert": "Invert",
    "posterize": "Posterize",
    "threshold": "Threshold",
    "gradient_map": "Gradient Map",
}


def has_settings(kind):
    return kind in ADJUSTMENTS


def default_params(kind):
    if kind == "curves":
        return {"rgb": None, "red": None, "green": None, "blue": None}
    if kind == "gradient_map":
        return {"gradient": gradlib.builtin("Black to White"), "reverse": False}
    if kind in ADJUSTMENTS:
        _, _, params, checks = ADJUSTMENTS[kind]
        out = {key: default for key, _, _, _, default, _ in params}
        out.update({key: default for key, _, default in checks})
        return out
    return {}


def new(kind, params=None):
    return {"kind": kind, "params": copy.deepcopy(params) if params is not None else default_params(kind)}


def copy_adjust(adj):
    return copy.deepcopy(adj) if adj is not None else None


def title(adj):
    return LAYER_KINDS.get(adj["kind"], adj["kind"])


def apply(adj, arr):
    """The adjustment applied to (h, w, 4) uint8 straight RGBA pixels."""
    kind = adj["kind"]
    if kind in INSTANT:
        return INSTANT[kind][1](arr)
    params = dict(adj.get("params") or {})
    if kind == "curves":
        params = {k: ([tuple(p) for p in v] if v else None) for k, v in params.items()}
    return ADJUSTMENTS[kind][1](arr, **params)


def _num(v, lo, hi, default, decimals):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    v = min(hi, max(lo, v))
    return int(round(v)) if decimals == 0 else v


def _curve(pts):
    """A curve's points from a file: up to 64 (in, out) pairs within 0..255, or None (unchanged)."""
    if not pts:
        return None
    try:
        out = [[min(255, max(0, int(round(float(a))))), min(255, max(0, int(round(float(b)))))]
               for a, b in list(pts)[:64]]
    except (TypeError, ValueError, OverflowError):
        return None
    return out if len(out) >= 2 else None


def clean_params(kind, params):
    """Settings read from a file, checked: unknown ones dropped, missing or unreadable ones given their
    defaults, and numbers kept within their sliders' range (a blur radius of a billion would take hours,
    or run out of memory, every time the image is drawn)."""
    out = default_params(kind)
    p = params if isinstance(params, dict) else {}
    if kind == "curves":
        return {ch: _curve(p.get(ch)) for ch in out}
    if kind == "gradient_map":
        try:
            g = gradlib.normalise(p.get("gradient")) if p.get("gradient") else out["gradient"]
        except (ValueError, TypeError, KeyError, AttributeError):
            g = out["gradient"]
        return {"gradient": g, "reverse": bool(p.get("reverse", False))}
    if kind in ADJUSTMENTS:
        _, _, specs, checks = ADJUSTMENTS[kind]
        for key, _, lo, hi, default, decimals in specs:
            if key in p:
                out[key] = _num(p[key], lo, hi, default, decimals)
        for key, _, default in checks:
            if key in p:
                out[key] = bool(p[key])
    return out


def to_json(adj):
    return json.dumps(adj, sort_keys=True)


def from_json(s):
    """An adjustment from saved JSON, or None if it isn't one Easel knows."""
    d = json.loads(s)
    kind = d.get("kind")
    if kind not in LAYER_KINDS:
        return None
    return {"kind": kind, "params": clean_params(kind, d.get("params"))}
