"""Symmetry painting: Brush, Pencil and Eraser strokes mirrored across an axis, both axes, or round a centre."""
import math
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EASEL_SETTINGS"] = os.path.join(tempfile.mkdtemp(), "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QMouseEvent
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QPushButton, QSpinBox

app = QApplication([])

from easel.app import MainWindow
from easel.document import Document
from easel import imageops as ops

passed = failed = 0


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


win = MainWindow()
win.resize(1300, 850)
win.show()
doc = Document(400, 300, "#ffffff")
win.add_document(doc)
app.processEvents()
v = win.view
o = win.opts


def settle():
    for _ in range(3):
        app.processEvents()


def ev(kind, pt, mods=Qt.NoModifier):
    vp = v.to_view(QPointF(*pt))
    b = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    bs = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
    v.viewportEvent(QMouseEvent(kind, vp, v.viewport().mapToGlobal(vp.toPoint()), b, bs, mods))


def stroke(pts, mods=Qt.NoModifier):
    ev(QEvent.MouseButtonPress, pts[0], mods)
    for p in pts[1:]:
        ev(QEvent.MouseMove, p, mods)
    ev(QEvent.MouseButtonRelease, pts[-1], mods)
    settle()


def pix():
    return ops.to_array(doc.layer.image)


def dark(a, x, y):
    return a[int(y), int(x), :3].max() < 100


def reset():
    while doc.undo_stack:
        doc.undo()
    settle()


win.set_tool("brush")
o.set(size=8, hardness=1.0, opacity=1.0, symmetry="off")
o.set_color(QColor("#000000"))
win._build_options()
settle()
btn = win.opts_bar.findChild(QPushButton, "symmetryButton")
S = win.sym_settings
check(btn is not None and btn.menu() is not None and btn.text() == "Symmetry: Off",
      "the options bar has one Symmetry button (a drop-down), off to start")
check(S.radios["off"].isChecked() and not S.centre.isEnabled() and not S.count.isEnabled(),
      "its drop-down: Off chosen; Centre and the radial settings wait")

# off: just the stroke
stroke([(50, 50), (80, 60)])
a = pix()
check(dark(a, 60, 53) and not dark(a, 340, 53), "off: one stroke")
reset()

# left / right
S.radios["vertical"].setChecked(True)
settle()
check(o.symmetry == "vertical" and btn.text() == "Symmetry: ↔" and S.centre.isEnabled(), "Left ↔ Right")
stroke([(50, 50), (80, 60)])
a = pix()
check(dark(a, 60, 53) and dark(a, 400 - 60, 53), "a stroke on the left is mirrored on the right")
check(not dark(a, 60, 300 - 53), "and not top to bottom")
check(len(doc.undo_stack) == 1 and doc.undo_stack[-1][0] == "Brush", "one undo step for both")
check(np.abs(a[:, :200].astype(int) - a[:, ::-1][:, :200].astype(int)).max() <= 1, "exactly mirrored (to rounding)")
reset()

# top / bottom
o.set(symmetry="horizontal")
stroke([(50, 50), (80, 60)])
a = pix()
check(dark(a, 60, 53) and dark(a, 60, 300 - 53) and not dark(a, 400 - 60, 53), "Top ↕ Bottom")
reset()

# both
o.set(symmetry="both")
stroke([(50, 50), (80, 60)])
a = pix()
check(all(dark(a, x, y) for x, y in ((60, 53), (340, 53), (60, 247), (340, 247))), "Both: four ways")
reset()

# radial
S.radios["radial"].setChecked(True)
S.count.setValue(6)
S.mirror.setChecked(False)
settle()
check(o.symmetry == "radial" and o.sym_count == 6 and S.count.isEnabled() and S.mirror.isEnabled(),
      "Radial: how many times round, and Mirror")
check(btn.text() == "Symmetry: Radial × 6", "the button says so")
c = QPointF(200, 150)
stroke([(200, 60), (200, 62)])            # a dot 90 px above the centre
a = pix()
hits = 0
for k in range(6):
    ang = math.radians(-90 + 60 * k)
    hits += dark(a, 200 + 90 * math.cos(ang) + 0.5, 150 + 90 * math.sin(ang) + 0.5)
check(hits == 6, f"Radial × 6: six copies round the centre ({hits})")
check(not dark(a, 200, 150 + 90 - 30), "(and nothing between them)")
reset()
o.set(sym_mirror=True)
stroke([(230, 60), (232, 62)])
a = pix()
check(dark(a, 230.5, 61) and dark(a, 400 - 230.5, 61), "Mirror: each copy mirrored too")
reset()
o.set(sym_mirror=False)

# angled flat tips turn with their copies
o.set(symmetry="vertical", roundness=0.2, angle=30, size=30)
stroke([(100, 150), (100, 151)])
a = pix()
left = a[120:180, 70:130, :3].max(-1) < 100
right = (a[120:180, 270:330, :3].max(-1) < 100)
check(left.sum() > 50 and np.array_equal(left, right[:, ::-1]), "a flat, angled tip is mirrored, not just copied")
reset()
o.set(roundness=1.0, angle=0, size=8)

