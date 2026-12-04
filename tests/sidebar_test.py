"""The customisable sidebar: rows of tabbed panels (Color / Properties / Layers, Paths, History by default),
tabs sorted within a row, moved between rows or into new rows, rows moved up and down (by drag and drop and by
menu), the arrangement saved and restored, and bad saved data falling back to the default."""
import json
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QByteArray, QEvent, QMimeData, QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QDropEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QMenu

app = QApplication([])

from easel import sidebar as sb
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
win.add_document(Document(300, 200, "#ffffff"))
app.processEvents()
S = win.sidebar


def spec():
    return S.layout_spec()


def saved():
    S._save_timer.stop()
    S.layout_changed.emit()
    return json.loads(QSettings(os.environ["EASEL_SETTINGS"], QSettings.IniFormat).value("sidebar/layout"))


check(spec() == [["color", "swatches"], ["properties"], ["layers", "paths", "history"]],
      "default: Color, Properties, then Layers / Paths / History")
check([S.rows[2].tabText(i) for i in range(3)] == ["Layers", "Paths", "History"], "tab titles")
check(S.rows[0].widget(0) is win.color_panel and S.rows[1].widget(0) is win.properties, "the real panels")
check(all(r.grip.text() == "⠿" for r in S.rows), "every row has a grip to drag it by")
check(all(r.tabBar().isMovable() for r in S.rows), "tabs can be dragged along their row")
check(S.split.sizes()[0] < S.split.sizes()[2], "the Color row starts compact")

# ------------------------------------------------------------------ tabs within a row (Qt's own movable tabs)
S.rows[2].tabBar().moveTab(0, 2)
check(spec()[2] == ["paths", "history", "layers"], "reordering tabs in a row")
check(saved()["rows"][2]["tabs"] == ["paths", "history", "layers"], "is saved")
S.rows[2].tabBar().moveTab(2, 0)

# ------------------------------------------------------------------ moving tabs between rows
S.move_tab("history", 1)
check(spec() == [["color", "swatches"], ["properties", "history"], ["layers", "paths"]], "move a tab to another row")
check(S.rows[1].currentWidget() is win.history, "and it's in front there")
S.move_tab("history", 1, 0)
check(spec()[1] == ["history", "properties"], "to a position in that row")
S.move_tab("history", 2, 1)
check(spec() == [["color", "swatches"], ["properties"], ["layers", "history", "paths"]], "and back, between two tabs")
S.move_tab("history", 2, 3)
check(spec()[2] == ["layers", "paths", "history"], "moving along its own row")
S.move_tab("properties", 2)
check(spec() == [["color", "swatches"], ["layers", "paths", "history", "properties"]], "a row left empty goes away")
S.new_row("properties", 1)
check(spec() == [["color", "swatches"], ["properties"], ["layers", "paths", "history"]], "a tab can get a row of its own")
S.new_row("properties", 1)
check(spec() == [["color", "swatches"], ["properties"], ["layers", "paths", "history"]], "(already alone there: no change)")
S.new_row("paths", 3)
check(spec() == [["color", "swatches"], ["properties"], ["layers", "history"], ["paths"]], "a new row at the bottom")
S.move_tab("paths", 2, 1)
check(spec() == [["color", "swatches"], ["properties"], ["layers", "paths", "history"]], "and back")

# ------------------------------------------------------------------ moving rows
S.move_row(2, 0)
check(spec() == [["layers", "paths", "history"], ["color", "swatches"], ["properties"]], "move a row to the top")
check([S.split.widget(i) for i in range(3)] == S.rows, "the splitter shows them in that order")
S.move_row(0, 3)
check(spec() == [["color", "swatches"], ["properties"], ["layers", "paths", "history"]], "and to the bottom")
S.move_row(1, 1)
S.move_row(1, 2)
check(spec() == [["color", "swatches"], ["properties"], ["layers", "paths", "history"]], "moving a row onto itself does nothing")
S.move_row(0, 2)
check(spec() == [["properties"], ["color", "swatches"], ["layers", "paths", "history"]], "swap the first two")
st = saved()
check([r["tabs"] for r in st["rows"]] == spec() and len(st["sizes"]) == 3, "rows and heights are saved")
S.move_row(1, 0)


