"""Object Selection: finding the object inside a box or a lasso, and the tool that does it."""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EASEL_SETTINGS"] = os.path.join(tempfile.mkdtemp(), "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox

app = QApplication([])

from easel import objectselect as OS
from easel import imageops as ops
from easel.refine import blur, dilate
from easel.app import MainWindow, TOOL_KEYS
from easel.document import Document

passed = failed = 0


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


rng = np.random.default_rng(11)


def busy(H, W):
    """A busy, blotchy green background."""
    out = np.zeros((H, W, 3), np.float32)
    ws = np.zeros((H, W), np.float32)
    for c in ((90, 140, 60), (60, 100, 50), (150, 170, 90), (110, 90, 60)):
        w = blur((rng.random((H, W)) < 0.002).astype(np.float32), min(H, W) * 0.03) + 1e-4
        out += w[..., None] * np.array(c, np.float32)
        ws += w
    return out / ws[..., None]


def scene(H, W, kind):
    yy, xx = np.mgrid[0:H, 0:W]
    bg = busy(H, W)
    cy, cx = H / 2, W / 2
    rr = np.hypot(yy - cy, xx - cx) / min(H, W)
    if kind == "ball":
        obj = rr < 0.28
        shade = np.clip(1.1 - 1.6 * np.hypot((yy - cy + H * .1) / min(H, W), (xx - cx + W * .1) / min(H, W)),
                        .25, 1)
        fg = np.stack([210 * shade, 60 * shade + 20, 50 * shade + 20], -1)
    elif kind == "figure":
        head = np.hypot(yy - H * .3, xx - cx) / min(H, W) < .1
        body = (np.abs(xx - cx) < W * .16 * (0.6 + (yy - H * .4) / H)) & (yy > H * .38) & (yy < H * .92)
        obj = head | body
        fg = np.where(head[..., None], np.array([220, 180, 150], np.float32), np.array([40, 60, 160], np.float32))
        fg = fg + 0 * yy[..., None]
    elif kind == "ring":          # a hole in the middle shows the background through it
        obj = (rr < 0.3) & (rr > 0.12)
        fg = np.zeros((H, W, 3), np.float32) + (240, 225, 200)
    else:                         # runs off the bottom of the picture
        obj = (np.abs(xx - cx) < W * .15) & (yy > H * .35)
        fg = np.zeros((H, W, 3), np.float32) + (230, 200, 60)
    img = np.where(obj[..., None], fg, bg) + rng.normal(0, 5, (H, W, 3))
    rgba = np.concatenate([np.clip(img, 0, 255), np.full((H, W, 1), 255.0)], -1).astype(np.uint8)
    return rgba, obj


def box(obj, m):
    H, W = obj.shape
    ys, xs = np.nonzero(obj)
    r = np.zeros((H, W), bool)
    r[max(0, ys.min() - m):min(H, ys.max() + m + 1), max(0, xs.min() - m):min(W, xs.max() + m + 1)] = True
    return r


def iou(a, b):
    return (a & b).sum() / max(1, (a | b).sum())


# ---------------------------------------------------------------- building blocks
m = np.zeros((30, 40), bool)
m[2:10, 2:10] = True
m[20:25, 30:38] = True
m[15, 15] = True
parts = OS.label_parts(m)
check([a for a, _ in parts] == [64, 40, 1], "the parts of a mask, biggest first")
check(np.array_equal(parts[0][1] | parts[1][1] | parts[2][1], m), "and together they make the mask")
t = np.zeros((40, 40), bool)
t[5:35, 5:35] = True
t[19:21, 19:21] = False            # a pinhole
t[0, 0] = True                     # a speck
t[30:33, 37:40] = True             # a stray bit, small next to the main part
td = OS._tidy(t)
check(td[20, 20] and not td[0, 0] and not td[31, 38], "tidying fills pinholes and drops specks and stray bits")
seeds = np.zeros((20, 30), bool)
seeds[:, 0] = True
rgb = np.zeros((20, 30, 3), np.float32)
rgb[:, 15:] = 1.0                  # a hard edge half way across
cx, cy = OS.edge_costs(rgb)
g = OS.geodesic(seeds, cx, cy)
check(g[:, :15].max() < 0.01 and g[:, 15:].min() > 1.0, "reaching across costs nothing until an edge is crossed")
check(OS._colour_model(np.array([0, 0, 1]), np.ones(3)).argmax() == 0, "the colour model counts colours")

# ---------------------------------------------------------------- finding objects
for kind in ("ball", "figure", "ring", "cut"):
    img, obj = scene(300, 420, kind)
    got = OS.find_object(img, box(obj, 20)) >= 0.5
    check(iou(got, obj) > 0.97, f"finds the {kind} in a box (IoU {iou(got, obj):.3f})")
