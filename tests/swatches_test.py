"""The Swatches panel: sets of saved colours, clicking them, adding, renaming, reordering, deleting, and
keeping them between sessions."""
import json
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
SETTINGS = os.path.join(tempfile.mkdtemp(), "settings.ini")
os.environ["EASEL_SETTINGS"] = SETTINGS        # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QMouseEvent
from PySide6.QtWidgets import QApplication

app = QApplication([])

from easel.app import MainWindow
from easel.document import Document
from easel import panels, swatches
from easel.swatches import BUILTIN_SETS, SwatchStore

passed = failed = 0


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


answers = []
asked = []
panels._ask_name = lambda parent, title, label, text="": (asked.append((title, text)), answers.pop(0))[1]
confirms = []
panels._confirm = lambda parent, title, text, yes="OK": (asked.append((title, text)), confirms.pop(0))[1]
told = []
panels._tell = lambda parent, title, text: told.append(text)

win = MainWindow()
win.resize(1300, 850)
win.show()
win.add_document(Document(200, 100, "#ffffff"))
app.processEvents()
P = win.swatches
S = win.swatch_store
G = P.grid
opts = win.opts
menus = []


def fake_menu(m, pos):
    menus.append([a.text() for a in m.actions() if not a.isSeparator()])
    menus.append({a.text(): a for a in m.actions() if not a.isSeparator()})


P.exec_menu = fake_menu


def menu_action(text):
    acts = menus[-1]
    menus.clear()
    acts[text].trigger()
    app.processEvents()


def mouse(kind, pos, button=Qt.LeftButton, buttons=None, mods=Qt.NoModifier):
    pos = QPointF(pos)
    if buttons is None:
        buttons = button if kind != QEvent.MouseButtonRelease else Qt.NoButton
    e = QMouseEvent(kind, pos, G.mapToGlobal(pos.toPoint()), button, buttons, mods)
    QApplication.sendEvent(G, e)
    app.processEvents()


def click(i, mods=Qt.NoModifier):
    c = G.rect_of(i).center()
    mouse(QEvent.MouseButtonPress, c, mods=mods)
    mouse(QEvent.MouseButtonRelease, c, mods=mods)


def colors():
    return [s["color"] for s in S.swatches]


# ------------------------------------------------------------------ in the sidebar
win.sidebar.show_panel("swatches")
app.processEvents()
check(win.sidebar.row_of("swatches") == win.sidebar.row_of("color"), "Swatches sits beside Color")
check(P.isVisible() and G.height() > 0, "and shows")
check([P.sets.itemText(i) for i in range(P.sets.count())] == [n for n, _ in BUILTIN_SETS], "the built-in sets")
check(colors() == BUILTIN_SETS[0][1], "Basic is showing")
check(not hasattr(win.color_panel, "swatches"), "the Color panel no longer has its own fixed grid")

# ------------------------------------------------------------------ using swatches
click(4)
check(opts.primary.name() == BUILTIN_SETS[0][1][4], "click: the foreground colour")
click(13, Qt.AltModifier)
check(opts.secondary.name() == BUILTIN_SETS[0][1][13] and opts.primary.name() == BUILTIN_SETS[0][1][4],
      "Alt+click: the background colour")
mouse(QEvent.MouseButtonPress, G.rect_of(2).center(), Qt.RightButton)
check(menus and menus[0][:4] == ["Use as Foreground", "Use as Background", "Rename Swatch…", "Delete Swatch"],
      "right-click a swatch: its menu")
menus.pop(0)
menu_action("Use as Background")
check(opts.secondary.name() == BUILTIN_SETS[0][1][2], "Use as Background")

# ------------------------------------------------------------------ adding
opts.set_color(QColor("#123456"))
n = len(S.swatches)
P.buttons["add"].click()
app.processEvents()
check(len(S.swatches) == n + 1 and colors()[-1] == "#123456", "+ adds the foreground colour at the end")
h = G.height()
for k in range(20):
    S.add(QColor(k * 10, 0, 0))
app.processEvents()
check(G.height() > h, "the grid grows as swatches are added")

# ------------------------------------------------------------------ renaming and deleting
answers.append("Deep Sea")
mouse(QEvent.MouseButtonDblClick, G.rect_of(n).center())
check(S.swatches[n]["name"] == "Deep Sea", "double-click renames a swatch")
mouse(QEvent.MouseButtonRelease, G.rect_of(n).center())
check(opts.primary.name() == "#123456", "(and the double-click's release doesn't pick another colour)")
answers.append(None)
P.rename(n)
check(S.swatches[n]["name"] == "Deep Sea", "cancelling keeps the name")
before = colors()
mouse(QEvent.MouseButtonPress, G.rect_of(0).center(), Qt.RightButton)
menus.pop(0)
menu_action("Delete Swatch")
check(colors() == before[1:], "Delete Swatch")

