"""Paths: drawing with the Pen (corners, curves, closing, carrying on, adding / deleting / converting points),
the Path Selection and Direct Selection tools, the Paths panel, fill / stroke / selection commands, undo, and
paths following whole-image changes and saved in .ora files and recovery copies."""
import os
import sys
import tempfile

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QKeySequence, QMouseEvent, QPainterPath
from PySide6.QtWidgets import QApplication

app = QApplication([])

from easel import dialogs as dlg
from easel import fileio
from easel import paths as pathlib
from easel import recovery as reclib
from easel.app import MainWindow, TOOLS
from easel.document import Document, mask_to_path, path_to_mask

passed = failed = 0


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


def mouse(v, kind, pt, mods=Qt.NoModifier):
    vp = v.to_view(QPointF(*pt))
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease,
         "dbl": QEvent.MouseButtonDblClick}[kind]
    e = QMouseEvent(t, vp, v.viewport().mapToGlobal(vp.toPoint()), Qt.LeftButton if kind != "move" else Qt.NoButton,
                    Qt.NoButton if kind == "release" else Qt.LeftButton, mods)
    v.viewportEvent(e)


def click(v, pt, mods=Qt.NoModifier):
    mouse(v, "press", pt, mods)
    mouse(v, "release", pt, mods)


def drag(v, a, b, steps=6, mods=Qt.NoModifier):
    mouse(v, "press", a, mods)
    for i in range(1, steps + 1):
        mouse(v, "move", (a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps), mods)
    mouse(v, "release", b, mods)


def key(v, k, mods=Qt.NoModifier):
    ov = QKeyEvent(QEvent.ShortcutOverride, k, mods)
    v.event(ov)
    v.keyPressEvent(QKeyEvent(QEvent.KeyPress, k, mods))
    return ov.isAccepted()


def near(p, x, y, tol=0.6):
    return abs(p.x() - x) <= tol and abs(p.y() - y) <= tol


def max_dev(qp, path):
    """How far (px) the outline qp's points are from the path's curves."""
    samp = []
    for sb in path["subs"]:
        for i, j in pathlib.segments(sb):
            p0, c1, c2, p3 = pathlib.seg_points(sb, i, j)
            for t in np.linspace(0, 1, 300):
                q = pathlib.bez(p0, c1, c2, p3, t)
                samp.append((q.x(), q.y()))
    samp = np.array(samp)
    pts = np.array([(qp.elementAt(k).x, qp.elementAt(k).y) for k in range(qp.elementCount())])
    mids = (pts[:-1] + pts[1:]) / 2
    dd = np.hypot(mids[:, None, 0] - samp[None, :, 0], mids[:, None, 1] - samp[None, :, 1]).min(axis=1)
    return dd.max()


def last_label(doc):
    labels, cur = doc.history_labels()
    return labels[cur]


win = MainWindow()
win.settings.setValue("auto_update", False)
win.resize(1300, 850)
win.show()
app.processEvents()
win.view_prefs.set(snap=False)

# ------------------------------------------------------------------ tools
check(all(k in TOOLS for k in ("pen", "path_select", "direct_select")), "Pen, Path Selection, Direct Selection")
doc = Document(400, 300, "#ffffff")
v = win.add_document(doc)
app.processEvents()
v.set_zoom(1.0)
app.processEvents()
win._tool_key(["pen"], False)
check(win.tool == "pen" and v.tool == "pen", "P chooses the Pen")
win._tool_key(["path_select", "direct_select"], False)
win._tool_key(["path_select", "direct_select"], True)
check(win.tool == "direct_select", "Shift+A cycles to Direct Selection")
check(win.paths_panel.empty.isVisibleTo(win.paths_panel) and win.paths_panel.list.count() == 0,
      "the Paths panel says there are none yet")
check(not win.act_fill_path.isEnabled() and not win.act_path_sel.isEnabled(), "path commands wait for a path")

# ------------------------------------------------------------------ drawing with the Pen
win.set_tool("pen")
click(v, (50, 50))
check(len(doc.paths) == 1 and doc.active_path == 0 and doc.paths[0]["name"] == "Path 1",
      "the first click makes Path 1")
