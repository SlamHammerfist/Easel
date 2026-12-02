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

# "Keep proportions": width and height scale together from corners and edges; Shift frees them
from easel.canvas import _scale_quad
sq = [QPointF(0, 0), QPointF(100, 0), QPointF(100, 50), QPointF(0, 50)]
q = _scale_quad(sq, (0.5, 1), QPointF(50, 50), QPointF(50, 100), True, False)
check(near(q[0], QPointF(-50, 0)) and near(q[2], QPointF(150, 100)), f"bottom edge, locked {q}")
q = _scale_quad(sq, (1, 0.5), QPointF(100, 25), QPointF(150, 25), True, False)
check(near(q[0], QPointF(0, -12.5)) and near(q[2], QPointF(150, 62.5)), f"right edge, locked {q}")
q = _scale_quad(sq, (0.5, 1), QPointF(50, 50), QPointF(50, 100), False, False)
check(near(q[0], QPointF(0, 0)) and near(q[2], QPointF(100, 100)), f"bottom edge, free {q}")

win.set_tool("move")
check(win.opts.show_controls, "controls still on")
mlock = [c for c in win.opts_bar.findChildren(QCheckBox) if c.text() == "Keep proportions"]
check(mlock and not mlock[0].isChecked(), "lock on the Move tool bar, off")
mlock[0].setChecked(True)
check(win.opts.keep_aspect, "ticking it on the Move bar sets the lock")
r = v._controls_rect()
w0, h0 = r.width(), r.height()
win.opts.set(keep_aspect=True)
# corner dragged mostly sideways still scales the height to match
drag(v, r.bottomRight().toTuple(), (r.right() + 40, r.bottom() + 2))
lockbox = [c for c in win.opts_bar.findChildren(QCheckBox) if c.text() == "Keep proportions"]
check(lockbox and lockbox[0].isChecked(), "lock shown, on, in the Free Transform bar")
q = v.xform["quad"]
sw, sh = (q[1].x() - q[0].x()) / w0, (q[3].y() - q[0].y()) / h0
check(abs(sw - sh) < 0.01 and sw > 1.1, f"locked corner: {sw:.3f} x {sh:.3f}")
v.cancel_transform()
# an edge resizes both
r = v._controls_rect()
drag(v, (r.center().x(), r.bottom()), (r.center().x(), r.bottom() + 30))
q = v.xform["quad"]
sw, sh = (q[1].x() - q[0].x()) / w0, (q[3].y() - q[0].y()) / h0
check(abs(sw - sh) < 0.01 and sh > 1.1, f"locked edge: {sw:.3f} x {sh:.3f}")
v.cancel_transform()
# Shift frees it for one drag
r = v._controls_rect()
drag(v, r.bottomRight().toTuple(), (r.right() + 40, r.bottom() + 2), mods=Qt.ShiftModifier)
q = v.xform["quad"]
sw, sh = (q[1].x() - q[0].x()) / w0, (q[3].y() - q[0].y()) / h0
check(sw > 1.1 and abs(sh - 1) < 0.1, f"Shift frees it: {sw:.3f} x {sh:.3f}")
lockbox[0].setChecked(False)
check(not win.opts.keep_aspect, "unticking turns it off")
v.cancel_transform()
win._save_tool_settings()
check(win.settings.value("tools/keep_aspect") in (False, "false"), "lock saved")

# the options bar keeps one height, so the canvas doesn't jump when tools change
from easel.app import TOOLS


def canvas_top():
    for _ in range(3):
        app.processEvents()
    return v.mapTo(win, v.rect().topLeft()).y(), v.viewport().height()


for theme in range(2):
    seen = set()
    for t in TOOLS:
        win.set_tool(t)
        seen.add(canvas_top())
    win.set_tool("move")
    v.begin_transform()
    seen.add(canvas_top())
    v.cancel_transform()
    win.set_tool("text")
    v.begin_text(QPointF(50, 50))
    seen.add(canvas_top())
    v.cancel_text()
    check(len(seen) == 1, f"canvas stays put across tools (theme {theme}): {sorted(seen)}")
    win.toggle_theme()

v.viewport().repaint()
check(not ERRORS, ERRORS)
for i in range(win.tabs.count()):
    win.tabs.widget(i).doc.mark_saved()
win.close()
print(f"OK {passed} checks")
