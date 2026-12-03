"""Shape tools: Rounded Rectangle, Polygon, Star and Custom Shape (plus Shift / Alt while dragging)."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import math

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QMouseEvent
from PySide6.QtWidgets import QApplication, QComboBox, QSpinBox

from easel import imageops as ops
from easel import shapes
from easel.app import MainWindow, TOOLS, TOOL_GROUPS
from easel.document import Document

app = QApplication(sys.argv)
ERRORS = []
sys.excepthook = lambda *a: (ERRORS.append(a), sys.__excepthook__(*a))
win = MainWindow()
win.resize(1300, 850)
win.settings.setValue("auto_update", False)
win.show()
app.processEvents()
passed = 0


def check(cond, what):
    global passed
    if not cond:
        raise AssertionError(what)
    passed += 1


def mouse(v, kind, pt, mods=Qt.NoModifier):
    vp = v.to_view(QPointF(*pt))
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    e = QMouseEvent(t, vp, v.viewport().mapToGlobal(vp.toPoint()), Qt.LeftButton if kind != "move" else Qt.NoButton,
                    Qt.NoButton if kind == "release" else Qt.LeftButton, mods)
    v.viewportEvent(e)


def drag(v, a, b, steps=6, mods=Qt.NoModifier):
    mouse(v, "press", a)
    for i in range(1, steps + 1):
        mouse(v, "move", (a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps), mods)
    mouse(v, "release", b, mods)


def painted(x, y):
    return ops.to_array(doc.layer.image)[int(y), int(x), 3] > 0


def revert(n0):
    while len(doc.undo_stack) > n0:
        win._undo()


new_tools = ("round_rect", "polygon", "star", "custom")
for t in new_tools:
    check(t in TOOLS and not win.tool_actions[t].icon().isNull(), f"{t} is a tool with an icon")
check(any(set(new_tools) <= set(g) for g in TOOL_GROUPS if g), "they share the U group with the other shapes")

# ---------------------------------------------------------------- geometry
r = QRectF(0, 0, 100, 100)
pts = shapes.regular_points(r, 6)
check(len(pts) == 6 and abs(pts[0].x() - 50) < 1e-6 and abs(pts[0].y()) < 1e-6, "polygon starts at the top")
check(all(abs(math.hypot(p.x() - 50, p.y() - 50) - 50) < 1e-6 for p in pts), "polygon corners on the circle")
sp = shapes.regular_points(r, 5, star=True, inner=0.4)
check(len(sp) == 10 and abs(math.hypot(sp[1].x() - 50, sp[1].y() - 50) - 20) < 1e-6, "star inner points")
for key, _ in shapes.CUSTOM_SHAPES:
    p = shapes.shape_path("custom", QRectF(10, 20, 200, 100), custom=key)
    b = p.boundingRect()
    check(not p.isEmpty() and b.left() >= 9.5 and b.right() <= 210.5 and b.top() >= 19.5 and b.bottom() <= 120.5,
          f"custom shape {key} fills its box")
rr = shapes.shape_path("round_rect", QRectF(0, 0, 40, 20), radius=500)
check(not rr.isEmpty() and rr.contains(QPointF(20, 10)), "a huge radius is clamped to a pill")

# ---------------------------------------------------------------- drawing on the canvas
doc = Document(400, 300, None)
v = win.add_document(doc)
app.processEvents()
o = win.opts
o.set(shape_mode="fill", opacity=1.0, antialias=True)
o.set_color(QColor("#c2410c"))
n0 = len(doc.undo_stack)

win.set_tool("round_rect")
o.set(corner_radius=40)
drag(v, (50, 50), (250, 200))
check(painted(150, 125) and not painted(52, 52) and painted(150, 52), "rounded rectangle: filled, corners cut")
check(doc.undo_stack[-1][0] == "Rounded Rectangle", "history label")
revert(n0)

win.set_tool("polygon")
o.set(sides=4)
drag(v, (100, 50), (300, 250))
# a 4-sided polygon is a diamond: the box corners are empty
check(painted(200, 150) and not painted(110, 60) and painted(200, 60), "polygon with 4 sides is a diamond")
check(doc.undo_stack[-1][0] == "Polygon", "polygon label")
revert(n0)

win.set_tool("star")
o.set(star_points=5, star_inner=0.4)
drag(v, (100, 50), (300, 250))
c = (200, 150)
check(painted(*c) and painted(200, 56), "star: centre and top point filled")
# between the top two points (36 deg from the top), past the inner radius, is empty
ang = math.radians(-90 + 36)
check(not painted(200 + math.cos(ang) * 80, 150 + math.sin(ang) * 80), "star: notches between points are empty")
revert(n0)

win.set_tool("custom")
o.set(custom_shape="heart")
drag(v, (100, 50), (300, 250))
check(painted(200, 150) and not painted(200, 56) and painted(150, 70), "heart: lobes filled, dip empty")
check(doc.undo_stack[-1][0] == "Custom Shape", "custom shape label")
revert(n0)
o.set(custom_shape="check")
drag(v, (100, 50), (300, 250))
check(not painted(110, 60) and painted(200, 150), "check mark drawn")
revert(n0)

# Shift keeps it even, Alt draws from the centre
win.set_tool("polygon")
o.set(sides=6)
drag(v, (100, 100), (300, 160), mods=Qt.ShiftModifier)
a = ops.to_array(doc.layer.image)[..., 3] > 0
ys, xs = np.nonzero(a)
check(abs((ys.max() - ys.min()) - 200) <= 3, f"Shift makes a 200-tall even hexagon ({ys.max() - ys.min()})")
revert(n0)
drag(v, (200, 150), (260, 190), mods=Qt.AltModifier)
a = ops.to_array(doc.layer.image)[..., 3] > 0
ys, xs = np.nonzero(a)
check(abs((ys.min() + ys.max()) / 2 - 150) <= 2 and abs((xs.min() + xs.max()) / 2 - 200) <= 2,
      "Alt draws from the centre")
revert(n0)

# outline mode draws only the edge
o.set(shape_mode="stroke", line_width=4)
win.set_tool("star")
drag(v, (100, 50), (300, 250))
check(not painted(200, 150), "outline mode leaves the inside empty")
revert(n0)

# ---------------------------------------------------------------- options bar and settings
def bar_spins():
    app.processEvents()
    app.processEvents()
    return [s.prefix() + s.suffix() for s in win.opts_bar.findChildren(QSpinBox)]


win.set_tool("round_rect")
check(any(s.maximum() == 1000 for s in win.opts_bar.findChildren(QSpinBox)), "radius setting")
win.set_tool("custom")
app.processEvents()
app.processEvents()
combos = [c for c in win.opts_bar.findChildren(QComboBox) if c.findData("heart") >= 0]
check(len(combos) == 1 and combos[0].count() == len(shapes.CUSTOM_SHAPES), "custom shape menu lists the set")
combos[0].setCurrentIndex(combos[0].findData("cloud"))
check(o.custom_shape == "cloud", "choosing from the menu sets the shape")
win.set_tool("star")
app.processEvents()
app.processEvents()
check(any(s.suffix() == "%" and s.minimum() == 5 for s in win.opts_bar.findChildren(QSpinBox)), "star indent")
o.set(sides=9, star_points=7, corner_radius=12)
win._save_tool_settings()
win2_vals = {k: win.settings.value("tools/" + k) for k in ("sides", "star_points", "corner_radius", "custom_shape")}
check(str(win2_vals["sides"]) == "9" and str(win2_vals["star_points"]) == "7" and win2_vals["custom_shape"] == "cloud",
      "shape settings are saved")

v.viewport().repaint()
check(not ERRORS, ERRORS)
doc.mark_saved()
win.close()
print(f"OK {passed} checks")