check(v.pen_sub == 0 and last_label(doc) == "Pen", "and starts drawing (one undo step)")
click(v, (150, 50))
drag(v, (150, 150), (200, 150))
sub = doc.vpath["subs"][0]
n2 = sub["nodes"][2]
check(len(sub["nodes"]) == 3 and not sub["closed"], "clicks add points")
check(near(pathlib.h_out(n2), 200, 150) and near(pathlib.h_in(n2), 100, 150) and n2[pathlib.SMOOTH] == 1,
      "dragging pulls out matching handles (a smooth curve)")
check(not pathlib.has_in(sub["nodes"][1]) and not pathlib.has_out(sub["nodes"][1]), "a plain click is a corner")
check(last_label(doc) == "Add Anchor Point", "each point is an undo step")
click(v, (50, 50))
check(sub["closed"] and v.pen_sub is None and len(sub["nodes"]) == 3, "clicking the first point closes the shape")
check(last_label(doc) == "Close Path", "Close Path")
doc.undo()
check(not doc.vpath["subs"][0]["closed"], "undo opens it again")
doc.redo()
check(doc.vpath["subs"][0]["closed"], "redo closes it")
sub = doc.vpath["subs"][0]
check(win.paths_panel.list.count() == 1 and win.paths_panel.list.currentRow() == 0
      and win.paths_panel.list.item(0).text() == "Path 1", "the panel lists it, selected")
check(win.act_fill_path.isEnabled() and win.act_path_sel.isEnabled() and win.act_stroke_path.isEnabled(),
      "and the path commands come on")

# an open shape in the same path; Enter finishes it
click(v, (250, 50))
check(v.pen_sub == 1 and len(doc.vpath["subs"]) == 2, "a click away from the path starts another shape in it")
click(v, (300, 100))
check(key(v, Qt.Key_Return) and v.pen_sub is None, "Enter finishes an open shape (before any menu shortcut)")
check(len(doc.vpath["subs"][1]["nodes"]) == 2 and not doc.vpath["subs"][1]["closed"], "left open")
# carry on from its end
click(v, (300, 100))
check(v.pen_sub == 1, "clicking an open end carries on drawing")
click(v, (350, 50))
check(len(doc.vpath["subs"][1]["nodes"]) == 3, "adding to that shape")
key(v, Qt.Key_Backspace)
check(len(doc.vpath["subs"][1]["nodes"]) == 2 and v.pen_sub == 1, "Backspace removes the last point")
click(v, (350, 50))
mouse(v, "dbl", (350, 50))
check(v.pen_sub is None and len(doc.vpath["subs"][1]["nodes"]) == 3, "double-click finishes (no extra point)")
# carry on from its start: the shape turns round
click(v, (250, 50))
check(v.pen_sub == 1 and near(pathlib.anchor(doc.vpath["subs"][1]["nodes"][-1]), 250, 50),
      "carrying on from the first point turns the shape round")
key(v, Qt.Key_Escape)
check(v.pen_sub is None, "Esc finishes too")

# auto add / delete
before = pathlib.to_qpath(doc.vpath).boundingRect()
click(v, (100, 50))
sub = doc.vpath["subs"][0]
check(len(sub["nodes"]) == 4 and near(pathlib.anchor(sub["nodes"][1]), 100, 50) and
      last_label(doc) == "Add Anchor Point", "clicking a curve adds a point on it")
check(pathlib.to_qpath(doc.vpath).boundingRect() == before, "without changing the shape")
click(v, (100, 50))
check(len(doc.vpath["subs"][0]["nodes"]) == 3 and last_label(doc) == "Delete Anchor Point",
      "clicking a point deletes it")
