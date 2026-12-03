"""Free Transform for paths: Ctrl+T with a path tool scales, rotates, skews, flips and moves the whole path or
just its selected points (handles too), with undo, cancel and the options bar; and the new Flip / Rotate 90°
buttons, which also work on pixels."""
import math
import os
import sys
import tempfile

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton

app = QApplication([])

from easel import imageops as ops
from easel import paths as pathlib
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


def close(a, b, tol=0.01):
    return abs(a - b) <= tol


def mouse(kind, pt, mods=Qt.NoModifier):
    vp = v.to_view(QPointF(*pt))
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    e = QMouseEvent(t, vp, v.viewport().mapToGlobal(vp.toPoint()), Qt.LeftButton if kind != "move" else Qt.NoButton,
                    Qt.NoButton if kind == "release" else Qt.LeftButton, mods)
    v.viewportEvent(e)


def drag(a, b, mods=Qt.NoModifier, steps=5):
    mouse("press", a, mods)
    for i in range(1, steps + 1):
        mouse("move", (a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps), mods)
    mouse("release", b, mods)


def key(k):
    v.keyPressEvent(QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier))


def anchors(path=None):
    path = path or doc.vpath
    return [(round(n[0], 3), round(n[1], 3)) for s in path["subs"] for n in s["nodes"]]


def bar_label():
    return [w.text() for w in win.opts_bar.findChildren(QLabel) if w.objectName() == "toolName"][0]


win = MainWindow()
win.resize(1300, 900)
win.show()
doc = Document(400, 300, "#ffffff")
win.add_document(doc)
app.processEvents()
v = win.view
v.prefs.snap = False

# a square 100..200 x 100..200, and a curve
sq = pathlib.new_path("Square")
sq["subs"] = [{"nodes": [pathlib.node(100, 100), pathlib.node(200, 100), pathlib.node(200, 200),
                         pathlib.node(100, 200)], "closed": True}]
doc.add_path(sq)
pixels0 = ops.to_array(doc.layer.image)

# ------------------------------------------------------------------ which Free Transform Ctrl+T does
win.set_tool("brush")
check(win.act_transform.text().replace("&", "") == "Free Transform", "with the Brush, Ctrl+T is Free Transform")
win.set_tool("path_select")
check(win.act_transform.text().replace("&", "") == "Free Transform Path", "with a path tool: Free Transform Path")
check(v.transforming_path(), "the view agrees")

# ------------------------------------------------------------------ whole path: scale from a corner
win.act_transform.trigger()
x = v.xform
check(x is not None and x["kind"] == "path" and not x["points"], "Ctrl+T starts transforming the whole path")
check(x["src"] == QRectF(100, 100, 100, 100), "the box fits the path")
check(bar_label() == "Transform Path", "the options bar says Transform Path")
check(not any(c.text() == "Smooth" for c in win.opts_bar.findChildren(QCheckBox)), "no Smooth option for a path")
check(all(win.opts_bar.findChild(QPushButton, "xform_" + k) for k in ("flip_h", "flip_v", "rot_ccw", "rot_cw")),
      "Flip and Rotate 90° buttons")
drag((200, 200), (300, 250))
check(anchors(v.xform["preview"]) == [(100, 100), (300, 100), (300, 250), (100, 250)],
      "dragging the bottom-right handle stretches the preview")
check(anchors() == [(100, 100), (200, 100), (200, 200), (100, 200)], "the path itself waits for Apply")
key(Qt.Key_Return)
check(v.xform is None and anchors() == [(100, 100), (300, 100), (300, 250), (100, 250)], "Enter applies")
check(doc.undo_stack[-1][0] == "Transform Path", "one undo step, “Transform Path”")
check(np.array_equal(ops.to_array(doc.layer.image), pixels0), "the layer's pixels are untouched")
check(doc.vpath["name"] == "Square", "the path keeps its name")
doc.undo()
check(anchors() == [(100, 100), (200, 100), (200, 200), (100, 200)], "undo puts it back")

# ------------------------------------------------------------------ rotate, move, Esc
win.act_transform.trigger()
drag((150, 150), (170, 140))
check(anchors(v.xform["preview"])[0] == (120, 90), "dragging inside moves")
key(Qt.Key_Escape)
check(v.xform is None and anchors()[0] == (100, 100), "Esc cancels")
n_undo = len(doc.undo_stack)
win.act_transform.trigger()
v.rotate_transform(90)
v.apply_transform()
check(anchors() == [(200, 100), (200, 200), (100, 200), (100, 100)], "Rotate 90° clockwise turns about the centre")
doc.undo()
win.act_transform.trigger()
drag((150, 60), (250, 160), Qt.ShiftModifier)    # outside the box: rotate, Shift in 15° steps
pre = v.xform["preview"]
a = pre["subs"][0]["nodes"][0]
ang = math.degrees(math.atan2(a[1] - 150, a[0] - 150))
check(close(math.hypot(a[0] - 150, a[1] - 150), math.hypot(50, 50), 0.05)
      and (close(ang % 15, 0, 0.05) or close(ang % 15, 15, 0.05))
      and not close(ang, -135, 0.05), "dragging outside rotates, in 15° steps with Shift")
v.cancel_transform()
check(len(doc.undo_stack) == n_undo, "cancelling leaves no undo step")

