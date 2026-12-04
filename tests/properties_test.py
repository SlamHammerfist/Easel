"""The Properties panel: it follows the current layer (pixel, text, group, adjustment, mask), its W / H / X / Y
boxes resize and move the layer exactly, Rotate / Flip / 90° and Align work on the whole layer with one undo
step each, and the quick-action buttons run the app's commands."""
import os
import sys
import tempfile

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

app = QApplication([])

from easel import imageops as ops
from easel.app import MainWindow
from easel.document import Document

passed = failed = 0


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


win = MainWindow()
win.resize(1300, 900)
win.show()
P = win.properties
check(win.sidebar.row_of("properties") is not None, "a Properties panel in the sidebar")
check(any("Open or create" in l.text() for l in P.findChildren(QLabel)), "with no image, it says so")

doc = Document(400, 300, "#ffffff")
win.add_document(doc)
win.sidebar.show_panel("properties")
app.processEvents()


def settle():
    P.timer.stop()
    P.refresh()
    app.processEvents()


def title():
    return P.findChild(QLabel, "propertiesTitle").text()


def paint_rect(x, y, w, h, color="red"):
    img = doc.layer.image
    p = QPainter(img)
    p.fillRect(x, y, w, h, QColor(color))
    p.end()
    doc.set_layer_image(img)


def vals():
    return tuple(P.fields[k].value() for k in ("w", "h", "x", "y") if k in P.fields)


def quick(key):
    return P.findChild(QPushButton, "quick_" + key)


settle()
check(title() == "Pixel Layer", "the background is a pixel layer")
check(vals() == (400, 300, 0, 0), "its size and position: the whole canvas")

# ------------------------------------------------------------------ a pixel layer
doc.add_layer()
settle()
check(not P.fields["w"].isEnabled() and P.empty_note.isVisibleTo(P), "an empty layer: nothing to transform")
paint_rect(50, 40, 100, 60)
settle()
check(vals() == (100, 60, 50, 40), "W, H, X, Y follow the layer's pixels")
check(P.fields["w"].isEnabled() and not P.empty_note.isVisibleTo(P), "and can be edited")
check(P.name_label.text() == doc.layer.name, "the layer's name is shown")
n = len(doc.undo_stack)
P.fields["w"].setValue(200)
settle()
check(doc.layer_bounds() == QRect(50, 40, 200, 120) and vals() == (200, 120, 50, 40),
      "W with Keep proportions: exactly 200 × 120, top-left stays")
check(len(doc.undo_stack) == n + 1 and doc.undo_stack[-1][0] == "Resize Layer", "one undo step, “Resize Layer”")
a = ops.to_array(doc.layer.image)
check((a[40:160, 50:250, 0] == 255).all() and (a[..., 3] > 0).sum() == 200 * 120, "solid, no soft spill")
P.link.setChecked(False)
P.fields["h"].setValue(60)
settle()
check(doc.layer_bounds() == QRect(50, 40, 200, 60), "without Keep proportions only H changes")
P.link.setChecked(True)
P.fields["x"].setValue(10)
settle()
check(doc.layer_bounds() == QRect(10, 40, 200, 60) and doc.undo_stack[-1][0] == "Move Layer", "X moves it")
P.fields["y"].setValue(200)
settle()
check(doc.layer_bounds() == QRect(10, 200, 200, 60), "Y moves it")
doc.undo()
settle()
check(doc.layer_bounds() == QRect(10, 40, 200, 60) and vals() == (200, 60, 10, 40), "undo, and the boxes follow")

# a selection doesn't limit the panel: it's the whole layer
sel = QPainterPath()
sel.addRect(QRectF(0, 0, 60, 60))
doc.set_selection(sel, "Select")
settle()
P.fields["x"].setValue(20)
settle()
check(doc.layer_bounds() == QRect(20, 40, 200, 60), "with a selection, the whole layer still moves")
check(P.align_note.text() == "Lines up with the selection.", "Align says it uses the selection")

# align
P.findChild(QPushButton, "prop_align_left").click()
settle()
check(doc.layer_bounds().x() == 0 and doc.undo_stack[-1][0] == "Align Layer", "Align Left to the selection")
P.findChild(QPushButton, "prop_align_bottom").click()
settle()
check(doc.layer_bounds().bottom() == 59, "Align Bottom to the selection")
doc.deselect()
settle()
check(P.align_note.text() == "Lines up with the canvas.", "without a selection, the canvas")
for key, want in (("right", lambda r: r.x() + r.width() == 400), ("top", lambda r: r.y() == 0),
                  ("hcentre", lambda r: r.x() == 100), ("vcentre", lambda r: r.y() == 120),
                  ("left", lambda r: r.x() == 0), ("bottom", lambda r: r.y() + r.height() == 300)):
    P.findChild(QPushButton, "prop_align_" + key).click()
    settle()
    check(want(doc.layer_bounds()), f"Align {key} to the canvas ({doc.layer_bounds()})")
check(doc.layer_bounds().size() == QRect(0, 0, 200, 60).size(), "aligning never changes the size")

