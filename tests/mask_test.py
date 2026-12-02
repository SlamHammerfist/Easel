"""Layer masks: add, paint, fill, filter, move, transform, toggle, apply, undo, and .ora round trip."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPainterPath
from PySide6.QtWidgets import QApplication

from easel import fileio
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


def drag(v, a, b, steps=8):
    mouse(v, "press", a)
    for i in range(1, steps + 1):
        mouse(v, "move", (a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps))
    mouse(v, "release", b)


doc = Document(200, 100, "#ffffff")
v = win.add_document(doc)
app.processEvents()
v.fit()
comp = lambda x, y: doc.flattened().pixelColor(x, y)

# a red layer over the white background
doc.add_layer()
win.opts.set_color(QColor("#ff0000"))
win.fill_selection(False)
check(comp(50, 50).name() == "#ff0000", "red layer")
red_key = doc.layer.image.cacheKey()

# Hide All: layer disappears, pixels untouched, now editing the mask
win.act_mask_hide.trigger()
check(doc.layer.mask is not None and doc.editing_mask, "mask added and targeted")
check(comp(50, 50).name() == "#ffffff", "hide all hides the layer")
check(doc.layer.image.cacheKey() == red_key, "pixels untouched by the mask")
check(win.act_mask_edit.isChecked() and not win.act_mask_reveal.isEnabled(), "menu state")

# brush in white on the mask reveals; the colour never lands on the layer
win.opts.set_color(QColor("#ffffff"))
win.set_tool("brush")
win.opts.set(size=10, hardness=1.0, opacity=1.0)
drag(v, (20, 50), (80, 50))
check(comp(50, 50).name() == "#ff0000", "white paint on the mask reveals")
check(comp(50, 80).name() == "#ffffff", "elsewhere stays hidden")
check(doc.layer.image.cacheKey() == red_key, "painting the mask leaves the pixels alone")
check(doc.layer.mask.pixelColor(50, 50).name() == "#ffffff", "mask stores white")

# coloured paint on the mask is stored as grey (its brightness)
win.opts.set_color(QColor("#00ff00"))
drag(v, (150, 20), (150, 30))
g = doc.layer.mask.pixelColor(150, 25)
check(g.red() == g.green() == g.blue() and 130 < g.red() < 170, f"green stored as grey: {g.name()}")

# eraser on a mask paints the background colour (white = reveal)
win.set_tool("eraser")
drag(v, (120, 80), (130, 80))
check(comp(125, 80).name() == "#ff0000", "eraser on the mask reveals")

# undo/redo restore the mask
doc.undo()
check(comp(125, 80).name() == "#ffffff", "undo eraser on mask")
doc.redo()
check(comp(125, 80).name() == "#ff0000", "redo eraser on mask")

# fill on the mask (bucket + Edit > Fill) and Invert adjustment work on the mask
win.opts.set_color(QColor("#000000"))
win.fill_selection(False)
check(comp(50, 50).name() == "#ffffff", "fill mask black hides everything")
win.instant("invert")
check(comp(50, 50).name() == "#ff0000" and doc.layer.image.cacheKey() == red_key, "invert acts on the mask")

# a selection limits mask edits
path = QPainterPath()
path.addRect(0, 0, 100, 100)
doc.set_selection(path)
win.fill_selection(False)    # black inside the left half
doc.deselect()
check(comp(50, 50).name() == "#ffffff" and comp(150, 50).name() == "#ff0000", "fill limited by selection")

# switch to the pixels: painting now changes the layer, not the mask
win.toggle_edit_mask()
check(not doc.editing_mask and not win.act_mask_edit.isChecked(), "editing pixels again")
win.set_tool("brush")
win.opts.set_color(QColor("#0000ff"))
drag(v, (150, 10), (170, 10))
check(comp(160, 10).name() == "#0000ff", "paint on pixels shows through the white part of the mask")
mask_before = doc.layer.mask.cacheKey()
check(doc.layer.image.cacheKey() != red_key, "pixels changed")

# disable / enable mask
doc.set_mask_enabled(False)
check(comp(50, 50).name() == "#ff0000", "disabled mask shows everything")
doc.set_mask_enabled(True)
check(comp(50, 50).name() == "#ffffff", "re-enabled mask hides again")

# moving the whole layer carries its mask along
win.set_tool("move")
drag(v, (150, 50), (140, 50))
check(comp(140, 50).name() == "#ff0000" and comp(40, 50).name() == "#ffffff", "move carries the mask")
check(comp(195, 50).name() == "#ffffff", "uncovered area of a moved layer is empty")
doc.undo()
check(doc.layer.mask.cacheKey() == mask_before, "undo move restores the mask")

# layer transform carries the mask; whole-image ops transform masks
doc.flip(True)
check(comp(150, 50).name() == "#ffffff" and comp(50, 50).name() == "#ff0000", "flip image flips the mask")
doc.undo()
doc.resize_canvas(300, 100, 0.0, 0.5)
check(doc.layer.mask.width() == 300 and doc.layer.mask.pixelColor(250, 50).name() == "#ffffff",
      "canvas size grows the mask with white")
doc.undo()

# duplicate keeps the mask (independent copy)
doc.duplicate_layer()
check(doc.layer.mask is not None and doc.layer.mask.cacheKey() == doc.layers[doc.active - 1].mask.cacheKey(),
      "duplicate copies the mask")
doc.delete_layer()

# .ora round trip keeps masks and their on/off state
doc.set_mask_enabled(False)
ora = os.path.join(tmp, "m.ora")
fileio.save_ora(doc, ora)
d2 = fileio.load(ora)
check(d2.layers[1].mask is not None and not d2.layers[1].mask_enabled, "mask saved with its state")
check(d2.layers[1].mask.pixelColor(50, 50) == doc.layers[1].mask.pixelColor(50, 50), "mask pixels saved")
doc.set_mask_enabled(True)
fileio.save_ora(doc, ora)
d2 = fileio.load(ora)
check(d2.flattened().pixelColor(50, 50) == doc.flattened().pixelColor(50, 50)
      and d2.flattened().pixelColor(150, 50) == doc.flattened().pixelColor(150, 50), "masked composite after load")
check(fileio.load(ora).layers[0].mask is None, "unmasked layer stays unmasked")

# load mask as selection
doc.selection_from_mask()
b = doc.selection.boundingRect()
check(b.left() >= 99 and b.right() <= 201, f"selection from mask covers the shown area: {b}")
doc.deselect()

# merge down bakes the mask
n = len(doc.layers)
expect = doc.flattened().pixelColor(50, 50), doc.flattened().pixelColor(150, 50)
doc.merge_down()
check(len(doc.layers) == n - 1 and doc.layers[0].mask is None, "merged")
check((comp(50, 50), comp(150, 50)) == expect, "merge down keeps the masked look")
doc.undo()

# apply mask bakes it into the pixels; delete just drops it
doc.set_active(1)
doc.delete_mask(apply=True)
check(doc.layer.mask is None and comp(50, 50).name() == "#ffffff" and doc.layer.image.pixelColor(50, 50).alpha() == 0,
      "apply mask")
doc.undo()
doc.delete_mask()
check(doc.layer.mask is None and comp(50, 50).name() == "#ff0000", "delete mask")
doc.undo()

# Reveal Selection: selected area shown, rest hidden
doc.delete_mask()
path = QPainterPath()
path.addRect(0, 0, 100, 100)
doc.set_selection(path)
win.add_mask(True)
check(comp(50, 50).name() == "#ff0000" and comp(150, 50).name() == "#ffffff", "reveal selection")
check(not doc.has_selection(), "selection consumed by the mask")

# layers panel: clicking the thumbnails switches the target; shift+click toggles
win.layers.refresh()
app.processEvents()
lst = win.layers.list
item = lst.item(0)   # top row = top layer
from easel.panels import thumb_rects
img_r, mask_r = thumb_rects(lst.visualItemRect(item), True)


def click(pt, mods=Qt.NoModifier):
    for t in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
        e = QMouseEvent(t, pt, lst.viewport().mapToGlobal(pt.toPoint()), Qt.LeftButton,
                        Qt.LeftButton if t == QEvent.MouseButtonPress else Qt.NoButton, mods)
        QApplication.sendEvent(lst.viewport(), e)


click(img_r.center())
check(not doc.editing_mask, "click pixels thumbnail")
click(mask_r.center())
check(doc.editing_mask, "click mask thumbnail")
click(mask_r.center(), Qt.ShiftModifier)
check(not doc.layer.mask_enabled, "shift+click disables the mask")
click(mask_r.center(), Qt.ShiftModifier)
check(doc.layer.mask_enabled, "shift+click enables it again")
win.layers.buttons["mask"].click()
check(not doc.editing_mask, "mask button toggles the target")

win.grab().save(os.path.join(tmp, "mask_shot.png"))
check(not ERRORS, ERRORS)
print("screenshot", os.path.join(tmp, "mask_shot.png"))
for i in range(win.tabs.count()):
    win.tabs.widget(i).doc.mark_saved()
win.close()
print(f"OK {passed} checks")