# ------------------------------------------------------------------ reordering by dragging
before = colors()
a = G.rect_of(0).center()
b = G.rect_of(3).center() + QPointF(G.CELL / 2 + 1, 0)      # the gap after swatch 3
mouse(QEvent.MouseButtonPress, a)
mouse(QEvent.MouseMove, b, Qt.NoButton, Qt.LeftButton)
check(G.drag_to == 4, "dragging shows where it will land")
mouse(QEvent.MouseButtonRelease, b)
check(colors() == before[1:4] + [before[0]] + before[4:], "dropping moves the swatch")
check(opts.primary.name() == "#123456", "a drag doesn't pick the colour")
before = colors()
S.move(5, 0)
check(colors() == [before[5]] + before[:5] + before[6:], "moving one to the front")

# ------------------------------------------------------------------ sets
answers.append("Brand")
P.buttons["options"].click()
check(menus[0] == ["New Set…", "Rename Set…", "Delete Set…", "Reset Swatches…"], "the sets menu")
menus.pop(0)
menu_action("New Set…")
check(S.names()[-1] == "Brand" and P.sets.currentText() == "Brand" and S.swatches == [], "New Set… makes an empty set")
P.add_foreground()
check(colors() == ["#123456"], "and you fill it")
answers.append("basic")
P.new_set()
check(told and "already" in told[-1] and S.names().count("Brand") == 1, "names must differ (any case)")
answers.append("Brand Colours")
P.rename_set()
check(P.sets.currentText() == "Brand Colours", "Rename Set…")
P.sets.setCurrentIndex(2)
P.sets.activated.emit(2)
app.processEvents()
check(S.current == 2 and colors() == BUILTIN_SETS[2][1], "choosing a set shows its swatches")
P.sets.setCurrentIndex(len(S.sets) - 1)
P.sets.activated.emit(len(S.sets) - 1)
app.processEvents()
confirms.append(False)
P.delete_set()
check("Brand Colours" in S.names(), "Delete Set… asks first")
confirms.append(True)
P.delete_set()
check("Brand Colours" not in S.names() and S.current == len(S.sets) - 1, "and deletes")

# ------------------------------------------------------------------ remembered
win.settings.sync()
S2 = SwatchStore(win.settings)
check(S2.sets == S.sets and S2.current == S.current, "swatches and the set showing are remembered")
raw = json.loads(win.settings.value("swatches/sets"))
check(raw[0]["swatches"][0]["color"] == S.sets[0]["swatches"][0]["color"], "kept in the settings file")

# bad saved data falls back to the built-in sets; broken entries are left out
win.settings.setValue("swatches/sets", "{oops")
check([s["name"] for s in SwatchStore(win.settings).sets] == [n for n, _ in BUILTIN_SETS], "unreadable: built-ins")
win.settings.setValue("swatches/sets", json.dumps([
    {"name": "Mine", "swatches": [{"color": "#ff0000", "name": "Red"}, {"color": "nonsense"}, "x",
                                  {"color": "#00ff00", "name": 5}]},
    {"name": "mine", "swatches": []}, {"name": "", "swatches": []}, 7]))
win.settings.setValue("swatches/current", 9)
T = SwatchStore(win.settings)
check(T.sets == [{"name": "Mine", "swatches": [{"color": "#ff0000", "name": "Red"},
                                               {"color": "#00ff00", "name": ""}]}] and T.current == 0,
      "broken swatches, repeated names and a bad current set are left out")

# Reset Swatches
S.new_set("Temp")
confirms.append(True)
P.reset()
check(S.names() == [n for n, _ in BUILTIN_SETS] and S.current == 0 and colors() == BUILTIN_SETS[0][1],
      "Reset Swatches puts back the built-in sets")
one = SwatchStore(win.settings)
one.sets = one.sets[:1]
one.current = 0
check(one.delete_set() is False, "the last set can't be deleted")

# the current foreground colour is outlined
opts.set_color(QColor(BUILTIN_SETS[0][1][6]))
img = G.grab().toImage()
dpr = img.devicePixelRatio()
def left_edge(i):
    r = G.rect_of(i)
    return img.pixelColor(int((r.left() - 1) * dpr), int(r.center().y() * dpr))


check(left_edge(6) != left_edge(7), "the foreground colour's swatch is outlined (and only it)")

# empty space: right-click adds
S.new_set("Empty")
mouse(QEvent.MouseButtonPress, QPointF(G.width() - 3, 3), Qt.RightButton)
check(menus[0][0] == "Add Foreground Colour", "right-click on empty space: Add Foreground Colour")
menus.clear()

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
