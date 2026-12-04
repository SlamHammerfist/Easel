"""Brush presets: the built-in ones, saving your own (kept between sessions), renaming, deleting, the options-bar
button and its menu, and the Save as Preset button in Brush Settings."""
import json
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QListWidget, QPushButton, QSpinBox

app = QApplication([])

from easel import brushes
from easel import panels
from easel.app import MainWindow
from easel.canvas import ToolOptions
from easel.document import Document

passed = failed = 0


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


# dialogs answer from these queues instead of waiting for a person
answers, confirms, told = [], [], []
panels._ask_name = lambda parent, title, label, text="": answers.pop(0) if answers else None
panels._confirm = lambda parent, title, text, yes="OK": confirms.pop(0) if confirms else False
panels._tell = lambda parent, title, text: told.append(text)

# ------------------------------------------------------------------ the store on its own
ini = os.path.join(tmp, "store.ini")
st = brushes.PresetStore(QSettings(ini, QSettings.IniFormat))
names = [p["name"] for p in st.builtin]
check(names == ["Hard Round", "Soft Round", "Soft Airbrush", "Inking Pen", "Calligraphy", "Spray", "Stipple"],
      "seven built-in presets")
check(st.user == [], "none of your own to start with")
o = ToolOptions()
check(st.match(o) is None, "the default brush isn't a preset")
check(st.apply("Calligraphy", o) and o.roundness == 0.2 and o.angle == 45 and o.size == 24 and o.hardness == 1.0,
      "applying a preset sets the size, hardness and shape")
check(o.spacing == brushes.DEFAULTS["spacing"] and o.scatter == 0.0, "... and puts back what it doesn't change")
check(st.match(o) == "Calligraphy", "and is recognised")
st.apply("Spray", o)
check(o.scatter == 3.0 and o.pressure_size is False and o.roundness == 1.0 and st.match(o) == "Spray",
      "switching presets changes everything over")
o.set(size=7)
check(st.match(o) is None, "changing the size makes it Custom")
check(not st.apply("No Such Brush", o), "an unknown name does nothing")
check(st.apply("soft round", o) and o.hardness == 0.0, "names aren't case-sensitive")

o.set(size=33, hardness=0.4, scatter=0.75, angle=-30, roundness=0.5)
p = st.save("  My Brush ", o)
check(p["name"] == "My Brush" and st.is_user("my brush"), "saving keeps it, trimmed")
check(st.match(o) == "My Brush", "the saved preset matches the brush")
for bad, why in (("", "name"), ("Hard Round", "built-in"), ("x" * 61, "long")):
    try:
        st.save(bad, o)
        check(False, f"refuses {why!r}")
    except ValueError as e:
        check(why in str(e), f"refuses a bad name ({why})")
o.set(size=40)
st.save("my brush", o)
check(len(st.user) == 1 and st.user[0]["size"] == 40, "saving under the same name replaces it")
st.save("Second", o)
try:
    st.rename("Second", "MY BRUSH")
    check(False, "rename can't clash")
except ValueError:
    check(True, "rename can't take a name you already use")
try:
    st.rename("Second", "Stipple")
    check(False, "rename can't take a built-in name")
except ValueError:
    check(True, "rename can't take a built-in name")
st.rename("Second", "Big Soft")
check([q["name"] for q in st.user] == ["my brush", "Big Soft"], "rename (replacing took the new spelling)")
st.rename("Big Soft", "big soft")
check(st.user[1]["name"] == "big soft", "rename can change just the case")

# kept between sessions
st2 = brushes.PresetStore(QSettings(ini, QSettings.IniFormat))
check([q["name"] for q in st2.user] == ["my brush", "big soft"] and st2.user[0]["scatter"] == 0.75
      and st2.user[0]["angle"] == -30, "presets are remembered")
st2.delete("MY BRUSH")
check([q["name"] for q in st2.user] == ["big soft"], "delete")
check([q["name"] for q in brushes.PresetStore(QSettings(ini, QSettings.IniFormat)).user] == ["big soft"],
      "the deletion is remembered")

# damaged or odd stored data doesn't break anything
s = QSettings(ini, QSettings.IniFormat)
s.setValue(brushes.PresetStore.KEY, json.dumps([
    {"name": "Good", "size": "12", "hardness": 9, "roundness": 0, "pressure_opacity": "true"},
    {"name": ""}, {"size": 5}, "nonsense", {"name": "good"}, {"name": "Hard Round", "size": 3},
    {"name": "Bad", "size": "huge"}]))
s.sync()
st3 = brushes.PresetStore(QSettings(ini, QSettings.IniFormat))
check([q["name"] for q in st3.user] == ["Good"], "unusable, duplicate and built-in-named entries are skipped")
g = st3.user[0]
check(g["size"] == 12 and g["hardness"] == 1.0 and g["roundness"] == 0.05 and g["pressure_opacity"] is True
      and g["spacing"] == brushes.DEFAULTS["spacing"], "values are converted and kept in range")
s.setValue(brushes.PresetStore.KEY, "{not json")
s.sync()
check(brushes.PresetStore(QSettings(ini, QSettings.IniFormat)).user == [], "unreadable data: no presets, no crash")

# ------------------------------------------------------------------ in the window
win = MainWindow()
win.resize(1300, 900)
win.show()
win.add_document(Document(300, 200, "#ffffff"))
app.processEvents()
o = win.opts