# splitting a curve keeps it in place
sub = doc.vpath["subs"][0]
mask_before = path_to_mask(pathlib.fill_qpath(doc.vpath), 400, 300).astype(int)
seg = [(i, j) for i, j in pathlib.segments(sub) if i == 1][0]
p0, c1, c2, p3 = pathlib.seg_points(sub, *seg)
mid = pathlib.bez(p0, c1, c2, p3, 0.5)
click(v, (mid.x(), mid.y()))
mask_after = path_to_mask(pathlib.fill_qpath(doc.vpath), 400, 300).astype(int)
check(len(doc.vpath["subs"][0]["nodes"]) == 4 and abs(mask_before - mask_after).max() <= 2,
      "a point added on a curve keeps the curve's shape")
doc.undo()

# convert point
win.opts.set(pen_auto=True)
click(v, (150, 150), Qt.AltModifier)
n2 = doc.vpath["subs"][0]["nodes"][2]
check(not pathlib.has_in(n2) and not pathlib.has_out(n2) and last_label(doc) == "Convert Point",
      "Alt+click a curve point makes it a corner")
drag(v, (150, 150), (150, 200), mods=Qt.AltModifier)
n2 = doc.vpath["subs"][0]["nodes"][2]
check(near(pathlib.h_out(n2), 150, 200) and near(pathlib.h_in(n2), 150, 100), "Alt+drag pulls out new handles")
win.opts.set(pen_auto=False)
n = len(doc.vpath["subs"][0]["nodes"])
click(v, (150, 50))
check(len(doc.vpath["subs"][0]["nodes"]) == n, "with Auto Add/Delete off, clicking a point doesn't delete it")
key(v, Qt.Key_Escape)
win.opts.set(pen_auto=True)

# Ctrl with the Pen moves points
v.path_sel = set()
drag(v, (150, 50), (160, 40), mods=Qt.ControlModifier)
check(near(pathlib.anchor(doc.vpath["subs"][0]["nodes"][1]), 160, 40), "Ctrl+drag with the Pen moves a point")
doc.undo()
check(near(pathlib.anchor(doc.vpath["subs"][0]["nodes"][1]), 150, 50), "in one undo step")

# ------------------------------------------------------------------ Direct Selection
win.set_tool("direct_select")
click(v, (150, 50))
check(v.path_sel == {(0, 1)}, "clicking a point selects it")
drag(v, (150, 50), (170, 60))
check(near(pathlib.anchor(doc.vpath["subs"][0]["nodes"][1]), 170, 60) and last_label(doc) == "Move Anchor Points",
      "dragging moves it")
click(v, (150, 150))
check(v.path_sel == {(0, 2)}, "another point")
click(v, (170, 60), Qt.ShiftModifier)
check(v.path_sel == {(0, 1), (0, 2)}, "Shift+click adds a point to the selection")
key(v, Qt.Key_Right)
check(near(pathlib.anchor(doc.vpath["subs"][0]["nodes"][1]), 171, 60) and
      near(pathlib.anchor(doc.vpath["subs"][0]["nodes"][2]), 151, 150) and last_label(doc) == "Nudge Anchor Points",
      "arrow keys nudge the selected points")
key(v, Qt.Key_Left, Qt.ShiftModifier)
check(near(pathlib.anchor(doc.vpath["subs"][0]["nodes"][1]), 161, 60), "Shift+arrow nudges 10 px")
doc.undo()
doc.undo()
# a handle: the smooth point's other handle turns with it
click(v, (150, 150))
n2 = doc.vpath["subs"][0]["nodes"][2]
check((0, 2, "out") in v._visible_handles() and (0, 2, "in") in v._visible_handles(), "its handles show")
drag(v, (150, 200), (200, 150))
n2 = doc.vpath["subs"][0]["nodes"][2]
check(near(pathlib.h_out(n2), 200, 150) and near(pathlib.h_in(n2), 100, 150) and last_label(doc) == "Move Handle",
      "dragging a handle of a smooth point turns the other one too")
drag(v, (200, 150), (200, 200), mods=Qt.AltModifier)
n2 = doc.vpath["subs"][0]["nodes"][2]
check(near(pathlib.h_out(n2), 200, 200) and near(pathlib.h_in(n2), 100, 150) and n2[pathlib.SMOOTH] == 0,
      "Alt+drag moves one handle alone (a corner)")