img, obj = scene(300, 420, "figure")
lasso = blur((dilate(obj.astype(np.float32), 14) > 0.5).astype(np.float32), 6) > 0.3
got = OS.find_object(img, lasso)
check(iou(got >= 0.5, obj) > 0.97, "finds it in a lasso too")
check(got.dtype == np.float32 and got.min() >= 0 and got.max() <= 1, "the answer is 0–1")
check(not (got[~lasso] > 0).any(), "nothing outside what was drawn is selected")
img, obj = scene(300, 420, "ring")
got = OS.find_object(img, box(obj, 20)) >= 0.5
check(not got[150, 210], "the hole in a ring stays unselected")
check(not OS.find_object(img, np.zeros((300, 420), bool)).any(), "nothing drawn, nothing found")
tiny = np.zeros((300, 420), bool)
tiny[10:12, 10:12] = True
check(not OS.find_object(img, tiny).any(), "a tiny box finds nothing")
flat = np.zeros((200, 200, 4), np.uint8) + 128
flat[..., 3] = 255
r = np.zeros((200, 200), bool)
r[50:150, 50:150] = True
check((OS.find_object(flat, r) >= 0.5).sum() < 100, "a plain picture has no object to find")
clear = np.zeros((200, 200, 4), np.uint8)
clear[60:140, 70:130] = (200, 50, 50, 255)             # an object on a see-through layer
got = OS.find_object(clear, r) >= 0.5
check(iou(got, clear[..., 3] > 0) > 0.95, "on a see-through layer the object is what's there")
big, bobj = scene(1500, 2000, "figure")
t0 = time.perf_counter()
got = OS.find_object(big, box(bobj, 80))
dt = time.perf_counter() - t0
check(iou(got >= 0.5, bobj) > 0.98, "a 3-megapixel picture works too")
check(dt < 3.0, f"and quickly ({dt:.2f} s)")

# ---------------------------------------------------------------- the tool
win = MainWindow()
win.resize(1300, 850)
win.show()
H, W = 300, 420
img, obj = scene(H, W, "figure")
d = Document(W, H, "#ffffff")
win.add_document(d)
d.layer.image = ops.to_qimage(img)
app.processEvents()
v = win.view
o = win.opts


def ev(kind, pt, mods=Qt.NoModifier):
    vp = v.to_view(QPointF(*pt))
    b = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    bs = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
    v.viewportEvent(QMouseEvent(kind, vp, v.viewport().mapToGlobal(vp.toPoint()), b, bs, mods))


def drag(pts, mods=Qt.NoModifier):
    ev(QEvent.MouseButtonPress, pts[0], mods)
    for p in pts[1:]:
        ev(QEvent.MouseMove, p, mods)
    ev(QEvent.MouseButtonRelease, pts[-1], mods)
    app.processEvents()


def sel():
    m = d.selection_mask()
    return np.zeros((H, W), bool) if m is None else m >= 128


check(TOOL_KEYS["W"][0] == "object_select", "W picks Object Selection first, as its group's lead tool")
win.set_tool("object_select")
check(v.tool == "object_select", "the tool can be picked")
bar = win.findChildren(QComboBox, "objectMode")
check(bar and bar[0].currentData() == "rect", "it draws a rectangle to start with")
ys, xs = np.nonzero(obj)
a, b = (xs.min() - 20, ys.min() - 20), (xs.max() + 20, min(H - 1, ys.max() + 15))
drag([a, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), b])
check(iou(sel(), obj) > 0.97, "dragging a box round the figure selects it")
check(d.history_labels()[0][-1] == "Object Selection",
      "one undo step, called Object Selection")
d.undo()
check(not d.has_selection(), "undo takes it away")

# Shift adds, Alt subtracts
head = np.hypot(*np.mgrid[0:H, 0:W] - np.array([H * .3, W / 2])[:, None, None]) / min(H, W) < .1
drag([a, b])
before = sel().sum()
drag([(W / 2 - 50, H * .3 - 45), (W / 2 + 50, H * .3 + 28)], Qt.AltModifier)
check(sel().sum() < before - head.sum() * 0.8 and not sel()[int(H * .3), int(W / 2)],
      "Alt + drag round the head takes it away")
drag([(W / 2 - 50, H * .3 - 45), (W / 2 + 50, H * .3 + 28)], Qt.ShiftModifier)
check(sel()[int(H * .3), int(W / 2)] and iou(sel(), obj) > 0.95, "Shift + drag adds it back")

# a lasso
d.deselect()
bar[0].setCurrentIndex(bar[0].findData("lasso"))
check(o.object_mode == "lasso", "Lasso can be picked")
cy0, cx0 = H * .6, W / 2
ring = [(cx0 + 150 * np.cos(t), cy0 + 150 * np.sin(t) * 0.95) for t in np.linspace(0, 2 * np.pi, 60)]
ring = [(min(W - 1, max(0, x)), min(H - 1, max(0, y))) for x, y in ring]
drag(ring)
check(iou(sel(), obj) > 0.95, f"drawing round it with the lasso selects it ({iou(sel(), obj):.3f})")
bar[0].setCurrentIndex(bar[0].findData("rect"))

# nothing found / nothing drawn
d.deselect()
hints = []
v.tool_hint.connect(hints.append)
drag([(5, 5), (6, 6)])
check(not d.has_selection() and hints, "a click without a box just says what to do")
plain = Document(200, 150, "#808080")
win.add_document(plain)
d = plain
v = win.view
v.tool_hint.connect(hints.append)
n = len(hints)
drag([(30, 30), (170, 120)])
check(not d.has_selection() and len(hints) > n, "when no object is found, it says so")

# remembered
win._save_tool_settings()
check(win.settings.value("tools/object_mode") == "rect", "the Draw setting is saved with the others")
o.object_mode = "lasso"
win._save_tool_settings()
o.object_mode = "rect"
win._load_tool_settings()
check(o.object_mode == "lasso", "and loaded again")
o.object_mode = "rect"
sm = [c for c in win.findChildren(QCheckBox) if c.text() == "Sample all layers" and c.isVisible()]
check(bool(sm), "it can sample all layers")

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
