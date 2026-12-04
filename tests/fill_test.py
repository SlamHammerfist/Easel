"""Fill layers: solid colour, gradient and pattern layers, their window, and keeping them through edits and files."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EASEL_SETTINGS"] = os.path.join(tempfile.mkdtemp(), "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QPainterPath, QTransform
from PySide6.QtWidgets import QApplication

app = QApplication([])

from easel import fills as F
from easel import fileio
from easel import gradienteditor as GE
from easel import gradients as G
from easel import imageops as ops
from easel.app import MainWindow
from easel.document import Document, new_image
from easel.filldialog import FillDialog
from easel.properties import layer_kind


def pick(dd, name):
    """Choose a pattern by name in a fill window."""
    i = [dd.pattern.itemText(k) for k in range(dd.pattern.count())].index(name)
    dd.pattern.setCurrentIndex(i)

passed = failed = 0


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


def px(img, x, y):
    return tuple(int(v) for v in ops.to_array(img)[y, x])


# ---------------------------------------------------------------- the model
for k in F.KINDS:
    f = F.new(k, fg="#ff0000", bg="#0000ff")
    check(F.from_json(F.to_json(f)) == f, f"a {k} fill survives JSON")
check(F.from_json("nope") is None and F.from_json('{"kind": "plaid"}') is None, "bad JSON gives None")
p = F.from_json({"kind": "gradient", "params": {"style": "zigzag", "angle": "x", "scale": 5000,
                                                 "gradient": {"colors": "bad"}}})["params"]
check(p["style"] == "linear" and p["angle"] == 90 and p["scale"] == 1000 and p["gradient"]["colors"],
      "bad settings get sensible values")
check(F.new("pattern", {"pattern": "Nope"})["params"]["pattern"] == "Checkerboard", "an unknown pattern is replaced")
try:
    F.new("plaid")
    check(False, "an unknown kind is refused")
except ValueError:
    check(True, "an unknown kind is refused")
check(F.new("solid", fg="#ff0000")["params"]["color"] == "#ff0000", "a new colour fill takes the foreground colour")
gp = F.new("gradient", fg="#ff0000", bg="#0000ff")["params"]
check([c for _, c in gp["gradient"]["colors"]] == ["#ff0000", "#0000ff"], "a new gradient fill fixes in the colours")
check(F.title(F.new("pattern")) == "Pattern Fill" and F.summary(F.new("solid", fg="#123456")) == "#123456",
      "titles and summaries")

a = F.render_array(F.new("solid", {"color": "#336699"}), 7, 5)
check(a.shape == (5, 7, 4) and (a == (0x33, 0x66, 0x99, 255)).all(), "a colour fill is that colour everywhere")


def grad(**kw):
    p = dict(F.default_params("gradient"), gradient=G.builtin("Black to White"), dither=False)
    p.update(kw)
    return F.render_array(F.new("gradient", p), 100, 60)


a = grad()
check(a[0, 50, 0] > 250 and a[-1, 50, 0] < 5, "90°: black at the bottom, white at the top")
a = grad(angle=0)
check(a[30, 0, 0] < 5 and a[30, -1, 0] > 250 and abs(int(a[30, 50, 0]) - 128) < 5, "0°: left to right")
check(grad(angle=0, reverse=True)[30, 0, 0] > 250, "Reverse turns it round")
check(grad(angle=180)[30, 0, 0] > 250, "180°: right to left")
a = grad(angle=0, scale=50)
check(a[30, 20, 0] < 5 and a[30, 80, 0] > 250 and abs(int(a[30, 50, 0]) - 128) < 5, "a smaller scale is steeper")
a = grad(angle=0, offset_x=25)
check(abs(int(a[30, 75, 0]) - 128) < 5, "an offset moves the centre")
a = grad(style="radial")
check(a[30, 50, 0] < 5 and a[0, 0, 0] > 245, "radial: from the middle out")
a = grad(style="reflected", angle=0)
check(a[30, 50, 0] < 5 and a[30, 0, 0] > 245 and a[30, -1, 0] > 245, "reflected: both ways from the middle")
a = grad(style="diamond")
check(a[30, 50, 0] < 5 and a[0, 50, 0] < a[0, 0, 0], "diamond")
a = grad(style="angle", angle=0)
check(a[29, 99, 0] < 15 and a[31, 99, 0] > 240 and abs(int(a[5, 50, 0]) - 64) < 10,
      "angle: once round, anticlockwise from the angle")
fade = G.make("Fade", [[0, "#ff0000"], [1, "#ff0000"]], [[0, 1.0], [1, 0.0]])
a = grad(gradient=fade, angle=0)
check(a[30, 0, 3] > 250 and a[30, -1, 3] < 5 and a[30, -1, 0] > 250, "a gradient's opacity carries over")
d1 = F.render_array(F.new("gradient", dict(F.default_params("gradient"), dither=True)), 80, 80)
d2 = F.render_array(F.new("gradient", dict(F.default_params("gradient"), dither=True)), 80, 80)
check((d1 == d2).all() and len(np.unique(d1[:, 40, 0])) > 50, "dither is the same every time")

for name in F.PATTERNS:
    t = F.pattern_tile(name, 16)
    check(t.shape == (16, 16) and 0.03 < t.mean() < 0.97, f"the {name} tile has shapes and gaps")
pat = dict(F.default_params("pattern", "#ff0000", "#0000ff"), pattern="Checkerboard", scale=25.0)   # 8 px tiles
a = F.render_array(F.new("pattern", pat), 40, 24)
check(tuple(a[1, 1]) == (0, 0, 255, 255) and tuple(a[1, 5]) == (255, 0, 0, 255) and tuple(a[1, 9]) == (0, 0, 255, 255),
      "a pattern repeats across the canvas in its two colours")
a = F.render_array(F.new("pattern", dict(pat, transparent=True)), 40, 24)
check(a[1, 1, 3] == 0 and tuple(a[1, 5]) == (255, 0, 0, 255), "Transparent background leaves the gaps empty")
a = F.render_array(F.new("pattern", dict(pat, scale=50.0)), 40, 24)
check(tuple(a[1, 9]) == (255, 0, 0, 255), "Scale makes the tiles bigger")

# ---------------------------------------------------------------- in a document
d = Document(80, 60, "#ffffff")
blue = F.new("solid", {"color": "#0000ff"})
l = d.add_fill_layer(blue)
check(l.fill == blue and l.name == "Color Fill 1" and d.layer is l and l.mask is not None and l.editing_mask,
      "a new fill layer: named, on top, with a mask that's edited")
check(px(d.composite(), 10, 10)[:3] == (0, 0, 255), "it fills the whole canvas")
check(d.history_labels()[0][-1] == "New Color Fill Layer", "one undo step")
l.fill["params"]["color"] = "#000000"
check(blue["params"]["color"] == "#0000ff", "it keeps its own copy of the settings")
l.fill["params"]["color"] = "#0000ff"
check(layer_kind(l) == "fill", "the Properties panel knows it's a fill layer")

red = F.new("solid", {"color": "#ff0000"})
d.set_fill(red)
check(px(d.composite(), 10, 10)[:3] == (255, 0, 0) and d.history_labels()[0][-1] == "Edit Color Fill",
      "changing it redraws it")
d.set_fill(red)
check(d.history_labels()[0][-1] == "Edit Color Fill" and len(d.history_labels()[0]) == 3, "no change, no undo step")
d.undo()
check(d.layer.fill["params"]["color"] == "#0000ff" and px(d.composite(), 10, 10)[:3] == (0, 0, 255), "undo")
d.redo()
check(d.layer.fill["params"]["color"] == "#ff0000", "redo")
d.set_fill(F.new("gradient"), label="Change Fill")
check(d.layer.fill["kind"] == "gradient" and d.layer.name == "Color Fill 1", "it can change kind")
d.undo()

# painting goes to the mask
l = d.layer
black = new_image(80, 60, "#000000")
d.checkpoint("Paint")
d.set_layer_image(black)
check(d.layer.fill is not None and px(d.layer.image, 5, 5)[:3] == (255, 0, 0) and
      px(d.composite(), 5, 5)[:3] == (255, 255, 255), "painting changes the mask, not the fill")
d.undo()
check(not d.delete_mask() and d.layer.mask is not None, "its mask can't be deleted")
d.set_edit_mask(False)
check(d.layer.editing_mask, "or stop being edited")

# with a selection
pp = QPainterPath()
pp.addRect(0, 0, 40, 60)
d.set_selection(pp)
g = d.add_fill_layer(F.new("solid", {"color": "#00ff00"}))
comp = d.composite()
check(px(comp, 10, 10)[:3] == (0, 255, 0) and px(comp, 60, 10)[:3] == (255, 0, 0) and d.selection is None,
      "with a selection, it shows only there (and the selection is used up)")
check(g.name == "Color Fill 2", "names count up")

# blend modes and opacity work as on any layer
d.set_layer_props(d.active, "Opacity", opacity=0.5)
check(abs(px(d.composite(), 10, 10)[0] - 128) <= 2, "opacity")
d.undo()

# transforms
d2 = Document(40, 30, "#ffffff")
d2.add_fill_layer(F.new("gradient", dict(F.default_params("gradient"), gradient=G.builtin("Black to White"),
                                         angle=0.0, dither=False)))
d2.resize_image(80, 60)
check(d2.layer.image.size().width() == 80 and px(d2.layer.image, 0, 30)[0] < 5 and px(d2.layer.image, 79, 30)[0] > 250,
      "Image Size redraws the fill at the new size")
d2.resize_canvas(100, 60, 0, 0.5, fill="#ff0000")
check(px(d2.layer.image, 99, 30)[0] > 250 and px(d2.layers[0].image, 99, 30)[:3] == (255, 0, 0),
      "Canvas Size: the fill still covers everything")
d2.crop(QRect(50, 0, 50, 60))
check(d2.width == 50 and px(d2.layer.image, 0, 30)[0] < 5, "Crop redraws it across what's left")
d2.rotate(90)
check(d2.layer.image.width() == 60 and d2.layer.image.height() == 50, "Rotate too")
d2.undo()
d2.undo()
check(d2.width == 100 and px(d2.layer.image, 0, 30)[0] < 5, "and undo puts it back")

# moving one moves its mask
d3 = Document(60, 40, "#ffffff")
pp = QPainterPath()
pp.addRect(0, 0, 20, 40)
d3.set_selection(pp)
d3.add_fill_layer(F.new("solid", {"color": "#000000"}))
before = d3.layer.image
d3.transform_layer(QTransform.fromTranslate(30, 0), "Move", smooth=False)
comp = d3.composite()
check(d3.layer.image.cacheKey() == before.cacheKey() and px(comp, 55, 5)[:3] == (255, 255, 255) and
      px(comp, 35, 5)[:3] == (0, 0, 0), "moving it moves the mask (the fill stays put)")
d3.undo()
gr = d3.group_layer()
d3.transform_layer(QTransform.fromTranslate(30, 0), "Move", smooth=False)
check(d3.layers[d3.active - 1].image.cacheKey() == before.cacheKey() and px(d3.composite(), 35, 5)[:3] == (0, 0, 0),
      "in a group too")
d3.undo()
d3.undo()

# merging
d4 = Document(30, 20, "#ffffff")
d4.add_fill_layer(F.new("solid", {"color": "#ff0000"}))
d4.merge_down()
check(len(d4.layers) == 1 and d4.layer.fill is None and px(d4.layer.image, 5, 5)[:3] == (255, 0, 0),
      "Merge Down: a fill layer merges into the layer below")
d4.undo()
d4.add_layer()
d4.merge_down()
check(d4.layer.fill is None and not d4.layer.editing_mask and d4.layer.mask is not None,
      "merging into a fill layer makes it pixels")
d4.undo()
d4.set_active(1)
check(d4.rasterize_fill() and d4.layer.fill is None and not d4.layer.editing_mask and d4.layer.mask is not None and
      px(d4.layer.image, 5, 5)[:3] == (255, 0, 0), "Rasterize Fill Layer keeps its pixels and mask")
check(not d4.rasterize_fill(), "only on fill layers")
d4.undo()
d4.duplicate_layer()
d4.set_fill(F.new("solid", {"color": "#00ff00"}))
check(d4.layers[1].fill["params"]["color"] == "#ff0000", "a copy has its own settings")

# saving
path = os.path.join(tempfile.mkdtemp(), "fill.ora")
d5 = Document(50, 40, "#ffffff")
pp = QPainterPath()
pp.addRect(0, 0, 25, 40)
d5.set_selection(pp)
pf = F.new("pattern", dict(F.default_params("pattern", "#112233", "#ddeeff"), pattern="Polka Dots"))
d5.add_fill_layer(pf)
fileio.save_ora(d5, path)
back = fileio.load_ora(path)
bl = back.layers[-1]
check(bl.fill == pf and bl.editing_mask and ops.to_array(bl.image).tobytes() == ops.to_array(d5.layer.image).tobytes(),
      "it saves and loads as a fill layer")
check(px(back.composite(), 40, 20)[:3] == (255, 255, 255), "with its mask")
import zipfile
import xml.etree.ElementTree as ET
src = os.path.join(os.path.dirname(path), "bad.ora")
with zipfile.ZipFile(path) as zin, zipfile.ZipFile(src, "w") as zout:
    for it in zin.infolist():
        data = zin.read(it.filename)
        if it.filename == "stack.xml":
            data = data.replace(b'&quot;pattern&quot;', b'&quot;plaid&quot;', 1)
        zout.writestr(it, data)
bad = fileio.load_ora(src)
check(bad.layers[-1].fill is None and px(bad.layers[-1].image, 1, 1)[3] == 255,
      "an unreadable fill loads as pixels")

# ---------------------------------------------------------------- the window
dd = FillDialog(None, F.new("solid", {"color": "#123456"}))
check(dd.values() == F.new("solid", {"color": "#123456"}), "the colour window starts at the layer's colour")
dd.picker.setCurrentColor(QColor("#abcdef"))
check(dd.values()["params"]["color"] == "#abcdef", "and returns the new one")
got = []
dd.preview.connect(got.append)
dd.timer.stop()
dd._emit()
check(got and got[-1]["params"]["color"] == "#abcdef", "it's previewed")
dd.show_preview.setChecked(False)
dd.timer.stop()
dd._emit()
check(got[-1] == {}, "or not, with Preview off")

store = G.GradientStore(None)
gfill = F.new("gradient", dict(F.default_params("gradient"), gradient=G.builtin("Sunset"), style="radial",
                               angle=45.0, scale=150.0, reverse=True, offset_x=10.0))
dd = FillDialog(None, gfill, store, "#ff0000", "#0000ff")
check(dd.values() == gfill, "the gradient window shows all the settings")
dd.style.setCurrentIndex(dd.style.findData("angle"))
dd.angle.setValue(-30)
dd.scale.setValue(80)
dd.reverse.setChecked(False)
dd.dither.setChecked(False)
dd.offset_y.setValue(-20)
v = dd.values()["params"]
check(v["style"] == "angle" and v["angle"] == -30 and v["scale"] == 80 and not v["reverse"] and not v["dither"] and
      v["offset_y"] == -20, "and changes them")
dd.button.set_gradient(G.builtin("Foreground to Background"))
check([c for _, c in dd.values()["params"]["gradient"]["colors"]] == ["#ff0000", "#0000ff"],
      "a Foreground / Background preset is fixed to the current colours")
dd.offset_x.setValue(40)
from PySide6.QtWidgets import QPushButton
[b for b in dd.findChildren(QPushButton) if b.text() == "Centre"][0].click()
check(dd.values()["params"]["offset_x"] == 0, "Centre puts the offset back")

pfill = F.new("pattern", dict(F.default_params("pattern", "#111111", "#eeeeee"), pattern="Bricks", scale=200.0))
dd = FillDialog(None, pfill)
check(dd.values() == pfill and dd.pattern.count() == len(F.PATTERNS), "the pattern window lists every pattern")
dd.swap_colours()
v = dd.values()["params"]
check(v["color1"] == "#eeeeee" and v["color2"] == "#111111", "Swap swaps the colours")
GE.pick_colour = lambda c, parent: QColor("#00ff00")
dd.color1.click()
GE.pick_colour = None
check(dd.values()["params"]["color1"] == "#00ff00", "clicking a colour chooses another")
dd.transparent.setChecked(True)
check(dd.values()["params"]["transparent"] and not dd.color2.isEnabled(), "Transparent background")

# ---------------------------------------------------------------- in the app
win = MainWindow()
win.resize(1100, 700)
win.show()
check([a.text().replace("&", "") for a in win.fill_menu.actions()] == ["Solid Color…", "Gradient…", "Pattern…"],
      "Layer > New Fill Layer")
pa = [a for a in win.fill_adjust_menu.actions() if not a.isSeparator()]
check(pa[:3] == list(win.fill_layer_actions.values()) and win.adjust_layer_actions["levels"] in pa,
      "the Layers panel's button offers fill and adjustment layers")
dw = Document(120, 80, "#ffffff")
win.add_document(dw)


def run_fill(trigger, work, accept=True):
    def go():
        w = [x for x in QApplication.topLevelWidgets() if isinstance(x, FillDialog) and x.isVisible()]
        if not w:
            QTimer.singleShot(20, go)
            return
        work(w[0])
        w[0].timer.stop()
        w[0]._emit()
        app.processEvents()
        w[0].accept() if accept else w[0].reject()
    QTimer.singleShot(0, go)
    trigger()


seen = {}


def pick_green(dd):
    dd.picker.setCurrentColor(QColor("#00ff00"))
    dd.timer.stop()
    dd._emit()
    seen["preview"] = px(dw.composite(), 5, 5)[:3]


run_fill(lambda: win.fill_layer_actions["solid"].trigger(), pick_green)
check(seen.get("preview") == (0, 255, 0), "the canvas shows it while you choose")
check(dw.layer.fill == F.new("solid", {"color": "#00ff00"}) and px(dw.composite(), 5, 5)[:3] == (0, 255, 0),
      "Solid Color… adds a colour fill layer")
check(dw.history_labels()[0][-1] == "New Color Fill Layer" and len(dw.history_labels()[0]) == 2,
      "as one undo step")
app.processEvents()
check(win.act_edit_fill.isEnabled() and win.act_rasterize_fill.isEnabled() and win.act_layer_style.isEnabled() and
      not win.act_mask_delete.isEnabled() and not win.act_edit_adjust.isEnabled(), "the Layer menu fits a fill layer")
win.properties.refresh()
from PySide6.QtWidgets import QLabel
titles = [w.text() for w in win.properties.widget().findChildren(QLabel) if w.objectName() == "propertiesTitle"]
check(titles == ["Fill Layer: Color Fill"], "Properties says what it is")
check("quick_edit_fill" in win.properties.buttons and "quick_rasterize_fill" in win.properties.buttons,
      "with its quick actions")

n = len(dw.layers)
run_fill(lambda: win.new_fill_layer("pattern"), lambda dd: pick(dd, "Polka Dots"), accept=False)
check(len(dw.layers) == n and dw.history_labels()[0][-1] == "New Color Fill Layer" and not dw.redo_stack,
      "Cancel leaves no layer and no history")

run_fill(lambda: win.new_fill_layer("gradient"), lambda dd: dd.style.setCurrentIndex(dd.style.findData("radial")))
check(dw.layer.fill["kind"] == "gradient" and dw.layer.fill["params"]["style"] == "radial", "Gradient… too")
run_fill(lambda: win.new_fill_layer("pattern"), lambda dd: pick(dd, "Waves"))
check(dw.layer.fill["kind"] == "pattern" and dw.layer.fill["params"]["pattern"] == "Waves", "and Pattern…")

before = ops.to_array(dw.composite())
run_fill(lambda: win.edit_fill(), lambda dd: pick(dd, "Grid"), accept=False)
check(dw.layer.fill["params"]["pattern"] == "Waves" and (ops.to_array(dw.composite()) == before).all(),
      "cancelling an edit puts everything back")
k = len(dw.history_labels()[0])
run_fill(lambda: win.act_edit_fill.trigger(), lambda dd: pick(dd, "Grid"))
check(dw.layer.fill["params"]["pattern"] == "Grid" and dw.history_labels()[0][-1] == "Edit Pattern Fill" and
      len(dw.history_labels()[0]) == k + 1, "Edit Fill… changes it, in one undo step")
run_fill(lambda: win.layers.list.fill_double_clicked.emit(dw.active),
         lambda dd: dd.scale.setValue(300))
check(dw.layer.fill["params"]["scale"] == 300, "double-clicking its thumbnail edits it")

win.layers.refresh()
app.processEvents()
win.act_rasterize_fill.trigger()
check(dw.layer.fill is None and dw.history_labels()[0][-1] == "Rasterize Fill Layer", "Rasterize Fill Layer")
app.processEvents()
check(not win.act_edit_fill.isEnabled(), "after which it's a pixel layer")

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
