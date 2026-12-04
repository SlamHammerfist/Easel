"""Select and Mask: the edge-refining steps, the window (brushes, settings, views, outputs) and its results."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EASEL_SETTINGS"] = os.path.join(tempfile.mkdtemp(), "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSettings, Qt, QTimer
from PySide6.QtGui import QMouseEvent, QPainterPath, QWheelEvent
from PySide6.QtWidgets import QApplication, QMenu

app = QApplication([])

from easel import refine as R
from easel import imageops as ops
from easel import selectmask as SM
from easel.app import MainWindow
from easel.document import Document

passed = failed = 0


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


rng = np.random.default_rng(3)

# ---------------------------------------------------------------- building blocks
for r in (1, 2, 3, 5, 8):
    a = rng.random((23, 31)).astype(np.float32)
    want = np.empty_like(a)
    for y in range(a.shape[0]):
        for x in range(a.shape[1]):
            want[y, x] = a[max(0, y - r):y + r + 1, x].max()
    check(np.array_equal(R._max_1d(a, r, 0), want), f"the max filter (radius {r}) matches the slow way")
dot = np.zeros((21, 21), np.float32)
dot[10, 10] = 1
check(R.dilate(dot, 3).sum() == 49 and R.dilate(dot, 3)[7:14, 7:14].all(), "dilate grows a dot to a square")
check(R.erode(R.dilate(dot, 3), 3).sum() == 1, "erode takes it back")
check(R.dilate(dot, 0) is dot and R.erode(dot, 0) is dot, "radius 0 changes nothing")

# ---------------------------------------------------------------- the steps
h, w = 80, 200
xx = np.arange(w)[None, :].repeat(h, 0)
true_a = np.clip((xx - 80) / 40.0, 0, 1).astype(np.float32)          # a soft edge from x = 80 to 120
fg, bg = np.array([0.9, 0.7, 0.2]), np.array([0.1, 0.3, 0.8])
rgb = (true_a[..., None] * fg + (1 - true_a[..., None]) * bg).astype(np.float32)
hard = (xx >= 100).astype(np.float32)

check(not R.edge_band(hard, 0).any(), "no radius, no edge band")
band = R.edge_band(hard, 30)
check(band[:, 75:125].all() and not band[:, :65].any() and not band[:, 135:].any(), "the band runs along the edge")
got = R.detect_edges(hard, rgb, band)
inside = band > 0
err = np.abs(got - true_a)[inside].mean()
check(err < 0.03, f"edge detection finds the soft edge from the colours (error {err:.3f})")
check(np.array_equal(got[~inside], hard[~inside]), "outside the band the mask is left alone")
flat = np.full((h, w, 3), 0.5, np.float32)
check(np.array_equal(R.detect_edges(hard, flat, band), hard), "where the colours can't tell, the mask stays")
check(R.detect_edges(hard, rgb, np.zeros_like(hard)) is hard, "an empty band changes nothing")

jag = np.zeros((60, 60), np.float32)
jag[10:50, 10:50] = 1
jag[10:50:2, 50] = 1                                                  # a jagged right edge
sm = R.smooth(jag, 30)
check(R.smooth(jag, 0) is jag, "Smooth 0 changes nothing")
check(sm[30, 30] > 0.99 and sm[2, 2] < 0.01, "Smooth keeps the inside and outside")
check(abs(sm[11, 50] - sm[12, 50]) < abs(jag[11, 50] - jag[12, 50]), "Smooth rounds off the jags")
fe = R.feather(jag, 8)
check(R.feather(jag, 0) is jag and 0.2 < fe[30, 10] < 0.8, "Feather softens the edge")
co = R.contrast(fe, 100)
check(R.contrast(fe, 0) is fe and set(np.unique(co)) <= {0.0, 0.5, 1.0}, "Contrast 100% makes it hard again")
check(R.contrast(fe, 50)[30, 12] > fe[30, 12], "Contrast pushes soft values apart")
check(R.shift_edge(jag, 4).sum() > jag.sum() > R.shift_edge(jag, -4).sum(), "Shift Edge grows and shrinks")
check(R.shift_edge(jag, 0) is jag, "Shift Edge 0 changes nothing")
check(np.array_equal(R.refine(jag, None, {}), jag), "no settings, no change")
check(R.margin({"radius": 10, "feather": 4, "shift": -3}) >= 10 + 6 + 3, "the margin covers every step's reach")

alpha = true_a
dec = R.decontaminate(rgb, alpha, 1.0, 10)
mid = (slice(None), slice(95, 105))
check(np.abs(dec[mid] - fg).mean() < np.abs(rgb[mid] - fg).mean() / 2, "Decontaminate takes the background out")
check(np.array_equal(dec[:, 130:], rgb[:, 130:]) and np.array_equal(dec[:, :79], rgb[:, :79]),
      "Decontaminate leaves solid and unselected pixels alone")
check(R.decontaminate(rgb, alpha, 0) is rgb, "Decontaminate 0 changes nothing")

# ---------------------------------------------------------------- the document side
doc = Document(120, 80, "#ffffff")
soft = np.zeros((80, 120), np.uint8)
soft[20:60, 30:90] = 255
soft[20:60, 25:30] = 128
soft[20:60, 20:25] = 60
doc.set_soft_selection(soft, "Refine")
check(doc.has_selection() and np.array_equal(doc.selection_mask(), soft), "a soft selection keeps its values")
r = QPainterPath()
r.addRect(QRectF(0, 0, 10, 10))
doc.set_selection(r, "Rect")
check(doc.selection_mask()[5, 50] == 0, "a new selection replaces it")
doc.undo()
check(np.array_equal(doc.selection_mask(), soft), "undo brings the soft selection back, soft")
doc.set_soft_selection(np.zeros((80, 120), np.uint8))
check(not doc.has_selection(), "an empty soft selection deselects")
doc.undo()

a8 = np.zeros((80, 120), np.uint8)
a8[10:70, 10:110] = 200
n0 = len(doc.layers)
doc.apply_refined(a8, "selection")
check(np.array_equal(doc.selection_mask(), a8), "output to a selection")
doc.apply_refined(a8, "layer_mask")
l = doc.layer
check(l.mask is not None and np.array_equal(ops.mask_to_array(l.mask), a8) and not doc.has_selection(),
      "output to a layer mask (and the selection goes)")
doc.undo()
check(doc.layer.mask is None and np.array_equal(doc.selection_mask(), a8), "one undo takes it back")
px = ops.to_array(doc.layer.image)
doc.apply_refined(a8, "new_layer", px)
new = doc.layer
check(len(doc.layers) == n0 + 1 and new.name.endswith("copy") and not doc.layers[doc.active - 1].visible,
      "a new layer goes above, the original hidden")
na = ops.to_array(new.image)
check(na[40, 60, 3] in (199, 200, 201) and na[2, 2, 3] == 0 and new.mask is None, "a new layer: see-through outside")
doc.undo()
check(len(doc.layers) == n0 and doc.layer.visible, "undo takes the new layer away")
doc.apply_refined(a8, "new_layer_mask", px)
check(len(doc.layers) == n0 + 1 and doc.layer.mask is not None and ops.to_array(doc.layer.image)[2, 2, 3] == 255,
      "a new layer with a layer mask keeps its pixels")
doc.undo()

# ---------------------------------------------------------------- the window
H, W = 160, 240
yy, xx = np.mgrid[0:H, 0:W]
pic = np.zeros((H, W, 4), np.uint8)
pic[..., 3] = 255
rr = np.hypot(yy - 80, xx - 120)
fur = np.clip((60 - rr) / 12, 0, 1)
for c, (a_, b_) in enumerate(((40, 230), (120, 170), (200, 60))):
    pic[..., c] = (a_ * (1 - fur) + b_ * fur).astype(np.uint8)
sel = ((rr < 54) * 255).astype(np.uint8)
everything = pic.copy()
everything[..., 1] = 0
st = QSettings(os.environ["EASEL_SETTINGS"], QSettings.IniFormat)


def settle(d):
    app.processEvents()
    if d.timer.isActive():
        d.timer.stop()
        d._recompute()


dd = SM.SelectMaskDialog(None, pic, sel, st, everything, True)
dd.show()
settle(dd)
check(np.array_equal(dd.alpha, sel / 255.0), "it starts as the selection")
check(dd.tool == "refine" and dd.tool_buttons["refine"].isChecked(), "the Refine Edge Brush is picked first")
check(dd.output() == "selection" and dd.view.currentData() == "overlay", "Overlay view, output to a selection")

dd.spins["feather"].setValue(6)
settle(dd)
check(((dd.alpha > 0.05) & (dd.alpha < 0.95)).sum() > 100, "Feather softens the preview")
dd.spins["feather"].setValue(0)
dd.spins["radius"].setValue(14)
settle(dd)
ring = (rr > 49) & (rr < 59)
err0 = np.abs(sel / 255.0 - fur)[ring].mean()
err1 = np.abs(dd.alpha - fur)[ring].mean()
check(err1 < err0 / 2, f"Radius finds the soft edge ({err0:.3f} → {err1:.3f})")
dd.spins["radius"].setValue(0)
settle(dd)

# brushes, by mouse
cv = dd.canvas
cv.resize(480, 320)
cv.fit()


def mouse(kind, pt, mods=Qt.NoModifier):
    vp = QPointF(pt[0], pt[1]) * cv.zoom + cv.offset
    b = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    bs = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
    e = QMouseEvent(kind, vp, cv.mapToGlobal(vp.toPoint()), b, bs, mods)
    {QEvent.MouseButtonPress: cv.mousePressEvent, QEvent.MouseMove: cv.mouseMoveEvent,
     QEvent.MouseButtonRelease: cv.mouseReleaseEvent}[kind](e)


def drag(pts, mods=Qt.NoModifier):
    mouse(QEvent.MouseButtonPress, pts[0], mods)
    for p in pts[1:]:
        mouse(QEvent.MouseMove, p, mods)
    mouse(QEvent.MouseButtonRelease, pts[-1], mods)
    settle(dd)


dd.set_tool("brush")
dd.size_spin.setValue(20)
check(not dd.undo_btn.isEnabled(), "nothing to undo yet")
drag([(20, 20), (40, 20)])
check(dd.alpha[20, 30] == 1 and dd.alpha[20, 5] == 0, "the Brush adds to the selection")
check(dd.undo_btn.isEnabled(), "a stroke can be undone")
drag([(120, 80), (125, 80)], Qt.AltModifier)
check(dd.alpha[80, 122] == 0 and dd.alpha[80, 100] == 1, "Alt + Brush takes away")
part = dd.alpha.copy()
dd.compute()
check(np.abs(part - dd.alpha).max() < 1e-4, "working out only near a stroke gives the same as the whole")
dd.undo()
settle(dd)
check(dd.alpha[80, 122] == 1 and dd.alpha[20, 30] == 1, "undo takes back the last stroke only")

dd.set_tool("refine")
dd.size_spin.setValue(16)
drag([(120 + 54, 80), (120 + 54, 90)])
check(dd.band[85, 174] == 1 and dd.band[20, 20] == 0, "the Refine Edge Brush marks where to work out edges")
check(abs(dd.alpha[85, 174] - fur[85, 174]) < abs(sel[85, 174] / 255 - fur[85, 174]) or
      abs(dd.alpha[85, 174] - fur[85, 174]) < 0.1, "and the edge is worked out there")
drag([(174, 85)], Qt.AltModifier)
check(dd.band[85, 174] == 0, "Alt + Refine Edge Brush rubs it out")

dd.spins["shift"].setValue(5)
dd.reset()
settle(dd)
check(not dd.touch.any() and not dd.band.any() and all(sp.value() == 0 for sp in dd.spins.values()),
      "Reset clears the strokes and the settings")
check(np.array_equal(dd.alpha, sel / 255.0), "and the mask is the selection again")
dd.undo()
settle(dd)
check(dd.touch.any(), "Reset can be undone")
for _ in range(25):
    dd._paint(None, QPointF(5, 5), False)
check(len(dd.undo_stack) == 20, "undo keeps the last 20 strokes")

# brush size
dd.size_spin.setValue(40)
dd._resize(1)
check(dd.size_spin.value() == 45 and cv.size == 45, "] makes the brush bigger")
dd._resize(-1)
check(dd.size_spin.value() == 40, "[ makes it smaller")
we = QWheelEvent(QPointF(100, 100), QPointF(cv.mapToGlobal(QPoint(100, 100))), QPoint(), QPoint(0, 120),
                 Qt.NoButton, Qt.AltModifier, Qt.NoScrollPhase, False)
cv.wheelEvent(we)
check(dd.size_spin.value() == 44, "Alt + wheel sizes the brush, and the box follows")
z = cv.zoom
we = QWheelEvent(QPointF(100, 100), QPointF(cv.mapToGlobal(QPoint(100, 100))), QPoint(), QPoint(0, 120),
                 Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
cv.wheelEvent(we)
check(cv.zoom > z, "the wheel zooms")

# views
seen = set()
for i in range(dd.view.count()):
    dd.view.setCurrentIndex(i)
    seen.add(dd._preview_arr.tobytes())
check(len(seen) == dd.view.count(), "every view looks different")
dd.view.setCurrentIndex(dd.view.findData("mask"))
check(abs(int(dd._preview_arr[80, 120, 0]) - round(dd.alpha[80, 120] * 255)) <= 1 and
      dd._preview_arr[2, 2, 0] == 0, "Black & White shows the mask")
dd._next_view()
check(dd.view.currentData() == "overlay", "F cycles the views (skipping Original)")
dd._toggle_original()
check(dd.view.currentData() == "original", "P shows the original")
dd._toggle_original()
check(dd.view.currentData() == "overlay", "and P again goes back")
dd.show_edge.setChecked(True)
check(dd.canvas.edge is not None, "Show Edge draws the edge band")
dd.show_edge.setChecked(False)
check(dd.canvas.edge is None, "and hides it")
dd.sample_all.setChecked(True)
check(dd.rgba is everything, "Sample All Layers works from every layer")
dd.sample_all.setChecked(False)
check(dd.rgba is pic, "or just this one")

# outputs
item = lambda d, k: d.out.model().item(d.out.findData(k)).isEnabled()
check(all(item(dd, k) for k, _ in SM.OUTPUTS), "every output is open for a layer")
dd.out.setCurrentIndex(dd.out.findData("layer_mask"))
dd.decon.setChecked(True)
check(dd.output() == "new_layer_mask" and not item(dd, "selection") and not item(dd, "layer_mask"),
      "Decontaminate Colours only goes to a new layer")
check(dd.decon_amount.isEnabled(), "and its Amount opens")
dd.spins["radius"].setValue(14)
dd.compute()
clean = dd.result_pixels()
check(np.abs(clean.astype(int) - pic.astype(int)).max() > 10, "the new layer's edge colours are cleaned up")
dd.decon.setChecked(False)
check(item(dd, "selection") and np.array_equal(dd.result_pixels(), pic), "without it, the layer's own pixels")
dd.spins["feather"].setValue(7)
dd.out.setCurrentIndex(dd.out.findData("new_layer"))
dd.view.setCurrentIndex(dd.view.findData("black"))
dd.accept()
dd2 = SM.SelectMaskDialog(None, pic, sel, st, everything, True)
check(dd2.spins["feather"].value() == 7 and dd2.spins["radius"].value() == 14, "the settings are remembered")
check(dd2.output() == "new_layer" and dd2.view.currentData() == "black" and dd2.size_spin.value() == 44,
      "and so are the output, view and brush size")
dd2.reject()
dd3 = SM.SelectMaskDialog(None, pic, sel, st, everything, can_layer=False)
check(dd3.output() == "selection" and not item(dd3, "new_layer") and not dd3.decon.isEnabled(),
      "on a group or adjustment layer, only a selection")
dd3.reject()
dd4 = SM.SelectMaskDialog(None, pic, None, None)
check(not dd4.alpha.any() and not dd4.sample_all.isEnabled(), "with nothing selected, it starts empty")
dd4.set_tool("brush")
dd4._paint(None, QPointF(50, 50), False)
dd4.compute()
check(dd4.alpha[50, 50] == 1, "and you can paint a selection from scratch")
dd4.reject()
st.setValue("selectmask/feather", "lots")
dd5 = SM.SelectMaskDialog(None, pic, sel, st)
check(dd5.spins["feather"].value() == 0, "a broken setting is ignored")
dd5.reject()
for k in [k for k in st.allKeys() if k.startswith("selectmask/")]:
    st.remove(k)

# ---------------------------------------------------------------- in the app
win = MainWindow()
win.resize(1200, 800)
win.show()
d = Document(W, H, "#ffffff")
win.add_document(d)
d.layer.image = ops.to_qimage(pic)
app.processEvents()
sm = [m for m in win.findChildren(QMenu) if m.title().replace("&", "") == "Select"]
acts = sm[0].actions() if sm else []
check(win.act_color_range in acts and acts[acts.index(win.act_color_range) + 1] is win.act_select_mask,
      "Select and Mask… is in the Select menu, after Color Range")
check(win.act_select_mask.shortcut().toString() == "Ctrl+Alt+R" and win.act_select_mask.isEnabled(),
      "Alt+Ctrl+R, on whenever there's a picture")


def run(work, accept=True):
    seen = {}

    def go():
        w = [x for x in QApplication.topLevelWidgets() if isinstance(x, SM.SelectMaskDialog) and x.isVisible()]
        if not w:
            QTimer.singleShot(20, go)
            return
        seen["d"] = w[0]
        work(w[0])
        w[0].accept() if accept else w[0].reject()

    QTimer.singleShot(0, go)
    win.act_select_mask.trigger()
    return seen.get("d")


circle = QPainterPath()
circle.addEllipse(QRectF(66, 26, 108, 108))
d.set_selection(circle, "Ellipse")
before = d.selection_mask().copy()


def feather_it(x):
    x.spins["feather"].setValue(8)
    x.out.setCurrentIndex(x.out.findData("selection"))


got = run(feather_it)
check(got is not None and np.array_equal(got.layer_rgba, pic), "it opens on the layer's pixels")
m = d.selection_mask()
check(m is not None and ((m > 10) & (m < 245)).sum() > 200, "OK gives a soft selection")
d.undo()
check(np.array_equal(d.selection_mask(), before), "undo gives the old selection back")
n = len(d.layers)
run(lambda x: x.spins["feather"].setValue(8), accept=False)
check(np.array_equal(d.selection_mask(), before) and len(d.layers) == n, "Cancel changes nothing")


def to_new_layer(x):
    x.spins["radius"].setValue(12)
    x.decon.setChecked(True)


run(to_new_layer)
check(len(d.layers) == n + 1 and d.layer.mask is not None and not d.has_selection(),
      "Decontaminate makes a new layer with a layer mask")
d.undo()
run(lambda x: x.out.setCurrentIndex(x.out.findData("layer_mask")))
check(d.layer.mask is not None and len(d.layers) == n, "output to the layer's own mask")
d.undo()
check(d.layer.mask is None, "undone")

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
