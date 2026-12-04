"""Filter > Liquify: the warp engine (Forward Warp, Reconstruct, Twirl, Pucker, Bloat, undo, Restore All), the
Liquify window (tools, settings, pen pressure, mouse strokes) and applying it to the layer with undo and the
selection."""
import math
import os
import sys
import tempfile
import time

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QPointF, QRectF, QSettings, Qt, QTimer
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPainterPath
from PySide6.QtWidgets import QApplication, QDialog

app = QApplication([])

from easel import imageops as ops
from easel import liquifydlg
from easel.app import MainWindow
from easel.document import Document
from easel.liquify import Liquify, bilinear, falloff

passed = failed = 0


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


def picture(w=200, h=150):
    """Stripes, so any movement shows."""
    a = np.zeros((h, w, 4), np.uint8)
    a[..., 3] = 255
    a[:, :, 0] = (np.arange(w) * 255 // (w - 1))[None, :]
    a[::10, :, 1] = 255
    a[:, ::10, 2] = 255
    return a


def centroid(mask):
    ys, xs = np.nonzero(mask)
    return xs.mean(), ys.mean()


# ------------------------------------------------------------------ helpers
img = np.arange(12, dtype=np.float32).reshape(3, 4, 1)
check(bilinear(img, np.array([1.5]), np.array([1.0]))[0, 0] == 5.5, "bilinear sampling")
check(bilinear(img, np.array([-5.0]), np.array([9.0]))[0, 0] == 8, "sampling outside clamps to the edge")
t = np.linspace(0, 1, 11)
for dens in (0.0, 0.5, 1.0):
    f = falloff(t, dens)
    check(f[0] == 1 and abs(f[-1]) < 1e-6 and np.all(np.diff(f) <= 1e-6), f"falloff {dens}: 1 to 0, never rising")
check(falloff(np.array([0.5]), 1.0)[0] > falloff(np.array([0.5]), 0.0)[0], "higher density stays strong further out")

# ------------------------------------------------------------------ the engine
a = picture()
L = Liquify(a)
check(np.array_equal(L.result(), a) and not L.changed() and not L.can_undo(), "starts as the picture, unchanged")

# Forward Warp moves a dot along with the brush
dot = np.zeros((100, 100, 4), np.uint8)
dot[45:55, 30:40] = (255, 0, 0, 255)
L = Liquify(dot)
L.begin_stroke()
box = L.stroke_to("warp", (34.5, 49.5), (54.5, 49.5), 30, 0.5, 1.0)
L.end_stroke()
cx, cy = centroid(L.result()[..., 3] > 128)
check(cx > 45 and abs(cy - 49.5) < 1.5, f"Forward Warp pushes the dot right ({cx:.1f}, {cy:.1f})")
check(box is not None and box[0] <= 15 and box[2] >= 84, "the changed area covers the stroke and brush")
far = L.result()[:, 90:]
check(np.array_equal(far, dot[:, 90:]), "outside the brush, nothing changes")
check(L.can_undo() and L.changed(), "the stroke can be undone")
L.undo()
check(np.array_equal(L.result(), dot) and not L.changed(), "undo puts it back exactly")
L.begin_stroke()
check(L.stroke_to("warp", (50, 50), (50, 50), 20) is None, "Forward Warp held still does nothing")
L.end_stroke()
check(not L.can_undo(), "and leaves no undo step")

# Pucker draws in, Bloat pushes out
ring = np.zeros((120, 120, 4), np.uint8)
yy, xx = np.mgrid[0:120, 0:120]
rr = np.hypot(xx - 60, yy - 60)
ring[(rr > 20) & (rr < 24)] = (0, 0, 0, 255)


def mean_radius(arr):
    ys, xs = np.nonzero(arr[..., 3] > 128)
    return np.hypot(xs - 60, ys - 60).mean()


r0 = mean_radius(ring)
for tool, sign in (("pucker", -1), ("bloat", 1)):
    L = Liquify(ring)
    L.begin_stroke()
    for _ in range(15):
        L.dab(tool, 60, 60, 50, 0.5, 1.0)
    L.end_stroke()
    r1 = mean_radius(L.result())
    check((r1 - r0) * sign > 2, f"{tool} moves the ring {'out' if sign > 0 else 'in'} ({r0:.1f} → {r1:.1f})")
    L2 = Liquify(ring)
    for _ in range(15):
        L2.dab(tool, 60, 60, 50, 0.5, 1.0, reverse=True)
    check((mean_radius(L2.result()) - r0) * sign < -2, f"{tool} with Alt does the opposite")

# Twirl turns, clockwise by default, anticlockwise with Alt
bar = np.zeros((120, 120, 4), np.uint8)
bar[58:62, 65:85] = (0, 0, 0, 255)          # to the right of the centre


def bar_angle(arr):
    ys, xs = np.nonzero(arr[..., 3] > 128)
    return math.degrees(math.atan2(ys.mean() - 60, xs.mean() - 60))


angles = {}
for rev in (False, True):
    L = Liquify(bar)
    for _ in range(10):
        L.dab("twirl", 60, 60, 50, 0.5, 1.0, reverse=rev)
    angles[rev] = bar_angle(L.result())
check(angles[False] > 5 and angles[True] < -5,
      f"Twirl turns clockwise on screen, Alt anticlockwise ({angles[False]:.0f}°, {angles[True]:.0f}°)")
dist = L.result()[..., 3] > 128
ys, xs = np.nonzero(dist)
check(abs(np.hypot(xs.mean() - 60, ys.mean() - 60) - 15) < 4, "Twirl keeps things at the same distance")

# Reconstruct brings it back
L = Liquify(ring)
L.begin_stroke()
for _ in range(15):
    L.dab("bloat", 60, 60, 50, 0.5, 1.0)
L.end_stroke()
L.begin_stroke()
for _ in range(400):
    L.dab("reconstruct", 60, 60, 70, 0.5, 1.0)
L.end_stroke()
check(not L.changed() and np.array_equal(L.result(), ring), "Reconstruct paints it all the way back")
L.undo()
check(L.changed() and abs(mean_radius(L.result()) - r0) > 2, "and that can be undone too")

# Restore All
check(L.restore_all() is not None and not L.changed() and np.array_equal(L.result(), ring), "Restore All")
L.undo()
check(L.changed(), "Restore All is undoable")
check(Liquify(ring).restore_all() is None, "Restore All with nothing to restore does nothing")

# undo history is limited
L = Liquify(ring)
L.max_undo = 3
for i in range(5):
    L.begin_stroke()
    L.dab("bloat", 60, 60, 30, 0.5, 1.0)
    L.end_stroke()
n = 0
while L.undo() is not None:
    n += 1
check(n == 3, "only the last few strokes are kept for undo")

# transparency: no dark fringes from sampling between see-through and opaque pixels
glass = np.zeros((60, 60, 4), np.uint8)
glass[:, 30:] = (255, 255, 255, 255)
L = Liquify(glass)
L.dab("twirl", 30, 30, 25, 0.5, 1.0)
out = L.result()
vis = out[..., 3] > 0
check(vis.any() and out[vis][:, :3].min() >= 250, "warped edges stay white, not darkened (premultiplied)")

# the image edge
L = Liquify(picture())
check(L.dab("bloat", -500, -500, 30) is None, "a dab off the picture does nothing")
check(L.dab("bloat", 0, 0, 30, 0.5, 1.0) is not None, "a dab over the corner works")

# ------------------------------------------------------------------ the window
s = QSettings(os.path.join(tmp, "liq.ini"), QSettings.IniFormat)
dd = liquifydlg.LiquifyDialog(None, picture(), s)
dd.show()
app.processEvents()
cv = dd.canvas
check(cv.tool == "warp" and dd.tool_buttons["warp"].isChecked(), "starts with Forward Warp")
check([b.text() for b in dd.tool_buttons.values()] == ["Forward Warp", "Reconstruct", "Twirl", "Pucker", "Bloat"],
      "five tools")
check(not dd.undo_btn.isEnabled() and not dd.restore_btn.isEnabled(), "Undo and Restore All wait for a change")
check(cv.size == 100 and cv.density == 0.5 and cv.rate == 0.5 and cv.use_pressure, "default settings")
cv.fit()
check(QRectF(0, 0, cv.width(), cv.height()).contains(
    QRectF(cv.offset.x(), cv.offset.y(), 200 * cv.zoom, 150 * cv.zoom)), "the picture fits the window")


def vpos(x, y):
    return cv.offset + QPointF(x, y) * cv.zoom


def mouse(kind, x, y, mods=Qt.NoModifier, button=Qt.LeftButton):
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    p = vpos(x, y)
    e = QMouseEvent(t, p, cv.mapToGlobal(p.toPoint()), button if kind != "move" else Qt.NoButton,
                    Qt.NoButton if kind == "release" else button, mods)
    QApplication.sendEvent(cv, e)


dd.spins["size"].setValue(60)
dd.spins["rate"].setValue(100)
check(cv.size == 60 and cv.rate == 1.0, "the settings reach the brush")
before = dd.engine.result()
mouse("press", 60, 75)
for i in range(1, 6):
    mouse("move", 60 + 8 * i, 75)
mouse("release", 100, 75)
check(not np.array_equal(dd.engine.result(), before), "dragging with Forward Warp changes the picture")
check(dd.undo_btn.isEnabled() and dd.restore_btn.isEnabled(), "Undo and Restore All are ready")
dd.undo()
check(np.array_equal(dd.engine.result(), before) and not dd.undo_btn.isEnabled(), "Undo")

# a continuous tool keeps working while held still
dd.set_tool("pucker")
check(dd.tool_buttons["pucker"].isChecked(), "picking a tool checks its button")
mouse("press", 100, 75)
r1 = np.abs(dd.engine.field).max()
end = time.monotonic() + 0.4
while time.monotonic() < end:
    app.processEvents()
    time.sleep(0.01)
r2 = np.abs(dd.engine.field).max()
mouse("release", 100, 75)
check(r2 > r1 > 0, "Pucker keeps working while the mouse is held still")
end = time.monotonic() + 0.15
while time.monotonic() < end:
    app.processEvents()
check(np.abs(dd.engine.field).max() == r2, "and stops when it's let go")
dd.restore_all()
check(not dd.engine.changed(), "Restore All button")

# pen pressure: a light touch does less
dd.set_tool("bloat")
cv._tablet_pressure = 0.2
cv._tablet_time = time.monotonic()
cv.use_pressure = True


class _Dev:
    def type(self):
        from PySide6.QtGui import QInputDevice
        return QInputDevice.DeviceType.Stylus


class _PenEvent:
    def pointingDevice(self):
        return _Dev()


check(cv._event_pressure(_PenEvent()) == 0.2, "a pen's pressure is read")
cv.use_pressure = False
check(cv._event_pressure(_PenEvent()) == 1.0, "unless Pen pressure is off")
cv.use_pressure = True
cv._pressure = 0.2
r_light = cv._rate()
cv._pressure = 1.0
check(abs(r_light - 0.2 * cv.rate) < 1e-9 and cv._rate() == cv.rate, "pressure scales the strength")

# keys
dd.spins["size"].setValue(60)
dd._resize(1)
check(dd.spins["size"].value() == 70, "] makes the brush bigger")
dd._resize(-1)
check(dd.spins["size"].value() == 60, "[ makes it smaller")
z = cv.zoom
cv.zoom_by(2)
check(abs(cv.zoom - 2 * z) < 1e-9, "zoom in")
cv.fit()
check(abs(cv.zoom - z) < 1e-9, "Ctrl+0 fits again")

# settings are remembered
dd.spins["density"].setValue(80)
dd.set_tool("twirl")
dd.reject()
dd2 = liquifydlg.LiquifyDialog(None, picture(), s)
check(dd2.spins["size"].value() == 60 and dd2.spins["density"].value() == 80 and dd2.canvas.tool == "twirl",
      "the brush settings and tool are remembered")
check(dd2.result_array() is None, "nothing done: no result")
dd2.reject()

# ------------------------------------------------------------------ in the app
win = MainWindow()
win.resize(1300, 900)
win.show()
doc = Document(200, 150, "#ffffff")
win.add_document(doc)
app.processEvents()
doc.set_layer_image(ops.to_qimage(picture()))
pix0 = ops.to_array(doc.layer.image)
check(win.act_liquify.text().replace("&", "") == "Liquify…"
      and win.act_liquify.shortcut().toString() == "Ctrl+Shift+X", "Filter > Liquify… (Ctrl+Shift+X)")
from PySide6.QtWidgets import QMenu
fl = [m for m in win.findChildren(QMenu) if m.title().replace("&", "") == "Filter"]
check(fl and fl[0].actions()[0] is win.act_liquify, "first in the Filter menu")


def run_liquify(work, accept=True):
    """Open Filter > Liquify, do `work(dialog)`, then OK or Cancel."""
    seen = {}

    def go():
        w = [x for x in QApplication.topLevelWidgets() if isinstance(x, liquifydlg.LiquifyDialog) and x.isVisible()]
        if not w:
            QTimer.singleShot(20, go)
            return
        seen["d"] = w[0]
        work(w[0])
        w[0].accept() if accept else w[0].reject()

    QTimer.singleShot(0, go)
    win.act_liquify.trigger()
    return seen.get("d")


def bloat(d):
    for _ in range(10):
        d.engine.dab("bloat", 100, 75, 40, 0.5, 1.0)


n_undo = len(doc.undo_stack)
run_liquify(bloat, accept=False)
check(np.array_equal(ops.to_array(doc.layer.image), pix0) and len(doc.undo_stack) == n_undo,
      "Cancel leaves the layer alone")
run_liquify(lambda d: None)
check(len(doc.undo_stack) == n_undo, "OK with nothing done adds no undo step")
run_liquify(bloat)
after = ops.to_array(doc.layer.image)
check(not np.array_equal(after, pix0), "OK applies it to the layer")
check(doc.undo_stack[-1][0] == "Liquify", "as one undo step, “Liquify”")
doc.undo()
check(np.array_equal(ops.to_array(doc.layer.image), pix0), "undo")

# with a selection, only the selected part changes
path = QPainterPath()
path.addRect(QRectF(0, 0, 100, 150))
doc.set_selection(path, "Select")
run_liquify(bloat)
res = ops.to_array(doc.layer.image)
check(np.array_equal(res[:, 101:], pix0[:, 101:]) and not np.array_equal(res[:, :100], pix0[:, :100]),
      "only inside the selection")
doc.undo()
doc.deselect()

# a group or a hidden layer isn't liquified
doc.new_group()
seen = run_liquify(bloat)
check(seen is None, "a group can't be liquified")
doc.undo()
doc.layer.visible = False
check(run_liquify(bloat) is None, "nor a hidden layer")
doc.layer.visible = True

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
