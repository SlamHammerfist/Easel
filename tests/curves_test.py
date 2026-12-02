"""Curves: the maths, the graph's mouse and keyboard editing, presets, and applying it in the app."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainterPath
from PySide6.QtWidgets import QApplication, QDialog

from easel import dialogs as dlg
from easel import imageops as ops
from easel.app import MainWindow
from easel.document import Document

app = QApplication(sys.argv)
ERRORS = []
sys.excepthook = lambda *a: (ERRORS.append(a), sys.__excepthook__(*a))
passed = 0


def check(cond, what):
    global passed
    if not cond:
        raise AssertionError(what)
    passed += 1


# ---------------------------------------------------------------- maths
lut = ops.curve_lut
check((lut([(0, 0), (255, 255)]) == np.arange(256)).all(), "identity")
s = lut([(0, 0), (64, 40), (192, 215), (255, 255)])
check(s[64] == 40 and s[192] == 215 and s[0] == 0 and s[255] == 255, "passes through its points")
check((np.diff(s.astype(int)) >= 0).all(), "an S-curve stays monotone (no overshoot)")
check(lut([(0, 255), (255, 0)])[0] == 255 and lut([(0, 255), (255, 0)])[255] == 0, "negative")
c = lut([(40, 0), (200, 255)])
check(c[0] == 0 and c[40] == 0 and c[200] == 255 and c[255] == 255, "flat outside the end points")
check(lut([(0, 0), (128, 200), (128, 100), (255, 255)])[128] in (100, 200), "duplicate inputs: one point kept")
a = np.zeros((2, 3, 4), np.uint8)
a[..., 0], a[..., 1], a[..., 2], a[..., 3] = 100, 50, 200, 123
o = ops.curves(a, rgb=[(0, 0), (100, 150), (255, 255)], red=[(0, 0), (150, 10), (255, 255)])
check(o[0, 0, 0] == 10, f"red: rgb curve then the red curve ({o[0, 0, 0]})")
check(o[0, 0, 3] == 123, "alpha untouched")
check(o[0, 0, 1] == ops.curve_lut([(0, 0), (100, 150), (255, 255)])[50], "green follows rgb only")
check((ops.curves(a) == a).all(), "no curves = unchanged")

# ---------------------------------------------------------------- the graph
img = np.zeros((40, 60, 4), np.uint8)
img[..., 0] = np.arange(60)[None, :] * 4
img[..., 3] = 255
d = dlg.CurvesDialog(None, img)
g = d.graph
check(g.hist and g.hist["red"].sum() == 40 * 60, "histogram of the image")
emitted = []
d.preview.connect(emitted.append)


def mouse(kind, x, y, mods=Qt.NoModifier):
    v = g.to_view(x, y)
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease,
         "double": QEvent.MouseButtonDblClick}[kind]
    e = QMouseEvent(t, v, g.mapToGlobal(v.toPoint()), Qt.LeftButton if kind != "move" else Qt.NoButton,
                    Qt.NoButton if kind == "release" else Qt.LeftButton, mods)
    {"press": g.mousePressEvent, "move": g.mouseMoveEvent, "release": g.mouseReleaseEvent,
     "double": g.mouseDoubleClickEvent}[kind](e)


def key(k, mods=Qt.NoModifier):
    g.keyPressEvent(QKeyEvent(QEvent.KeyPress, k, mods))


check(d.values() == {"rgb": None, "red": None, "green": None, "blue": None}, "starts unchanged")
mouse("press", 128, 128)
check(len(g.points) == 3 and g.sel == 1, f"click adds a point {g.points}")
mouse("move", 128, 170)
mouse("release", 128, 170)
x, y = g.points[1]
check(abs(x - 128) <= 1 and abs(y - 170) <= 1, f"dragged up {g.points[1]}")
check(d.inp.value() == x and d.out.value() == y and d.inp.isEnabled(), "input / output show the point")
check(d.values()["rgb"] == g.points, "values carry the curve")
# a point can't pass its neighbours
mouse("press", x, y)
mouse("move", 270, 170)
mouse("release", 270, 170)
check(g.points[1][0] == 254, f"kept left of the end point {g.points}")
key(Qt.Key_Left, Qt.ShiftModifier)
key(Qt.Key_Down)
check(g.points[1] == (244, 169), f"arrows nudge {g.points[1]}")
d.inp.setValue(100)
d.out.setValue(90)
check(g.points[1] == (100, 90), "spin boxes move the point")
# end points can move, but not be removed
mouse("press", 0, 0)
mouse("move", 0, 30)
mouse("release", 0, 30)
check(g.points[0] == (0, 30), "end point moves")
mouse("double", 0, 30)
key(Qt.Key_Delete)
check(len(g.points) == 3, "end points can't be removed")
# double-click and Delete remove inner points; dragging off the graph does too
mouse("double", 100, 90)
check(len(g.points) == 2, "double-click removes")
mouse("press", 60, 60)
key(Qt.Key_Delete)
check(len(g.points) == 2, "Delete removes")
mouse("press", 60, 60)
mouse("move", 60, -80)
check(len(g.points) == 2 and g.sel is None, "dragged off the graph removes")
mouse("release", 60, -80)
# channels keep their own curves
d.channel.setCurrentIndex(1)
check(g.channel == "red" and g.points == [(0, 0), (255, 255)], "red has its own curve")
mouse("press", 128, 128)
mouse("move", 128, 60)
mouse("release", 128, 60)
v = d.values()
check(v["red"] is not None and v["green"] is None and v["rgb"] == [(0, 30), (255, 255)], f"per channel {v}")
g.repaint()  # draws the red histogram and faint curves without errors
d.channel.setCurrentIndex(0)
g.repaint()
# presets set the RGB curve and clear the colour channels
i = [d.preset.itemText(k) for k in range(d.preset.count())].index("Strong Contrast")
d.preset.setCurrentIndex(i)
d._apply_preset(i)
v = d.values()
check(v["rgb"] == [(0, 0), (64, 38), (192, 218), (255, 255)] and v["red"] is None, f"preset {v}")
mouse("press", 30, 30)
check(d.preset.currentText() == "Custom", "editing after a preset shows Custom")
d._reset()
check(d.values() == {"rgb": None, "red": None, "green": None, "blue": None}, "reset clears every channel")
d._emit()
check(emitted and emitted[-1] == d.values(), "preview signal")
d.show_preview.setChecked(False)
d._emit()
check(emitted[-1] == {}, "preview off sends nothing")
d.close()

# ---------------------------------------------------------------- in the app
win = MainWindow()
win.resize(1300, 850)
win.settings.setValue("auto_update", False)
win.show()
app.processEvents()
doc = Document(200, 100, "#808080")
v = win.add_document(doc)
app.processEvents()
check(win.adjust_actions["curves"].shortcut().toString() == "Ctrl+M", "Ctrl+M")
check(win.adjust_actions["curves"].text() == "Curves…", "menu entry")

answer = {"fn": None}


def fake_exec(self):
    if answer["fn"] is None:
        return QDialog.Rejected
    answer["fn"](self)
    self._emit()
    return QDialog.Accepted


dlg.CurvesDialog.exec = fake_exec


def lighten(dd):
    dd.graph.set_points([(0, 0), (128, 200), (255, 255)], "rgb")


answer["fn"] = lighten
win.adjust("curves")
check(doc.layer.image.pixelColor(10, 10).red() == 200, f"applied {doc.layer.image.pixelColor(10, 10).name()}")
check(doc.undo_stack[-1][0] == "Curves", "one undo step")
doc.undo()
check(doc.layer.image.pixelColor(10, 10).red() == 128, "undo")

# only inside the selection
path = QPainterPath()
path.addRect(0, 0, 100, 100)
doc.set_selection(path)
win.adjust("curves")
check(doc.layer.image.pixelColor(10, 10).red() == 200 and doc.layer.image.pixelColor(150, 10).red() == 128,
      "selection respected")
doc.deselect()

# cancel leaves it alone
answer["fn"] = None
n = len(doc.undo_stack)
win.adjust("curves")
check(len(doc.undo_stack) == n and v.override is None, "cancel")

# a layer mask can be edited with Curves too
doc.add_mask(from_selection=False, reveal=True)
doc.set_edit_mask(True)
answer["fn"] = lambda dd: dd.graph.set_points([(0, 0), (255, 100)], "rgb")
win.adjust("curves")
check(doc.layer.mask.pixelColor(5, 5).red() == 100, f"mask edited {doc.layer.mask.pixelColor(5, 5).name()}")

win.grab()
check(not ERRORS, ERRORS)
for k in range(win.tabs.count()):
    win.tabs.widget(k).doc.mark_saved()
win.close()
print(f"OK {passed} checks")
