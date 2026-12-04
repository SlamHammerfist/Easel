"""Warp: bending a layer (or the selected pixels) with a grid of 16 points, part of Free Transform."""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EASEL_SETTINGS"] = os.path.join(tempfile.mkdtemp(), "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QTransform
from PySide6.QtWidgets import QApplication, QComboBox, QPushButton, QSpinBox

app = QApplication([])

from easel.app import MainWindow
from easel.document import Document, new_image
from easel import imageops as ops
from easel import warp

passed = failed = 0


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


# ------------------------------------------------------------------ the engine
src = QRectF(20, 10, 100, 50)
ident = warp.grid_from_transform(src)
check(np.allclose(warp.evaluate(ident, np.array(0.25), np.array(0.5)), (45, 35)), "even points: the box itself")
m = QTransform().translate(30, 5).rotate(20).scale(1.5, 0.8)
aff = warp.grid_from_transform(src, m)
p = m.map(QPointF(20 + 100 * 0.7, 10 + 50 * 0.2))
check(np.allclose(warp.evaluate(aff, np.array(0.7), np.array(0.2)), (p.x(), p.y())), "a straight transform exactly")
uv = warp.locate(aff, p.x(), p.y())
check(uv is not None and abs(uv[0] - 0.7) < 1e-6 and abs(uv[1] - 0.2) < 1e-6, "finding a point on the patch")
check(warp.locate(aff, -500, -500) is None, "a point off the patch")
moved = warp.drag_surface(ident, 0.3, 0.6, (7, -4))
check(np.allclose(warp.evaluate(moved, np.array(0.3), np.array(0.6)), (20 + 30 + 7, 10 + 30 - 4)),
      "dragging the surface moves that point with the mouse")
check(np.allclose(moved[0, 3], ident[0, 3], atol=0.5), "and far points hardly at all")
for style in warp.STYLES[1:]:
    c = warp.styled(ident, style, 50)
    check(not np.allclose(c, ident) and np.allclose(warp.styled(ident, style, 0), ident), f"style {style}")
arch = warp.styled(ident, "Arch", 50)
mid_top = warp.evaluate(arch, np.array(0.5), np.array(0.0))
check(mid_top[1] < 10 - 10, "Arch at 50% lifts the middle of the top edge by a quarter of the height")

piece = new_image(100, 50, "#ff0000")
base = new_image(200, 120)
out = ops.to_array(warp.warp_over(piece, src, ident, base))
inside = out[12:58, 22:118]
check((inside == (255, 0, 0, 255)).all(), "unbent: the same pixels")
check(out[9, 50, 3] == 0 and out[60, 50, 3] == 0 and out[30, 19, 3] == 0, "and nothing outside the box")
out = ops.to_array(warp.warp_over(piece, src, warp.styled(ident, "Arch", 50), base))
check(out[3, 70, 3] > 200 and out[50, 70, 3] == 0, "Arch moves the middle up")
check(out[55, 22, 3] > 200, "the corners stay")
big = new_image(1500, 1000, "#00ff00")
bsrc = QRectF(0, 0, 1500, 1000)
t = time.time()
warp.warp_over(big, bsrc, warp.styled(warp.grid_from_transform(bsrc), "Flag", 40), new_image(1600, 1100))
check(time.time() - t < 3.0, f"a 1.5 MP layer bends in good time ({time.time() - t:.2f}s)")
sq = QPainterPath()
sq.addRect(QRectF(20, 10, 100, 50))
wp = warp.warp_path(sq, src, warp.styled(ident, "Arch", 50))
check(wp.boundingRect().top() < 0 and abs(wp.boundingRect().bottom() - 60) < 1, "a selection outline bends too")

# ------------------------------------------------------------------ in the app
win = MainWindow()
win.resize(1300, 850)
win.show()
doc = Document(400, 300, "#ffffff")
win.add_document(doc)
app.processEvents()
v = win.view


def settle():
    for _ in range(3):
        app.processEvents()


def new_label():
    doc.add_layer("Label")
    img = doc.layer.image
    p = QPainter(img)
    p.fillRect(100, 100, 200, 80, QColor("#3b6fd4"))
    p.end()
    doc.set_layer_image(img)
    settle()


