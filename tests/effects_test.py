"""Layer effects (Layer > Layer Style): drop shadow, outer glow, stroke and colour overlay; how they are
composited, cached, undone, merged and saved, and the Layer Style dialog."""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QPoint, QRect, QTimer, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication

from easel import fileio
from easel import fx
from easel import imageops as ops
from easel.app import MainWindow
from easel.document import Document, new_image
from easel import dialogs as dlg
from easel.panels import fx_badge_rect

app = QApplication(sys.argv)
ERRORS = []
sys.excepthook = lambda *a: (ERRORS.append(a), sys.__excepthook__(*a))
passed = 0


def check(cond, what):
    global passed
    if not cond:
        raise AssertionError(what)
    passed += 1


def style(**on):
    """Effects with the named ones on, e.g. style(stroke={"size": 4})."""
    e = fx.default_effects()
    for k, vals in on.items():
        e[k]["on"] = True
        e[k].update(vals)
    return e


def square_doc(w=200, h=160, box=(60, 50, 80, 60), color=(40, 120, 220)):
    d = Document(w, h, "#ffffff")
    a = np.zeros((h, w, 4), np.uint8)
    x, y, bw, bh = box
    a[y:y + bh, x:x + bw] = (*color, 255)
    d.add_layer(image=ops.to_qimage(a))
    return d


def comp(d, **kw):
    return ops.to_array(d.composite(**kw))


# ------------------------------------------------------------------ the renderer
a = np.zeros((100, 100, 4), np.uint8)
a[40:60, 40:60] = (200, 50, 50, 255)
check(fx.render(a, None) is a and fx.render(a, fx.default_effects()) is a, "no effects on: pixels untouched")
check(fx.reach(None) == 0 and fx.reach(fx.default_effects()) == 0, "nothing on: no reach")

r = fx.render(a, style(stroke={"size": 4, "color": "#00ff00", "position": "outside"}))
check(tuple(r[50, 37]) == (0, 255, 0, 255), "outside stroke surrounds the shape")
check(tuple(r[50, 50]) == (200, 50, 50, 255), "outside stroke leaves the shape alone")
check(r[50, 33, 3] == 0, "stroke is only as wide as its size")
r = fx.render(a, style(stroke={"size": 4, "color": "#00ff00", "position": "inside"}))
check(tuple(r[50, 41]) == (0, 255, 0, 255) and r[50, 38, 3] == 0, "inside stroke stays inside")
check(tuple(r[50, 50]) == (200, 50, 50, 255), "inside stroke keeps the middle")
r = fx.render(a, style(stroke={"size": 4, "color": "#00ff00", "position": "center"}))
check(tuple(r[50, 39]) == (0, 255, 0, 255) and tuple(r[50, 41]) == (0, 255, 0, 255), "centre stroke straddles the edge")

e = style(drop_shadow={"angle": 90, "distance": 10, "size": 0, "opacity": 1.0})
r = fx.render(a, e)
check(r[65, 50, 3] == 255 and tuple(r[65, 50, :3]) == (0, 0, 0), "light from above casts the shadow downwards")
check(r[35, 50, 3] == 0, "and not upwards")
check(tuple(r[50, 50]) == (200, 50, 50, 255), "the shadow goes under the layer")
e = style(drop_shadow={"angle": 0, "distance": 10, "size": 0, "opacity": 1.0})
check(fx.render(a, e)[50, 35, 3] == 255 and fx.render(a, e)[50, 65, 3] == 0, "light from the right: shadow to the left")
soft = fx.render(a, style(drop_shadow={"angle": 90, "distance": 10, "size": 12, "opacity": 1.0}))
edge = soft[60:85, 50, 3].astype(int)
check(np.all(np.diff(edge[3:]) <= 0) and 0 < edge[-6] < 255, "a shadow with size fades out softly")
half = fx.render(a, style(drop_shadow={"angle": 90, "distance": 10, "size": 0, "opacity": 0.5}))
check(abs(int(half[65, 50, 3]) - 128) <= 2, "shadow opacity")