# flip / rotate
doc.undo_stack.clear()
P.findChild(QPushButton, "prop_align_hcentre").click()
P.findChild(QPushButton, "prop_align_vcentre").click()
settle()
b = doc.layer_bounds()
paint_rect(b.x(), b.y(), 10, 10, "blue")          # a mark in the top-left corner
settle()
b0 = doc.layer_bounds()
P.findChild(QPushButton, "prop_flip_h").click()
settle()
a = ops.to_array(doc.layer.image)
blue = (a[..., 2] > 200) & (a[..., 0] < 50)
ys, xs = np.nonzero(blue)
check(doc.layer_bounds() == b0 and xs.min() >= b0.right() - 10 and doc.undo_stack[-1][0] == "Flip Layer Horizontal",
      "Flip H mirrors it in place")
P.findChild(QPushButton, "prop_flip_v").click()
settle()
a = ops.to_array(doc.layer.image)
ys, xs = np.nonzero((a[..., 2] > 200) & (a[..., 0] < 50))
check(doc.layer_bounds() == b0 and ys.min() >= b0.bottom() - 10, "Flip V")
P.findChild(QPushButton, "prop_rot_r").click()
settle()
r = doc.layer_bounds()
check(r.width() == 60 and r.height() == 200 and abs(r.center().x() - b0.center().x()) <= 1,
      "90° R turns it upright about its centre")
check(doc.undo_stack[-1][0] == "Rotate Layer 90°", "undo step “Rotate Layer 90°”")
P.findChild(QPushButton, "prop_rot_l").click()
settle()
check(doc.layer_bounds().size() == b0.size(), "90° L turns it back")
P.fields["angle"].setValue(45)
settle()
r = doc.layer_bounds()
check(r.width() > 180 and r.height() > 180 and P.fields["angle"].value() == 0,
      "typing an angle rotates it, and the box goes back to 0")
check(doc.undo_stack[-1][0] == "Rotate Layer 45°", "undo step “Rotate Layer 45°”")
doc.undo()
settle()

# quick actions are the app's commands
for key in ("transform", "sel_opaque", "layer_style", "liquify", "mask_reveal"):
    check(quick(key) is not None, f"pixel layer: quick action {key}")
for key in ("dup_layer", "clip", "image_size", "canvas_size", "trim", "crop_sel", "edit_text", "ungroup"):
    check(quick(key) is None, f"pixel layer: no {key} button (kept simple)")
check(P.findChild(QLabel, "propertiesTitle").text() == "Pixel Layer" and
      not any(l.text().endswith(" px") and "×" in l.text() for l in P.findChildren(QLabel)),
      "no separate canvas section while a layer is selected")
quick("sel_opaque").click()
check(doc.selection is not None and doc.selection_bounds() == doc.layer_bounds(), "Select Pixels")
check(quick("transform").isEnabled() == win.act_transform.isEnabled(), "buttons follow their commands' state")
doc.deselect()
app.processEvents()
quick("transform").click()
check(win.view.xform is not None, "Free Transform starts transforming")
win.view.cancel_transform()

# a mask
quick("mask_reveal").click()
settle()
check(doc.layer.mask is not None and quick("mask_delete") is not None and quick("mask_reveal") is None,
      "Add Mask; the mask actions appear")
check(doc.layer.editing_mask and "w" not in P.fields
      and any("editing the layer mask" in l.text() for l in P.findChildren(QLabel)),
      "while editing the new mask, the transform waits")
quick("mask_edit").click()
settle()
check(not doc.layer.editing_mask and "w" in P.fields, "Edit Mask off: back to the pixels and the transform")
quick("mask_delete").click()
settle()
check(doc.layer.mask is None and quick("mask_reveal") is not None, "Delete mask")

# ------------------------------------------------------------------ a text layer
from easel import text as textlib
from PySide6.QtCore import QPoint
doc.add_text_layer(dict(textlib.default_info(), text="Hello"))
if doc.layer.text is not None:
    settle()
    check(title() == "Text Layer" and quick("edit_text") is not None and quick("rasterize_text") is not None,
          "a text layer: its own quick actions")
    w0 = P.fields["w"].value()
    P.fields["w"].setValue(w0 * 2)
    settle()
    check(doc.layer.text is not None, "resizing text keeps it editable text")
    doc.undo()
else:
    print("(text layer checks skipped: couldn't make one here)")
win.set_tool("move")

# ------------------------------------------------------------------ a group
doc.set_active(1)
doc.group_layer()
settle()
check(title() == "Group" and quick("ungroup") is not None and quick("mask_reveal") is None,
      "a group: Ungroup, no mask row")
gb = doc.layer_bounds()
check(gb is not None and vals()[:2] == (gb.width(), gb.height()), "a group's box covers its layers")
P.fields["x"].setValue(gb.x() + 7)
settle()
check(doc.layer_bounds().x() == gb.x() + 7, "moving a group moves its layers")
doc.undo()
doc.undo()

# ------------------------------------------------------------------ an adjustment layer
win.adjust_layer_actions["invert"].trigger() if "invert" in win.adjust_layer_actions else \
    list(win.adjust_layer_actions.values())[0].trigger()
