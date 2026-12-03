"""Brush settings and pen pressure: tip shape (angle, roundness), spacing, scatter, pressure on size and
opacity, pen input through tablet events, the Brush Settings popup, saved settings, the preview and
Stroke Path's simulated pressure."""
import math
import os
import sys
import tempfile

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QInputDevice, QMouseEvent, QPointingDevice, QTabletEvent
from PySide6.QtWidgets import QApplication, QPushButton

app = QApplication([])

from easel import brushes
from easel import imageops as ops
from easel import paths as pathlib
from easel.app import MainWindow
from easel.canvas import CanvasView, ToolOptions
from easel.document import Document
from easel.panels import BrushSettings

passed = failed = 0


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


PEN = QPointingDevice("test pen", 4242, QInputDevice.DeviceType.Stylus, QPointingDevice.PointerType.Pen,
                      QInputDevice.Capability.Position | QInputDevice.Capability.Pressure, 1, 3)


def stroke(tool="brush", pressures=None, pts=None, w=240, h=120, **kw):
    """Paint one stroke on a new transparent layer and return its pixels (h, w, 4)."""
    doc = Document(w, h, "#ffffff")
    doc.add_layer()
    o = ToolOptions()
    o.size, o.hardness, o.opacity = 20, 1.0, 1.0
    for k, v in kw.items():
        setattr(o, k, v)
    v = CanvasView(doc, o)
    v.tool = tool
    pts = pts or [QPointF(20, 60), QPointF(220, 60)]
    pressures = pressures or [1.0] * len(pts)
    v._begin_stroke(pts[0], False, pressure=pressures[0])
    for q, pr in zip(pts[1:], pressures[1:]):
        v._stroke_to(q, pressure=pr)
    d, v.drag = v.drag, None
    v._commit(d["label"], d["img"])
    return ops.to_array(doc.layers[doc.active].image)


def column_height(arr, x):
    return int((arr[:, x, 3] > 0).sum())


# ------------------------------------------------------------------ defaults
o = ToolOptions()
check(all(getattr(o, k) == v for k, v in brushes.DEFAULTS.items()), "new options start as a plain round brush")
check(o.spacing == 0.08 and o.pressure_size and not o.pressure_opacity, "spacing 8%, pressure on size only")

# ------------------------------------------------------------------ pressure on size
even = stroke(pressures=[1.0, 1.0])
taper = stroke(pressures=[0.2, 1.0])
check(abs(column_height(even, 40) - column_height(even, 200)) <= 1, "full pressure: an even line")
check(column_height(taper, 40) < column_height(taper, 200) - 8, "light then firm: thin, then full width")
check(abs(column_height(taper, 210) - column_height(even, 210)) <= 2, "full pressure reaches the full size")
off = stroke(pressures=[0.2, 1.0], pressure_size=False)
check(abs(column_height(off, 40) - column_height(off, 200)) <= 1, "pressure on size switched off: even again")
floor = stroke(pressures=[0.0, 0.0], min_size=0.5)
check(9 <= column_height(floor, 120) <= 12, "the lightest touch paints the smallest size (50% of 20 px)")
check(brushes.diameter(o, "smudge", 0.1) == o.size, "retouch brushes keep their size")
check(brushes.diameter(o, "pencil", 0.0) >= 1.0, "a pencil never goes below 1 px")

# ------------------------------------------------------------------ pressure on opacity
light = stroke(pressures=[0.4, 0.4], pressure_opacity=True)
check(abs(int(light[60, 120, 3]) - 102) <= 3, "light touch with pressure on opacity: about 40% opaque")
full_capped = stroke(pressures=[1.0, 1.0], pressure_opacity=True, hardness=0.3)
full_plain = stroke(pressures=[1.0, 1.0], hardness=0.3)
check(int(np.abs(full_capped.astype(int) - full_plain).max()) <= 2,
      "full pressure with pressure on opacity looks the same as an ordinary stroke")