doc.undo()
# marquee
key(v, Qt.Key_Escape)
check(v.path_sel == set() and doc.active_path == 0, "Esc deselects the points first")
drag(v, (30, 30), (180, 70))
check(v.path_sel == {(0, 0), (0, 1)}, "dragging a box selects the points in it")
drag(v, (330, 125), (290, 90), mods=Qt.ShiftModifier)
check(v.path_sel == {(0, 0), (0, 1), (1, 1)}, "Shift+box adds")
# delete points
n1 = len(doc.vpath["subs"][1]["nodes"])
v.path_sel = {(1, 1)}
check(key(v, Qt.Key_Delete), "Delete belongs to the selected points (not Edit > Clear)")
check(len(doc.vpath["subs"][1]["nodes"]) == n1 - 1, "and deletes them")
doc.undo()

# ------------------------------------------------------------------ Path Selection
win.set_tool("path_select")
click(v, (110, 90))
check(v.path_sel == {(0, k) for k in range(len(doc.vpath["subs"][0]["nodes"]))},
      "clicking inside a shape selects the whole shape")
check(v._visible_handles() == [], "(no handles: it moves shapes)")
before = [list(nd) for nd in doc.vpath["subs"][0]["nodes"]]
drag(v, (110, 90), (130, 100))
after = doc.vpath["subs"][0]["nodes"]
check(all(near(pathlib.anchor(a), b[0] + 20, b[1] + 10) and near(pathlib.h_out(a), b[4] + 20, b[5] + 10)
          for a, b in zip(after, before)) and last_label(doc) == "Move Path", "dragging moves the shape")
check(len(doc.vpath["subs"][1]["nodes"]) == 3 and near(pathlib.anchor(doc.vpath["subs"][1]["nodes"][0]), 350, 50),
      "and only that shape")
doc.undo()
k = len(doc.vpath["subs"])
drag(v, (110, 90), (110, 190), mods=Qt.AltModifier)
check(len(doc.vpath["subs"]) == k + 1 and last_label(doc) == "Duplicate Shape", "Alt+drag copies a shape")
check(near(pathlib.anchor(doc.vpath["subs"][-1]["nodes"][0]), 50, 150) and
      near(pathlib.anchor(doc.vpath["subs"][0]["nodes"][0]), 50, 50), "the copy moves, the original stays")
key(v, Qt.Key_Delete)
check(len(doc.vpath["subs"]) == k, "Delete removes the selected shape")
key(v, Qt.Key_Escape)
key(v, Qt.Key_Escape)
check(doc.active_path is None and len(doc.paths) == 1, "Esc again puts the path away (it stays in the panel)")
check(win.paths_panel.list.currentRow() == -1 and not win.act_fill_path.isEnabled(), "the panel shows none chosen")
click(v, (110, 90))
check(doc.active_path == 0, "clicking a shape with Path Selection brings its path back")

# ------------------------------------------------------------------ the Paths panel and path commands
pp = win.paths_panel
win.new_path()
check(len(doc.paths) == 2 and doc.active_path == 1 and doc.paths[1]["name"] == "Path 2", "New Path")
check(pp.list.count() == 2 and pp.list.currentRow() == 1, "listed and chosen")
check(not pp.buttons["fill"].isEnabled() and pp.buttons["delete"].isEnabled(), "an empty path can't be filled")
pp.list.setCurrentRow(0)
check(doc.active_path == 0, "choosing a row shows that path")
doc.rename_path(0, "Outline")
check(pp.list.item(0).text() == "Outline" and last_label(doc) == "Rename Path", "renaming")
pp.list.item(0).setText("Logo")
check(doc.paths[0]["name"] == "Logo", "renaming in the panel")
win.duplicate_path()
check(len(doc.paths) == 3 and doc.active_path == 1 and doc.paths[1]["name"].startswith("Logo"), "Duplicate Path")
win.delete_path()
check(len(doc.paths) == 2 and doc.active_path is None, "Delete Path")
pp.list.setCurrentRow(1)
win.delete_path()
pp.list.setCurrentRow(0)
check(len(doc.paths) == 1 and doc.active_path == 0, "back to one path")

