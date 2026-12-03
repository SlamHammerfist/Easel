"""Layer groups: making and ungrouping them, how they draw (pass through or isolated), moving layers in and
out, the Layers panel rows, the Move tool, merging, undo and .ora files."""
import os
import sys
import tempfile
import zipfile
import xml.etree.ElementTree as ET

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QTransform
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from easel import fileio
from easel import imageops as ops
from easel.app import MainWindow
from easel.document import PASS, Document, new_image
from easel.panels import arrow_rect

app = QApplication(sys.argv)
ERRORS = []
sys.excepthook = lambda *a: (ERRORS.append(a), sys.__excepthook__(*a))
passed = 0


def check(cond, what):
    global passed
    if not cond:
        raise AssertionError(what)
    passed += 1


def solid(d, color, rect):
    img = new_image(d.width, d.height)
    p = QPainter(img)
    p.fillRect(*rect, QColor(color))
    p.end()
    return img


def tree(d):
    """The layer list top first, indented by group, groups ending in '/'."""
    return [("  " * d.depth(i)) + l.name + ("/" if l.is_group else "") for i, l in enumerate(d.layers)][::-1]


def px(d, x, y):
    return tuple(int(c) for c in ops.to_array(d.composite())[y, x, :3])


def idx(d, name):
    return next(i for i, l in enumerate(d.layers) if l.name == name)


def sample():
    """Background, Red (top-left), and a group "G" holding Green (middle) and Blue (bottom-right)."""
    d = Document(100, 100, "#ffffff")
    d.add_layer("Red", solid(d, "#ff0000", (0, 0, 50, 50)))
    d.add_layer("Green", solid(d, "#00ff00", (25, 25, 50, 50)))
    d.group_layer()
    d.layer.name = "G"
    d.add_layer("Blue", solid(d, "#0000ff", (60, 60, 30, 30)))
    return d


# ------------------------------------------------------------------ structure
d = sample()
check(tree(d) == ["G/", "  Blue", "  Green", "Red", "Background"], f"group with two layers ({tree(d)})")
check(d.undo_stack[-2][0] == "Group Layers", "Group Layers is an undo step")
g = idx(d, "G")
check(d.layers[g].is_group and d.layers[g].blend == PASS, "groups start as Pass Through")
check(d.children(g) == [idx(d, "Green"), idx(d, "Blue")] and d.block_start(g) == idx(d, "Green"), "children and block")
check(d.depth(idx(d, "Blue")) == 1 and d.depth(idx(d, "Red")) == 0, "depth")
check(px(d, 70, 70) == (0, 0, 255) and px(d, 30, 30) == (0, 255, 0) and px(d, 10, 10) == (255, 0, 0),
      "a pass-through group draws like ungrouped layers")
plain = ops.to_array(d.composite())

# hiding, opacity, blend
d.set_layer_props(g, "Hide Layer", visible=False)
check(px(d, 70, 70) == (255, 255, 255) and px(d, 10, 10) == (255, 0, 0), "hiding the group hides its layers")
check(not d.shown(idx(d, "Blue")) and d.layers[idx(d, "Blue")].visible, "they count as hidden, but keep their own eye")
d.set_layer_props(g, "Show Layer", visible=True, opacity=0.5)
r = px(d, 60, 30)
check(abs(r[0] - 128) <= 2 and r[1] == 255 and abs(r[2] - 128) <= 2, f"group opacity applies to it as a whole {r}")
r = px(d, 40, 40)            # green over red inside... red is outside the group: green is 50% over red
check(abs(r[0] - 128) <= 2 and abs(r[1] - 128) <= 2 and r[2] <= 2, "the group's layers are made first, then faded")
d.set_layer_props(g, "Blend Mode", opacity=1.0, blend="multiply")
check(px(d, 40, 40) == (0, 0, 0) and px(d, 60, 30) == (0, 255, 0), "group blend mode")
d.set_layer_props(g, "Blend Mode", blend=PASS)
d.end_prop_edit()
check(np.array_equal(ops.to_array(d.composite()), plain), "back to how it was")

# adjustment layers: pass through reaches below, an isolated group keeps it inside
d.set_active(idx(d, "Blue"))
d.add_adjustment_layer("invert")
check(tree(d)[:2] == ["G/", "  Invert"], "a new layer goes in the group, above the active one")
check(px(d, 10, 10) == (0, 255, 255), "Pass Through: an adjustment in the group changes what's below the group too")
d.set_layer_props(idx(d, "G"), "Blend Mode", blend="normal")
check(px(d, 10, 10) == (255, 0, 0) and px(d, 70, 70) == (255, 255, 0), "Normal: it changes only the group's layers")
d.undo()
d.undo()
check(tree(d)[:2] == ["G/", "  Blue"], "undo")

