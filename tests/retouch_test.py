"""Retouch brushes: Blur, Sharpen, Smudge, Dodge, Burn and Sponge, with selections, locks and undo."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPainterPath
from PySide6.QtWidgets import QApplication, QComboBox

from easel import imageops as ops
from easel.app import MainWindow, TOOLS
from easel.document import Document
from easel.retouch import RETOUCH_TOOLS, RetouchStroke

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


def drag(v, a, b, steps=12, mods=Qt.NoModifier):
    mouse(v, "press", a, mods)
    for i in range(1, steps + 1):
        mouse(v, "move", (a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps), mods)
    mouse(v, "release", b, mods)


def scrub(tool, a=(60, 100), b=(260, 100), passes=3, mods=Qt.NoModifier):
    win.set_tool(tool)
    for _ in range(passes):
        drag(v, a, b, mods=mods)
    app.processEvents()


def revert(n0):
    while len(doc.undo_stack) > n0:
        win._undo()


def arr():
    return ops.to_array(doc.layer.image).astype(np.int32)


def make_doc():
    """Left half dark red, right half light blue, with a hard vertical edge at x=160."""
    d = Document(320, 200, "#ffffff")
    img = d.layers[0].image
    p = QPainter(img)
    p.fillRect(0, 0, 160, 200, QColor(120, 30, 30))
    p.fillRect(160, 0, 160, 200, QColor(140, 180, 230))
    p.end()
    return d


# every tool is registered with an icon, a group and a shortcut letter
for t in RETOUCH_TOOLS:
    check(t in TOOLS and t in win.tool_actions, f"{t} is a tool")
    check(not win.tool_actions[t].icon().isNull(), f"{t} has an icon")

doc = make_doc()
v = win.add_document(doc)
app.processEvents()
win.opts.set(size=40, hardness=0.5, strength=1.0)
before = arr()
n0 = len(doc.undo_stack)

# Blur softens the hard edge
scrub("blur", (160, 40), (160, 160))
a = arr()
row = a[100, 150:171, 0]
steps_before = np.count_nonzero(np.diff(before[100, 150:171, 0]))
steps_after = np.count_nonzero(np.diff(row))
check(steps_before == 1 and steps_after > 4, f"blur turns the edge into a ramp ({steps_before} -> {steps_after})")
check(np.array_equal(a[100, :100], before[100, :100]), "blur leaves pixels away from the brush alone")
check(len(doc.undo_stack) == n0 + 3 and doc.undo_stack[-1][0] == "Blur", "each stroke is a Blur history step")
revert(n0)
check(np.array_equal(arr(), before), "undo restores the blur")

# Sharpen increases contrast across a soft edge
win.opts.set(size=40)
scrub("blur", (160, 40), (160, 160), passes=4)
soft = arr()
scrub("sharpen", (160, 40), (160, 160), passes=4)
sharp = arr()
def spread(x):
    return np.abs(np.diff(x[100, 140:181, 2])).max()
check(spread(sharp) > spread(soft), f"sharpen steepens the edge ({spread(soft)} -> {spread(sharp)})")
revert(n0)
check(np.array_equal(arr(), before), "undo restores sharpen and blur")

# Smudge drags red into the blue side
scrub("smudge", (120, 100), (220, 100), passes=1)
a = arr()
check(a[100, 200, 2] < before[100, 200, 2] - 15, f"smudge pushes the red side rightwards (blue {before[100,200,2]} -> {a[100,200,2]})")
check(np.array_equal(a[20, :], before[20, :]), "smudge stays under the brush")
revert(n0)

# Dodge lightens, Burn darkens, Alt swaps them
lum = lambda x: x[..., :3].mean()
scrub("dodge", (40, 100), (120, 100))
check(lum(arr()[95:105, 60:100]) > lum(before[95:105, 60:100]) + 10, "dodge lightens")
revert(n0)
scrub("burn", (200, 100), (300, 100))
check(lum(arr()[95:105, 220:280]) < lum(before[95:105, 220:280]) - 10, "burn darkens")
revert(n0)
scrub("dodge", (200, 100), (300, 100), mods=Qt.AltModifier)
check(lum(arr()[95:105, 220:280]) < lum(before[95:105, 220:280]) - 10, "Alt+dodge burns")
revert(n0)

# Sponge desaturates (and saturates)
sat = lambda x: (x[..., :3].max(-1) - x[..., :3].min(-1)).mean()
win.opts.set(sponge="desaturate")
scrub("sponge", (200, 100), (300, 100))
check(sat(arr()[95:105, 220:280]) < sat(before[95:105, 220:280]) - 15, "sponge desaturates")
revert(n0)
win.opts.set(sponge="saturate")
scrub("sponge", (200, 100), (300, 100))
check(sat(arr()[95:105, 220:280]) > sat(before[95:105, 220:280]) + 10, "sponge saturates")
revert(n0)
check(np.array_equal(arr(), before), "everything undone")

# a selection limits the effect
p = QPainterPath()
p.addRect(QRectF(0, 0, 320, 100))
doc.set_selection(p, "Select")
scrub("burn", (40, 100), (300, 100))
a = arr()
check(lum(a[85:95, 60:280]) < lum(before[85:95, 60:280]) - 5, "burn works inside the selection")
check(np.array_equal(a[101:, :], before[101:, :]), "nothing changes outside the selection")
revert(n0)
doc.set_selection(None, "Deselect")

# lock transparent pixels keeps alpha; transparent areas stay empty
doc.add_layer()
img = doc.layer.image.copy()
p = QPainter(img)
p.fillRect(100, 60, 120, 80, QColor(200, 60, 60))
p.end()
doc.checkpoint("Paint")
doc.set_layer_image(img)
doc.layer.locked = True
a0 = arr()
n1 = len(doc.undo_stack)
scrub("smudge", (80, 100), (240, 100), passes=2)
a = arr()
check(np.array_equal(a[..., 3], a0[..., 3]), "locked layer keeps its transparency")
check(not np.array_equal(a, a0), "locked smudge still moves colour inside the paint")
revert(n1)
doc.layer.locked = False
scrub("smudge", (160, 100), (250, 100), passes=1)
check(arr()[100, 235, 3] > 0, "unlocked smudge spreads paint into empty pixels")
revert(n1)

# the strength key 1-0 sets strength for retouch tools, not opacity
win.set_tool("dodge")
op = win.opts.opacity
win._set_opacity(0.3)
check(abs(win.opts.strength - 0.3) < 1e-6 and win.opts.opacity == op, "number keys set strength")
app.processEvents()
combos = [c for c in win.opts_bar.findChildren(QComboBox) if c.findData("midtones") >= 0]
check(len(combos) == 1, "dodge bar has a Range menu")
win.set_tool("sponge")
app.processEvents(); app.processEvents()
check(any(c.findData("saturate") >= 0 for c in win.opts_bar.findChildren(QComboBox)), "sponge bar has a Mode menu")

# shortcut letters cycle the groups
win.set_tool("move")
g = ["blur", "sharpen", "smudge"]
win._tool_key(g, False)
check(win.tool == "smudge", f"R picks the group's last-used tool ({win.tool})")
win._tool_key(g, True)
check(win.tool == "blur", "Shift+R cycles round to blur")
win._tool_key(["dodge", "burn", "sponge"], True)
check(win.tool in ("dodge", "burn", "sponge"), "O picks the toning group")

# engine edge cases: dabs off the image, tiny brushes
rs = RetouchStroke("blur", doc.layer.image, 1, 1.0, 1.0)
check(rs.dab(-50, -50) is None, "a dab fully outside does nothing")
check(rs.dab(0, 0) is not None, "a dab at the corner works")

v.viewport().repaint()
check(not ERRORS, ERRORS)
doc.mark_saved()
win.close()
print(f"OK {passed} checks")
