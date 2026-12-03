"""Spot Healing Brush, Magic Eraser and Background Eraser."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPainterPath
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox

from easel import imageops as ops
from easel.app import MainWindow, TOOLS
from easel.document import Document
from easel.heal import push_pull, spot_heal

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


def click(v, pt, mods=Qt.NoModifier):
    mouse(v, "press", pt, mods)
    mouse(v, "release", pt, mods)


def arr():
    return ops.to_array(doc.layer.image).astype(np.int32)


def set_layer(a):
    doc.checkpoint("Setup")
    doc.set_layer_image(ops.to_qimage(a.astype(np.uint8)))


def revert(n0):
    while len(doc.undo_stack) > n0:
        win._undo()


for t in ("heal", "bg_eraser", "magic_eraser"):
    check(t in TOOLS and not win.tool_actions[t].icon().isNull(), f"{t} is a tool with an icon")

# ---------------------------------------------------------------- push-pull fills smoothly
v0 = np.zeros((40, 40, 1), np.float32)
known = np.zeros((40, 40), bool)
known[:, 0] = True
known[:, -1] = True
v0[:, -1] = 100
f = push_pull(v0, known)
check(np.all(np.diff(f[20, :, 0]) >= -1) and 30 < f[20, 20, 0] < 70, "push-pull fills a ramp between known edges")

# ---------------------------------------------------------------- spot healing
rng = np.random.default_rng(3)
h, w = 240, 360
yy, xx = np.mgrid[0:h, 0:w]
clean = np.zeros((h, w, 4), np.uint8)
g = (70 + 140 * xx / w)[..., None] + rng.normal(0, 10, (h, w, 1))
clean[..., :3] = np.clip(g * np.array([1.0, 0.85, 0.7]), 0, 255)
clean[..., 3] = 255
spotted = clean.copy()
spot = (yy - 120) ** 2 + (xx - 180) ** 2 < 14 ** 2
spotted[spot, :3] = (10, 10, 10)

doc = Document(w, h, "#ffffff")
v = win.add_document(doc)
app.processEvents()
set_layer(spotted)
n0 = len(doc.undo_stack)
win.set_tool("heal")
win.opts.set(size=40, hardness=0.6)
drag(v, (175, 120), (185, 120), steps=4)
app.processEvents()
out = arr()
err = np.abs(out[spot, :3] - clean[spot, :3].astype(int)).mean()
check(err < 25, f"spot healing removes the spot (error {err:.1f})")
check(out[spot, :3].std() > 4, "healed area keeps some texture")
far = ((yy - 120) ** 2 + (xx - 180) ** 2) > 40 ** 2
check(np.array_equal(out[far], spotted[far].astype(int)), "pixels away from the stroke are untouched")
check(doc.undo_stack[-1][0] == "Spot Healing Brush" and len(doc.undo_stack) == n0 + 1, "one undo step")
revert(n0)
check(np.array_equal(arr(), spotted.astype(int)), "undo brings the spot back")
check(v.override is None, "no preview left behind")

# a selection limits healing
p = QPainterPath()
p.addRect(QRectF(0, 0, 180, 240))
doc.set_selection(p, "Select")
drag(v, (175, 120), (185, 120), steps=4)
out = arr()
check(np.array_equal(out[:, 181:], spotted[:, 181:].astype(int)), "healing stays inside the selection")
inside = spot & (xx < 178)
check(np.abs(out[inside, :3] - clean[inside, :3].astype(int)).mean() < 30, "healed inside the selection")
revert(n0)
doc.set_selection(None, "Deselect")

# the engine directly: nothing to heal, edges of the image, tiny image
check(spot_heal(spotted, np.zeros((h, w), np.float32)) is spotted, "empty mask does nothing")
m = np.zeros((h, w), np.float32)
m[:20, :20] = 1
check(spot_heal(spotted, m).shape == spotted.shape, "healing at the image corner works")
tiny = np.full((6, 6, 4), 200, np.uint8)
tiny[2:4, 2:4, :3] = 0
mt = np.zeros((6, 6), np.float32)
mt[2:4, 2:4] = 1
o = spot_heal(tiny, mt)
check(o[2:4, 2:4, :3].min() > 150, "a tiny image falls back to a smooth fill")

# ---------------------------------------------------------------- magic eraser
img = np.zeros((h, w, 4), np.uint8)
img[...] = (255, 255, 255, 255)
img[60:180, 100:260] = (200, 40, 40, 255)        # red box on white
set_layer(img)
n0 = len(doc.undo_stack)
win.set_tool("magic_eraser")
win.opts.set(tolerance=32, contiguous=True, opacity=1.0, antialias=True)
click(v, (10, 10))
a = arr()
check(a[10, 10, 3] == 0 and a[230, 350, 3] == 0, "magic eraser clears the white background")
check(a[120, 180, 3] == 255, "the red box stays")
check(doc.undo_stack[-1][0] == "Magic Eraser", "Magic Eraser history step")
revert(n0)
win.opts.set(contiguous=False)
click(v, (180, 120))
a = arr()
check(a[120, 180, 3] == 0 and a[10, 10, 3] == 255, "erases the clicked colour only")
revert(n0)
win.opts.set(contiguous=True)
# locked layer: paints the background colour instead of making holes
doc.layer.locked = True
win.opts.set_color(QColor("#00ff00"), secondary=True)
click(v, (10, 10))
a = arr()
check(a[10, 10, 3] == 255 and tuple(a[10, 10, :3]) == (0, 255, 0), "locked layer gets the background colour")
revert(n0)
doc.layer.locked = False

# ---------------------------------------------------------------- background eraser
img = np.zeros((h, w, 4), np.uint8)
img[...] = (40, 90, 200, 255)                      # blue sky
img[:, 180:] = (230, 200, 60, 255)                 # yellow subject on the right
set_layer(img)
n0 = len(doc.undo_stack)
win.set_tool("bg_eraser")
win.opts.set(size=60, hardness=0.9, bg_tolerance=40, bg_sampling="once", bg_limits="contiguous", protect_fg=False)
drag(v, (150, 120), (200, 120), steps=20)          # starts on blue, wanders over the edge
a = arr()
check(a[120, 165, 3] < 30, "background eraser erases the sampled blue")
check(a[120, 195, 3] == 255, "it keeps the yellow even under the brush (sampling once)")
check(doc.undo_stack[-1][0] == "Background Eraser", "Background Eraser history step")
# a second stroke that starts on the hole the first one made samples nothing, so it can't eat the yellow
drag(v, (165, 120), (205, 120), steps=20)
check(arr()[120, 195, 3] == 255, "sampling once from an erased spot erases nothing")
revert(n0)
win.opts.set(bg_sampling="continuous")
drag(v, (150, 120), (200, 120), steps=20)
check(arr()[120, 195, 3] < 255, "continuous sampling erases what is under the centre as it moves")
revert(n0)
# protect foreground colour
win.opts.set(bg_sampling="continuous", protect_fg=True)
win.opts.set_color(QColor(230, 200, 60))
drag(v, (150, 120), (200, 120), steps=20)
check(arr()[120, 195, 3] == 255, "protected foreground colour is never erased")
revert(n0)
win.opts.set(protect_fg=False)
# contiguous vs discontiguous: a blue island inside yellow
img2 = img.copy()
img2[110:130, 200:210] = (40, 90, 200, 255)
set_layer(img2)
n0 = len(doc.undo_stack)
win.opts.set(size=80, bg_sampling="once", bg_limits="contiguous")
click(v, (172, 120))
check(arr()[120, 205, 3] == 255, "contiguous leaves a separate blue patch alone")
revert(n0)
win.opts.set(bg_limits="discontiguous")
click(v, (172, 120))
check(arr()[120, 205, 3] < 30, "discontiguous erases it too")
revert(n0)

# ---------------------------------------------------------------- options bars and shortcuts
win.set_tool("bg_eraser")
app.processEvents()
app.processEvents()
datas = {c.itemData(i) for c in win.opts_bar.findChildren(QComboBox) for i in range(c.count())}
check({"continuous", "once", "contiguous", "discontiguous"} <= datas, "background eraser bar has its menus")
check(any(c.text() == "Protect foreground colour" for c in win.opts_bar.findChildren(QCheckBox)), "protect box")
win.set_tool("magic_eraser")
app.processEvents()
app.processEvents()
check(any(c.text() == "Contiguous" for c in win.opts_bar.findChildren(QCheckBox)), "magic eraser bar")
win.set_tool("move")
win._tool_key(["heal"], False)
check(win.tool == "heal", "J picks spot healing")
win.set_tool("eraser")
win._tool_key(["eraser", "bg_eraser", "magic_eraser"], True)
check(win.tool == "bg_eraser", "Shift+E cycles to the background eraser")

v.viewport().repaint()
check(not ERRORS, ERRORS)
for i in range(win.tabs.count()):
    win.tabs.widget(i).doc.mark_saved()
win.close()
print(f"OK {passed} checks")