# load as selection (open shapes filled as though closed)
win.path_to_selection()
r = doc.selection.boundingRect()
qp = pathlib.fill_qpath(doc.vpath).boundingRect()
check(doc.selection is not None and abs(r.left() - qp.left()) < 1 and abs(r.right() - qp.right()) < 1
      and last_label(doc) == "Load Path as Selection", "Load Path as Selection")
check(doc.selection.contains(QPointF(110, 90)) and doc.selection.contains(QPointF(300, 70)),
      "both shapes (the open one as if closed)")
check(QKeySequence("Ctrl+Return") in win.act_path_sel.shortcuts(), "Ctrl+Enter")
doc.deselect()

# make a path from a selection
q = QPainterPath()
q.addRect(QRectF(10, 20, 100, 60))
doc.combine_selection(q, "new", "Select")
i = doc.path_from_selection()
p = doc.paths[i]
corners = sorted((round(nd[0]), round(nd[1])) for nd in p["subs"][0]["nodes"])
check(i == 1 and doc.active_path == 1 and len(p["subs"]) == 1 and p["subs"][0]["closed"]
      and corners == [(10, 20), (10, 80), (110, 20), (110, 80)], "a rectangle selection becomes four corners")
doc.deselect()
q = QPainterPath()
q.addEllipse(QRectF(200, 100, 120, 80))
doc.combine_selection(q, "new", "Select")
i = doc.path_from_selection()
p = doc.paths[i]
check(any(nd[pathlib.SMOOTH] for nd in p["subs"][0]["nodes"]) and len(p["subs"][0]["nodes"]) <= 8,
      "an ellipse selection becomes a few smooth points")
check(max_dev(doc.selection, p) <= 1.2, "following the selection's outline (within a pixel)")
# a pixel outline (Magic Wand, Color Range…): fitted smoothly, without the steps
yy, xx = np.mgrid[0:300, 0:400]
blob = ((xx - 150) ** 2 / 90 ** 2 + (yy - 150) ** 2 / 60 ** 2) <= 1
traced = pathlib.from_qpath(mask_to_path(blob).simplified(), "x")
check(len(traced["subs"]) == 1 and len(traced["subs"][0]["nodes"]) <= 10, "a pixel outline becomes a few points")
check(max_dev(mask_to_path(blob).simplified(), traced) <= 1.2, "close to the pixel edges")
ell = np.zeros((300, 400), bool)
ell[50:150, 60:200] = True
ell[100:200, 150:300] = True
traced = pathlib.from_qpath(mask_to_path(ell).simplified(), "x")
corners = sorted((round(nd[0]), round(nd[1])) for nd in traced["subs"][0]["nodes"])
check(corners == sorted([(60, 50), (200, 50), (200, 100), (300, 100), (300, 200), (150, 200), (150, 150),
                         (60, 150)]) and not any(pathlib.has_in(nd) for nd in traced["subs"][0]["nodes"]),
      "square corners stay sharp corners")
doc.deselect()
doc.delete_path(2)
doc.delete_path(1)
pp.list.setCurrentRow(0)

# fill
win.opts.set_color(QColor("#ff0000"))
win.fill_path()
img = doc.layers[0].image
check(img.pixelColor(110, 90) == QColor("#ff0000") and img.pixelColor(10, 290) == QColor("#ffffff")
      and last_label(doc) == "Fill Path", "Fill Path fills the shapes with the foreground colour")
check(img.pixelColor(300, 75) == QColor("#ff0000"), "including the open shape, as if closed")
doc.undo()
check(doc.layers[0].image.pixelColor(110, 90) == QColor("#ffffff"), "undoable")
# stroke
win.opts.set_color(QColor("#0000ff"))
v.stroke_path("pencil", 3)
img = doc.layers[0].image
check(img.pixelColor(50, 50) == QColor("#0000ff") and img.pixelColor(110, 55) == QColor("#0000ff")
      and img.pixelColor(110, 90) == QColor("#ffffff") and last_label(doc) == "Stroke Path",
      "Stroke Path paints along the path (not inside it)")
