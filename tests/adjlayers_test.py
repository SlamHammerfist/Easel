"""Adjustment layers: an adjustment kept as a layer that changes what's below it, shaped by its mask;
painting, moving, merging, undo, caching, saving, and the dialogs."""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPainterPath
from PySide6.QtWidgets import QApplication

from easel import adjustments as adjlib
from easel import dialogs as dlg
from easel import fileio
from easel import imageops as ops
from easel.app import MainWindow
from easel.document import Document

app = QApplication(sys.argv)
ERRORS = []
sys.excepthook = lambda *a: (ERRORS.append(a), sys.__excepthook__(*a))
passed = 0


def check(cond, what):
    global passed
    if not cond:
        raise AssertionError(what)
    passed += 1


def px(d, x, y):
    return tuple(int(c) for c in ops.to_array(d.composite())[y, x, :3])


def near(a, b, tol=2):
    return all(abs(int(x) - int(y)) <= tol for x, y in zip(a, b))


def two_colour_doc():
    """Left half (0..99) red, right half blue, on a 200 x 100 canvas."""
    d = Document(200, 100, "#ffffff")
    a = np.zeros((100, 200, 4), np.uint8)
    a[..., 3] = 255
    a[:, :100, :3] = (200, 40, 40)
    a[:, 100:, :3] = (40, 60, 200)
    d.layers[0].image = ops.to_qimage(a)
    d.layers[0].name = "Photo"
    return d


# ------------------------------------------------------------------ the module
x = np.random.default_rng(1).integers(0, 255, (8, 8, 4)).astype(np.uint8)
for kind in adjlib.LAYER_KINDS:
    out = adjlib.apply(adjlib.new(kind), x)
    check(out.shape == x.shape and np.array_equal(out[..., 3], x[..., 3]), f"{kind} keeps the shape and alpha")
for kind in ("brightness", "levels", "curves", "exposure", "hue", "balance"):
    check(np.abs(adjlib.apply(adjlib.new(kind), x).astype(int) - x).max() <= 1, f"{kind} at its defaults changes nothing")
check(adjlib.from_json(adjlib.to_json(adjlib.new("hue", {"hue": 30}))) ==
      {"kind": "hue", "params": dict(adjlib.default_params("hue"), hue=30)}, "settings survive JSON")
check(adjlib.from_json('{"kind": "gaussian", "params": {}}') is None, "only per-pixel adjustments can be layers")

# ------------------------------------------------------------------ in the document
d = two_colour_doc()
plain = ops.to_array(d.composite())
pixels = d.layers[0].image.cacheKey()
lay = d.add_adjustment_layer("invert")
check(len(d.layers) == 2 and d.active == 1 and lay.is_adjustment and lay.name == "Invert", "adds a layer above")
check(d.undo_stack[-1][0] == "New Invert Layer", "as one undo step")
check(lay.mask is not None and lay.editing_mask and d.target is lay.mask, "it has a mask, and painting goes to it")
check(px(d, 50, 50) == (55, 215, 215) and px(d, 150, 50) == (215, 195, 55), "everything below shows inverted")
check(d.layers[0].image.cacheKey() == pixels, "without changing the pixels below")
d.set_edit_mask(False)
check(d.editing_mask, "there are no pixels to switch to")
check(not d.delete_mask() and not d.delete_mask(apply=True) and lay.mask is not None, "the mask can't be removed")

# the mask chooses where
m = lay.mask.copy()
p = QPainter(m)
p.fillRect(0, 0, 100, 100, QColor("black"))
p.fillRect(150, 0, 50, 100, QColor(128, 128, 128))
p.end()
d.checkpoint("Paint")
d.set_layer_image(m)
check(px(d, 50, 50) == (200, 40, 40), "black in the mask hides the adjustment")
check(px(d, 120, 50) == (215, 195, 55), "white shows it")
check(near(px(d, 170, 50), (128, 128, 128), 3), "grey shows it partly")
d.undo()
check(px(d, 50, 50) == (55, 215, 215), "undo")
d.set_mask_enabled(False)
check(px(d, 50, 50) == (55, 215, 215), "a turned-off mask shows it everywhere")
d.undo()