# new layers, new / empty groups
d.set_active(idx(d, "G"))
d.add_layer("Top")
check(tree(d)[:2] == ["G/", "  Top"], "a new layer with an open group selected goes inside, at the top")
d.undo()
d.set_collapsed(idx(d, "G"), True)
d.add_layer("Above")
check(tree(d)[:2] == ["Above", "G/"], "with a folded group selected it goes above the group")
d.undo()
d.set_collapsed(idx(d, "G"), False)
d.set_active(idx(d, "Red"))
d.new_group()
check(tree(d) == ["G/", "  Blue", "  Green", "Group 1/", "Red", "Background"] and d.layer.is_group,
      f"New Group makes an empty group ({tree(d)})")
check(d.children(d.active) == [] and np.array_equal(ops.to_array(d.composite()), plain), "an empty group draws nothing")
d.undo()

# moving: raise / lower step over whole groups and in and out of them
d = sample()
d.set_active(idx(d, "Red"))
d.raise_layer()
check(tree(d) == ["Red", "G/", "  Blue", "  Green", "Background"], f"Bring Forward jumps over a group ({tree(d)})")
d.lower_layer()
check(tree(d) == ["G/", "  Blue", "  Green", "Red", "Background"], "Send Backward too")
d.set_active(idx(d, "Blue"))
d.raise_layer()
check(tree(d) == ["Blue", "G/", "  Green", "Red", "Background"], "the top layer of a group steps out above it")
d.undo()
d.set_active(idx(d, "Green"))
d.lower_layer()
check(tree(d) == ["G/", "  Blue", "Green", "Red", "Background"], "the bottom layer steps out below it")
d.undo()
d.set_active(idx(d, "G"))
d.lower_layer()
d.lower_layer()
check(tree(d) == ["Red", "Background", "G/", "  Blue", "  Green"], f"a group moves with its layers ({tree(d)})")
d.lower_layer()
check(tree(d) == ["Red", "Background", "G/", "  Blue", "  Green"], "and stops at the bottom")
d.undo()
d.undo()

# place: above / below / into, and never into itself
d.place(idx(d, "Red"), idx(d, "G"), "into")
check(tree(d) == ["G/", "  Red", "  Blue", "  Green", "Background"], "dropping onto a group puts it at the top inside")
d.place(idx(d, "Red"), idx(d, "Green"), "below")
check(tree(d) == ["G/", "  Blue", "  Green", "  Red", "Background"], "below a layer in a group stays in the group")
d.place(idx(d, "Red"), idx(d, "G"), "below")
check(tree(d) == ["G/", "  Blue", "  Green", "Red", "Background"], "below the group takes it out")
d.set_active(idx(d, "Red"))
d.group_layer()
inner = d.active
d.place(inner, idx(d, "G"), "into")
check(tree(d) == ["G/", "  Group 1/", "    Red", "  Blue", "  Green", "Background"], f"groups nest ({tree(d)})")
n = len(d.undo_stack)
check(not d.place(idx(d, "G"), idx(d, "Red"), "above") and not d.place(idx(d, "G"), idx(d, "Group 1"), "into") and
      len(d.undo_stack) == n, "a group can't go inside itself")
check(px(d, 10, 10) == (255, 0, 0), "nested groups draw")
d.set_layer_props(idx(d, "G"), "Hide", visible=False)
check(px(d, 10, 10) == (255, 255, 255) and not d.shown(idx(d, "Red")), "hiding the outer group hides the inner layers")
d.undo()

# duplicate, delete, merge, ungroup
d = sample()
d.set_active(idx(d, "G"))
d.duplicate_layer()
check(tree(d) == ["G copy/", "  Blue", "  Green", "G/", "  Blue", "  Green", "Red", "Background"],
      "duplicating a group copies its layers")
uids = [l.uid for l in d.layers]
check(len(set(uids)) == len(uids), "with new ids, so the copies are separate")
check(d.children(idx(d, "G copy")) == [idx(d, "G copy") - 2, idx(d, "G copy") - 1], "the copies belong to the copy")
d.delete_layer()
check(tree(d) == ["G/", "  Blue", "  Green", "Red", "Background"] and d.undo_stack[-1][0] == "Delete Group",
      "deleting a group deletes its layers")
d.set_active(idx(d, "G"))
before = ops.to_array(d.composite())
check(d.can_merge_down(), "a group can be merged")
d.merge_down()
check(tree(d) == ["G", "Red", "Background"] and not d.layer.is_group and d.undo_stack[-1][0] == "Merge Group",
      "Merge Group makes one layer")
