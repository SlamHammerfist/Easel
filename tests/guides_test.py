"""Rulers, guides and snapping: dragging guides out of the rulers, moving and removing them with the Move
tool, undo, snapping the tools to guides / the canvas / other layers, guides following whole-image changes,
and guides saved in .ora files and recovery copies."""
import os
import sys
import tempfile
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QMouseEvent, QPainter
from PySide6.QtWidgets import QApplication

app = QApplication([])

from easel import dialogs as dlg
from easel import fileio
from easel import recovery as reclib
from easel.app import MainWindow
from easel.canvas import RULER, GUIDE_COLOR
from easel.document import Document, new_image

passed = failed = 0


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


def mouse(v, kind, pt, mods=Qt.NoModifier):
    """A mouse event on the canvas at a document point."""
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


def ruler_drag(v, ruler, to_view_pts):
    """Press on a ruler, move through view positions (relative to the canvas viewport), release at the last."""
    def ev(t, vpos):
        g = v.viewport().mapToGlobal(vpos.toPoint())
        local = ruler.mapFromGlobal(g)
        return QMouseEvent(t, QPointF(local), QPointF(g), Qt.LeftButton if t != QEvent.MouseMove else Qt.NoButton,
                           Qt.NoButton if t == QEvent.MouseButtonRelease else Qt.LeftButton, Qt.NoModifier)
    start = QPointF(ruler.mapTo(v.viewport(), ruler.rect().center()))
    ruler.mousePressEvent(ev(QEvent.MouseButtonPress, start))
    for p in to_view_pts:
        ruler.mouseMoveEvent(ev(QEvent.MouseMove, p))
    ruler.mouseReleaseEvent(ev(QEvent.MouseButtonRelease, to_view_pts[-1]))


win = MainWindow()
win.settings.setValue("auto_update", False)
win.resize(1300, 850)
win.show()
app.processEvents()
P = win.view_prefs
A = win.view_pref_actions

# ------------------------------------------------------------------ defaults and rulers
check(not P.rulers and P.guides and not P.lock_guides and P.snap and P.snap_guides and P.snap_canvas
      and P.snap_layers, "defaults: no rulers; guides shown; snapping to everything")
doc = Document(400, 300, "#ffffff")
v = win.add_document(doc, fit=False)
app.processEvents()
v.set_zoom(1.0)
app.processEvents()
check(v.viewportMargins().left() == 0 and not v.ruler_h.isVisible(), "no rulers to begin with")
A["rulers"].trigger()
app.processEvents()
check(P.rulers and v.viewportMargins().left() == RULER and v.viewportMargins().top() == RULER, "Ctrl+R shows them")
check(v.ruler_h.isVisible() and v.ruler_v.isVisible() and v.ruler_corner.isVisible(), "top, left and the corner")
g = v.viewport().geometry()
check(v.ruler_h.geometry().bottom() + 1 == g.top() and v.ruler_v.geometry().right() + 1 == g.left(),
      "sitting right against the canvas")
check(win.settings.value("rulers", False, bool) is True, "and it's remembered")
check(v.ruler_h.grab().width() == g.width(), "the ruler paints")

# ------------------------------------------------------------------ dragging guides out of the rulers
ruler_drag(v, v.ruler_h, [v.to_view(QPointF(50, 60)), v.to_view(QPointF(80, 100.3))])
check(doc.guides == [("h", 100.0)], "dragging down from the top ruler adds a horizontal guide")
check(doc.dirty and doc.history_labels()[0][-1] == "New Guide", "as an undo step")
ruler_drag(v, v.ruler_v, [v.to_view(QPointF(120, 50)), v.to_view(QPointF(150, 50))])
check(doc.guides[-1] == ("v", 150.0), "and from the left ruler a vertical one")
ruler_drag(v, v.ruler_v, [v.to_view(QPointF(120, 50)), QPointF(-5, 40)])
check(len(doc.guides) == 2, "letting go back over the ruler adds nothing")
# guide drags snap to the canvas centre (not to other guides)
ruler_drag(v, v.ruler_v, [v.to_view(QPointF(196, 30))])
check(doc.guides[-1] == ("v", 200.0), "a guide snaps to the canvas centre")
doc.undo()
check(len(doc.guides) == 2, "undo removes it")
doc.redo()
check(len(doc.guides) == 3, "redo puts it back")
doc.undo()

# they're drawn
v.viewport().repaint()
img = v.viewport().grab().toImage()
gv = v.to_view(QPointF(10, 100))
c = img.pixelColor(int(gv.x()) + 5, int(gv.y()))
check(abs(c.blue() - GUIDE_COLOR.blue()) < 40 and c.red() < 80, f"guides are drawn ({c.name()})")