new_label()
n0 = len(doc.undo_stack)
win.act_warp.trigger()
settle()
check(v.xform is not None and v.xform["warp"] is not None, "Edit → Warp starts warping")
bar = win.opts_bar
names = {w.objectName() for w in bar.findChildren(QPushButton)} | {w.objectName() for w in bar.findChildren(QComboBox)}
check({"xform_warp", "warp_style", "warp_reset"} <= names, "the options bar: Warp, Style, Reset")
check(not any(b.objectName().startswith("xform_flip") for b in bar.findChildren(QPushButton) if b.isVisible()),
      "no Flip or 90° buttons while warping")
wb = [b for b in bar.findChildren(QPushButton) if b.objectName() == "xform_warp"][0]
check(wb.isChecked(), "Warp is down")
check(np.allclose(v.xform["warp"]["ctrl"], warp.grid_from_transform(QRectF(100, 100, 200, 80))),
      "the grid starts round the layer's pixels")
win.view.apply_transform()
settle()
check(v.xform is None and len(doc.undo_stack) == n0, "applying an unbent warp changes nothing")

# a preset, applied
before = ops.to_array(doc.layer.image)
win.act_warp.trigger()
settle()
st = [c for c in bar.findChildren(QComboBox) if c.objectName() == "warp_style"][0]
st.setCurrentText("Arch")
settle()
bend = [s for s in bar.findChildren(QSpinBox) if s.objectName() == "warp_bend"][0]
check(bend.isEnabled(), "a style's Bend can be set")
bend.setValue(60)
settle()
check(v.xform["warp"]["style"] == "Arch" and v.xform["warp"]["bend"] == 60, "Style and Bend reach the warp")
check(ops.to_array(doc.layer.image).tobytes() == before.tobytes(), "the layer waits until Apply")
key = QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier)
v.keyPressEvent(key)
settle()
after = ops.to_array(doc.layer.image)
check(v.xform is None and doc.undo_stack[-1][0] == "Warp", "Enter applies, as one undo step “Warp”")
check(after[100 - 20, 200, 3] > 200 and after[175, 200, 3] < 50, "the middle has risen")
check(after[178, 102, 3] > 200, "the corners stayed")
doc.undo()
settle()
check(ops.to_array(doc.layer.image).tobytes() == before.tobytes(), "undo")

# dragging points with the mouse


def vmouse(kind, docpt, mods=Qt.NoModifier):
    vp = v.to_view(QPointF(*docpt))
    btn = Qt.LeftButton if kind != QEvent.MouseMove else Qt.NoButton
    btns = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
    v.viewportEvent(QMouseEvent(kind, vp, v.viewport().mapToGlobal(vp.toPoint()), btn, btns, mods))
    settle()


win.act_warp.trigger()
settle()
vmouse(QEvent.MouseButtonPress, (300, 100))           # the top-right corner
vmouse(QEvent.MouseMove, (330, 80))
vmouse(QEvent.MouseButtonRelease, (330, 80))
c = v.xform["warp"]["ctrl"]
check(np.allclose(c[0, 3], (330, 80)) and np.allclose(c[0, 2], warp.grid_from_transform(QRectF(100, 100, 200, 80))[0, 2]
                                                      + (30, -20)), "dragging a corner brings its handles along")
st = [c for c in bar.findChildren(QComboBox) if c.objectName() == "warp_style"][0]
check(st.currentText() == "Custom", "and the style shows Custom")
vmouse(QEvent.MouseButtonPress, (100, 180))           # the bottom-left corner, Alt: alone
vmouse(QEvent.MouseMove, (90, 190), Qt.AltModifier)
vmouse(QEvent.MouseButtonRelease, (90, 190), Qt.AltModifier)
c = v.xform["warp"]["ctrl"]
g = warp.grid_from_transform(QRectF(100, 100, 200, 80))
check(np.allclose(c[3, 0], (90, 190)) and np.allclose(c[3, 1], g[3, 1]), "Alt moves a corner alone")
mid = v.xform["warp"]["ctrl"].copy()
pt = warp.evaluate(mid, np.array(0.5), np.array(0.5))
vmouse(QEvent.MouseButtonPress, tuple(pt))            # the picture itself, between points
vmouse(QEvent.MouseMove, (pt[0], pt[1] + 25))
vmouse(QEvent.MouseButtonRelease, (pt[0], pt[1] + 25))
q = warp.evaluate(v.xform["warp"]["ctrl"], np.array(0.5), np.array(0.5))
check(np.allclose(q, pt + (0, 25), atol=0.01), "dragging the picture pulls it along")
vmouse(QEvent.MouseButtonPress, (10, 10))             # off the patch: nothing
vmouse(QEvent.MouseMove, (40, 40))
vmouse(QEvent.MouseButtonRelease, (40, 40))
check(np.allclose(warp.evaluate(v.xform["warp"]["ctrl"], np.array(0.5), np.array(0.5)), q), "off the picture: nothing")
v.nudge_transform(5, 0)
check(np.allclose(warp.evaluate(v.xform["warp"]["ctrl"], np.array(0.5), np.array(0.5)), q + (5, 0)), "arrow keys nudge")
[b for b in bar.findChildren(QPushButton) if b.objectName() == "warp_reset"][0].click()
settle()
check(np.allclose(v.xform["warp"]["ctrl"], v.xform["warp"]["base"]), "Reset takes the bend out")