check(np.array_equal(ops.to_array(d.composite()), before), "that looks the same")
d.undo()
d.set_active(idx(d, "Green"))
check(not d.can_merge_down(), "the bottom layer of a group doesn't merge into a layer outside it")
d.set_active(idx(d, "Blue"))
check(d.can_merge_down(), "layers in the same group merge")
d.set_active(idx(d, "G"))
d.ungroup()
check(tree(d) == ["Blue", "Green", "Red", "Background"] and d.undo_stack[-1][0] == "Ungroup Layers", "Ungroup")
check(np.array_equal(ops.to_array(d.composite()), before), "and it still looks the same")
d.undo()
d.set_layer_props(idx(d, "Green"), "Hide", visible=False)
d.end_prop_edit()
shown = ops.to_array(d.composite())
d.merge_visible()
check(tree(d) == ["Merged", "Green"] and np.array_equal(ops.to_array(d.composite()), shown),
      f"merge visible keeps hidden layers ({tree(d)})")
d.undo()

# deleting can't leave the image without a layer
d2 = Document(50, 50, "#ffffff")
d2.group_layer()
check(not d2.delete_layer() and len(d2.layers) == 2, "a group holding the only layer can't be deleted")

# moving and transforming a group moves its layers; pixels can't be put on a group
d = sample()
d.set_active(idx(d, "G"))
d.transform_layer(QTransform.fromTranslate(5, 0), "Move")
check(px(d, 92, 70) == (0, 0, 255) and px(d, 62, 70) == (0, 255, 0) and px(d, 77, 40) == (0, 255, 0) and px(d, 10, 10) == (255, 0, 0),
      "moving the group moves all its layers, not the others")
d.undo()
k = d.layer.image.cacheKey()
d.set_layer_image(solid(d, "#000000", (0, 0, 100, 100)))
check(d.layer.image.cacheKey() == k and px(d, 95, 5) == (255, 255, 255), "pixels can't be put on a group")

# whole-image changes keep groups
d.resize_image(50, 50)
check(tree(d) == ["G/", "  Blue", "  Green", "Red", "Background"] and px(d, 37, 37) == (0, 0, 255),
      "Image Size keeps the groups")

# ------------------------------------------------------------------ .ora
d = sample()
d.set_active(idx(d, "G"))
d.group_layer()
d.layer.name = "Outer"
d.set_layer_props(idx(d, "G"), "x", opacity=0.6, blend="screen")
d.set_layer_props(idx(d, "Green"), "x", visible=False)
d.set_collapsed(idx(d, "Outer"), True)
path = os.path.join(tmp, "groups.ora")
fileio.save_ora(d, path)
with zipfile.ZipFile(path) as z:
    xml = ET.fromstring(z.read("stack.xml"))
outer = xml.find("stack").find("stack")
check(outer is not None and outer.get("name") == "Outer" and outer.find("stack").get("name") == "G",
      "groups are saved as nested stacks (which GIMP and Krita read as groups)")
check(outer.get("isolation") == "auto" and outer.find("stack").get("composite-op") == "svg:screen" and
      outer.find("stack").get("isolation") == "isolate", "with Pass Through as isolation='auto'")
d2 = fileio.load_ora(path)
check(tree(d2) == tree(d), f"loading gives the same groups ({tree(d2)})")
g2 = d2.layers[idx(d2, "G")]
check(g2.blend == "screen" and abs(g2.opacity - 0.6) < 0.01 and d2.layers[idx(d2, "Outer")].blend == PASS and
      d2.layers[idx(d2, "Outer")].collapsed and not d2.layers[idx(d2, "Green")].visible, "and their settings")
check(np.abs(ops.to_array(d2.composite()).astype(int) - ops.to_array(d.composite()).astype(int)).max() <= 1,
      "and it looks the same")

# ------------------------------------------------------------------ the app
win = MainWindow()
win.resize(1300, 850)
win.settings.setValue("auto_update", False)
win.show()
app.processEvents()
doc = sample()
v = win.add_document(doc)
app.processEvents()
lst = win.layers.list


def rows():
    return [doc.layers[lst.item(r).data(Qt.UserRole)].name for r in range(lst.count())]