for d in app.topLevelWidgets():
    if d.isVisible() and d.inherits("QDialog"):
        d.accept()
settle()
if doc.layer.adjust is not None:
    check(title().startswith("Adjustment Layer: ") and "w" not in P.fields, "an adjustment layer: no transform")
    check(quick("edit_adjust") is not None, "Edit Adjustment")
else:
    print("(adjustment layer checks skipped)")

# ------------------------------------------------------------------ no layer selected: the canvas
doc.set_active(1)
settle()
win.layers.list.empty_clicked.emit()          # a click below the layers
settle()
check(not doc.layer_selected and title() == "Canvas", "with no layer selected, Properties shows the canvas")
check(P.name_label.text() == doc.title(), "and the image's name")
check(vals()[:2] == (400, 300) and "x" not in P.fields and "angle" not in P.fields,
      "W and H are the canvas size; no position or angle")
for key in ("image_size", "canvas_size", "trim", "crop_sel"):
    check(quick(key) is not None, f"canvas: quick action {key}")
check(quick("transform") is None and quick("mask_reveal") is None, "no layer actions")
n = len(doc.undo_stack)
P.fields["w"].setValue(800)
settle()
check((doc.width, doc.height) == (800, 600) and vals()[:2] == (800, 600) and not doc.layer_selected,
      "W with Keep proportions changes the canvas size (and stays on the canvas)")
check(doc.undo_stack[-1][0] == "Canvas Size", "one undo step, “Canvas Size”")
P.link.setChecked(False)
P.fields["h"].setValue(500)
settle()
check((doc.width, doc.height) == (800, 500), "without Keep proportions only H changes")
P.link.setChecked(True)
doc.undo()
doc.undo()
win.act_deselect_layers.trigger()
settle()
check((doc.width, doc.height) == (400, 300), "undo")
P.findChild(QPushButton, "prop_rot_r").click()
settle()
check((doc.width, doc.height) == (300, 400) and vals()[:2] == (300, 400), "90° R turns the whole image")
doc.undo()
win.act_deselect_layers.trigger()
settle()
before = ops.to_array(doc.composite())
P.findChild(QPushButton, "prop_flip_h").click()
settle()
check(np.array_equal(ops.to_array(doc.composite()), before[:, ::-1]), "Flip H flips the whole image")
doc.undo()
win.act_deselect_layers.trigger()
settle()

# nothing edits a layer while none is selected
n = len(doc.undo_stack)
win.act_fill_fg.trigger()
win.adjust_actions["invert"].trigger()
win.free_transform()
win.delete_key()
check(len(doc.undo_stack) == n and win.view.xform is None, "fills, filters, Free Transform and Delete wait")
check(not win.act_dup_layer.isEnabled() and not win.act_delete_layer.isEnabled() and not win.act_liquify.isEnabled(),
      "layer commands are greyed out")
check(not win.layers.blend.isEnabled() and not win.layers.buttons["delete"].isEnabled()
      and win.layers.buttons["add"].isEnabled(), "Layers panel: only adding layers and groups")
check(win.layers.list.currentRow() == -1 and not win.layers.list.selectedItems(), "no row highlighted")
win.set_tool("brush")
v = win.view
from PySide6.QtCore import QEvent, QPointF
from PySide6.QtGui import QMouseEvent
from PySide6.QtCore import Qt as _Qt
vp = v.to_view(QPointF(50, 50))
v.viewportEvent(QMouseEvent(QEvent.MouseButtonPress, vp, v.viewport().mapToGlobal(vp.toPoint()), _Qt.LeftButton,
                            _Qt.LeftButton, _Qt.NoModifier))
v.viewportEvent(QMouseEvent(QEvent.MouseButtonRelease, vp, v.viewport().mapToGlobal(vp.toPoint()), _Qt.LeftButton,
                            _Qt.NoButton, _Qt.NoModifier))
check(len(doc.undo_stack) == n and "No layer is selected" in win.st_hint.text(), "the brush says to pick a layer")
win.set_tool("move")
# choosing a layer again
win.layers.list.setCurrentRow(win.layers.list.count() - 1)
settle()
check(doc.layer_selected and doc.active == 0 and title() == "Pixel Layer", "clicking a layer selects it again")
win.act_deselect_layers.trigger()
settle()
win.layers.list.setCurrentRow(win.layers.list.count() - 1)      # the same layer as before
settle()
check(doc.layer_selected, "even the one that was selected before")
win.act_deselect_layers.trigger()
doc.add_layer()
settle()
check(doc.layer_selected and title() == "Pixel Layer", "a new layer is selected")
doc.undo()
check(win.act_deselect_layers.isEnabled(), "Select > Deselect Layers is ready again")

# another image
doc2 = Document(123, 45, "#000000")
win.add_document(doc2)
settle()
check(P.doc is doc2 and title() == "Pixel Layer", "switching images switches the panel")
win.tabs.setCurrentIndex(0)
settle()
check(P.doc is doc, "and back")

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