# ------------------------------------------------------------------ moving and removing with the Move tool
win.set_tool("move")
layer_before = doc.layer.image.copy()
drag(v, (30, 100), (30, 140))
check(doc.guides[0] == ("h", 140.0), "the Move tool drags a guide")
check(doc.layer.image == layer_before, "without moving the layer")
check(doc.history_labels()[0][-1] == "Move Guide", "an undo step")
drag(v, (150, 200), (150, 200))
check(doc.guides[1] == ("v", 150.0) and doc.history_labels()[0][-1] == "Move Guide", "a click doesn't move it")
# dragging it off the image (onto the ruler) removes it
mouse(v, "press", (150, 30))
off = v.to_view(QPointF(150, 30))
e = QMouseEvent(QEvent.MouseMove, QPointF(-8, off.y()), QPointF(v.viewport().mapToGlobal(off.toPoint())),
                Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
v.viewportEvent(e)
e = QMouseEvent(QEvent.MouseButtonRelease, QPointF(-8, off.y()), QPointF(v.viewport().mapToGlobal(off.toPoint())),
                Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
v.viewportEvent(e)
check(doc.guides == [("h", 140.0)], "dragging a guide back onto the ruler removes it")
check(doc.history_labels()[0][-1] == "Delete Guide", "as an undo step")
doc.undo()
check(len(doc.guides) == 2, "undo brings it back")

# locked guides stay put (the Move tool moves the layer instead)
A["lock_guides"].trigger()
doc.add_layer("Dot", new_image(400, 300))
p = QPainter(doc.layer.image)
p.fillRect(10, 10, 20, 20, QColor("#ff0000"))
p.end()
doc.changed.emit(doc.rect)
P.set(snap=False)
drag(v, (30, 140), (30, 150))
check(doc.guides[0] == ("h", 140.0), "a locked guide doesn't move")
check(doc.history_labels()[0][-1] == "Move", "the layer moves instead")
doc.undo()
A["lock_guides"].trigger()
P.set(snap=True)

# hidden guides can't be grabbed, and new ones show them again
A["guides"].trigger()
check(not P.guides, "Ctrl+; hides guides")
check(v._guide_hit(v.to_view(QPointF(30, 140))) is None, "hidden guides can't be grabbed")
ruler_drag(v, v.ruler_h, [v.to_view(QPointF(50, 250))])
check(P.guides and A["guides"].isChecked() and doc.guides[-1] == ("h", 250.0), "dragging out a guide shows them")
doc.undo()

# ------------------------------------------------------------------ snapping
# guides now: h 140, v 150. The "Dot" layer holds a 20x20 square at (10, 10).
win.set_tool("rect_select")
drag(v, (146, 136), (215, 223))
b = doc.selection.boundingRect()
check((b.left(), b.top()) == (150, 140), f"a marquee snaps to guides ({b})")
check(b.right() == 215 and b.bottom() == 223, "only when it's close")
check(v._snap_hits == [], "the snap marks go away after the drag")
drag(v, (196, 145), (395, 296))
b = doc.selection.boundingRect()
check((b.left(), b.right(), b.bottom()) == (200, 400, 300), f"and to the canvas centre and edges ({b})")
drag(v, (33, 34), (60, 60))
b = doc.selection.boundingRect()
check((b.left(), b.top()) == (30, 30), f"and to another layer's edges ({b})")
A["snap"].trigger()
check(not P.snap and not A["snap_layers"].isEnabled(), "Ctrl+Shift+; turns snapping off")
drag(v, (146, 136), (215, 223))
b = doc.selection.boundingRect()
check((b.left(), b.top()) == (146, 136), "and then nothing snaps")
A["snap"].trigger()
A["snap_guides"].trigger()
drag(v, (146, 136), (215, 223))
b = doc.selection.boundingRect()
check((b.left(), b.top()) == (146, 136), "Snap To > Guides off: guides don't pull")
A["snap_guides"].trigger()
doc.deselect()

# Move tool: the layer's content snaps by its edges or centre
win.set_tool("move")
drag(v, (20, 20), (157, 146))          # the square at (10, 10) would land at (147, 136): snaps to (150, 140)
r = v._layer_bounds(doc.active)
check(r.left() == 150 and r.top() == 140, f"moving a layer snaps its edges to guides ({r})")
doc.undo()
drag(v, (20, 20), (201, 60))           # its centre would be at x 201: snaps to the canvas centre
r = v._layer_bounds(doc.active)
check(r.center().x() == 200 and r.top() == 50, f"or its centre to the canvas centre ({r})")
doc.undo()
drag(v, (20, 20), (157, 146), mods=Qt.ShiftModifier)    # Shift: horizontal only, still snapping across
r = v._layer_bounds(doc.active)
check(r.left() == 150 and r.top() == 10, f"Shift keeps it level and still snaps sideways ({r})")
doc.undo()

# Free Transform: dragging a handle snaps the handle
v.begin_transform()
mouse(v, "press", (30, 30))
mouse(v, "move", (90, 90))
mouse(v, "move", (147, 137))
mouse(v, "release", (147, 137))
q = v.xform["quad"]
check(abs(q[2].x() - 150) < 1e-6 and abs(q[2].y() - 140) < 1e-6, f"a Free Transform handle snaps ({q[2]})")
v.cancel_transform()

# shapes
doc.set_active(0)
win.set_tool("rect")
win.opts.set(shape_mode="fill")
drag(v, (152, 143), (197, 197))
bg = doc.layers[0].image
check(bg.pixelColor(151, 141) != QColor("#ffffff") and bg.pixelColor(149, 141) == QColor("#ffffff")
      and bg.pixelColor(151, 139) == QColor("#ffffff"), "a shape's corner snaps to where guides cross")
check(bg.pixelColor(199, 160) != QColor("#ffffff") and bg.pixelColor(200, 160) == QColor("#ffffff"),
      "and its far side to the canvas centre")
doc.undo()

# ------------------------------------------------------------------ whole-image changes carry guides
doc.guides = [("h", 140.0), ("v", 150.0)]
doc.crop(QRectF(50, 40, 300, 200).toRect())
check(doc.guides == [("h", 100.0), ("v", 100.0)], f"cropping shifts guides ({doc.guides})")
doc.undo()
check(doc.guides == [("h", 140.0), ("v", 150.0)], "undo puts them back")
doc.rotate(90)       # 400x300 -> 300x400; a vertical guide at x becomes horizontal at y = x
check(sorted(doc.guides) == sorted([("v", 160.0), ("h", 150.0)]), f"rotating turns them ({doc.guides})")
doc.undo()
doc.flip(True)
check(("v", 250.0) in doc.guides and ("h", 140.0) in doc.guides, f"flipping mirrors them ({doc.guides})")
doc.undo()
doc.resize_image(800, 600)
check(sorted(doc.guides) == sorted([("h", 280.0), ("v", 300.0)]), f"image size scales them ({doc.guides})")
doc.undo()
doc.resize_canvas(500, 400)        # centred: +50, +50
check(sorted(doc.guides) == sorted([("h", 190.0), ("v", 200.0)]), f"canvas size shifts them ({doc.guides})")
doc.undo()

# ------------------------------------------------------------------ saved with the image
path = os.path.join(tmp, "g.ora")
fileio.save_ora(doc, path)
with zipfile.ZipFile(path) as z:
    xml = z.read("stack.xml").decode()
check("guides" in xml, "guides are written to the .ora")
back = fileio.load_ora(path)
check(back.guides == doc.guides, "and read back")
check(fileio.load_ora(path).history_labels()[0] == ["Open"], "loading them isn't an undo step")
plain = Document(10, 10, "#ffffff")
fileio.save_ora(plain, path)
with zipfile.ZipFile(path) as z:
    check("guides" not in z.read("stack.xml").decode(), "no guides: nothing extra written")
check(reclib.snapshot(doc).guides == doc.guides, "recovery copies keep them")

# ------------------------------------------------------------------ New Guide / Clear Guides
def fill_dialog():
    w = QApplication.activeModalWidget()
    if not isinstance(w, dlg.NewGuideDialog):
        QTimer.singleShot(20, fill_dialog)
        return
    w.orient.button(1).setChecked(True)
    w.pos.setValue(77)
    w.accept()


n = len(doc.guides)
QTimer.singleShot(0, fill_dialog)
win.new_guide()
check(len(doc.guides) == n + 1 and doc.guides[-1] == ("h", 77.0), "View > New Guide adds one at an exact place")
win.clear_guides()
check(doc.guides == [] and doc.history_labels()[0][-1] == "Clear Guides", "Clear Guides removes them all")
doc.undo()
check(len(doc.guides) == n + 1, "undoably")

# turning rulers off takes the margin away again
A["rulers"].trigger()
app.processEvents()
check(v.viewportMargins().left() == 0 and not v.ruler_h.isVisible(), "Ctrl+R again hides the rulers")

# a second image shares the view settings
v2 = win.add_document(Document(100, 100, "#ffffff"))
A["rulers"].trigger()
app.processEvents()
check(v2.ruler_h.isVisible() and v.viewportMargins().left() == RULER, "every open image follows the rulers setting")

win.settings.setValue("rulers", False)
print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