check(img.pixelColor(325, 75) == QColor("#0000ff") and img.pixelColor(300, 51) == QColor("#ffffff"),
      "an open shape isn't closed when stroked")
check(win.opts.size == 20 and v.tool == "path_select", "the brush size and tool are left as they were")
doc.undo()
d = dlg.StrokePathDialog(win, "eraser", 9)
check(d.values() == ("eraser", 9, False), "the Stroke Path dialog")
d.deleteLater()
# a group refuses
doc.new_group()
check(not v.fill_path() and doc.layer.is_group, "a group can't be filled")
doc.undo()

# ------------------------------------------------------------------ snapping
win.view_prefs.set(snap=True)
doc.add_guide("v", 120)
win.set_tool("pen")
key(v, Qt.Key_Escape)
doc.set_active_path(None)
click(v, (123, 220))
nd = doc.vpath["subs"][0]["nodes"][0]
check(doc.active_path == 1 and near(pathlib.anchor(nd), 120, 220), "Pen points snap to guides")
key(v, Qt.Key_Escape)
win.view_prefs.set(snap=False)

# ------------------------------------------------------------------ the canvas draws them
win.set_tool("direct_select")
doc.set_active_path(0)
v.path_sel = {(0, 2)}
shot = v.viewport().grab().toImage()
c = shot.pixelColor(v.to_view(QPointF(110, 55)).toPoint())
check(c.blue() > c.red() + 60, "the path shows on the canvas")
win.set_tool("brush")
shot = v.viewport().grab().toImage()
c = shot.pixelColor(v.to_view(QPointF(110, 55)).toPoint())
check(c.blue() > c.red() + 60, "(with any tool, while it's chosen)")

# ------------------------------------------------------------------ whole-image changes
orig = pathlib.copy_paths(doc.paths)
doc.rotate(90)
nd = doc.paths[0]["subs"][0]["nodes"][0]
check(near(pathlib.anchor(nd), 300 - 50, 50), "paths turn with the image")
doc.undo()
doc.crop(QRectF(40, 40, 200, 200).toRect())
nd = doc.paths[0]["subs"][0]["nodes"][0]
check(near(pathlib.anchor(nd), 10, 10), "and move with a crop")
doc.undo()
check(pathlib.to_json(doc.paths) == pathlib.to_json(orig), "undo puts them back")

# ------------------------------------------------------------------ files and recovery
f = os.path.join(tmp, "paths.ora")
fileio.save_ora(doc, f)
d2 = fileio.load_ora(f)
check(pathlib.to_json(d2.paths) == pathlib.to_json(doc.paths) and d2.active_path is None, "saved in .ora files")
snap = reclib.snapshot(doc)
check(pathlib.to_json(snap.paths) == pathlib.to_json(doc.paths) and snap.paths[0] is not doc.paths[0],
      "and in recovery copies")
plain = Document(10, 10, "#ffffff")
f2 = os.path.join(tmp, "plain.ora")
fileio.save_ora(plain, f2)
check(fileio.load_ora(f2).paths == [], "(a file without paths has none)")

# switching away from the Pen mid-shape
win.set_tool("pen")
doc.set_active_path(0)
click(v, (20, 250))
check(v.pen_sub is not None, "drawing")
win.set_tool("brush")
check(v.pen_sub is None, "choosing another tool finishes the shape")
doc.undo()

# ------------------------------------------------------------------ a short window: two-column toolbox
win.resize(1300, 640)
app.processEvents()
app.processEvents()
host = win.palette_host
check(win._palette_cols == 2 and all(b.mapTo(host, b.rect().bottomLeft()).y() <= host.height()
                                     for b in win.tool_buttons), "on a short window every tool still fits")
check(win.minimumSizeHint().height() < 600, "and the toolbox doesn't stop the window getting shorter")
win.resize(1300, 1000)
app.processEvents()
app.processEvents()
check(win._palette_cols == 1, "one column again when there's room")

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
