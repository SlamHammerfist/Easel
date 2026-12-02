"""Move tool "Show Transform Controls": the box, its handles starting Free Transform, and plain moves."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainterPath
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel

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


def near(a, b, tol=0.6):
    return abs(a.x() - b.x()) <= tol and abs(a.y() - b.y()) <= tol


doc = Document(400, 300, "#ffffff")
v = win.add_document(doc)
app.processEvents()
v.fit()
lay = lambda x, y: doc.layer.image.pixelColor(x, y)

doc.add_layer()
path = QPainterPath()
path.addRect(100, 100, 100, 50)
doc.set_selection(path)
win.opts.set_color(QColor("#ff0000"))
win.fill_selection(False)
doc.deselect()

# off by default: the Move tool shows no box and a handle position just moves the layer
win.set_tool("move")
box = win.opts_bar.findChild(QCheckBox)
check(box is not None and box.text() == "Show Transform Controls" and not box.isChecked(), "checkbox, off")
check(v._controls_rect() is None, "no box when off")

# on: a box around the layer's content
box.setChecked(True)
check(win.opts.show_controls, "option set")
check(v._controls_rect() == QRectF(100, 100, 100, 50), f"box at content {v._controls_rect()}")
check(v._controls_hit(v.to_view(QPointF(200, 150))) == 2, "bottom-right handle hit")
check(v._controls_hit(v.to_view(QPointF(150, 125))) is None, "inside is a plain move")
check(v._controls_hit(v.to_view(QPointF(200, 150)) + QPointF(14, 14)) == "rotate", "just outside a corner rotates")

# dragging inside moves the layer as before, and the box follows
depth = len(doc.undo_stack)
drag(v, (150, 125), (160, 135))
check(v.xform is None, "inside drag doesn't start Free Transform")
check(lay(205, 155).alpha() == 255 and lay(105, 105).alpha() == 0, "layer moved")
check(v._controls_rect() == QRectF(110, 110, 100, 50), f"box followed {v._controls_rect()}")
check(len(doc.undo_stack) == depth + 1, "one undo step")

# dragging the bottom-right handle starts Free Transform and resizes
drag(v, (210, 160), (260, 185))
check(v.xform is not None, "handle drag starts Free Transform")
check(win.opts_bar.findChild(QLabel, "toolName").text() == "Free Transform", "options bar switches")
check(near(v.xform["quad"][2], QPointF(260, 185)), f"corner dragged {v.xform['quad'][2]}")
check(near(v.xform["quad"][0], QPointF(110, 110)), "opposite corner stays")
check(v._controls_rect() is None, "controls hidden during Free Transform")
v.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier))
check(v.xform is None and lay(250, 180).alpha() == 255, "applied: layer scaled")
check(v._controls_rect() is not None and near(v._controls_rect().bottomRight(), QPointF(260, 185), 1.5),
      f"box around the new content {v._controls_rect()}")
check(win.tool == "move", "still the Move tool")

# rotating from just outside a corner
c = v.to_view(QPointF(*v._controls_rect().bottomRight().toTuple())) + QPointF(12, 12)
dc = v.to_doc(c)
mouse(v, "press", (dc.x(), dc.y()))
check(v.xform is not None and v.drag["mode"] == "rotate", "outside a corner rotates")
mouse(v, "move", (dc.x() - 30, dc.y() + 30))
mouse(v, "release", (dc.x() - 30, dc.y() + 30))
check(abs(v.xform["angle"]) > 5, f"rotated {v.xform['angle']}")
v.cancel_transform()

# a selection: the box is the selection's bounds
path = QPainterPath()
path.addRect(120, 120, 40, 30)
doc.set_selection(path)
check(v._controls_rect() == QRectF(120, 120, 40, 30), f"selection box {v._controls_rect()}")
doc.deselect()

# hidden or empty layer: no box
doc.add_layer()
check(v._controls_rect() is None, "empty layer has no box")
doc.set_active(1)
doc.layer.visible = False
check(v._controls_rect() is None, "hidden layer has no box")
doc.layer.visible = True

# other tools never show it, and it's remembered
win.set_tool("brush")
check(v._controls_rect() is None, "brush shows no box")
win._save_tool_settings()
check(win.settings.value("tools/show_controls") in (True, "true"), "saved")

v.viewport().repaint()
check(not ERRORS, ERRORS)
for i in range(win.tabs.count()):
    win.tabs.widget(i).doc.mark_saved()
win.close()
print(f"OK {passed} checks")
