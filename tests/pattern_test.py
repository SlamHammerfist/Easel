"""Patterns: the library, Define Pattern, the pattern picker, Fill with Pattern, the Paint Bucket's pattern fill,
image patterns in fill layers, and the Pattern Overlay layer style."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EASEL_SETTINGS"] = os.path.join(tempfile.mkdtemp(), "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QPointF, QRect, QSettings, QTimer
from PySide6.QtGui import QColor, QImage, QPainterPath
from PySide6.QtWidgets import QApplication, QComboBox, QLabel

app = QApplication([])

from easel import dialogs as dlg
from easel import fileio
from easel import fills as F
from easel import fx as fxlib
from easel import imageops as ops
from easel import patterns as P
from easel import patternui as PU
from easel.app import MainWindow
from easel.document import Document, new_image
from easel.filldialog import FillDialog

passed = failed = 0
TMP = tempfile.mkdtemp()


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


def arr_of(img):
    return ops.to_array(img)


def settings():
    return QSettings(os.path.join(tempfile.mkdtemp(), "s.ini"), QSettings.IniFormat)


# a 4 x 3 image pattern: red, green, blue, half-clear white in the first row
TILE = np.zeros((3, 4, 4), np.uint8)
TILE[...] = (10, 20, 30, 255)
TILE[0, 0] = (255, 0, 0, 255)
TILE[0, 1] = (0, 255, 0, 255)
TILE[0, 2] = (0, 0, 255, 255)
TILE[0, 3] = (255, 255, 255, 128)

# ---------------------------------------------------------------- the model
img = P.make_image("Tiny", TILE)
check(img["name"] == "Tiny" and isinstance(img["png"], str), "an image pattern keeps its name and pixels")
check((P.image_array(img) == TILE).all(), "and gives them back exactly")
check(P.clean_image({"name": "x", "png": "not base64!"}) is None and P.clean_image(None) is None and
      P.clean_image({"png": 5}) is None, "a broken image pattern is refused")
spec = P.clean_spec({"image": img})
check(spec["image"] == img and spec["pattern"] == "Checkerboard", "a spec with an image")
check(P.clean_spec({"pattern": "Nope", "color1": "bad"}) == P.default_spec(), "a bad spec gets the defaults")
check(P.spec_name(spec) == "Tiny" and P.spec_name(P.default_spec()) == "Checkerboard", "spec names")
r = P.render(spec, 10, 7)
check(r.shape == (7, 10, 4) and tuple(r[0, 0]) == (255, 0, 0, 255) and tuple(r[0, 4]) == (255, 0, 0, 255) and
      tuple(r[3, 1]) == (0, 255, 0, 255) and tuple(r[0, 7]) == (255, 255, 255, 128), "an image pattern repeats")
r2 = P.render(spec, 10, 7, origin=(1, 0))
check(tuple(r2[0, 0]) == (0, 255, 0, 255) and (r2[:, :9] == P.render(spec, 11, 7)[:, 1:10]).all(),
      "an origin lines the pattern up with the canvas")
check(P.tile(spec, 200).shape == (6, 8, 4), "an image pattern scales")
check(P.tile(P.default_spec(), 50).shape == (16, 16, 4), "a shape pattern scales from 32 px")
t = P.tile(dict(P.default_spec("#ff0000", "#0000ff"), transparent=True))
check(t[..., 3].min() == 0 and t[..., 3].max() == 255 and (t[t[..., 3] > 0][:, :3] == (255, 0, 0)).all(),
      "a shape pattern's background can be transparent")

store = P.PatternStore(settings())
check(store.all() == [], "the library starts empty")
check(store.add(img) == 0 and store.add(dict(img, name="Copy")) == 0 and len(store.items) == 1,
      "adding the same pixels twice keeps one")
check(store.add({"png": "junk"}) is None, "a broken pattern isn't added")
big = np.zeros((5, 5, 4), np.uint8)
big[..., 3] = 255
check(store.add(P.make_image("Black", big)) == 1 and store.unique_name() == "Pattern 1", "a second one")
store.rename(1, "  Ink  ")
check(store.items[1]["name"] == "Ink", "rename (tidied)")
store.rename(1, "   ")
check(store.items[1]["name"] == "Ink", "an empty name is ignored")
again = P.PatternStore(store.settings)
check([p["name"] for p in again.all()] == ["Tiny", "Ink"] and P.same_image(again.items[0], img),
      "the library is kept in the settings")
store.remove(0)
check([p["name"] for p in P.PatternStore(store.settings).all()] == ["Ink"], "remove")
store.settings.setValue(P.PatternStore.KEY, "not json")
check(P.PatternStore(store.settings).all() == [], "bad settings are ignored")

# ---------------------------------------------------------------- image patterns in fill layers
f = F.new("pattern", dict(P.default_spec(), image=img, scale=100.0))
check(F.from_json(F.to_json(f)) == f and F.summary(f) == "Tiny", "a fill layer can use an image pattern")
a = F.render_array(f, 9, 4)
check(tuple(a[0, 4]) == (255, 0, 0, 255) and tuple(a[1, 0]) == (10, 20, 30, 255), "and draws it")
d = Document(40, 30, "#ffffff")
d.add_fill_layer(f)
path = os.path.join(TMP, "imgfill.ora")
fileio.save_ora(d, path)
back = fileio.load_ora(path).layers[-1]
check(back.fill == f, "it saves and loads, pixels and all")

# ---------------------------------------------------------------- the picker
ps = P.PatternStore(settings())
ch = PU.PatternChooser(ps)
check(ch.combo.count() == len(P.SHAPES) and ch.value() == {"pattern": "Checkerboard", "image": None},
      "the picker lists the shape patterns")
ch.combo.setCurrentIndex(4)
check(ch.value()["pattern"] == P.SHAPES[4], "and picks one")
seen = []
ch.changed.connect(lambda: seen.append(1))
i = ch.add(img)
check(i == 0 and ch.value()["image"] == ps.items[0] and seen, "a new pattern joins the list, chosen")
ch2 = PU.PatternChooser(ps, {"image": img})
check(ch2.value()["image"]["png"] == img["png"], "a picker opens on an image pattern in the library")
other = P.make_image("Elsewhere", big)
ch3 = PU.PatternChooser(ps, {"image": other})
texts = [ch3.combo.itemText(k) for k in range(ch3.combo.count())]
check("Elsewhere (in this image)" in texts and ch3.value()["image"]["png"] == other["png"],
      "a pattern from a document that isn't in your library is still shown")
png = os.path.join(TMP, "wood.png")
wood = QImage(2000, 1000, QImage.Format_ARGB32)
wood.fill(QColor("#8b5a2b"))
wood.save(png)
PU.open_file = lambda parent: png
i = ch.from_file()
PU.open_file = None
check(i == 1 and ps.items[1]["name"] == "wood" and P.image_array(ps.items[1]).shape[:2] == (512, 1024),
      "Pattern from Image File (a big image is shrunk to 1024 px)")
ch._fill_menu()
acts = {a.text().replace("&", ""): a for a in ch.menu.actions()}
check(acts["Rename Pattern…"].isEnabled() and acts["Delete Pattern"].isEnabled(), "your patterns can be managed")
PU.ask_name = lambda *a: "Oak"
ch.rename()
PU.ask_name = None
check(ps.items[1]["name"] == "Oak" and ch.combo.currentText() == "Oak", "Rename Pattern")
PU.confirm = lambda *a: False
ch.delete()
check(len(ps.items) == 2, "Delete asks first")
PU.confirm = lambda *a: True
ch.delete()
PU.confirm = None
check(len(ps.items) == 1 and ch.value()["image"] is None, "and deletes")
ch.combo.setCurrentIndex(0)
ch._fill_menu()
acts = {a.text().replace("&", ""): a for a in ch.menu.actions()}
check(not acts["Rename Pattern…"].isEnabled() and not acts["Delete Pattern"].isEnabled(),
      "the shape patterns can't be renamed or deleted")

# the fill layer window uses it
dd = FillDialog(None, f, patterns=ps)
check(dd.values() == f and not dd.colours.isEnabled(), "a fill layer's window shows its image pattern (no colours)")
dd.pattern.setCurrentIndex(2)
check(dd.values()["params"]["image"] is None and dd.colours.isEnabled(), "a shape pattern takes colours again")

# ---------------------------------------------------------------- in the app
win = MainWindow()
win.resize(1100, 700)
win.show()
win.pattern_store.items = []
win.pattern_store.save()
from PySide6.QtWidgets import QMenu
edit = [m for m in win.findChildren(QMenu) if m.title().replace("&", "") == "Edit"]
check(edit and win.act_define_pattern in edit[0].actions() and win.act_fill_pattern in edit[0].actions(),
      "Edit → Define Pattern… and Fill with Pattern…")

dw = Document(60, 40, "#ffffff")
win.add_document(dw)
lay = dw.add_layer()
art = np.zeros((40, 60, 4), np.uint8)
art[10:20, 10:20] = (200, 50, 50, 255)
art[10:20, 20:30] = (50, 50, 200, 255)
dw.set_layer_image(ops.to_qimage(art))
pp = QPainterPath()
pp.addRect(10, 10, 20, 10)
dw.set_selection(pp)
PU.ask_name = lambda *a: "Flag"
i = win.define_pattern()
PU.ask_name = None
got = P.image_array(win.pattern_store.items[i])
check(win.pattern_store.items[i]["name"] == "Flag" and got.shape == (10, 20, 4) and (got == art[10:20, 10:30]).all(),
      "Define Pattern keeps the selected part of the layer")
n = len(win.pattern_store.items)
PU.ask_name = lambda *a: None
win.define_pattern()
check(len(win.pattern_store.items) == n, "Cancel keeps nothing")
pp = QPainterPath()
pp.addRect(40, 25, 10, 10)
dw.set_selection(pp)
PU.ask_name = lambda *a: "x"
check(win.define_pattern() is None and len(win.pattern_store.items) == n, "an empty area isn't kept")
dw.set_active(0)
dw.add_adjustment_layer("invert")
dw.set_selection(pp)
i = win.define_pattern()
check(i is not None and P.image_array(win.pattern_store.items[i])[0, 0, 0] == 0,
      "on an adjustment layer it keeps what you see")
PU.ask_name = None
big_doc = Document(1100, 20, "#ffffff")
win.add_document(big_doc)
check(win.define_pattern() is None, "a pattern can't be bigger than 1024 px")


def run(cls, trigger, work, accept=True):
    def go():
        w = [x for x in QApplication.topLevelWidgets() if isinstance(x, cls) and x.isVisible()]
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


d2 = Document(50, 30, "#ffffff")
win.add_document(d2)
d2.add_layer()
pp = QPainterPath()
pp.addRect(0, 0, 25, 30)
d2.set_selection(pp)
seen = {}


def fill_work(dd):
    k = [dd.chooser.combo.itemText(j) for j in range(dd.chooser.combo.count())].index("Flag")
    dd.chooser.combo.setCurrentIndex(k)
    dd.timer.stop()
    dd._emit()
    seen["preview"] = tuple(arr_of(d2.composite())[0, 0])


before = arr_of(d2.composite())
run(PU.PatternFillDialog, lambda: win.fill_with_pattern(), fill_work, accept=False)
check(seen["preview"][:3] == (200, 50, 50), "Fill with Pattern is previewed")
check((arr_of(d2.composite()) == before).all() and d2.history_labels()[0][-1] != "Fill with Pattern",
      "Cancel changes nothing")
run(PU.PatternFillDialog, lambda: win.act_fill_pattern.trigger(), fill_work)
c = arr_of(d2.composite())
check(tuple(c[0, 0, :3]) == (200, 50, 50) and tuple(c[0, 10, :3]) == (50, 50, 200) and
      tuple(c[0, 20, :3]) == (200, 50, 50) and tuple(c[0, 40, :3]) == (255, 255, 255),
      "it fills the selection with the pattern, lined up with the canvas")
check(d2.history_labels()[0][-1] == "Fill with Pattern", "as one undo step")
d2.undo()


def half(dd):
    dd.opacity.setValue(50)
    dd.scale.setValue(200)


run(PU.PatternFillDialog, lambda: win.fill_with_pattern(), half)
c = arr_of(d2.composite())
check(abs(int(c[0, 0, 1]) - 152) <= 2 and tuple(c[0, 30, :3]) == (255, 255, 255),
      "with opacity and scale (and it remembers the last pattern)")
d2.undo()

# the Paint Bucket
win.set_tool("fill")
app.processEvents()
src = win.findChild(QComboBox, "fillSource")
check(src is not None and src.currentData() == "fg", "the Paint Bucket fills with the foreground colour by default")
src.setCurrentIndex(src.findData("pattern"))
app.processEvents()
pc = win.findChild(PU.PatternChooser, "bucketPattern")
check(win.opts.fill_source == "pattern" and pc is not None and pc.isVisible(), "or a pattern")
k = [pc.combo.itemText(j) for j in range(pc.combo.count())].index("Flag")
pc.combo.setCurrentIndex(k)
check(win.opts.fill_pattern["image"]["name"] == "Flag", "chosen in the options bar")
d3 = Document(60, 30, "#ffffff")
win.add_document(d3)
blk = np.full((30, 60, 4), 255, np.uint8)
blk[:, 30:] = (0, 0, 0, 255)
d3.set_layer_image(ops.to_qimage(blk))
win.view._fill(QPointF(5, 5))
c = arr_of(d3.composite())
check(tuple(c[0, 0, :3]) == (200, 50, 50) and tuple(c[0, 15, :3]) == (50, 50, 200) and
      tuple(c[0, 25, :3]) == (200, 50, 50) and tuple(c[0, 45, :3]) == (0, 0, 0),
      "the bucket fills the area it's clicked in with the pattern")
check(d3.history_labels()[0][-1] == "Paint Bucket", "one undo step")
d3.undo()
win.opts.fill_pattern = {"pattern": "Stripes", "image": None}
win.opts.set(primary=QColor("#ff0000"), secondary=QColor("#00ff00"))
win.view._fill(QPointF(5, 5))
c = arr_of(d3.composite())
check(tuple(c[0, 0, :3]) == (255, 0, 0) and tuple(c[0, 20, :3]) == (0, 255, 0), "a shape pattern uses fg and bg")
d3.undo()
win.opts.fill_pattern = {"pattern": "Checkerboard", "image": win.pattern_store.items[0]}
win._save_tool_settings()
win.opts.fill_source, win.opts.fill_pattern = "fg", {"pattern": "Grid", "image": None}
win._load_tool_settings()
check(win.opts.fill_source == "pattern" and win.opts.fill_pattern["image"]["name"] == "Flag",
      "the bucket's pattern is remembered")
src = win.findChild(QComboBox, "fillSource")
win.opts.fill_source = "fg"

# ---------------------------------------------------------------- Pattern Overlay
e = fxlib.default_effects()
check("pattern_overlay" in fxlib.EFFECTS and fxlib.LABELS["pattern_overlay"] == "Pattern Overlay",
      "Pattern Overlay is a layer effect")
e["pattern_overlay"].update(on=True, spec=P.clean_spec({"image": img}))
sq = np.zeros((6, 8, 4), np.uint8)
sq[1:5, 1:7] = (90, 90, 90, 255)
r = fxlib.render(sq, e)
check(tuple(r[1, 1]) == (10, 20, 30, 255) and tuple(r[3, 1]) == (0, 255, 0, 255) and r[0, 0, 3] == 0,
      "it covers the layer's pixels (not its gaps)")
check(tuple(fxlib.render(sq, e)[3, 1]) == (0, 255, 0, 255) and tuple(fxlib.render(sq, e, (3, 0))[3, 1]) == (255, 0, 0, 255),
      "lined up with the canvas")
e["pattern_overlay"]["opacity"] = 0.5
r = fxlib.render(sq, e)
check(abs(int(r[3, 1, 1]) - 172) <= 2, "with opacity")
back = fxlib.from_json(fxlib.to_json(e))
check(back["pattern_overlay"]["spec"]["image"] == img, "it saves and loads")
check(fxlib.normalized({"pattern_overlay": {"spec": "bad"}})["pattern_overlay"]["spec"] == P.default_spec(),
      "a bad pattern gets the default")
check(fxlib.normalized({"pattern_overlay": {"scale": 5000}})["pattern_overlay"]["scale"] == 1000, "scale is limited")

d4 = Document(40, 20, "#ffffff")
win.add_document(d4)
d4.add_layer()
sqa = np.zeros((20, 40, 4), np.uint8)
sqa[2:18, 2:38] = (90, 90, 90, 255)
d4.set_layer_image(ops.to_qimage(sqa))


def style_work(dd):
    k = fxlib.EFFECTS.index("pattern_overlay")
    dd.list.setCurrentRow(k)
    ch = dd.widgets["pattern_overlay"]["spec"]
    j = [ch.combo.itemText(n) for n in range(ch.combo.count())].index("Flag")
    ch.combo.setCurrentIndex(j)


run(dlg.LayerStyleDialog, lambda: win.layer_style(), style_work)
po = d4.layer.effects["pattern_overlay"] if d4.layer.effects else None
check(po is not None and po["on"] and po["spec"]["image"]["name"] == "Flag", "Layer Style → Pattern Overlay")
c = arr_of(d4.composite())
check(tuple(c[5, 5, :3]) == (200, 50, 50) and tuple(c[5, 15, :3]) == (50, 50, 200) and
      tuple(c[5, 25, :3]) == (200, 50, 50) and tuple(c[0, 0, :3]) == (255, 255, 255),
      "the layer shows the pattern, lined up with the canvas")
path = os.path.join(TMP, "overlay.ora")
fileio.save_ora(d4, path)
back = fileio.load_ora(path)
check(back.layers[-1].effects["pattern_overlay"]["spec"]["image"]["name"] == "Flag" and
      (arr_of(back.composite()) == c).all(), "and saves with the file")

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
