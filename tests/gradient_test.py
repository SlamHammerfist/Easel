"""Gradients: the model and presets, the Gradient Editor, the Gradient tool's picker, and Gradient Map."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EASEL_SETTINGS"] = os.path.join(tempfile.mkdtemp(), "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QSettings, Qt, QTimer
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QMenu

app = QApplication([])

from easel import gradients as G
from easel import gradienteditor as GE
from easel import adjustments as adjlib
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


# ---------------------------------------------------------------- the model
g = G.normalise({"name": "T", "colors": [[1.5, "#00F"], [0, "ff0000"]], "alphas": [[0.5, 2]]})
check(g["colors"] == [[0.0, "#ff0000"], [1.0, "#0000ff"]] and g["alphas"] == [[0.5, 1.0]],
      "stops are sorted, clamped and tidied")
for bad in (None, {"colors": []}, {"colors": [[0, "#zzzzzz"]]}, {"colors": [[0, "#12"]]}):
    try:
        G.normalise(bad)
        check(False, f"{bad} is refused")
    except ValueError:
        check(True, f"{bad} is refused")
check(G.from_json("not json") is None and G.from_json('{"colors": 5}') is None, "bad JSON gives None")
sun = G.builtin("Sunset")
check(G.from_json(G.to_json(sun)) == sun, "a gradient survives JSON")
bw = G.builtin("Black to White")
s = G.sample(bw, 5)
check(np.allclose(s[:, 0], [0, 63.75, 127.5, 191.25, 255]) and np.allclose(s[:, 3], 1), "colours change evenly")
half = G.make("H", [[0.25, "#000000"], [0.75, "#ffffff"]], [[0, 1.0], [1, 0.0]])
s = G.sample(half, 5)
check(s[0, 0] == 0 and s[4, 0] == 255 and abs(s[2, 0] - 127.5) < 1e-3, "end stops hold beyond themselves")
check(abs(s[2, 3] - 0.5) < 1e-6, "opacity changes evenly too")
fgbg = G.builtin("Foreground to Background")
check(G.uses_colours(fgbg) and not G.uses_colours(bw), "it knows which gradients follow the colours")
r = G.resolve(fgbg, QColor("#ff0000"), "#00ff00")
check(r["colors"] == [[0.0, "#ff0000"], [1.0, "#00ff00"]], "resolving fixes the foreground and background in")
check(tuple(G.sample(fgbg, 2, "#ff0000", "#0000ff")[1, :3]) == (0, 0, 255), "or they're filled in when sampled")
fl = G.flipped(half)
check(fl["colors"] == [[0.25, "#ffffff"], [0.75, "#000000"]] and fl["alphas"] == [[0.0, 0.0], [1.0, 1.0]],
      "flipping runs it the other way")
check(G.colour_at(bw, 0.5)[:3] == (128, 128, 128), "the colour at a point (for a new stop)")
st = G.qt_stops(sun, n=16)
ps = [p for p, _ in st]
check(ps == sorted(ps) and len(set(ps)) == len(ps) and ps[0] == 0 and ps[-1] == 1, "Qt stops run 0 to 1")
rf = G.qt_stops(bw, reflected=True, n=8)
check(rf[0][1].red() == 255 and rf[-1][1].red() == 255 and min(c.red() for _, c in rf) == 0,
      "reflected: light at both ends, dark in the middle")
rv = G.qt_stops(bw, reversed_=True, n=8)
check(rv[0][1].red() == 255 and rv[-1][1].red() == 0, "reversed")
names = [x["name"] for x in G.BUILTIN]
check(len(names) == len(set(names)) >= 8 and G.DEFAULT in names, "the built-in presets")
check(G.builtin("nope") is None, "an unknown preset is None")

# presets
sett = QSettings(os.path.join(tempfile.mkdtemp(), "p.ini"), QSettings.IniFormat)
store = G.GradientStore(sett)
n0 = len(store.all())
i = store.add(sun, "My Sunset")
check(len(store.all()) == n0 + 1 and store.all()[i]["name"] == "My Sunset" and not store.is_builtin(i),
      "your own preset goes after the built-in ones")
store2 = G.GradientStore(sett)
check(store2.all()[i] == store.all()[i], "and is remembered")
store.rename(i, "Dusk")
store.remove(0)
check(store.all()[i]["name"] == "Dusk" and len(store.all()) == n0 + 1, "renamed; built-in ones can't be removed")
store.remove(i)
check(len(G.GradientStore(sett).all()) == n0, "removed")
sett.setValue(G.GradientStore.KEY, "[{\"colors\": 1}, {\"name\": \"ok\", \"colors\": [[0, \"#123456\"]]}]")
check([x["name"] for x in G.GradientStore(sett).custom] == ["ok"], "a broken saved preset is skipped")
sett.setValue(G.GradientStore.KEY, "garbage")
check(G.GradientStore(sett).custom == [], "broken settings give no presets")

# Gradient Map
arr = np.zeros((2, 3, 4), np.uint8)
arr[0] = [[0, 0, 0, 255], [128, 128, 128, 200], [255, 255, 255, 255]]
arr[1] = [[255, 0, 0, 255], [0, 255, 0, 255], [0, 0, 255, 0]]
out = G.gradient_map(arr, bw)
check(np.abs(out[0, :, 0].astype(int) - [0, 128, 255]).max() <= 1 and np.array_equal(out[..., 3], arr[..., 3]),
      "Black to White maps brightness to grey, keeping opacity")
check(out[1, 0, 0] == out[1, 0, 1] == out[1, 0, 2] and abs(int(out[1, 0, 0]) - 76) <= 1, "colours go by brightness")
rev = G.gradient_map(arr, bw, reverse=True)
check(abs(int(rev[0, 0, 0]) - 255) <= 1 and abs(int(rev[0, 2, 0])) <= 1, "Reverse swaps the ends")
duo = G.gradient_map(arr, G.make("D", [[0, "#0000ff"], [1, "#ffff00"]]))
check(tuple(duo[0, 0, :3]) == (0, 0, 255) and tuple(duo[0, 2, :3]) == (255, 255, 0), "any colours")
see = G.gradient_map(arr, G.make("S", [[0, "#ff0000"], [1, "#ff0000"]], [[0, 0.0], [1, 0.0]]))
check(np.array_equal(see, arr), "where the gradient is see-through, the picture shows")
check(np.array_equal(G.gradient_map(arr), G.gradient_map(arr, bw)), "no gradient means Black to White")

# ---------------------------------------------------------------- the stop bar
bar = GE.StopBar(bw)
bar.resize(420, 80)
bar.show()
app.processEvents()
rect = bar.bar_rect()


def mouse(w, kind, x, y, mods=Qt.NoModifier):
    b = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    bs = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
    e = QMouseEvent(kind, QPointF(x, y), w.mapToGlobal(QPointF(x, y)), b, bs, mods)
    {QEvent.MouseButtonPress: w.mousePressEvent, QEvent.MouseMove: w.mouseMoveEvent,
     QEvent.MouseButtonRelease: w.mouseReleaseEvent}[kind](e)


below, above = rect.bottom() + 8, rect.top() - 8
mouse(bar, QEvent.MouseButtonPress, bar.x_of(0.5), below)
mouse(bar, QEvent.MouseButtonRelease, bar.x_of(0.5), below)
check(len(bar.g["colors"]) == 3 and bar.sel == ("colors", 1), "a click below the bar adds a colour stop")
check(bar.g["colors"][1][1] == "#808080" and abs(bar.g["colors"][1][0] - 0.5) < 0.01,
      "with the colour the gradient had there")
mouse(bar, QEvent.MouseButtonPress, bar.x_of(0.3), above)
mouse(bar, QEvent.MouseButtonRelease, bar.x_of(0.3), above)
check(len(bar.g["alphas"]) == 3 and bar.sel[0] == "alphas", "a click above adds an opacity stop")
mouse(bar, QEvent.MouseButtonPress, bar.x_of(0.5), below)
check(bar.sel == ("colors", 1), "clicking a stop picks it")
mouse(bar, QEvent.MouseMove, bar.x_of(0.5) + rect.width() * 0.6, below)
mouse(bar, QEvent.MouseButtonRelease, bar.x_of(0.5) + rect.width() * 0.6, below)
check(bar.stop() == [1.0, "#808080"], "dragging moves it, no further than the end")
bar.move_stop(0.8)
x = bar.x_of(0.8)
mouse(bar, QEvent.MouseButtonPress, x, below)
mouse(bar, QEvent.MouseMove, x - rect.width() * 0.6, below)
check(abs(bar.stop()[0] - 0.2) < 0.01 and bar.sel == ("colors", 1), "back the other way")
mouse(bar, QEvent.MouseMove, x - rect.width() * 0.6, below + 60)
check(bar._drag["away"], "dragged well away, it's marked to go")
mouse(bar, QEvent.MouseButtonRelease, x - rect.width() * 0.6, below + 60)
check(len(bar.g["colors"]) == 2, "and goes when let go")
bar.sel = ("colors", 0)
bar.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Right, Qt.NoModifier))
check(abs(bar.g["colors"][0][0] - 0.01) < 1e-9, "the arrow keys nudge a stop")
bar.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Right, Qt.ShiftModifier))
check(abs(bar.g["colors"][0][0] - 0.11) < 1e-9, "Shift + arrow nudges further")
bar.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Delete, Qt.NoModifier))
check(len(bar.g["colors"]) == 1, "Delete takes a stop away")
check(not bar.remove_stop() and len(bar.g["colors"]) == 1, "but not the last one")
bar.hide()

# ---------------------------------------------------------------- the editor
sett2 = QSettings(os.path.join(tempfile.mkdtemp(), "e.ini"), QSettings.IniFormat)
store = G.GradientStore(sett2)
ed = GE.GradientEditor(None, bw, store, "#ff0000", "#0000ff")
ed.show()
seen = []
ed.changed.connect(seen.append)
check(ed.presets.count() == len(G.BUILTIN), "the presets are shown")
ed.load_preset(names.index("Sunset"))
check(ed.bar.g == sun and ed.name.text() == "Sunset" and seen, "clicking a preset loads it")
ed.bar.sel = ("colors", 1)
ed._show_stop()
check(ed.colour_btn.isVisible() and not ed.opacity.isVisible() and ed.location.value() == 45,
      "a colour stop shows its colour and location")
GE.pick_colour = lambda c, parent: QColor("#123456")
ed._choose_colour()
check(ed.bar.g["colors"][1][1] == "#123456", "its colour can be chosen")
ed.colour_kind.setCurrentIndex(ed.colour_kind.findData("fg"))
ed._kind_chosen(ed.colour_kind.currentIndex())
check(ed.bar.g["colors"][1][1] == "fg", "or set to follow the foreground")
ed.colour_kind.setCurrentIndex(ed.colour_kind.findData("fixed"))
ed._kind_chosen(ed.colour_kind.currentIndex())
check(ed.bar.g["colors"][1][1] == "#ff0000", "and back to a fixed colour (the foreground's)")
GE.pick_colour = lambda c, parent: None
ed._choose_colour()
check(ed.bar.g["colors"][1][1] == "#ff0000", "cancelling the colour changes nothing")
ed.location.setValue(30)
check(abs(ed.bar.g["colors"][1][0] - 0.3) < 1e-9, "Location moves the stop")
ed.bar.sel = ("alphas", 0)
ed._show_stop()
check(ed.opacity.isVisible() and not ed.colour_btn.isVisible() and ed.opacity.value() == 100,
      "an opacity stop shows its opacity")
ed.opacity.setValue(40)
check(abs(ed.bar.g["alphas"][0][1] - 0.4) < 1e-9, "Opacity changes it")
first = ed.bar.g["colors"][0][1]
ed.reverse()
check(ed.bar.g["colors"][-1][1] == first and ed.bar.g["alphas"][-1] == [1.0, 0.4], "Reverse flips it")
ed.name.setText("Mine")
ed.save_preset()
check(len(store.all()) == len(G.BUILTIN) + 1 and store.all()[-1]["name"] == "Mine" and
      ed.presets.count() == len(G.BUILTIN) + 1, "Save as Preset keeps it")
GE.ask_name = lambda *a: "Yours"
ed.rename_preset(len(G.BUILTIN))
check(store.all()[-1]["name"] == "Yours", "your presets can be renamed")
GE.confirm = lambda *a: False
ed.delete_preset(len(G.BUILTIN))
check(len(store.all()) == len(G.BUILTIN) + 1, "deleting asks first")
GE.confirm = lambda *a: True
ed.delete_preset(len(G.BUILTIN))
check(len(store.all()) == len(G.BUILTIN) and ed.presets.count() == len(G.BUILTIN), "and deletes")
ed.name.setText("Final")
res = ed.result()
check(res["name"] == "Final" and res["colors"] == ed.bar.g["colors"], "the result is what's shown")
ed.reject()

# the picker button
btn = GE.GradientButton(bw, store, lambda: ("#ff0000", "#0000ff"))
got = []
btn.changed.connect(got.append)
btn._fill_menu()
acts = [a for a in btn.menu_.actions() if a.text()]
check([a.text() for a in acts[:len(G.BUILTIN)]] == names and acts[-1].text() == "Edit Gradient…",
      "its menu lists the presets, then Edit Gradient…")
acts[names.index("Ocean")].trigger()
check(btn.g["name"] == "Ocean" and got and got[-1]["name"] == "Ocean", "picking one from the menu uses it")


def edit_it(dd):
    dd.load_preset(names.index("Copper"))
    return True


btn.run_editor = edit_it
btn.edit()
check(btn.g["name"] == "Copper", "Edit Gradient… opens the editor, and OK uses its gradient")
btn.run_editor = lambda dd: (dd.load_preset(0), False)[1]
btn.edit()
check(btn.g["name"] == "Copper", "Cancel keeps the old one")

# ---------------------------------------------------------------- the Gradient tool
win = MainWindow()
win.resize(1300, 850)
win.show()
d = Document(200, 100, "#ffffff")
win.add_document(d)
app.processEvents()
v = win.view
o = win.opts
check(o.gradient_def["name"] == G.DEFAULT, "it starts as Foreground to Background")
win.set_tool("gradient")
gbs = win.findChildren(GE.GradientButton, "gradientButton")
check(len(gbs) == 1, "the options bar has the gradient picker")


def ev(kind, pt):
    vp = v.to_view(QPointF(*pt))
    b = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    bs = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
    v.viewportEvent(QMouseEvent(kind, vp, v.viewport().mapToGlobal(vp.toPoint()), b, bs, Qt.NoModifier))


def draw(a, b):
    ev(QEvent.MouseButtonPress, a)
    ev(QEvent.MouseMove, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
    ev(QEvent.MouseMove, b)
    ev(QEvent.MouseButtonRelease, b)
    app.processEvents()
    return ops.to_array(d.layer.image)


o.set(primary=QColor("#ff0000"), secondary=QColor("#0000ff"))
px = draw((0, 50), (200, 50))
check(px[50, 1, 0] > 240 and px[50, 1, 2] < 15 and px[50, 198, 2] > 240 and px[50, 198, 0] < 15,
      "Foreground to Background, red to blue")
gbs[0].set_gradient(G.builtin("Spectrum"))
check(o.gradient_def["name"] == "Spectrum", "picking a gradient sets the tool's")
px = draw((0, 50), (200, 50))
check(tuple(px[50, 100, :3]) in [(0, 255, 255), (0, 254, 255), (0, 255, 254)] or
      (px[50, 100, 1] > 240 and px[50, 100, 2] > 240 and px[50, 100, 0] < 20), "Spectrum is cyan half way")
check(px[50, 34, 0] > 240 and px[50, 34, 1] > 240 and px[50, 34, 2] < 20, "and yellow a sixth of the way")
o.set(gradient_reverse=True)
px2 = draw((0, 50), (200, 50))
check(np.abs(px2[50, 166, :3].astype(int) - px[50, 34, :3].astype(int)).max() < 20, "Reverse flips it")
o.set(gradient_reverse=False, gradient="reflected")
gbs = win.findChildren(GE.GradientButton, "gradientButton")
gbs[0].set_gradient(G.builtin("Black to White"))
px = draw((100, 50), (200, 50))
check(px[50, 100, 0] < 10 and px[50, 2, 0] > 240 and px[50, 198, 0] > 240, "Reflected runs out both ways")
o.set(gradient="linear")
d.layer.image.fill(Qt.transparent)
gbs[0].set_gradient(G.builtin("Foreground to Transparent"))
px = draw((0, 50), (200, 50))
check(px[50, 1, 3] > 240 and px[50, 198, 3] < 15 and px[50, 1, 0] > 240, "Foreground to Transparent")

# remembered, and the old setting carried over
win._save_tool_settings()
check(G.from_json(win.settings.value("tools/gradient_def"))["name"] == "Foreground to Transparent",
      "the tool's gradient is saved")
o.gradient_def = G.builtin("Ocean")
win._load_tool_settings()
check(o.gradient_def["name"] == "Foreground to Transparent", "and loaded")
win.settings.remove("tools/gradient_def")
o.gradient_transparent = True
win._load_tool_settings()
check(o.gradient_def["name"] == "Foreground to Transparent", "the old Foreground to transparent box carries over")

# ---------------------------------------------------------------- Gradient Map in the app
from PySide6.QtWidgets import QMenu as _QM
adj = [m for m in win.findChildren(_QM) if m.title().replace("&", "") == "Adjustments"]
check(adj and win.adjust_actions["gradient_map"] in adj[0].actions(), "Image > Adjustments > Gradient Map…")
check("gradient_map" in win.adjust_layer_actions, "and as an adjustment layer")


def run_map(trigger, work, accept=True):
    def go():
        w = [x for x in QApplication.topLevelWidgets() if isinstance(x, GE.GradientMapDialog) and x.isVisible()]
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


d2 = Document(64, 32, "#808080")
win.add_document(d2)
d = d2
o.set(primary=QColor("#00ff00"), secondary=QColor("#ff00ff"))


def pick_fgbg(dd):
    dd.button.set_gradient(G.builtin("Foreground to Background"))
    check("fg" not in str(dd.values()["gradient"]["colors"]), "Gradient Map fixes the current colours in")


run_map(lambda: win.adjust("gradient_map"), pick_fgbg)
px = ops.to_array(d2.layer.image)
check(abs(int(px[5, 5, 0]) - 128) <= 3 and abs(int(px[5, 5, 1]) - 128) <= 3 and abs(int(px[5, 5, 2]) - 128) <= 3,
      "grey half way from green to magenta is grey")
d2.undo()
run_map(lambda: win.adjust("gradient_map"), lambda dd: dd.button.set_gradient(G.builtin("Duotone Blue")))
px = ops.to_array(d2.layer.image)
want = G.sample(G.builtin("Duotone Blue"), 256)[128, :3]
check(np.abs(px[5, 5, :3].astype(int) - want.round().astype(int)).max() <= 2, "Gradient Map recolours the layer")
d2.undo()
run_map(lambda: win.adjust("gradient_map"), lambda dd: dd.button.set_gradient(G.builtin("Duotone Blue")),
        accept=False)
check(tuple(ops.to_array(d2.layer.image)[5, 5, :3]) == (128, 128, 128), "Cancel leaves it")

n = len(d2.layers)


def layer_work(dd):
    dd.button.set_gradient(G.builtin("Sepia Tone"))
    dd.reverse.setChecked(True)


run_map(lambda: win.new_adjustment_layer("gradient_map"), layer_work)
l = d2.layer
check(len(d2.layers) == n + 1 and l.adjust and l.adjust["kind"] == "gradient_map" and
      l.adjust["params"]["reverse"] is True and l.adjust["params"]["gradient"]["name"] == "Sepia Tone",
      "a Gradient Map adjustment layer keeps its gradient")
comp = ops.to_array(d2.composite())
want = G.gradient_map(np.full((1, 1, 4), 128, np.uint8) | np.array([0, 0, 0, 255], np.uint8),
                      G.builtin("Sepia Tone"), True)[0, 0, :3]
check(np.abs(comp[5, 5, :3].astype(int) - want.astype(int)).max() <= 2, "and changes the picture below it")
back = adjlib.from_json(adjlib.to_json(l.adjust))
check(back == l.adjust, "it saves and loads with the file")
run_map(lambda: win.edit_adjustment(), lambda dd: (check(dd.reverse.isChecked() and
                                                         dd.button.g["name"] == "Sepia Tone",
                                                         "editing it shows its settings"),
                                                   dd.reverse.setChecked(False)))
check(d2.layer.adjust["params"]["reverse"] is False, "and changes them")

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