def button():
    return win.opts_bar.findChild(QPushButton, "brushPresetButton")


def size_box():
    return [b for b in win.opts_bar.findChildren(QSpinBox) if b.suffix() == " px"][0]


for tool in ("brush", "pencil", "eraser", "clone", "heal"):
    win.set_tool(tool)
    check(button() is not None, f"{tool}: a preset button")
for tool in ("blur", "dodge", "move", "bg_eraser"):
    win.set_tool(tool)
    check(button() is None, f"{tool}: no preset button")

win.set_tool("brush")
check(button().text() == "Custom", "the button says Custom for an unsaved brush")
menu = button().menu()
menu.aboutToShow.emit()
lst = menu.findChild(QListWidget, "brushPresetList")
check(lst is not None and lst.count() == 7, "the menu lists the presets")
check(not lst.item(0).icon().isNull(), "each with a sample stroke")
check(lst.selectedItems() == [], "nothing chosen while the brush is Custom")
lst.itemClicked.emit(lst.item(4))       # Calligraphy
app.processEvents()
check(o.roundness == 0.2 and o.size == 24, "clicking a preset applies it")
check(button().text() == "Calligraphy", "and the button says so")
check(size_box().value() == 24, "the Size box shows the preset's size")
win._brush_size(1)
app.processEvents()
check(button().text() == "Custom", "] makes it Custom again")

# save from the menu
answers[:] = ["Chisel"]
button().menu().aboutToShow.emit()
[a for a in button().menu().actions() if a.text() == "Save as Preset…"][0].trigger()
check(win.brush_presets.is_user("Chisel") and button().text() == "Chisel", "Save as Preset… from the menu")
saved = QSettings(os.environ["EASEL_SETTINGS"], QSettings.IniFormat).value(brushes.PresetStore.KEY)
check(saved and "Chisel" in saved, "written to the settings file straight away")
button().menu().aboutToShow.emit()
lst = button().menu().findChild(QListWidget, "brushPresetList")
check(lst.count() == 9 and lst.item(7).text() == "Your presets" and lst.item(8).text() == "Chisel",
      "your presets come after a heading")
check(not (lst.item(7).flags() & Qt.ItemIsEnabled), "the heading can't be picked")
check([i.text() for i in lst.selectedItems()] == ["Chisel"], "the brush in use is highlighted")

# a built-in name, then cancel
answers[:] = ["Spray", None]
told.clear()
check(panels.save_preset(win.brush_presets, o, win) is None and told and "built-in" in told[0],
      "a built-in name is explained, and Cancel saves nothing")
# same name: asked to replace
o.set(size=50)
answers[:] = ["chisel"]
confirms[:] = [True]
check(panels.save_preset(win.brush_presets, o, win) == "chisel" and len(win.brush_presets.user) == 1
      and win.brush_presets.user[0]["size"] == 50, "an existing name is replaced after asking")
o.set(size=51)
answers[:] = ["chisel", None]
confirms[:] = [False]
check(panels.save_preset(win.brush_presets, o, win) is None and win.brush_presets.user[0]["size"] == 50,
      "saying no to Replace keeps the old one")
answers[:] = []
o.set(size=50)
win.brush_presets.apply("chisel", o)
answers[:] = [None]
check(panels.save_preset(win.brush_presets, o, win) is None, "the dialog offers the current preset's name")

# rename / delete from the menu
button().menu().aboutToShow.emit()
ren = [a for a in button().menu().actions() if a.text() == "Rename Preset"][0].menu()
answers[:] = ["Wide Chisel"]
ren.actions()[0].trigger()
check(win.brush_presets.user[0]["name"] == "Wide Chisel" and button().text() == "Wide Chisel", "Rename Preset")
answers[:] = ["Hard Round", "Wide Chisel"]
told.clear()
check(panels.rename_preset(win.brush_presets, "Wide Chisel", win) is None and told,
      "renaming to a built-in name is explained; the same name changes nothing")
button().menu().aboutToShow.emit()
dele = [a for a in button().menu().actions() if a.text() == "Delete Preset"][0].menu()
confirms[:] = [False]
dele.actions()[0].trigger()
check(win.brush_presets.user, "Delete asks first, and No keeps it")
confirms[:] = [True]
dele.actions()[0].trigger()
check(win.brush_presets.user == [] and button().text() == "Custom", "Delete removes it")
button().menu().aboutToShow.emit()
check(not [a for a in button().menu().actions() if a.text() == "Delete Preset"][0].isEnabled(),
      "nothing to rename or delete when you have no presets")

# Save as Preset in Brush Settings
bs = panels.BrushSettings(o, "brush", store=win.brush_presets)
answers[:] = ["From Settings"]
bs.findChild(QPushButton, "brushSettingsSave").click()
check(win.brush_presets.is_user("From Settings"), "Brush Settings has Save as Preset…")
check(panels.BrushSettings(o, "brush").findChild(QPushButton, "brushSettingsSave") is None,
      "(only when it knows where to save)")

# a new window (next session) has them
win2 = MainWindow()
check([p["name"] for p in win2.brush_presets.user] == ["From Settings"], "the next session has your presets")

# a preset paints the same as setting things by hand
win.brush_presets.apply("Stipple", o)
check(o.spacing == 1.5 and o.scatter == 0.5 and o.size == 10, "Stipple: wide spacing and some scatter")

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