# opacity, hiding, blend mode
d.set_layer_props(1, "Layer Opacity", opacity=0.5)
check(near(px(d, 50, 50), (128, 128, 128), 2), "half opacity mixes halfway")
d.set_layer_props(1, "Hide Layer", opacity=1.0, visible=False)
check(np.array_equal(ops.to_array(d.composite()), plain), "a hidden adjustment layer changes nothing")
d.set_layer_props(1, "Show Layer", visible=True, blend="multiply")
check(near(px(d, 50, 50), (200 * 55 // 255, 40 * 215 // 255, 40 * 215 // 255), 2), "blend modes apply to the result")
d.set_layer_props(1, "Blend Mode", blend="normal")
d.end_prop_edit()

# only what's below: a layer above it isn't adjusted
d.add_layer()
top = d.layer.image.copy()
p = QPainter(top)
p.fillRect(0, 0, 20, 20, QColor("#00ff00"))
p.end()
d.layer.image = top
d.changed.emit(QRect())
check(px(d, 10, 10) == (0, 255, 0) and px(d, 50, 50) == (55, 215, 215), "layers above aren't adjusted")

# changing the settings
d.set_active(1)
d2 = two_colour_doc()
c = d2.add_adjustment_layer("curves")
d2.set_adjustment({"rgb": [[0, 0], [255, 128]], "red": None, "green": None, "blue": None})
check(d2.undo_stack[-1][0] == "Edit Curves", "editing the settings is an undo step")
check(near(px(d2, 50, 50), (100, 20, 20), 2), "curves darken everything below")
n = len(d2.undo_stack)
d2.set_adjustment(dict(c.adjust["params"]))
check(len(d2.undo_stack) == n, "the same settings add no step")
d2.undo()
check(px(d2, 50, 50) == (200, 40, 40), "undo")

# a selection limits it, and is used up
d3 = two_colour_doc()
path = QPainterPath()
path.addRect(QRectF(0, 0, 50, 100))
d3.set_selection(path)
d3.add_adjustment_layer("desaturate")
check(d3.selection is None, "the selection becomes the mask")
g = int(200 * 0.299 + 40 * 0.587 + 40 * 0.114 + 0.5)
check(px(d3, 20, 50) == (g, g, g) and px(d3, 70, 50) == (200, 40, 40), "and it shows only there")
d3.undo()
check(d3.selection is not None and len(d3.layers) == 1, "undo brings the selection back")

# ------------------------------------------------------------------ merging, duplicating, transforming
d4 = two_colour_doc()
d4.add_layer()
img = d4.layer.image.copy()
p = QPainter(img)
p.fillRect(0, 0, 200, 50, QColor(250, 250, 250))
p.end()
d4.layer.image = img
d4.add_adjustment_layer("posterize", {"levels_": 2})
want = ops.to_array(d4.composite())
check(d4.can_merge_down(), "an adjustment layer can merge down")
d4.merge_down()
check(len(d4.layers) == 2 and not d4.layer.is_adjustment, "merging it applies it to the layer below")
check(px(d4, 50, 20) == (255, 255, 255), "which now has the adjusted pixels")
check(px(d4, 50, 80) == (200, 40, 40), "and the layers further down are left as they were")
d4.undo()
d4.set_active(1)
d4.add_adjustment_layer("invert")
d4.set_active(3)
check(not d4.can_merge_down() and not d4.merge_down(), "nothing merges down into an adjustment layer")
d4.set_active(len(d4.layers) - 1)
before = ops.to_array(d4.composite())
d4.merge_visible()
check(np.array_equal(ops.to_array(d4.composite()), before) and not d4.layer.is_adjustment, "merge visible bakes them")
d4.undo()
d4.flatten()
check(len(d4.layers) == 1 and np.abs(ops.to_array(d4.composite()).astype(int) - before.astype(int)).max() <= 1,
      "flatten too")
d4.undo()
d4.duplicate_layer()
check(d4.layer.is_adjustment and d4.layer.adjust == d4.layers[d4.active - 1].adjust and
      d4.layer.adjust is not d4.layers[d4.active - 1].adjust, "a duplicate gets its own copy of the settings")
d4.undo()

d5 = two_colour_doc()
d5.add_adjustment_layer("invert")
d5.resize_image(100, 50)
check(d5.layers[1].is_adjustment and d5.layers[1].mask.width() == 100, "resizing the image keeps it")
check(near(px(d5, 20, 25), (55, 215, 215), 3), "and it still applies")
d5.rotate(90)
check(d5.layers[1].is_adjustment and d5.width == 50, "rotating keeps it")

# ------------------------------------------------------------------ cache
big = Document(3000, 2000, "#808080")
a = np.zeros((2000, 3000, 4), np.uint8)
a[500:1500, 500:2500] = (30, 120, 200, 255)
big.add_layer(image=ops.to_qimage(a))
big.add_adjustment_layer("hue", {"hue": 60, "saturation": 20, "lightness": 0, "colorize": False})
big.add_layer()
t = time.time()
first = ops.to_array(big.composite())
t1 = time.time() - t
t = time.time()
big.composite()
t2 = time.time() - t
check(t2 < 0.25 and t2 < t1 / 3, f"the adjusted image is kept (6 MP: {t1:.2f}s, then {t2:.3f}s)")
img = big.layer.image.copy()
p = QPainter(img)
p.fillRect(0, 0, 100, 100, QColor("#ff00ff"))
p.end()
big.checkpoint("Paint")
big.set_layer_image(img)
t = time.time()
r = ops.to_array(big.composite())
check(time.time() - t < 0.25 and tuple(r[50, 50, :3]) == (255, 0, 255), "painting above it doesn't redo it")
big.set_active(1)
img = big.layer.image.copy()
p = QPainter(img)
p.fillRect(0, 0, 200, 200, QColor("#ff0000"))
p.end()
big.checkpoint("Paint")
big.set_layer_image(img)
r = ops.to_array(big.composite())
check(tuple(r[150, 150, :3]) != (255, 0, 0),
      "painting below it is adjusted")
hued = adjlib.apply(adjlib.new("hue", {"hue": 60, "saturation": 20, "lightness": 0, "colorize": False}),
                    np.array([[[255, 0, 0, 255]]], np.uint8))[0, 0, :3]
check(near(r[150, 150, :3], hued, 2), "with the new pixels")
big.undo()
check(np.array_equal(ops.to_array(big.composite())[150, 150], first[150, 150]), "undo is shown right too")
# a preview (override) of the layer below isn't taken from the stale cache
over = ops.to_qimage(np.zeros((2000, 3000, 4), np.uint8))
t3 = big.composite(QRect(600, 600, 10, 10), {1: over}, big.composite())
check(tuple(ops.to_array(t3)[605, 605, :3]) != tuple(first[605, 605, :3]), "live previews below it show")

# ------------------------------------------------------------------ .ora
d6 = two_colour_doc()
d6.add_adjustment_layer("levels", {"in_black": 30, "in_white": 220, "gamma": 1.4, "out_black": 0, "out_white": 255})
m = d6.layer.mask.copy()
p = QPainter(m)
p.fillRect(0, 0, 60, 100, QColor("black"))
p.end()
d6.layer.mask = m
d6.layer.opacity = 0.8
path = os.path.join(tmp, "adj.ora")
fileio.save_ora(d6, path)
d7 = fileio.load_ora(path)
l7 = d7.layers[1]
check(l7.adjust == d6.layer.adjust and l7.editing_mask and abs(l7.opacity - 0.8) < 0.01, ".ora keeps the adjustment layer")
check(np.abs(ops.to_array(d7.composite()).astype(int) - ops.to_array(d6.composite()).astype(int)).max() <= 1,
      "and it looks the same after loading")

# ------------------------------------------------------------------ the app
win = MainWindow()
win.resize(1300, 850)
win.settings.setValue("auto_update", False)
win.show()
app.processEvents()
doc = two_colour_doc()
v = win.add_document(doc)
app.processEvents()


def on_dialog(fn):
    def run():
        w = QApplication.activeModalWidget()
        if w is not None and isinstance(w, (dlg.AdjustDialog, dlg.CurvesDialog)):
            fn(w)
        else:
            QTimer.singleShot(20, run)
    QTimer.singleShot(0, run)


seen = {}


def set_hue(w):
    check("Adjustment Layer" in w.windowTitle(), "the dialog says it's for an adjustment layer")
    w.controls["saturation"][0].setValue(-100)
    w._emit()
    app.processEvents()
    seen["preview"] = tuple(int(c) for c in ops.to_array(v.comp)[50, 50, :3])
    w.accept()


on_dialog(set_hue)
win.adjust_layer_actions["hue"].trigger()
r, g_, b = seen["preview"]
check(abs(r - g_) <= 2 and abs(g_ - b) <= 2, "the canvas previews the settings")
check(doc.layer.is_adjustment and doc.layer.adjust["params"]["saturation"] == -100, "OK keeps the layer with them")
check(doc.undo_stack[-1][0] == "New Hue / Saturation Layer" and len(doc.undo_stack) == 1, "as one undo step")
app.processEvents()
check(win.act_edit_adjust.isEnabled() and not win.act_layer_style.isEnabled() and not win.act_mask_delete.isEnabled(),
      "the menus fit an adjustment layer")
check(not win.layers.buttons["merge"].isEnabled() or doc.can_merge_down(), "merge button follows can_merge_down")


def change(w):
    check(w.controls["saturation"][0].value() == -100, "editing starts from the layer's settings")
    w.controls["saturation"][0].setValue(-50)
    w.accept()


on_dialog(change)
win.edit_adjustment()
check(doc.layer.adjust["params"]["saturation"] == -50 and doc.undo_stack[-1][0] == "Edit Hue / Saturation",
      "Edit Adjustment changes the settings")


def cancel(w):
    w.controls["saturation"][0].setValue(100)
    w._emit()
    w.reject()


on_dialog(cancel)
win.edit_adjustment()
check(doc.layer.adjust["params"]["saturation"] == -50, "Cancel keeps them")
check(near(tuple(ops.to_array(v.comp)[50, 50, :3]), px(doc, 50, 50), 1), "and the canvas shows them again")

n = len(doc.layers), len(doc.undo_stack)
on_dialog(lambda w: w.reject())
win.adjust_layer_actions["levels"].trigger()
check((len(doc.layers), len(doc.undo_stack)) == n and not doc.redo_stack, "Cancel on a new one leaves no trace")


def curves(w):
    w.graph.set_points([(0, 0), (255, 128)], "rgb")
    w.accept()


on_dialog(curves)
win.adjust_layer_actions["curves"].trigger()
check(doc.layer.adjust["kind"] == "curves" and doc.layer.adjust["params"]["rgb"] == [(0, 0), (255, 128)],
      "a Curves layer")


def reopen(w):
    seen["curve"] = list(w.graph.curves["rgb"])
    w.reject()


on_dialog(reopen)
win.edit_adjustment()
check(seen["curve"] == [(0, 0), (255, 128)], "Curves reopens with its curve")

win.adjust_layer_actions["invert"].trigger()
check(doc.layer.adjust["kind"] == "invert" and not win.act_edit_adjust.isEnabled(), "Invert needs no dialog")

# painting with the brush paints the mask: black hides the adjustment
def mouse(kind, pt):
    vp = v.to_view(QPointF(*pt))
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    e = QMouseEvent(t, vp, v.viewport().mapToGlobal(vp.toPoint()), Qt.LeftButton if kind != "move" else Qt.NoButton,
                    Qt.NoButton if kind == "release" else Qt.LeftButton, Qt.NoModifier)
    v.viewportEvent(e)


before = px(doc, 150, 50)
win.opts.set_color(QColor("#000000"))
win.set_tool("brush")
win.opts.set(size=20, hardness=1.0, opacity=1.0)
key = doc.layer.image.cacheKey()
mouse("press", (140, 50))
for i in range(1, 6):
    mouse("move", (140 + i * 4, 50))
mouse("release", (160, 50))
check(doc.layer.image.cacheKey() == key and doc.layer.mask.pixelColor(150, 50).name() == "#000000",
      "the brush paints the adjustment layer's mask")
inv = tuple(255 - c for c in before)
check(near(px(doc, 150, 50), inv, 2), "and black there hides the Invert")

# moving it moves the mask
win.set_tool("move")
mouse("press", (150, 50))
for i in range(1, 5):
    mouse("move", (150, 50 + i * 5))
mouse("release", (150, 70))
check(doc.layer.mask.pixelColor(150, 70).name() == "#000000", "the Move tool moves its mask")

# the panel and the panel's menu
check(win.adjust_menu.actions() == list(win.adjust_layer_actions.values()), "New Adjustment Layer menu")
check("adjust" in win.layers.buttons, "the Layers panel has a button for it")

# .ora from the app
path = os.path.join(tmp, "app.ora")
fileio.save_ora(doc, path)
back = fileio.load_ora(path)
check([l.adjust["kind"] if l.adjust else None for l in back.layers] ==
      [l.adjust["kind"] if l.adjust else None for l in doc.layers], "all of them are saved")

check(not ERRORS, ERRORS)
doc.mark_saved()
win.close()
print(f"OK {passed} checks")