g = fx.render(a, style(outer_glow={"size": 12, "color": "#ffff00", "opacity": 1.0}))
check(g[50, 37, 3] > 60 and g[50, 37, 0] == 255 and g[50, 37, 2] == 0, "outer glow shines around the shape")
check(g[50, 37, 3] > g[50, 32, 3] > 0, "and fades with distance")
g2 = fx.render(a, style(outer_glow={"size": 12, "spread": 80, "color": "#ffff00", "opacity": 1.0}))
check(g2[50, 34, 3] > g[50, 34, 3], "spread makes the glow stronger further out")

o = fx.render(a, style(color_overlay={"color": "#0000ff", "opacity": 1.0}))
check(tuple(o[50, 50]) == (0, 0, 255, 255) and o[10, 10, 3] == 0, "colour overlay recolours only the layer")
o = fx.render(a, style(color_overlay={"color": "#0000ff", "opacity": 0.5}))
check(abs(int(o[50, 50, 0]) - 100) <= 1 and abs(int(o[50, 50, 2]) - 153) <= 1, "overlay opacity mixes")

semi = a.copy()
semi[..., 3] = np.where(semi[..., 3] > 0, 128, 0)
r = fx.render(semi, style(stroke={"size": 3, "color": "#000000", "position": "outside"}))
check(r[50, 38, 3] == 128 and r[50, 50, 3] == 128, "half-transparent layer: stroke follows its strength")

e = style(drop_shadow={"distance": 20, "size": 10}, outer_glow={"size": 30}, stroke={"size": 5})
check(fx.reach(e) >= 45, f"reach covers the biggest effect ({fx.reach(e)})")
back = fx.from_json(fx.to_json(e))
check(back == e, "effects survive JSON")
check(fx.normalized({"stroke": {"on": True, "size": 7.0, "bogus": 1}})["stroke"] ==
      dict(fx.DEFAULTS["stroke"], on=True, size=7), "partial / unknown settings are filled in and dropped")

# ------------------------------------------------------------------ in the document
d = square_doc()
plain = comp(d)
check(d.layer.effects is None and not d.layer.has_effects, "layers start without effects")
d.set_effects(style(stroke={"size": 5, "color": "#ff0000"}))
check(d.undo_stack[-1][0] == "Layer Style", "Layer Style is an undo step")
s = comp(d)
check(tuple(s[80, 57, :3]) == (255, 0, 0), "the composite shows the stroke")
check(tuple(s[80, 100, :3]) == (40, 120, 220), "and the layer")
d.undo()
check(np.array_equal(comp(d), plain) and d.layer.effects is None, "undo removes the style")
d.redo()
check(np.array_equal(comp(d), s), "redo brings it back")
n = len(d.undo_stack)
d.set_effects(fx.copy_effects(d.layer.effects))
check(len(d.undo_stack) == n, "setting the same style again adds no step")

# cached until something changes
d.composite()
key = d.layer._fx_cache[0]
d.composite()
check(d.layer._fx_cache[0] == key, "the styled layer is cached")
d.checkpoint("Paint")
img = d.layer.image.copy()
p = QPainter(img)
p.fillRect(150, 20, 20, 20, QColor("#00aa00"))
p.end()
d.set_layer_image(img)
s2 = comp(d)
check(tuple(s2[30, 147, :3]) == (255, 0, 0), "painting new pixels gets the stroke too")
check(d.layer._fx_cache[0] != key, "and refreshes the cache")
d.undo()

# a live preview (region only) matches the full render
full = comp(d)
d2 = square_doc()
d2.set_effects(style(stroke={"size": 5}, drop_shadow={"distance": 9, "size": 12}, outer_glow={"size": 15}))
full = comp(d2)
target = d2.composite()
over = {d2.active: ops.to_qimage(ops.to_array(d2.layer.image))}
for rect in (QRect(50, 40, 10, 10), QRect(130, 100, 30, 30), QRect(0, 0, 200, 160)):
    t2 = new_image(200, 160)
    d2.composite(rect, over, t2)
    part = ops.to_array(t2)[rect.y():rect.bottom() + 1, rect.x():rect.right() + 1].astype(int)
    want = full[rect.y():rect.bottom() + 1, rect.x():rect.right() + 1].astype(int)
    check(np.abs(part - want).max() <= 2, f"region {rect.getRect()} renders like the whole")
