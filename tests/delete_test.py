"""The Delete key: deletes the active layer, clears a selection instead, and types while editing text."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath, QTransform
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from easel import text as textlib
from easel.app import MainWindow
from easel.document import Document

app = QApplication(sys.argv)
ERRORS = []
sys.excepthook = lambda *a: (ERRORS.append(a), sys.__excepthook__(*a))
win = MainWindow()
win.resize(1200, 800)
win.settings.setValue("auto_update", False)
win.show()
app.processEvents()
passed = 0


def check(cond, what):
    global passed
    if not cond:
        raise AssertionError(what)
    passed += 1


def press_delete():
    v.setFocus()
    app.processEvents()
    QTest.keyClick(v, Qt.Key_Delete)
    app.processEvents()


doc = Document(200, 150, "#ffffff")
v = win.add_document(doc)
app.processEvents()
doc.add_layer()
doc.layer.image.fill(QColor("#ff0000"))
doc.add_layer()
doc.layer.image.fill(QColor("#00ff00"))
names = [l.name for l in doc.layers]
check(len(doc.layers) == 3 and doc.active == 2, "three layers, top active")

# no selection: the layer goes
press_delete()
check(len(doc.layers) == 2, f"Delete removed the layer ({len(doc.layers)} left)")
check([l.name for l in doc.layers] == names[:2], "the active layer was the one removed")
check(doc.active == 1, "the layer below becomes active")
win._undo()
check(len(doc.layers) == 3 and doc.layers[2].image.pixelColor(5, 5) == QColor("#00ff00"), "undo brings it back")

# with a selection: only the selected pixels are cleared
p = QPainterPath()
p.addRect(QRectF(0, 0, 50, 50))
doc.set_selection(p, "Select")
press_delete()
check(len(doc.layers) == 3, "a selection keeps the layer")
check(doc.layer.image.pixelColor(10, 10).alpha() == 0, "selected pixels cleared")
check(doc.layer.image.pixelColor(150, 100) == QColor("#00ff00"), "the rest is untouched")

# a layer clicked in the Layers panel: Delete removes the layer even with a selection
lst = win.layers.list
lst.setFocus()
app.processEvents()
QTest.keyClick(lst, Qt.Key_Delete)
app.processEvents()
check(len(doc.layers) == 2, f"Delete in the Layers panel removes the layer ({len(doc.layers)} left)")
check(doc.selection is not None, "the selection is kept")
win._undo()
check(len(doc.layers) == 3, "undo brings it back")
doc.set_selection(None, "Deselect")

# the last layer can't be deleted, so it is cleared
while len(doc.layers) > 1:
    press_delete()
check(len(doc.layers) == 1, "down to one layer")
press_delete()
check(len(doc.layers) == 1 and doc.layer.image.pixelColor(5, 5).alpha() == 0, "the last layer is cleared, not deleted")

# typing in a text layer: Delete deletes a character, not the layer
info = textlib.default_info("#000000", None, 24)
info.update(text="Hello")
info["matrix"] = QTransform.fromTranslate(20, 20)
doc.add_text_layer(info)
n = len(doc.layers)
win.set_tool("text")
app.processEvents()
v.begin_text(index=doc.active)
v.text_edit.set_cursor(0)
press_delete()
check(v.text_edit is not None and v.text_edit.text == "ello", f"Delete while typing edits text ({v.text_edit and v.text_edit.text!r})")
check(len(doc.layers) == n, "the text layer stays while typing")
v.commit_text()
press_delete()
check(len(doc.layers) == n - 1, "after finishing, Delete removes the text layer")

check(not ERRORS, ERRORS)
doc.mark_saved()
win.close()
print(f"OK {passed} checks")