# ------------------------------------------------------------------ drag and drop
def drop(row, pos, mime, data):
    md = QMimeData()
    md.setData(mime, QByteArray(data.encode()))
    e = QDropEvent(QPointF(pos), Qt.MoveAction, md, Qt.LeftButton, Qt.NoModifier)
    row.dropEvent(e)


r = S.rows[1]
bar = r.tabBar()
drop(r, bar.mapTo(r, bar.tabRect(0).center() + QPoint(5, 0)), sb.PANEL_MIME, "history")
check(spec() == [["color", "swatches"], ["properties", "history"], ["layers", "paths"]],
      "dropping a tab on a row's tabs puts it there (after the tab it's dropped on the right half of)")
r = S.rows[1]
bar = r.tabBar()
drop(r, bar.mapTo(r, QPoint(bar.tabRect(0).left() + 2, bar.height() // 2)), sb.PANEL_MIME, "layers")
check(spec()[1] == ["layers", "properties", "history"], "dropped on a tab's left half: before it")
r = S.rows[1]
drop(r, QPoint(10, r.height() - 5), sb.PANEL_MIME, "layers")
check(spec() == [["color", "swatches"], ["properties", "history"], ["layers"], ["paths"]],
      "dropped on the lower half of a panel: a new row below")
r = S.rows[0]
drop(r, QPoint(10, r.tabBar().height() + 8), sb.PANEL_MIME, "paths")
check(spec() == [["paths"], ["color", "swatches"], ["properties", "history"], ["layers"]], "upper half: a new row above")
S.reset()
check(spec() == [["color", "swatches"], ["properties"], ["layers", "paths", "history"]], "Reset Sidebar Layout")
drop(S.rows[0], QPoint(10, S.rows[0].height() - 2), sb.ROW_MIME, "2")
check(spec() == [["color", "swatches"], ["layers", "paths", "history"], ["properties"]],
      "dropping a row on the lower half of another puts it below")
drop(S.rows[0], QPoint(10, 2), sb.ROW_MIME, "2")
check(spec() == [["properties"], ["color", "swatches"], ["layers", "paths", "history"]], "upper half: above")
S.reset()

# where the drop marker goes
md = QMimeData()
md.setData(sb.PANEL_MIME, QByteArray(b"paths"))
S._show_drop(S.rows[1], QPoint(5, 5), md)
check(S.marker.isVisible() and S.marker.width() == 4, "over the tabs, a line between tabs")
S._show_drop(S.rows[1], QPoint(5, S.rows[1].height() - 3), md)
check(S.marker.height() == 4 and S.marker.width() == S.width(), "over a panel, a line between rows")
S._hide_drop()
check(not S.marker.isVisible(), "and it goes when the drag leaves")

# a tab dragged out of its row starts a panel drag; along the row it's an ordinary reorder
started = []
S._drag_panel = lambda pid, source: started.append(pid)
bar = S.rows[2].tabBar()
c = bar.tabRect(1).center()


def bar_mouse(kind, pt, buttons=Qt.LeftButton):
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    e = QMouseEvent(t, QPointF(pt), QPointF(bar.mapToGlobal(pt)), Qt.LeftButton if kind != "move" else Qt.NoButton,
                    buttons, Qt.NoModifier)
    QApplication.sendEvent(bar, e)


bar_mouse("press", c)
bar_mouse("move", c + QPoint(30, 2))
bar_mouse("release", c + QPoint(30, 2), Qt.NoButton)
check(started == [], "dragging along the row doesn't start a panel drag")
bar_mouse("press", c)
bar_mouse("move", c + QPoint(0, 10))
bar_mouse("move", c + QPoint(0, 80))
check(started == ["paths"], "dragging the Paths tab down out of its row starts moving it")
bar_mouse("release", c + QPoint(0, 80), Qt.NoButton)
del S._drag_panel

# ------------------------------------------------------------------ menus
acts = {}


def capture(m, pos):
    acts["items"] = [(x.text(), x.isEnabled()) for x in m.actions() if x.text()]
    acts["menu"] = m


S.exec_menu = capture
bar = S.rows[2].tabBar()
S._tab_menu(bar, bar.tabRect(0).center())
names = dict(acts["items"])
check(names.get("Move “Layers” to the Row Above") is True and names.get("Move “Layers” to the Row Below") is False,
      "tab menu: move to the row above / below (none below the last row)")
check(names.get("Give “Layers” a Row of Its Own") is True, "tab menu: a row of its own")
check(names.get("Move Row Up") is True and names.get("Move Row Down") is False and "Reset Sidebar Layout" in names,
      "row commands too")
[x for x in acts["menu"].actions() if x.text() == "Move “Layers” to the Row Above"][0].trigger()
check(spec() == [["color", "swatches"], ["properties", "layers"], ["paths", "history"]], "Move to the Row Above")
S._row_menu(S.rows[0], QPoint(0, 0))
names = dict(acts["items"])
check(names.get("Move Row Up") is False and names.get("Move Row Down") is True, "the first row can only go down")
[x for x in acts["menu"].actions() if x.text() == "Move Row Down"][0].trigger()
check(spec() == [["properties", "layers"], ["color", "swatches"], ["paths", "history"]], "Move Row Down")
S._tab_menu(S.rows[0].tabBar(), S.rows[0].tabBar().tabRect(1).center())
[x for x in acts["menu"].actions() if x.text() == "Give “Layers” a Row of Its Own"][0].trigger()
check(spec() == [["properties"], ["layers"], ["color", "swatches"], ["paths", "history"]], "Give it a Row of Its Own")
del S.exec_menu

# the app still finds its panels wherever they are
win.sidebar.show_panel("paths")
check(S.rows[S.row_of("paths")].currentWidget() is win.paths_panel, "show_panel brings a panel forward")
win.new_path()
check(S.rows[S.row_of("paths")].currentWidget() is win.paths_panel, "New Path still shows the Paths panel")
check(win.layers.doc is win.doc and win.properties.doc is win.doc, "panels still follow the image after moving")

# ------------------------------------------------------------------ remembered next time
layout_now = spec()
S.rows[3].setCurrentIndex(1)
st = saved()
win2 = MainWindow()
check(win2.sidebar.layout_spec() == layout_now, "the next window has the same arrangement")
check(win2.sidebar.rows[3].currentWidget() is win2.history, "and the same tabs in front")

# bad or old saved data
for bad in ("{oops", json.dumps({"rows": "x"}), json.dumps([1, 2]), ""):
    S.restore(bad)
    check(spec() == [["color", "swatches"], ["properties"], ["layers", "paths", "history"]], f"unreadable {bad[:10]!r}: default")
S.restore(json.dumps({"rows": [{"tabs": ["layers", "nonsense", "layers"]}, {"tabs": []}, {"tabs": ["color"]}],
                      "sizes": "big"}))
check(spec() == [["layers", "paths", "history"], ["color", "swatches", "properties"]],
      "unknown and repeated panels dropped, empty rows removed; missing panels join a panel they share a row with"
      " by default (Swatches beside Color), or else the last row")
S.restore(json.dumps({"rows": [{"tabs": ["history"]}]}))
check(spec() == [["layers", "paths", "history", "color", "swatches", "properties"]], "every panel always has a place")
S.reset()

# theme changes restyle every row, including new ones
win.toggle_theme()
S.new_row("history", 3)
check(S.rows[-1].styleSheet() == S.rows[0].styleSheet() != "", "new rows get the current look")
win.toggle_theme()

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