t2 = new_image(200, 160)
d2.composite(QRect(60, 50, 2, 2), over, t2)
grown = ops.to_array(t2)
check(grown[50, 50, 3] > 0, "a small change redraws as far as the effects reach")

# hidden, opacity and blend still apply; the mask shapes the effects
d3 = square_doc()
d3.set_effects(style(stroke={"size": 5, "color": "#ff0000"}))
d3.set_layer_props(d3.active, "Hide Layer", visible=False)
check(np.array_equal(comp(d3), comp(square_doc(color=(255, 255, 255)))), "a hidden layer shows no effects")
d3.set_layer_props(d3.active, "Show Layer", visible=True, opacity=0.5)
check(abs(int(comp(d3)[80, 57, 1]) - 128) <= 2, "layer opacity fades the effects too")
d3.set_layer_props(d3.active, "x", opacity=1.0)
d3.add_mask(from_selection=False, reveal=True)
m = d3.layer.mask.copy()
p = QPainter(m)
p.fillRect(0, 0, 100, 160, QColor("black"))
p.end()
d3.layer.mask = m
d3.layer.edit_mask = False
d3.changed.emit(QRect())
r = comp(d3)
check(tuple(r[80, 105, :3]) == (40, 120, 220) and tuple(r[80, 97, :3]) == (255, 0, 0), "the stroke follows the mask's edge")
check(tuple(r[80, 70, :3]) == (255, 255, 255) and tuple(r[80, 57, :3]) == (255, 255, 255), "and the hidden part has none")

# duplicate, merge down, merge visible
d4 = square_doc()
d4.set_effects(style(drop_shadow={"distance": 8, "size": 6}))
want = comp(d4)
d4.duplicate_layer()
check(d4.layer.effects == d4.layers[d4.active - 1].effects and d4.layer.effects is not d4.layers[d4.active - 1].effects,
      "a duplicate gets its own copy of the style")
d4.undo()
d4.merge_down()
check(len(d4.layers) == 1 and d4.layer.effects is None, "merge down makes one plain layer")
check(np.abs(comp(d4).astype(int) - want.astype(int)).max() <= 2, "with the effects baked into its pixels")
d4.undo()
d4.merge_visible()
check(np.abs(comp(d4).astype(int) - want.astype(int)).max() <= 2 and d4.layer.effects is None, "merge visible bakes them too")

# .ora keeps the style; other programs get the look in mergedimage.png
d5 = square_doc()
e5 = style(stroke={"size": 3, "color": "#123456", "position": "inside"}, outer_glow={"size": 9})
d5.set_effects(e5)
path = os.path.join(tmp, "fx.ora")
fileio.save_ora(d5, path)
d6 = fileio.load_ora(path)
check(d6.layers[1].effects == e5 and d6.layers[0].effects is None, ".ora keeps each layer's style")
check(np.array_equal(comp(d6), comp(d5)), "and it looks the same after loading")
import zipfile
with zipfile.ZipFile(path) as z:
    from PySide6.QtGui import QImage
    mi = QImage()
    mi.loadFromData(z.read("mergedimage.png"))
check(np.abs(ops.to_array(mi).astype(int) - comp(d5).astype(int)).max() <= 1, "the saved merged image includes the effects")

# speed: a big canvas styles in well under two seconds, then draws from the cache
big = square_doc(3000, 2000, (500, 400, 1500, 1000))
big.set_effects(style(drop_shadow={"size": 20}, outer_glow={"size": 25}, stroke={"size": 6}))
t = time.time()
big.composite()
first = time.time() - t
t = time.time()
big.composite()
again = time.time() - t
check(first < 2.0 and again < 0.2, f"6 MP canvas: {first:.2f}s first, {again:.3f}s cached")

