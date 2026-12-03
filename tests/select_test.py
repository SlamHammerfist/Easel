"""Polygonal Lasso, Quick Selection and Select > Color Range."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QEvent, QPointF, Qt, QTimer
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from easel import dialogs as dlg
from easel import imageops as ops
from easel.app import MainWindow, TOOLS
from easel.document import Document, path_to_mask
from easel.selecttools import QuickSelect, color_range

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
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease,
         "double": QEvent.MouseButtonDblClick}[kind]
    e = QMouseEvent(t, vp, v.viewport().mapToGlobal(vp.toPoint()), Qt.LeftButton if kind != "move" else Qt.NoButton,
                    Qt.NoButton if kind == "release" else Qt.LeftButton, mods)
    v.viewportEvent(e)


def click(v, pt, mods=Qt.NoModifier):
    mouse(v, "press", pt, mods)
    mouse(v, "release", pt, mods)


def drag(v, a, b, steps=12, mods=Qt.NoModifier):
    mouse(v, "press", a, mods)
    for i in range(1, steps + 1):
        mouse(v, "move", (a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps), mods)
    mouse(v, "release", b, mods)


def selected(x, y):
    return doc.selection is not None and doc.selection.contains(QPointF(x, y))


def sel_mask():
    return path_to_mask(doc.selection, doc.width, doc.height) >= 128 if doc.selection is not None else \
        np.zeros((doc.height, doc.width), bool)


def key(k):
    v.setFocus()
    app.processEvents()
    QTest.keyClick(v, k)
    app.processEvents()


for t in ("poly_lasso", "quick_select"):
    check(t in TOOLS and not win.tool_actions[t].icon().isNull(), f"{t} is a tool with an icon")

# test image: white with a red disc (noisy) on the left and a blue square on the right
h, w = 300, 400
rng = np.random.default_rng(5)
yy, xx = np.mgrid[0:h, 0:w]
a = np.zeros((h, w, 4), np.uint8)
a[..., 3] = 255
a[..., :3] = np.clip(240 + rng.normal(0, 4, (h, w, 1)), 0, 255)
disc = (yy - 150) ** 2 + (xx - 120) ** 2 < 70 ** 2
a[disc, :3] = np.clip(np.array([200, 40, 40]) + rng.normal(0, 8, (disc.sum(), 1)), 0, 255)
a[100:200, 260:360, :3] = (40, 70, 210)
doc = Document(w, h, "#ffffff")
doc.layers[0].image = ops.to_qimage(a)
v = win.add_document(doc)
app.processEvents()

# ---------------------------------------------------------------- polygonal lasso
win.set_tool("poly_lasso")
for pt in ((50, 50), (250, 50), (150, 250)):
    click(v, pt)
check(v.poly is not None and len(v.poly["points"]) == 3, "three corners placed")
check(doc.selection is None, "no selection until it is closed")
click(v, (51, 51))                       # the first point closes it
check(v.poly is None and selected(150, 100) and not selected(60, 240), "clicking the first point closes the triangle")
check(doc.undo_stack[-1][0] == "Polygonal Lasso", "history step")

# Enter closes, Esc cancels, Backspace removes a corner
doc.deselect()
for pt in ((20, 20), (100, 20), (100, 100), (20, 100), (60, 60)):
    click(v, pt)
key(Qt.Key_Backspace)
check(len(v.poly["points"]) == 4, "Backspace removes the last corner")
key(Qt.Key_Delete)
check(len(v.poly["points"]) == 3, "Delete removes a corner too (and not the layer)")
check(len(doc.layers) == 1, "the layer is still there")
click(v, (20, 100))
key(Qt.Key_Return)
check(v.poly is None and selected(60, 60) and selected(30, 90), "Enter closes the polygon")
doc.deselect()
for pt in ((20, 20), (100, 20), (100, 100)):
    click(v, pt)
key(Qt.Key_Escape)
check(v.poly is None and doc.selection is None, "Esc cancels")

# double-click closes
for pt in ((200, 150), (300, 150)):
    click(v, pt)
mouse(v, "press", (250, 250))
mouse(v, "release", (250, 250))
mouse(v, "double", (250, 250))
mouse(v, "release", (250, 250))
check(v.poly is None and selected(250, 180), "double-click closes")

# Alt subtracts from the selection
for pt in ((240, 160), (260, 160), (250, 190)):
    click(v, pt, Qt.AltModifier if pt == (240, 160) else Qt.NoModifier)
key(Qt.Key_Return)
check(not selected(250, 168) and selected(250, 220), "Alt starts a subtracting polygon")
doc.deselect()

# Shift snaps the edge to 45 degrees
click(v, (50, 50))
click(v, (150, 60), Qt.ShiftModifier)
check(abs(v.poly["points"][1].y() - 50) < 0.01, "Shift snaps to horizontal")
win.set_tool("lasso")
check(v.poly is None, "switching tools drops the unfinished polygon")

# ---------------------------------------------------------------- quick selection
qs = QuickSelect(a, 30)
qs.dab(120, 150)
m = qs.result()
ring = (yy - 150) ** 2 + (xx - 120) ** 2
check(m[ring <= 13 ** 2].mean() > 0.97, "one dab selects the area under the brush")
check(not m[ring > 18 ** 2].any(), f"and nothing much past the brush ({int(m.sum())} px, brush {int(np.pi * 225)})")

qs = QuickSelect(a, 30)
qs.dab(56, 150)                                   # the brush overlaps the disc's left edge (x = 50)
m = qs.result()
check(m[150, 52:66].all(), "a dab across an edge selects the side under the brush's middle")
check(not m[140:161, 30:48].any(), "and stops at the edge")

# a flat, low-contrast picture (pixel art): one dab still only covers the brush
flat = np.zeros((200, 200, 4), np.uint8)
flat[..., 3] = 255
flat[..., :3] = (150, 170, 220)
flat[60:140, 60:140, :3] = (160, 180, 225)
qs = QuickSelect(flat, 20)
qs.dab(100, 100)
m = qs.result()
fy, fx = np.mgrid[0:200, 0:200]
check(m.sum() < np.pi * 13 ** 2 and not m[(fy - 100) ** 2 + (fx - 100) ** 2 > 12.5 ** 2].any(),
      f"a flat area doesn't grow past a 20 px brush ({int(m.sum())} px)")
check(qs.dab(-500, -500) is None, "a dab off the image does nothing")
clear = flat.copy()
clear[..., 3] = 0
check(QuickSelect(clear, 20).dab(100, 100) is None, "transparent pixels are never selected")

doc.deselect()
win.set_tool("quick_select")
win.opts.set(size=30, sample_merged=False)
drag(v, (100, 150), (140, 150), steps=6)
m = sel_mask()
check(m[140:161, 100:141].mean() > 0.95, "a stroke selects the band it paints over")
check(not selected(120, 172) and not selected(120, 128) and not selected(80, 150),
      "and not the rest of the disc")
check(doc.undo_stack[-1][0] == "Quick Selection", "Quick Selection history step")
check(v.drag is None, "the stroke has finished")
# the next stroke adds without Shift
drag(v, (300, 150), (320, 150), steps=4)
check(selected(120, 150) and selected(310, 150), "a second stroke adds to the selection")
check(not selected(310, 115), "only where it painted")
check(not selected(230, 50), "the white background stays unselected")
# Alt subtracts
drag(v, (300, 150), (320, 150), steps=4, mods=Qt.AltModifier)
check(selected(120, 150) and not selected(310, 150), "Alt removes it again")

# ---------------------------------------------------------------- colour range
wr = color_range(a, "sampled", (200, 40, 40), 60)
sel = wr >= 0.5
check((sel & disc).sum() / disc.sum() > 0.95 and not sel[150, 310] and not sel[20, 20], "sampled colour picks the disc")
check(color_range(a, "sampled", (200, 40, 40), 0)[disc].mean() < 0.5, "zero fuzziness is strict")
check((color_range(a, "reds") >= 0.5)[disc].mean() > 0.95, "Reds finds the red disc")
check((color_range(a, "blues") >= 0.5)[150, 310] and not (color_range(a, "blues") >= 0.5)[150, 120], "Blues")
check((color_range(a, "highlights") >= 0.5)[20, 20] and not (color_range(a, "highlights") >= 0.5)[150, 310],
      "Highlights finds the white")
transparent = a.copy()
transparent[..., 3] = 0
check(not color_range(transparent, "sampled", (240, 240, 240), 100).any(), "transparent pixels never count")


def drive_dialog(setup):
    def go():
        d = QApplication.activeModalWidget()
        if d is None:
            QTimer.singleShot(20, go)
            return
        setup(d)
        d.accept()
    QTimer.singleShot(0, go)


doc.deselect()


def pick_blue(d):
    step = -(-d.arr.shape[1] // d.small.shape[1])       # the preview's image is a 1-in-step copy
    d.preview.picked.emit(310 // step, 150 // step)
    d.fuzz.setValue(50)


drive_dialog(pick_blue)
win.color_range()
check(selected(310, 150) and not selected(120, 150) and not selected(20, 20), "Color Range selects the picked blue")
check(doc.undo_stack[-1][0] == "Color Range", "Color Range history step")


def add_reds(d):
    d.kind.setCurrentIndex(d.kind.findData("reds"))
    d.mode.setCurrentIndex(d.mode.findData("add"))
    check("%" in d.count.text(), "the dialog says how much is selected")


drive_dialog(add_reds)
win.color_range()
check(selected(310, 150) and selected(120, 150) and not selected(20, 20), "adding Reds keeps the blue")


def inverted(d):
    d.kind.setCurrentIndex(d.kind.findData("highlights"))
    d.invert.setChecked(True)


drive_dialog(inverted)
win.color_range()
check(not selected(20, 20) and selected(120, 150), "Invert selects everything but the highlights")
check(win.act_color_range in win.findChildren(type(win.act_color_range)), "Color Range is in the menus")

v.viewport().repaint()
check(not ERRORS, ERRORS)
doc.mark_saved()
win.close()
print(f"OK {passed} checks")