# ------------------------------------------------------------------ flip
win.act_transform.trigger()
win.opts_bar.findChild(QPushButton, "xform_flip_h").click()
check(anchors(v.xform["preview"]) == [(200, 100), (100, 100), (100, 200), (200, 200)], "Flip H mirrors it")
win.opts_bar.findChild(QPushButton, "xform_flip_v").click()
check(anchors(v.xform["preview"]) == [(200, 200), (100, 200), (100, 100), (200, 100)], "then Flip V")
v.cancel_transform()

# ------------------------------------------------------------------ handles go with their points
curve = pathlib.new_path("Curve")
c0 = pathlib.node(100, 150)
c1 = pathlib.node(200, 150)
pathlib.set_out(c0, QPointF(130, 100))
pathlib.set_out(c1, QPointF(230, 200))
curve["subs"] = [{"nodes": [c0, c1], "closed": False}]
doc.add_path(curve)
v.path_sel = set()
win.act_transform.trigger()
src = v.xform["src"]
check(105 < src.top() < 125 and close(src.bottom(), 150, 0.5), "the box fits the curve, not its handles")
cy = src.center().y()
v.flip_transform(False)
v.apply_transform()
n0 = doc.vpath["subs"][0]["nodes"][0]
check(close(n0[1], 2 * cy - 150) and close(pathlib.h_out(n0).y(), 2 * cy - 100)
      and close(pathlib.h_in(n0).y(), 2 * cy - 200), "flipping turns the handles over too")

# ------------------------------------------------------------------ selected points only
doc.set_active_path(0)
win.set_tool("direct_select")
v.path_sel = {(0, 1), (0, 2)}
win.act_transform.trigger()
x = v.xform
check(x["points"] and x["src"] == QRectF(200, 100, 0, 100).adjusted(-0.5, 0, 0.5, 0),
      "with points selected, only they are in the box (a line gets a little width)")
check(bar_label() == "Transform Points", "the options bar says Transform Points")
v.nudge_transform(40, 0)
v.apply_transform()
check(anchors() == [(100, 100), (240, 100), (240, 200), (100, 200)], "only the selected points moved")
check(doc.undo_stack[-1][0] == "Transform Points", "undo step “Transform Points”")
doc.undo()

# ------------------------------------------------------------------ a straight line
line = pathlib.new_path("Line")
line["subs"] = [{"nodes": [pathlib.node(50, 250), pathlib.node(150, 250)], "closed": False}]
doc.add_path(line)
v.path_sel = set()
win.act_transform.trigger()
check(v.xform["src"].height() > 0, "a flat line still gets a box")
v.rotate_transform(90)
v.apply_transform()
check(anchors() == [(100, 200), (100, 300)], "and can be turned upright")

# ------------------------------------------------------------------ things that end it
win.act_transform.trigger()
v.nudge_transform(5, 5)
win.set_tool("pen")
check(v.xform is None and anchors() == [(105, 205), (105, 305)], "switching tools applies it")
win.set_tool("path_select")
win.act_transform.trigger()
v.nudge_transform(5, 5)
doc.set_active_path(0)
check(v.xform is None and anchors()[0] == (100, 100), "choosing another path cancels it")
doc.set_active_path(2)
win.act_transform.trigger()
v.nudge_transform(5, 5)
win._undo()
check(v.xform is None and anchors() == [(105, 205), (105, 305)], "Ctrl+Z while transforming cancels it")

# ------------------------------------------------------------------ on a group, paths still transform
doc.set_active_path(0)
doc.new_group()
check(doc.layer.is_group, "a group is the current layer")
win.act_transform.trigger()
check(v.xform is not None and v.xform["kind"] == "path", "a path can be transformed with a group chosen")
v.cancel_transform()
win.set_tool("brush")
check(not win.act_transform.isEnabled(), "but Free Transform of pixels isn't offered for a group")
doc.undo()

# ------------------------------------------------------------------ no path: Ctrl+T is the pixels again
doc.set_active_path(None)
win.set_tool("path_select")
check(not v.transforming_path() and win.act_transform.text().replace("&", "") == "Free Transform",
      "with no path chosen, Ctrl+T transforms the layer")

# ------------------------------------------------------------------ Flip / Rotate 90° on pixels
win.set_tool("move")
doc.add_layer()
img = doc.layer.image
from PySide6.QtGui import QPainter
p = QPainter(img)
p.fillRect(50, 50, 40, 20, QColor("red"))
p.end()
doc.set_layer_image(img)
win.act_transform.trigger()
check(bar_label() == "Free Transform" and any(c.text() == "Smooth" for c in win.opts_bar.findChildren(QCheckBox)),
      "pixels: Free Transform, with Smooth")
win.opts_bar.findChild(QPushButton, "xform_rot_cw").click()
v.apply_transform()
a = ops.to_array(doc.layer.image)[..., 3] > 0
ys, xs = np.nonzero(a)
check(xs.max() - xs.min() + 1 == 20 and ys.max() - ys.min() + 1 == 40, "Rotate 90° turns the pixels upright")
p = QPainter(img := doc.layer.image)
p.fillRect(xs.min(), ys.min(), 5, 5, QColor("blue"))      # a mark in the top-left corner
p.end()
doc.set_layer_image(img)
win.act_transform.trigger()
win.opts_bar.findChild(QPushButton, "xform_flip_h").click()
v.apply_transform()
arr = ops.to_array(doc.layer.image)
blue = np.nonzero((arr[..., 2] > 200) & (arr[..., 0] < 50) & (arr[..., 3] > 0))
check(blue[1].min() >= xs.max() - 5 and blue[0].min() == ys.min(), "Flip H moves the mark to the right-hand side")
check(int((arr[..., 3] > 0).sum()) == int(a.sum()), "and keeps every pixel")

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