# ------------------------------------------------------------------ the app
win = MainWindow()
win.resize(1300, 850)
win.settings.setValue("auto_update", False)
win.show()
app.processEvents()
doc = square_doc()
v = win.add_document(doc)
app.processEvents()
check(not win.act_clear_style.isEnabled(), "Clear Layer Style is off without a style")


def on_dialog(fn):
    def run():
        w = QApplication.activeModalWidget()
        if isinstance(w, dlg.LayerStyleDialog):
            fn(w)
        else:
            QTimer.singleShot(20, run)
    QTimer.singleShot(0, run)


seen = {}


def tweak(w):
    check(w.list.currentRow() == fx.EFFECTS.index("stroke"), "the dialog opens on the effect asked for")
    w.widgets["stroke"]["size"].setValue(6)          # changing a setting turns the effect on
    check(w.list.item(fx.EFFECTS.index("stroke")).checkState() == Qt.Checked, "changing a setting ticks its effect")
    w.widgets["stroke"]["color"].set_color("#ff0000")
    w._set("stroke", "color", "#ff0000")
    w._emit()
    app.processEvents()
    seen["preview"] = ops.to_array(v.comp)[80, 55, :3].tolist()
    w.reject()


on_dialog(tweak)
n = len(doc.undo_stack)
win.layer_style("stroke")
check(seen["preview"] == [255, 0, 0], "the canvas previews the style while the dialog is open")
check(doc.layer.effects is None and len(doc.undo_stack) == n, "Cancel leaves the layer as it was")
check(tuple(ops.to_array(v.comp)[80, 55, :3]) == (255, 255, 255), "and the canvas too")


def accept(w):
    w.list.item(fx.EFFECTS.index("drop_shadow")).setCheckState(Qt.Checked)
    w.widgets["drop_shadow"]["distance"].setValue(12)
    w.accept()


on_dialog(accept)
win.layer_style()
check(doc.layer.has_effects and doc.layer.effects["drop_shadow"]["distance"] == 12, "OK applies the style")
check(doc.undo_stack[-1][0] == "Layer Style" and len(doc.undo_stack) == n + 1, "as one undo step")
app.processEvents()
check(win.act_clear_style.isEnabled(), "Clear Layer Style is on with a style")


def preview_off(w):
    w.list.item(fx.EFFECTS.index("color_overlay")).setCheckState(Qt.Checked)
    w._emit()
    on = ops.to_array(v.comp)[80, 100, :3].tolist()
    w.show_preview.setChecked(False)
    w._emit()
    seen["off"] = (on, ops.to_array(v.comp)[80, 100, :3].tolist())
    w._clear()
    check(w.effects() is None, "Clear All turns everything off")
    w.reject()


on_dialog(preview_off)
win.layer_style()
on, off = seen["off"]
check(on != [40, 120, 220] and off == [40, 120, 220], "unticking Preview shows the layer as it was")
check(doc.layer.effects["drop_shadow"]["on"], "and Cancel keeps the existing style")

# the Layers panel marks the layer and opens the dialog from the badge
lst = win.layers.list
item = lst.item(0)
rect = lst.visualItemRect(item)
got = []
lst.fx_double_clicked.connect(got.append)
on_dialog(lambda w: (got.append("dialog"), w.reject()))
from PySide6.QtTest import QTest
QTest.mouseDClick(lst.viewport(), Qt.LeftButton, Qt.NoModifier, fx_badge_rect(rect).center().toPoint())
check(sorted(map(str, got)) == sorted([str(doc.active), "dialog"]), f"double-clicking fx opens the layer's style ({got})")

win.act_clear_style.trigger()
check(doc.layer.effects is None and doc.undo_stack[-1][0] == "Clear Layer Style", "Clear Layer Style")
win._undo()
check(doc.layer.has_effects, "and it undoes")

check(not ERRORS, ERRORS)
doc.mark_saved()
win.close()
print(f"OK {passed} checks")