ramp = stroke(pressures=[0.1, 1.0], pressure_opacity=True, pressure_size=False)
check(ramp[60, 30, 3] < ramp[60, 120, 3] < ramp[60, 210, 3], "opacity builds up as the pen presses harder")
check(ramp[60, 210, 3] >= 250, "and reaches full opacity")
erased = stroke("eraser", pressures=[0.5, 0.5], pressure_opacity=True)
doc = Document(240, 120, "#ff0000")
o2 = ToolOptions()
o2.size, o2.hardness, o2.pressure_opacity = 20, 1.0, True
v = CanvasView(doc, o2)
v.tool = "eraser"
v._begin_stroke(QPointF(20, 60), False, pressure=0.5)
v._stroke_to(QPointF(220, 60), pressure=0.5)
d, v.drag = v.drag, None
v._commit(d["label"], d["img"])
a = ops.to_array(doc.layers[0].image)
check(abs(int(a[60, 120, 3]) - 128) <= 4, "a light Eraser touch erases about half")
check(not brushes.uses_cap(o2, "clone") and brushes.uses_cap(o2, "pencil"),
      "opacity pressure: Brush, Pencil and Eraser only")

# ------------------------------------------------------------------ tip shape
al = brushes.tip_alpha(40, 1.0, False, 0, 0.25)
ys, xs = np.nonzero(al > 0.5)
check(35 <= xs.max() - xs.min() <= 41 and 8 <= ys.max() - ys.min() <= 12, "roundness 25%: a flat ellipse")
al = brushes.tip_alpha(40, 1.0, False, 90, 0.25)
ys, xs = np.nonzero(al > 0.5)
check(35 <= ys.max() - ys.min() <= 41 and 8 <= xs.max() - xs.min() <= 12, "angle 90°: turned upright")
al = brushes.tip_alpha(40, 1.0, False, 45, 0.25)
ys, xs = np.nonzero(al > 0.5)
check(abs(np.corrcoef(xs, ys)[0, 1] + 0.9) < 0.1, "angle 45°: leaning up to the right")
check(brushes.tip_alpha(30, 1.0, False, 30, 1.0) is brushes.tip_alpha(30, 1.0, False, 75, 1.0),
      "a round tip ignores the angle (one cached tip)")
flat = stroke(roundness=0.2, angle=0)
check(column_height(flat, 120) <= 6, "a flat tip painted along its long side gives a thin line")
flat_v = stroke(roundness=0.2, angle=90)
check(column_height(flat_v, 120) >= 18, "the same tip turned 90° gives a full-width line")
pen_flat = stroke("pencil", roundness=0.3, size=12)
check(set(np.unique(pen_flat[..., 3])) <= {0, 255}, "a flattened pencil stays hard-edged")

# ------------------------------------------------------------------ spacing
def gaps(arr, y=60):
    row = arr[y, :, 3] > 0
    return int(np.sum(row[1:] & ~row[:-1]))