check(rows() == ["G", "Blue", "Green", "Red", "Background"], "the panel lists groups and their layers")
gi = idx(doc, "G")
grow = rows().index("G")
rect = lst.visualItemRect(lst.item(grow))
QTest.mouseClick(lst.viewport(), Qt.LeftButton, Qt.NoModifier, arrow_rect(rect, 0).center().toPoint())
app.processEvents()
check(rows() == ["G", "Red", "Background"] and doc.layers[gi].collapsed, "the arrow folds the group")
QTest.mouseClick(lst.viewport(), Qt.LeftButton, Qt.NoModifier, arrow_rect(rect, 0).center().toPoint())
app.processEvents()
check(rows() == ["G", "Blue", "Green", "Red", "Background"], "and unfolds it")
lst.setCurrentRow(rows().index("Green"))
check(doc.active == idx(doc, "Green"), "clicking a row selects that layer")
lst.setCurrentRow(rows().index("G"))
check(doc.layer.is_group, "or the group")
check(win.layers.blend.itemData(0) == PASS and win.layers.blend.currentData() == PASS,
      "a group's blend list has Pass Through")
lst.setCurrentRow(rows().index("Red"))
check(win.layers.blend.itemData(0) != PASS, "a layer's doesn't")

# drops: where on a row decides above / below / into
red_rect = lst.visualItemRect(lst.item(rows().index("Red")))
g_rect = lst.visualItemRect(lst.item(rows().index("G")))
check(lst.drop_target(QPoint(150, g_rect.center().y())) == (idx(doc, "G"), "into"), "the middle of a group row: into")
check(lst.drop_target(QPoint(150, g_rect.top() + 3)) == (idx(doc, "G"), "above"), "its top edge: above")
check(lst.drop_target(QPoint(150, red_rect.top() + 3)) == (idx(doc, "Red"), "above") and
      lst.drop_target(QPoint(150, red_rect.bottom() - 3)) == (idx(doc, "Red"), "below"), "a layer row: above / below")
lst.reordered.emit(idx(doc, "Red"), idx(doc, "G"), "into")
app.processEvents()
check(rows() == ["G", "Red", "Blue", "Green", "Background"], "dropping a layer onto a group puts it inside")
win._undo()
app.processEvents()

# menus and shortcuts
lst.setCurrentRow(rows().index("Red"))
win.act_group.trigger()
check(tree(doc)[3:5] == ["Group 1/", "  Red"] and doc.layer.is_group, "Ctrl+G groups the layer")
app.processEvents()
check(win.act_ungroup.isEnabled() and win.act_merge_down.text() == "&Merge Group", "group menu items")
check(not win.act_layer_style.isEnabled() and not win.act_transform.isEnabled(), "layer-only items are off for groups")
win.act_ungroup.trigger()
check(tree(doc)[3] == "Red", "Ctrl+Shift+G ungroups")
win.act_new_group.trigger()
check(doc.layer.is_group and doc.children(doc.active) == [], "New Group")
win._undo()

# painting a group says what to do instead
lst.setCurrentRow(rows().index("G"))
hints = []
v.tool_hint.connect(hints.append)
win.set_tool("brush")


def mouse(kind, pt):
    vp = v.to_view(QPointF(*pt))
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    e = QMouseEvent(t, vp, v.viewport().mapToGlobal(vp.toPoint()), Qt.LeftButton if kind != "move" else Qt.NoButton,
                    Qt.NoButton if kind == "release" else Qt.LeftButton, Qt.NoModifier)
    v.viewportEvent(e)


n = len(doc.undo_stack)
mouse("press", (50, 50))
mouse("release", (50, 50))
check(len(doc.undo_stack) == n and hints and "group" in hints[-1], "the brush won't paint on a group")
win.fill_selection(False)
check(len(doc.undo_stack) == n and "group" in win.st_hint.text(), "nor fill")

# the Move tool drags the whole group
win.set_tool("move")
mouse("press", (70, 70))
for i in range(1, 5):
    mouse("move", (70, 70 - i * 5))
app.processEvents()
check(tuple(ops.to_array(v.comp)[45, 70, :3]) == (0, 0, 255), "dragging a group previews all its layers moving")
mouse("release", (70, 50))
check(px(doc, 70, 45) == (0, 0, 255) and px(doc, 40, 15) == (0, 255, 0) and px(doc, 10, 10) == (255, 0, 0),
      "and moves them")
check(doc.undo_stack[-1][0] == "Move", "as one step")
v.nudge(1, 0)
check(px(doc, 90, 45) == (0, 0, 255), "arrow keys nudge the group")

# copying a group copies how it looks
from PySide6.QtGui import QGuiApplication
win.copy()
clip = QGuiApplication.clipboard().image()
check(not clip.isNull() and clip.pixelColor(10, 10).alpha() == 0 and clip.pixelColor(90, 45).name() == "#0000ff",
      "copying a group copies its layers together")

check(not ERRORS, ERRORS)
doc.mark_saved()
win.close()
print(f"OK {passed} checks")