# switching back to the box
v.set_warp_style("Bulge", 50)
wb = [b for b in bar.findChildren(QPushButton) if b.objectName() == "xform_warp"][0]
wb.click()
settle()
check(v.xform["warp"] is None and win.opts_bar.findChild(QComboBox, "warp_style") is None,
      "Warp off: back to the box")
check(any(b.objectName() == "xform_flip_h" for b in win.opts_bar.findChildren(QPushButton)), "with its buttons")
r = v.xform["quad"]
check(QPointF(r[0]).toTuple() == (105.0, 100.0), "keeping the corners (after the nudge)")
v.cancel_transform()
settle()
check(ops.to_array(doc.layer.image).tobytes() == before.tobytes() and len(doc.undo_stack) == n0,
      "Esc / Cancel leaves the layer as it was")

# Ctrl+T, then Warp
win.act_transform.trigger()
settle()
wb = [b for b in win.opts_bar.findChildren(QPushButton) if b.objectName() == "xform_warp"][0]
check(not wb.isChecked(), "Free Transform shows a Warp button")
v.rotate_transform(90)
wb.click()
settle()
g = warp.grid_from_transform(v.xform["src"], v.transform_matrix())
check(v.xform["warp"] is not None and np.allclose(v.xform["warp"]["ctrl"], g), "Warp starts from the box as it is")
v.cancel_transform()

# a selection: only its pixels bend, and the selection bends with them
sel = QPainterPath()
sel.addRect(QRectF(100, 100, 100, 80))
doc.set_selection(sel)
settle()
win.act_warp.trigger()
settle()
v.set_warp_style("Arch", 50)
v.apply_transform()
settle()
a = ops.to_array(doc.layer.image)
check(a[140, 250, 3] == 255 and a[100 - 15, 150, 3] > 200, "selected pixels bend; the rest stay")
check(doc.selection.boundingRect().top() < 95, "the selection bends with them")
doc.undo()
doc.deselect()
settle()

# a mask comes along
doc.add_mask(from_selection=False)
settle()
win.act_warp.trigger()
settle()
v.set_warp_style("Arch", 50)
v.apply_transform()
settle()
mv = ops.mask_values(doc.layer.mask)
check(mv.shape == (300, 400) and mv[150, 30] == 255, "the layer's mask is bent too (and stays white elsewhere)")
doc.undo()
doc.undo()
settle()

# a text layer becomes pixels
from easel import text as textlib
win.set_tool("text")
doc.add_text_layer(dict(textlib.default_info(), text="Bend me", matrix=QTransform.fromTranslate(50, 60)))
settle()
check(doc.layer.text is not None, "(a text layer to warp)")
win.act_warp.trigger()
settle()
v.set_warp_style("Flag", 50)
v.apply_transform()
settle()
check(doc.layer.text is None and doc.undo_stack[-1][0] == "Warp", "warping text turns it into pixels")
doc.undo()
settle()
check(doc.layer.text is not None, "undo brings the text back")
win.set_tool("move")

# a path tool's Free Transform has no Warp; a group can't warp
check(not v.can_warp(), "no warp without a transform")
v.xform = {"kind": "path"}
check(not v.can_warp(), "nor for a path's Free Transform (it bends pixels)")
v.xform = None
doc.set_active(0)
win.act_deselect_layers.trigger()
settle()
check(not win.act_warp.isEnabled(), "Warp waits for a layer to be selected")

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
