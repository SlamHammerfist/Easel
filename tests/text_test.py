"""Editable text layers typed on the canvas: create, edit, the options bar, undo, move / transform / resize
keep them editable, painting turns them into pixels, and .ora files keep the text."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QFontComboBox, QPushButton, QSpinBox, QToolButton

from easel import imageops as ops
from easel import text as textlib
from easel.app import MainWindow
from easel.document import Document
from easel.fileio import load_ora, save_ora
from easel.textedit import TextEditor

app = QApplication(sys.argv)
ERRORS = []
sys.excepthook = lambda *a: (ERRORS.append(a), sys.__excepthook__(*a))
passed = 0


def check(cond, what):
    global passed
    if not cond:
        raise AssertionError(what)
    passed += 1


# ---------------------------------------------------------------- the editor on its own
ed = TextEditor(dict(textlib.default_info(), text="Hello world\nsecond line"))
check(ed.cursor == len(ed.text), "caret starts at the end")
ed.move("start")
ed.move("word_right")
check(ed.cursor == 5, f"word right {ed.cursor}")
ed.move("word_right", extend=True)
check(ed.selected_text() == " world", f"shift extends {ed.selected_text()!r}")
ed.insert("!")
check(ed.text == "Hello!\nsecond line", ed.text)
ed.move("down")
check(textlib.Layout(ed.info).line_col(ed.cursor)[0] == 1, "down moves to the next line")
ed.move("end")
ed.backspace(word=True)
check(ed.text == "Hello!\nsecond ", f"ctrl+backspace deletes a word {ed.text!r}")
ed.undo()
check(ed.text == "Hello!\nsecond line", "undo")
ed.redo()
check(ed.text == "Hello!\nsecond ", "redo")
ed.select_word(1)
check(ed.selected_text() == "Hello", f"double-click word {ed.selected_text()!r}")
ed.select_all()
ed.insert("a")
ed.insert("b")
ed.insert("c")
check(ed.text == "abc", ed.text)
ed.undo()
check(ed.text == "Hello!\nsecond ", f"typing over a selection undoes in one step {ed.text!r}")
lay = textlib.Layout(dict(textlib.default_info(), text="ab\ncd", align="right"))
check(abs(lay.x_at(0, 2) - lay.x_at(1, 2)) < 0.01, "right-aligned lines end together")
check(lay.hit(QPointF(lay.x_at(1, 1) + 0.1, lay.top(1) + 2)) == 4, "hit finds line 2, column 1")

# ---------------------------------------------------------------- in the app
win = MainWindow()
win.resize(1400, 900)
win.settings.setValue("auto_update", False)
win.show()
app.processEvents()
doc = Document(900, 500, "#ffffff")
v = win.add_document(doc)
app.processEvents()
v.fit()
notices = []
doc.notice.connect(notices.append)


def mouse(kind, pt, mods=Qt.NoModifier, button=Qt.LeftButton):
    vp = v.to_view(QPointF(*pt))
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease,
         "double": QEvent.MouseButtonDblClick}[kind]
    e = QMouseEvent(t, vp, v.viewport().mapToGlobal(vp.toPoint()), button if kind != "move" else Qt.NoButton,
                    Qt.NoButton if kind == "release" else button, mods)
    v.viewportEvent(e)


def click(pt, mods=Qt.NoModifier):
    mouse("press", pt, mods)
    mouse("release", pt, mods)


def drag(a, b, steps=6, mods=Qt.NoModifier):
    mouse("press", a, mods)
    for i in range(1, steps + 1):
        mouse("move", (a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps), mods)
    mouse("release", b, mods)


def keys(text):
    v.setFocus()
    QTest.keyClicks(v, text)
    app.processEvents()


def key(k, mods=Qt.NoModifier):
    v.setFocus()
    QTest.keyClick(v, k, mods)
    app.processEvents()


def box_of(img):
    return ops.bbox(ops.to_array(img)[..., 3] > 0)


def bar(cls, text=None):
    for _ in range(3):        # the bar is rebuilt on the next pass of the event loop
        app.processEvents()
    for w in win.opts_bar.findChildren(cls):
        if (text is None or w.text() == text) and w.isVisible():
            return w
    return None


# --- new text: click, type on the canvas, Esc
win.opts.set_color(QColor("#ff0000"))
win.opts.text_size = 28
win.set_tool("text")
click((50, 60))
check(v.text_edit is not None and v.text_edit.index is None, "click starts typing")
check(bar(QPushButton, "Done") is not None, "options bar shows Done / Cancel while typing")
keys("Hello")
check(v.text_edit.text == "Hello", f"typed {v.text_edit.text!r}")
check(win.tool == "text", "tool letters (H, E, L) type instead of switching tools")
check(len(doc.layers) == 1, "no layer until it's finished")
v.grab()   # draws the live text, box and caret
key(Qt.Key_Escape)
check(v.text_edit is None and len(doc.layers) == 2, "Esc finishes it as a new layer")
l = doc.layer
check(l.text["text"] == "Hello" and l.name == "Text: Hello", f"text layer {l.name}")
check(doc.undo_stack[-1][0] == "Text", "one undo step")
b = box_of(l.image)
check(b is not None and 45 <= b[0] <= 60 and 35 <= b[1] <= 70, f"near the click {b}")
x, y, w, h = b
check(any(l.image.pixelColor(xx, yy).red() > 200 and l.image.pixelColor(xx, yy).green() < 60
          for xx in range(x, x + w) for yy in range(y, y + h, 2)), "red (the foreground colour)")

# --- click the text to edit it; Ctrl+A, type, Ctrl+Z inside the typing
click((x + 10, y + h // 2))
check(v.text_edit is not None and v.text_edit.index == 1, "clicking text edits that layer")
check(v.text_edit.cursor in (0, 1, 2), f"caret where clicked {v.text_edit.cursor}")
key(Qt.Key_A, Qt.ControlModifier)
check(v.text_edit.selected_text() == "Hello", "Ctrl+A selects the text, not the canvas")
check(doc.selection is None, "no canvas selection")
keys("Hello world")
check(v.text_edit.text == "Hello world", v.text_edit.text)
key(Qt.Key_Z, Qt.ControlModifier)
check(v.text_edit.text == "Hello", f"Ctrl+Z undoes the typing {v.text_edit.text!r}")
key(Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
check(v.text_edit.text == "Hello world", "Ctrl+Shift+Z redoes")
check(doc.layer.text["text"] == "Hello", "layer unchanged until finished")
key(Qt.Key_End, Qt.ControlModifier)
key(Qt.Key_Return)
keys("again")
check(v.text_edit.text == "Hello world\nagain", repr(v.text_edit.text))
key(Qt.Key_Return, Qt.ControlModifier)
check(v.text_edit is None and doc.layer.text["text"] == "Hello world\nagain", "Ctrl+Enter finishes")
check(doc.undo_stack[-1][0] == "Edit Text" and doc.layer.name == "Text: Hello world again", "edit step")
doc.undo()
check(doc.layer.text["text"] == "Hello", "undo restores the old text")
doc.redo()

# --- the options bar while typing changes the text; Cancel throws it away
win.edit_text()
check(v.text_edit is not None and v.text_edit.selected_text() == "Hello world\nagain", "Edit Text selects all")
size = bar(QSpinBox)
size.setValue(40)
check(v.text_edit.info["size"] == 40, "size from the bar")
bold = bar(QToolButton, "B")
bold.setChecked(True)
check(v.text_edit.info["bold"], "bold from the bar")
check(v.hasFocus(), "focus back on the canvas after a button")
bar(QPushButton, "Cancel").click()
app.processEvents()
check(v.text_edit is None and doc.layer.text["size"] == 28 and not doc.layer.text["bold"], "Cancel")
# Done keeps the changes
win.edit_text()
bar(QSpinBox).setValue(36)
bar(QPushButton, "Done").click()
app.processEvents()
check(doc.layer.text["size"] == 36, "Done keeps them")
check(win.opts.text_size == 36, "remembered for new text")

# --- with a text layer selected (not typing), the bar changes the whole layer; steps merge
check(bar(QPushButton, "Done") is None, "no Done when not typing")
n = len(doc.undo_stack)
s = bar(QSpinBox)
s.setValue(37)
s.setValue(38)
check(doc.layer.text["size"] == 38 and len(doc.undo_stack) == n + 1, "style changes are one undo step")
check(doc.undo_stack[-1][0] == "Text Style", doc.undo_stack[-1][0])
bar(QCheckBox, "Smooth").setChecked(False)
check(not doc.layer.text["aa"], "smooth off")
bar(QCheckBox, "Smooth").setChecked(True)
fc = bar(QFontComboBox)
check(fc is not None and fc.currentFont().family() == doc.layer.text["family"], "font shown")

# --- the colour palette recolours text being typed
win.edit_text()
win.opts.set_color(QColor("#00aa00"))
check(QColor(v.text_edit.info["color"]).name() == "#00aa00", "palette colour applies")
key(Qt.Key_Escape)
check(QColor(doc.layer.text["color"]).name() == "#00aa00", "kept")

# --- click outside the text finishes; a click outside with nothing typed makes no layer
win.edit_text()
key(Qt.Key_End, Qt.ControlModifier)
keys("!")
click((800, 450))
check(v.text_edit is None and doc.layer.text["text"].endswith("!"), "click outside finishes")
click((800, 450))
check(v.text_edit is not None and v.text_edit.index is None, "next click starts new text")
key(Qt.Key_Escape)
check(len(doc.layers) == 2, "empty new text makes no layer")

# --- switching tools finishes typing; emptying a text layer removes it
click((700, 300))
keys("Tool")
win.set_tool("move")
check(v.text_edit is None and len(doc.layers) == 3 and doc.layer.text["text"] == "Tool", "tool switch finishes")
win.edit_text()
key(Qt.Key_Delete)  # everything selected: deleted
check(v.text_edit.text == "", "deleted")
key(Qt.Key_Escape)
check(len(doc.layers) == 2 and all(l.name != "Text: Tool" for l in doc.layers), "emptied text layer is removed")
doc.set_active(1)

# --- drag to select, double-click a word
win.edit_text()
key(Qt.Key_Home, Qt.ControlModifier)
c = v.text_edit
lay = c.layout()
m = c.info["matrix"]
p0 = m.map(QPointF(lay.x_at(0, 0) + 1, lay.top(0) + lay.ls / 2))
p1 = m.map(QPointF(lay.x_at(0, 5), lay.top(0) + lay.ls / 2))
drag((p0.x(), p0.y()), (p1.x(), p1.y()))
check(c.selected_text() == "Hello", f"drag selects {c.selected_text()!r}")
pw = m.map(QPointF(lay.x_at(0, 8), lay.top(0) + lay.ls / 2))
mouse("double", (pw.x(), pw.y()))
check(c.selected_text() == "world", f"double-click selects a word {c.selected_text()!r}")
key(Qt.Key_Escape)

# --- moving keeps it editable
b0 = box_of(doc.layer.image)
win.set_tool("move")
drag((b0[0] + 10, b0[1] + 10), (b0[0] + 40, b0[1] + 30))
check(doc.layer.text is not None, "still text after a move")
b1 = box_of(doc.layer.image)
check((b1[0] - b0[0], b1[1] - b0[1]) == (30, 20) and b1[2:] == b0[2:], f"moved {b0} -> {b1}")

# --- Free Transform: redrawn bigger, sharp, still editable
win.act_transform.trigger()
r = v.xform["src"]
drag((r.right(), r.bottom()), (r.left() + r.width() * 2, r.top() + r.height() * 2),
     mods=Qt.NoModifier if win.opts.keep_aspect else Qt.ShiftModifier)
key(Qt.Key_Return)
check(v.xform is None and doc.layer.text is not None, "still text after Free Transform")
m = doc.layer.text["matrix"]
check(abs(m.m11() - 2) < 0.05 and abs(m.m22() - 2) < 0.05, f"scaled 2x ({m.m11():.3f}, {m.m22():.3f})")
a = ops.to_array(doc.layer.image)[..., 3]
check(((a > 0) & (a < 255)).sum() / max(1, (a > 0).sum()) < 0.45, "crisp edges")
win.set_tool("text")
win.edit_text()
keys("Hi")
key(Qt.Key_Escape)
check(abs(doc.layer.text["matrix"].m11() - 2) < 0.05 and doc.layer.text["text"] == "Hi", "edit keeps the size")
doc.undo()

# --- whole-image changes keep text editable
big = box_of(doc.layer.image)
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
check(t2 is not None and t2["text"] == doc.layer.text["text"] and t2["color"] == doc.layer.text["color"], "ora")
check(t2["matrix"] == doc.layer.text["matrix"] and d2.layers[0].text is None, "ora keeps placement")

# --- painting turns it into pixels (with a note), undo brings the text back
win.set_tool("brush")
notices.clear()
c = box_of(doc.layer.image)
drag((c[0] + 5, c[1] + 5), (c[0] + 60, c[1] + 20))
check(doc.layer.text is None and notices and "pixel layer" in notices[-1], "brush rasterizes, with a note")
doc.undo()
check(doc.layer.text is not None, "undo brings the text back")
win.act_rasterize_text.trigger()
check(doc.layer.text is None and doc.undo_stack[-1][0] == "Rasterize Text", "rasterize")
check(not win.act_edit_text.isEnabled(), "Edit Text disabled on pixel layers")
doc.undo()

# --- typing is finished when the image changes underneath or the tab changes
win.set_tool("text")
here = len(doc.undo_stack)
win.edit_text()
keys("X")
doc.jump_to(1)        # the History panel going back
check(v.text_edit is None, "history jump cancels typing")
doc.jump_to(here)
win.edit_text()
keys("Y")
v3 = win.add_document(Document(200, 100, "#ffffff"))
app.processEvents()
check(v.text_edit is None and doc.layer.text["text"] == "Y", f"switching tabs finishes typing")
win.tabs.setCurrentWidget(v)
app.processEvents()

# duplicates and merges
doc.duplicate_layer()
check(doc.layer.text is not None and doc.layer.text is not doc.layers[doc.active - 1].text, "duplicate copies")
doc.merge_down()
check(doc.layer.text is None, "merging makes pixels")

win.layers.list.viewport().repaint()
check(not ERRORS, ERRORS)
for i in range(win.tabs.count()):
    win.tabs.widget(i).doc.mark_saved()
win.close()
print(f"OK {passed} checks")
