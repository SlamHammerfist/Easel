"""Editable text layers: create, edit, undo, move / transform / resize keep them editable, painting turns
them into pixels, and .ora files keep the text."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QDialog

from easel import dialogs as dlg
from easel import imageops as ops
from easel import text as textlib
from easel.app import MainWindow
from easel.document import Document
from easel.fileio import load_ora, save_ora

app = QApplication(sys.argv)
ERRORS = []
sys.excepthook = lambda *a: (ERRORS.append(a), sys.__excepthook__(*a))
win = MainWindow()
win.resize(1400, 900)
win.settings.setValue("auto_update", False)
win.show()
app.processEvents()
passed = 0


def check(cond, what):
    global passed
    if not cond:
        raise AssertionError(what)
    passed += 1


def mouse(v, kind, pt, mods=Qt.NoModifier):
    vp = v.to_view(QPointF(*pt))
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    e = QMouseEvent(t, vp, v.viewport().mapToGlobal(vp.toPoint()), Qt.LeftButton if kind != "move" else Qt.NoButton,
                    Qt.NoButton if kind == "release" else Qt.LeftButton, mods)
    v.viewportEvent(e)


def drag(v, a, b, steps=6, mods=Qt.NoModifier):
    mouse(v, "press", a, mods)
    for i in range(1, steps + 1):
        mouse(v, "move", (a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps), mods)
    mouse(v, "release", b, mods)


# the Text dialog is modal: answer it from the test instead
answer = {"fn": None, "seen": None}


def fake_exec(self):
    answer["seen"] = self.info()
    if answer["fn"] is None:
        return QDialog.Rejected
    ok = answer["fn"](self)
    self.preview.emit()
    return QDialog.Accepted if ok is not False else QDialog.Rejected


dlg.TextDialog.exec = fake_exec


def type_text(text, color=None, size=None):
    def fn(dd):
        dd.edit.setPlainText(text)
        if color:
            dd.color = QColor(color)
        if size:
            dd.size.setValue(size)
    answer["fn"] = fn


def box_of(img):
    b = ops.bbox(ops.to_array(img)[..., 3] > 0)
    return b  # (x, y, w, h) or None


doc = Document(900, 500, "#ffffff")
v = win.add_document(doc)
app.processEvents()
v.fit()
notices = []
doc.notice.connect(notices.append)

# --- create with the Text tool
win.set_tool("text")
type_text("Hello", "#ff0000", 28)
mouse(v, "press", (50, 60))
mouse(v, "release", (50, 60))
check(len(doc.layers) == 2, "text layer added")
l = doc.layer
check(l.text is not None and l.text["text"] == "Hello", "layer keeps its text")
check(l.name == "Text: Hello", f"named {l.name}")
b = box_of(l.image)
check(b is not None and 48 <= b[0] <= 60 and 58 <= b[1] <= 80, f"drawn at the click {b}")
x, y, w, h = b
reds = [l.image.pixelColor(xx, yy) for xx in range(x, x + w) for yy in range(y, y + h, 3)]
check(any(c.red() > 200 and c.green() < 60 and c.alpha() == 255 for c in reds), "red text")
check(doc.undo_stack[-1][0] == "Text", "one undo step")

# --- click it again: the dialog opens with the text, and Update changes the layer
type_text("Hello world", "#0000ff")
mouse(v, "press", (x + 10, y + 10))
mouse(v, "release", (x + 10, y + 10))
check(answer["seen"]["text"] == "Hello", "dialog prefilled with the layer's text")
check(len(doc.layers) == 2, "editing doesn't add a layer")
check(doc.layer.text["text"] == "Hello world" and doc.layer.name == "Text: Hello world", "text updated, name follows")
check(doc.undo_stack[-1][0] == "Edit Text", "edit is one undo step")
b2 = box_of(doc.layer.image)
check(b2[2] > w + 40, f"longer text is wider {b2} vs {b}")
blues = [doc.layer.image.pixelColor(xx, yy) for xx in range(b2[0], b2[0] + b2[2]) for yy in range(b2[1], b2[1] + b2[3], 3)]
check(any(c.blue() > 200 and c.red() < 60 and c.alpha() == 255 for c in blues), "blue now")
check(v.override is None, "preview cleared")

doc.undo()
check(doc.layer.text["text"] == "Hello" and doc.layer.name == "Text: Hello", "undo restores the old text")
doc.redo()
check(doc.layer.text["text"] == "Hello world", "redo")

# cancelling or emptying changes nothing
depth = len(doc.undo_stack)
answer["fn"] = lambda dd: False
win.edit_text()
type_text("   ")
win.edit_text()
check(len(doc.undo_stack) == depth and doc.layer.text["text"] == "Hello world", "cancel / empty leave it")

# --- moving keeps it editable
b0 = box_of(doc.layer.image)
win.set_tool("move")
drag(v, (b0[0] + 10, b0[1] + 10), (b0[0] + 40, b0[1] + 30))
check(doc.layer.text is not None, "still text after a move")
b1 = box_of(doc.layer.image)
check((b1[0] - b0[0], b1[1] - b0[1]) == (30, 20) and b1[2:] == b0[2:], f"moved {b0} -> {b1}")
check(doc.layer.text["matrix"].dx() - b0[0] > 0, "matrix moved")

# --- Free Transform: scaled text is redrawn, not stretched pixels, and stays editable
win.act_transform.trigger()
r = v.xform["src"]
drag(v, (r.right(), r.bottom()), (r.left() + r.width() * 2, r.top() + r.height() * 2), mods=Qt.ShiftModifier
     if not win.opts.keep_aspect else Qt.NoModifier)
v.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier))
check(v.xform is None and doc.layer.text is not None, "still text after Free Transform")
m = doc.layer.text["matrix"]
check(abs(m.m11() - 2) < 0.05 and abs(m.m22() - 2) < 0.05, f"scaled 2x ({m.m11():.3f}, {m.m22():.3f})")
check(doc.undo_stack[-1][0] == "Free Transform", "one undo step")
big = box_of(doc.layer.image)
check(big[2] > b1[2] * 1.8, f"drawn bigger {big}")
# re-rendered from the font: edges stay crisp (few half-transparent pixels relative to the area)
a = ops.to_array(doc.layer.image)[..., 3]
partial = ((a > 0) & (a < 255)).sum() / max(1, (a > 0).sum())
check(partial < 0.45, f"crisp edges ({partial:.2f})")
# editing after the transform keeps the transform
type_text("Hi")
win.edit_text()
check(abs(doc.layer.text["matrix"].m11() - 2) < 0.05, "edit keeps the size")
doc.undo()   # back to "Hello world"

# --- whole-image changes keep text editable
doc.resize_image(450, 250)
check(doc.layer.text is not None and abs(doc.layer.text["matrix"].m11() - 1) < 0.05, "image size scales text")
doc.undo()
doc.rotate(90)
check(doc.layer.text is not None, "rotate canvas keeps text")
doc.undo()
doc.crop(doc.rect.adjusted(20, 10, 0, 0))
check(doc.layer.text is not None and box_of(doc.layer.image)[0] == big[0] - 20, "crop keeps text")
doc.undo()

# --- .ora keeps the text
path = os.path.join(tmp, "t.ora")
save_ora(doc, path)
d2 = load_ora(path)
t2 = d2.layers[1].text
check(t2 is not None and t2["text"] == "Hello world" and t2["color"] == doc.layer.text["color"], "ora keeps text")
check(t2["matrix"] == doc.layer.text["matrix"], "ora keeps placement")
check(d2.layers[0].text is None, "background stays pixels")

# --- painting turns it into pixels (with a note), undo brings the text back
win.set_tool("brush")
notices.clear()
c = box_of(doc.layer.image)
drag(v, (c[0] + 5, c[1] + 5), (c[0] + 60, c[1] + 20))
check(doc.layer.text is None, "brush rasterizes")
check(notices and "pixel layer" in notices[-1], f"note shown {notices}")
doc.undo()
check(doc.layer.text is not None, "undo brings the text back")

# --- Rasterize Text
win.act_rasterize_text.trigger()
check(doc.layer.text is None and doc.undo_stack[-1][0] == "Rasterize Text", "rasterize")
check(not win.act_edit_text.isEnabled(), "Edit Text disabled on pixel layers")
doc.undo()
check(win.act_edit_text.isEnabled(), "Edit Text enabled on text layers")

# --- clicking empty canvas with the Text tool adds a new layer, even when a text layer is active
win.set_tool("text")
type_text("Second")
mouse(v, "press", (700, 420))
mouse(v, "release", (700, 420))
check(len(doc.layers) == 3 and doc.layer.text["text"] == "Second", "new text elsewhere")
# clicking the first text with the second active edits the first one
c = box_of(doc.layers[1].image)
type_text("First")
mouse(v, "press", (c[0] + 8, c[1] + 8))
mouse(v, "release", (c[0] + 8, c[1] + 8))
check(doc.active == 1 and doc.layers[1].text["text"] == "First", "edits the text under the click")

# duplicates and merges
doc.duplicate_layer()
check(doc.layer.text is not None and doc.layer.text is not doc.layers[1].text, "duplicate copies the text")
doc.merge_down()
check(doc.layer.text is None, "merging makes pixels")

# the panel draws the badge without errors
win.layers.list.viewport().repaint()
check(not ERRORS, ERRORS)
for i in range(win.tabs.count()):
    win.tabs.widget(i).doc.mark_saved()
win.close()
print(f"OK {passed} checks")