check(gaps(stroke()) == 1, "default spacing: one unbroken line")
check(gaps(stroke(spacing=2.0)) >= 4, "spacing 200%: separate dots")
dots = stroke(spacing=3.0, size=10, pts=[QPointF(10, 60), QPointF(230, 60)])
check(abs(gaps(dots) - (220 // 30 + 1)) <= 1, "dots land one spacing apart (300% of 10 px = 30 px)")
check(gaps(stroke("pencil", size=1, spacing=0.08)) == 1, "a 1 px pencil line stays unbroken")
check(brushes.spacing(type("O", (), {"spacing": 0.08, "roundness": 0.2})(), "brush", 40) < 1.0,
      "a flat tip packs its dabs closer, for smooth edges")
check(abs(brushes.spacing(type("O", (), {"spacing": 2.0, "roundness": 0.2})(), "brush", 40) - 80) < 1e-9,
      "but wide spacing for dots is kept as set")

# ------------------------------------------------------------------ scatter
plain = stroke(size=8)
scat = stroke(size=8, scatter=2.0)
check(np.ptp(np.nonzero(plain[..., 3].any(1))[0]) <= 10, "no scatter: dabs stay on the line")
check(np.ptp(np.nonzero(scat[..., 3].any(1))[0]) >= 20, "scatter 200%: dabs spread to either side")
check(brushes.reach(ToolOptions(), "brush") < brushes.reach(type("O", (), {"size": 20, "scatter": 2.0})(), "brush"),
      "the redraw area grows to cover scattered dabs")

# ------------------------------------------------------------------ tablet input
win = MainWindow()
win.resize(1300, 900)
win.show()
win.add_document(Document(400, 300, "#ffffff"))
app.processEvents()
view = win.view
vp = view.viewport()


def tablet(kind, pt, pressure):
    t = {"press": QEvent.TabletPress, "move": QEvent.TabletMove, "release": QEvent.TabletRelease}[kind]
    lp = view.to_view(QPointF(*pt))
    e = QTabletEvent(t, PEN, lp, QPointF(vp.mapToGlobal(lp.toPoint())), pressure, 0, 0, 0, 0, 0,
                     Qt.NoModifier, Qt.LeftButton if kind != "move" else Qt.NoButton,
                     Qt.NoButton if kind == "release" else Qt.LeftButton)
    return view.viewportEvent(e), e


def mouse(kind, pt, device=None):
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    lp = view.to_view(QPointF(*pt))
    args = (t, lp, QPointF(vp.mapToGlobal(lp.toPoint())), Qt.LeftButton if kind != "move" else Qt.NoButton,
            Qt.NoButton if kind == "release" else Qt.LeftButton, Qt.NoModifier)
    e = QMouseEvent(*args, device) if device is not None else QMouseEvent(*args)
    view.viewportEvent(e)


def pen_stroke(points):
    """Pen input as Qt delivers it: a tablet event, then the mouse event made from it."""
    for i, (pt, pr) in enumerate(points):
        kind = "press" if i == 0 else "move"
        tablet(kind, pt, pr)
        mouse(kind, pt, PEN)
    tablet("release", points[-1][0], 0.0)
    mouse("release", points[-1][0], PEN)


handled, ev = tablet("move", (50, 50), 0.3)
check(not handled and not ev.isAccepted(), "tablet events are passed on, so Qt makes mouse events from them")
win.set_tool("brush")
win.opts.set(size=30, hardness=1.0, opacity=1.0)
win.doc.add_layer()
pen_stroke([((40 + 32 * i, 150), 0.15 + 0.85 * i / 10) for i in range(11)])
arr = ops.to_array(win.doc.layer.image)
check(column_height(arr, 60) + 10 < column_height(arr, 340), "a pen stroke pressing harder gets wider")
check(column_height(arr, 340) >= 26, "full pen pressure paints the full size")
win.doc.add_layer()
mouse("press", (40, 80))
for i in range(1, 11):
    mouse("move", (40 + 32 * i, 80))
mouse("release", (360, 80))
arr = ops.to_array(win.doc.layer.image)
check(abs(column_height(arr, 60) - column_height(arr, 340)) <= 1, "the mouse paints at full pressure")
check(view._pressure == 1.0, "and leaves the pressure at full")
tablet("move", (10, 10), 0.4)
e = QMouseEvent(QEvent.MouseMove, QPointF(5, 5), QPointF(5, 5), Qt.NoButton, Qt.NoButton, Qt.NoModifier, PEN)
check(abs(view._event_pressure(e) - 0.4) < 1e-6, "a mouse event from the pen reads the pen's pressure")
e = QMouseEvent(QEvent.MouseMove, QPointF(5, 5), QPointF(5, 5), Qt.NoButton, Qt.NoButton, Qt.NoModifier)
check(view._event_pressure(e) == 1.0, "a real mouse event is full pressure")

# ------------------------------------------------------------------ cursor outline
win.opts.set(roundness=0.3, angle=30)
view.mouse_doc = QPointF(100, 100)
img = view.viewport().grab()
check(not img.isNull(), "the brush outline draws for a flattened tip")
win.opts.set(**brushes.DEFAULTS)

# ------------------------------------------------------------------ the options bar and popup
def bar_button():
    return win.opts_bar.findChild(QPushButton, "brushSettingsButton")


check(bar_button() is not None, "the Brush has a Brush Settings button")
for t in ("pencil", "eraser", "clone", "heal"):
    win.set_tool(t)
    check(bar_button() is not None, f"so does the {t}")
for t in ("smudge", "move", "pen"):
    win.set_tool(t)
    check(bar_button() is None, f"but not the {t}")
win.set_tool("brush")
popup = bar_button().menu().actions()[0].defaultWidget()
check(isinstance(popup, BrushSettings), "the button opens the Brush Settings popup")
sl, sp, _ = popup.rows["spacing"]
sp.setValue(150)
check(abs(win.opts.spacing - 1.5) < 1e-9 and sl.value() == 150, "Spacing 150% sets the option")
popup.rows["roundness"][1].setValue(40)
check(abs(win.opts.roundness - 0.4) < 1e-9 and popup.rows["angle"][1].isEnabled(),
      "Roundness 40%, and Angle can now be set")
popup.rows["angle"][0].setValue(-45)
check(win.opts.angle == -45 and popup.rows["angle"][1].value() == -45, "the Angle slider sets the angle")
popup.rows["scatter"][1].setValue(80)
check(abs(win.opts.scatter - 0.8) < 1e-9, "Scatter 80%")
popup.p_opacity.setChecked(True)
popup.p_size.setChecked(False)
check(win.opts.pressure_opacity and not win.opts.pressure_size and not popup.min_size.isEnabled(),
      "pressure checkboxes; smallest size greys out with size pressure off")
win.opts.set(size=55)
check(popup.rows["spacing"][1].value() == 150, "the popup keeps up when other options change")
pm = popup.preview.pixmap()
check(pm is not None and not pm.isNull(), "the popup shows a preview stroke")
popup.reset()
check(all(getattr(win.opts, k) == v for k, v in brushes.DEFAULTS.items()), "Reset gives back a plain round brush")
check(not popup.rows["angle"][1].isEnabled(), "a round tip has no angle to set")
cl = BrushSettings(win.opts, "clone")
check(not cl.p_opacity.isEnabled(), "the Clone Stamp can't use pressure on opacity")

# ------------------------------------------------------------------ preview
o = ToolOptions()
o.size, o.hardness = 30, 1.0
img = brushes.preview(o, "brush", 260, 70, QColor("black"))
a = ops.to_array(img)[..., 3]
check(a.any(), "the preview draws a stroke")
cols = [int((a[:, x] > 0).sum()) for x in (20, 130)]
check(cols[0] < cols[1], "the preview tapers like a pen stroke")
o.pressure_size = False
a = ops.to_array(brushes.preview(o, "brush", 260, 70, QColor("black")))[..., 3]
check(a.any(), "a preview without size pressure still draws")
o.size = 900
a = ops.to_array(brushes.preview(o, "brush", 260, 70, QColor("black")))[..., 3]
check(a.any() and a[:, 0].sum() == 0, "a huge brush is scaled down to fit the preview")

# ------------------------------------------------------------------ saved settings
win.opts.set(spacing=0.5, angle=20, roundness=0.6, scatter=0.3, pressure_size=False, min_size=0.25,
             pressure_opacity=True)
win._save_tool_settings()
win2 = MainWindow()
o2 = win2.opts
check((abs(o2.spacing - 0.5) < 1e-9, o2.angle, abs(o2.roundness - 0.6) < 1e-9, abs(o2.scatter - 0.3) < 1e-9,
       o2.pressure_size, abs(o2.min_size - 0.25) < 1e-9, o2.pressure_opacity) ==
      (True, 20, True, True, False, True, True), "brush settings are remembered")
win.opts.set(**brushes.DEFAULTS)

# ------------------------------------------------------------------ Stroke Path: simulate pressure
win.doc.add_layer()
vp_ = pathlib.new_path("p")
vp_["subs"] = [{"nodes": [pathlib.node(40, 200), pathlib.node(360, 200)], "closed": False}]
win.doc.add_path(vp_)
win.opts.set(size=24, hardness=1.0)
win.view.stroke_path("brush", 24, simulate=True)
arr = ops.to_array(win.doc.layer.image)
check(column_height(arr, 50) < column_height(arr, 200) - 10 and column_height(arr, 350) < column_height(arr, 200) - 10,
      "simulated pressure: thin at both ends, full in the middle")
check(win.opts.pressure_size, "and the brush's own settings are left as they were")
win.doc.add_layer()
win.opts.set(pressure_size=False)
win.view.stroke_path("brush", 24, simulate=True)
arr = ops.to_array(win.doc.layer.image)
check(column_height(arr, 50) < column_height(arr, 200) - 10, "it tapers even with size pressure switched off")
check(not win.opts.pressure_size, "which stays switched off")
win.doc.add_layer()
win.view.stroke_path("brush", 24)
arr = ops.to_array(win.doc.layer.image)
check(abs(column_height(arr, 50) - column_height(arr, 200)) <= 1, "without it, an even stroke")

# ------------------------------------------------------------------ other tools are unaffected
win.opts.set(scatter=3.0, roundness=0.2, spacing=4.0)
win.set_tool("smudge")
mouse("press", (100, 100))
mouse("move", (200, 100))
mouse("release", (200, 100))
check(view.drag is None, "the Smudge tool still paints with odd brush settings")
win.opts.set(**brushes.DEFAULTS)

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