# pencil and eraser too
win.set_tool("pencil")
o.set(symmetry="vertical", size=1)
stroke([(10, 10), (20, 10)])
a = pix()
check(dark(a, 15, 10) and dark(a, 400 - 16, 10) and not dark(a, 400 - 15 + 1, 12), "Pencil, to the pixel")
reset()
win.set_tool("brush")
o.set(size=8)
doc.add_layer()
img = doc.layer.image
img.fill(QColor("#ff0000"))
doc.set_layer_image(img)
settle()
win.set_tool("eraser")
stroke([(50, 50), (80, 60)])
a = pix()
check(a[53, 60, 3] == 0 and a[53, 340, 3] == 0 and a[150, 200, 3] == 255, "Eraser")
doc.undo()
doc.undo()
doc.undo()
settle()

# other tools ignore it
win.set_tool("clone")
check(not v.symmetry_on(), "Clone Stamp and the rest paint as before")
win.set_tool("brush")
check(v.symmetry_on(), "(the brush still has it)")

# a selection limits every copy
from PySide6.QtGui import QPainterPath
sel = QPainterPath()
sel.addRect(0, 0, 200, 300)
doc.set_selection(sel)
settle()
stroke([(50, 50), (80, 60)])
a = pix()
check(dark(a, 60, 53) and not dark(a, 340, 53), "the copies stay inside the selection")
doc.deselect()
reset()

# moving the axis by its handle
cv = v.view_transform().map(v.sym_centre())
check(v._sym_hit(cv), "the centre handle can be grabbed")
ev(QEvent.MouseButtonPress, (200, 150))
ev(QEvent.MouseMove, (250, 100))
ev(QEvent.MouseButtonRelease, (250, 100))
settle()
check(abs(v.sym_centre().x() - 250) < 0.6 and abs(v.sym_centre().y() - 150) < 0.6,
      "Left ↔ Right: dragging the handle moves the axis sideways only")
check(len(doc.undo_stack) == 0, "and paints nothing")
stroke([(200, 80), (210, 80)])
a = pix()
check(dark(a, 205, 80) and dark(a, 295, 80), "strokes mirror across the moved axis")
reset()
ev(QEvent.MouseButtonPress, (250, 150))
ev(QEvent.MouseMove, (203, 150))
ev(QEvent.MouseButtonRelease, (203, 150))
check(abs(v.sym_centre().x() - 200) < 0.01, "it snaps back to the middle when near it")
o.set(symmetry="both")
v.set_sym_centre(QPointF(100, 100))
ev(QEvent.MouseButtonPress, (100, 100))
ev(QEvent.MouseMove, (120, 260), Qt.ShiftModifier)
ev(QEvent.MouseButtonRelease, (120, 260), Qt.ShiftModifier)
check(v.sym_centre() == QPointF(200, 150), "Shift puts it in the middle")
v.set_sym_centre(QPointF(100, 100))
win._build_options()
settle()
win.sym_settings.centre.click()
settle()
check(v.sym_centre() == QPointF(200, 150), "Centre puts it back in the middle")
v.set_sym_centre(QPointF(100, 75))
doc.sym_pos = (0.25, 0.25)
check(v.sym_centre() == QPointF(100, 75), "kept as a share of the canvas")

# remembered
win._save_tool_settings()
win.settings.sync()
check(win.settings.value("tools/symmetry") == "both", "the symmetry setting is remembered")

# the axes are drawn
o.set(symmetry="vertical")
v.set_sym_centre(QPointF(200, 150))
settle()
g = v.viewport().grab().toImage()
cx = v.view_transform().map(QPointF(200, 30))
px = g.pixelColor(int(cx.x() * g.devicePixelRatio()), int(cx.y() * g.devicePixelRatio()))
o.set(symmetry="off")
settle()
g2 = v.viewport().grab().toImage()
px2 = g2.pixelColor(int(cx.x() * g2.devicePixelRatio()), int(cx.y() * g2.devicePixelRatio()))
check(px != px2, "the axis line shows on the canvas while symmetry is on")

# the options bar stays compact: symmetry is one button whatever the mode, and the hint gives way
from easel.chrome import HintLabel
for tool in ("brush", "pencil", "eraser"):
    win.set_tool(tool)
    widths = {}
    for sym in ("off", "radial"):
        o.set(symmetry=sym, sym_count=12, sym_mirror=True)
        win._build_options()
        settle()
        widths[sym] = win.opts_bar.sizeHint().width()
    check(widths["radial"] - widths["off"] < 150, f"{tool}: Radial adds only a little to the bar "
                                                 f"({widths['radial'] - widths['off']} px)")
    hints = win.opts_bar.findChildren(HintLabel)
    check(hints and all(h.sizeHint().width() <= 60 for h in hints), f"{tool}: the hint never pushes controls out")
o.set(symmetry="off")
h = HintLabel("A long piece of help text that would not fit in a small space at all", "More.")
h.resize(80, 20)
check(h.shown_text().endswith("…") and "More." in h.toolTip() and h.text() in h.toolTip(),
      "a hint too long for its room ends in … and shows in full on hover")

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
