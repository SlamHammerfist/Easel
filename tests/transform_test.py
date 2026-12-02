"""Free Transform: move, scale, rotate, distort, apply / cancel, selections, masks and what ends it."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainterPath
from PySide6.QtWidgets import QApplication, QLabel

from easel.app import MainWindow
from easel.document import Document

app = QApplication(sys.argv)
ERRORS = []
sys.excepthook = lambda *a: (ERRORS.append(a), sys.__excepthook__(*a))
win = MainWindow()
win.resize(1400, 900)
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
    mouse(v, "press", a, mods)
    for i in range(1, steps + 1):
        mouse(v, "move", (a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps), mods)
    mouse(v, "release", b, mods)


def key(v, k, mods=Qt.NoModifier):
    v.keyPressEvent(QKeyEvent(QEvent.KeyPress, k, mods))


def near(a, b, tol=0.6):
    return abs(a.x() - b.x()) <= tol and abs(a.y() - b.y()) <= tol


doc = Document(400, 300, "#ffffff")
v = win.add_document(doc)
app.processEvents()
v.fit()
comp = lambda x, y: doc.flattened().pixelColor(x, y).name()
lay = lambda x, y: doc.layer.image.pixelColor(x, y)

# a red 100 x 50 block on its own layer
doc.add_layer()
path = QPainterPath()
path.addRect(100, 100, 100, 50)
doc.set_selection(path)
win.opts.set_color(QColor("#ff0000"))
win.fill_selection(False)
doc.deselect()
undo_depth = len(doc.undo_stack)

# Ctrl+T starts it around the layer's content, not the whole canvas
win.act_transform.trigger()
x = v.xform
check(x is not None and x["src"].topLeft() == QPointF(100, 100), "box at content")
check(x["src"].width() == 100 and x["src"].height() == 50, f"box size {x['src']}")
check(len(doc.undo_stack) == undo_depth, "starting is not an undo step")
check(win.opts_bar.findChild(QLabel, "toolName").text() == "Free Transform", "options bar shows Free Transform")

# move by dragging inside the box; the layer itself is untouched until Apply
drag(v, (150, 125), (170, 145))
check(near(v.xform["quad"][0], QPointF(120, 120)), f"moved {v.xform['quad'][0]}")
check(lay(110, 110).alpha() == 255, "layer untouched while previewing")
check(v.comp.pixelColor(110, 110).name() == "#ffffff" and v.comp.pixelColor(210, 160).name() == "#ff0000",
      "preview shows the move")

# Esc cancels everything
key(v, Qt.Key_Escape)
check(v.xform is None and comp(110, 110) == "#ff0000" and len(doc.undo_stack) == undo_depth, "Esc cancels")

# scale from the bottom-right corner, then Enter applies as one undo step
v.begin_transform()
drag(v, (200, 150), (300, 200))
q = v.xform["quad"]
check(near(q[0], QPointF(100, 100)) and near(q[2], QPointF(300, 200)), f"corner scale {q}")
check("200%" in v.transform_info(), v.transform_info())
key(v, Qt.Key_Return)
check(v.xform is None and len(doc.undo_stack) == undo_depth + 1, "Enter applies, one undo step")
check(doc.history_labels()[0][-1] == "Free Transform", "history label")
check(comp(290, 190) == "#ff0000" and comp(310, 190) == "#ffffff", "scaled pixels")
doc.undo()
check(comp(290, 190) == "#ffffff" and comp(150, 125) == "#ff0000", "undo restores")

# Shift keeps proportions; Alt scales from the centre
v.begin_transform()
drag(v, (200, 150), (300, 160), mods=Qt.ShiftModifier)
q = v.xform["quad"]
w, h = q[1].x() - q[0].x(), q[3].y() - q[0].y()
check(abs(w / h - 2) < 0.02, f"aspect kept {w}x{h}")
v.cancel_transform()
v.begin_transform()
drag(v, (200, 125), (250, 125), mods=Qt.AltModifier)   # right edge handle, from the centre
q = v.xform["quad"]
check(near(q[0], QPointF(50, 100)) and near(q[1], QPointF(250, 100)), f"alt edge {q}")
v.cancel_transform()

# rotate by dragging outside the box; Shift snaps to 15 degrees
v.begin_transform()
drag(v, (260, 125), (250, 175), mods=Qt.ShiftModifier)
ang = v.xform["angle"]
check(abs(ang - round(ang / 15) * 15) < 1e-6 and ang != 0, f"rotation snapped: {ang}")
c = sum(v.xform["quad"], QPointF()) / 4
check(near(c, QPointF(150, 125)), "rotates around the centre")
win.set_tool("brush")            # switching tools applies it
check(v.xform is None and doc.history_labels()[0][-1] == "Free Transform", "tool switch applies")
doc.undo()

# Ctrl+drag a corner distorts (perspective)
v.begin_transform()
drag(v, (200, 100), (230, 80), mods=Qt.ControlModifier)
q = v.xform["quad"]
check(near(q[1], QPointF(230, 80)) and near(q[2], QPointF(200, 150)), f"distort moves one corner {q}")
check(not v.transform_matrix().isAffine(), "distort is a perspective transform")
v.apply_transform()
check(comp(215, 95) == "#ff0000", "distorted pixels")
doc.undo()

# arrow keys nudge the box
v.begin_transform()
key(v, Qt.Key_Right)
key(v, Qt.Key_Down, Qt.ShiftModifier)
check(near(v.xform["quad"][0], QPointF(101, 110)), f"nudge {v.xform['quad'][0]}")
# Ctrl+Z cancels a transform in progress instead of undoing the step before
depth = len(doc.undo_stack)
win.act_undo.trigger()
check(v.xform is None and len(doc.undo_stack) == depth and comp(150, 125) == "#ff0000", "undo cancels")

# an untouched transform applies as nothing
v.begin_transform()
v.apply_transform()
check(len(doc.undo_stack) == depth, "unchanged transform adds no step")

# selection: only the selected pixels move, and the selection follows
path = QPainterPath()
path.addRect(100, 100, 50, 50)
doc.set_selection(path)
v.begin_transform()
check(v.xform["src"].width() == 50, "box at the selection")
drag(v, (125, 125), (125, 205))
v.apply_transform()
check(comp(125, 125) == "#ffffff" and comp(125, 205) == "#ff0000" and comp(175, 125) == "#ff0000", "selection moved")
b = doc.selection.boundingRect()
check(abs(b.top() - 180) < 1 and abs(b.left() - 100) < 1, f"selection follows {b}")
doc.undo()
doc.undo()   # selection

# other commands apply it first (menu action)
v.begin_transform()
drag(v, (150, 125), (150, 135))
win.act_new_layer.trigger()
check(v.xform is None and doc.history_labels()[0][-2] == "Free Transform", "a command applies it first")
doc.undo(); doc.undo()

# a layer mask moves with the layer; transforming the mask leaves the pixels
path = QPainterPath()
path.addRect(100, 100, 50, 50)
doc.set_selection(path)
win.add_mask(True)          # shows only the left half of the block
win.toggle_edit_mask(False)
v.begin_transform()
drag(v, (125, 125), (125, 185))
v.apply_transform()
check(comp(125, 185) == "#ff0000" and comp(175, 185) == "#ffffff", "mask moved with the layer")
doc.undo()
win.toggle_edit_mask(True)
v.begin_transform()
check(v.xform["src"].width() == 400, "a mask's box is the whole canvas")
drag(v, (200, 150), (250, 150))
v.apply_transform()
check(comp(175, 125) == "#ff0000" and comp(125, 125) == "#ffffff", "mask moved, pixels stayed")
check(doc.layer.image.pixelColor(125, 125).alpha() == 255, "pixels untouched by a mask transform")
check(doc.layer.mask.pixelColor(10, 10).name() == "#ffffff", "uncovered mask area shows the layer")
doc.undo()

# clicking another layer in the panel applies it
win.toggle_edit_mask(False)
v.begin_transform()
drag(v, (125, 125), (135, 125))
win.layers.list.setCurrentRow(win.layers.list.count() - 1)   # Background
check(v.xform is None and doc.active == 0, "layer switch applies it")
check(doc.layers[1].image.pixelColor(105, 125).alpha() == 0, "applied to the layer it started on")

# an empty layer can't be transformed
doc.add_layer()
check(not v.begin_transform() and v.xform is None, "empty layer")

# numeric transform dialog is still there
check(win.act_numeric_transform.isEnabled(), "numeric transform available")

win.grab().save(os.path.join(tmp, "xform_shot.png"))
check(not ERRORS, ERRORS)
for i in range(win.tabs.count()):
    win.tabs.widget(i).doc.mark_saved()
win.close()
print(f"OK {passed} checks")
