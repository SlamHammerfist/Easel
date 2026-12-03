"""Headless smoke test: builds the window and drives the main features."""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent
from PySide6.QtWidgets import QApplication

from easel import fileio, imageops as ops
from easel.app import ADJUSTMENTS, INSTANT, MainWindow
from easel.document import Document

app = QApplication(sys.argv)
ERRORS = []
sys.excepthook = lambda *a: (ERRORS.append(a), sys.__excepthook__(*a))
win = MainWindow()
win.resize(1400, 900)
win.settings.setValue("auto_update", False)  # no network in tests
win.view_prefs.set(snap=False)                 # these drags check exact positions
win.show()
app.processEvents()


def mouse(v, kind, pt, mods=Qt.NoModifier, button=Qt.LeftButton):
    vp = v.to_view(QPointF(*pt))
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    buttons = Qt.NoButton if kind == "release" else button
    e = QMouseEvent(t, vp, v.viewport().mapToGlobal(vp.toPoint()), button if kind != "move" else Qt.NoButton,
                    buttons, mods)
    v.viewportEvent(e)


def drag(v, a, b, steps=8, mods=Qt.NoModifier):
    mouse(v, "press", a, mods)
    for i in range(1, steps + 1):
        mouse(v, "move", (a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps), mods)
    mouse(v, "release", b, mods)


doc = Document(400, 300, "#ffffff")
v = win.add_document(doc)
app.processEvents()
v.fit()
px = lambda x, y, layer=None: (doc.layers[layer if layer is not None else doc.active].image.pixelColor(x, y))

# brush
win.opts.set_color(QColor("#ff0000"))
win.set_tool("brush")
win.opts.set(size=10, hardness=1.0, opacity=1.0)
drag(v, (50, 50), (150, 50))
assert px(100, 50).red() > 200 and px(100, 50).green() < 50, px(100, 50).name()
assert doc.can_undo()
doc.undo(); assert px(100, 50).name() == "#ffffff"; doc.redo(); assert px(100, 50).red() > 200

# new layer + pencil + eraser
doc.add_layer()
win.set_tool("pencil")
win.opts.set_color(QColor("#0000ff"))
drag(v, (10, 200), (60, 200))
assert px(30, 200).blue() == 255 and px(30, 200).alpha() == 255
win.set_tool("eraser")
drag(v, (20, 200), (40, 200))
assert px(30, 200).alpha() == 0

# selection + fill + clip
win.set_tool("rect_select")
drag(v, (200, 100), (300, 200))
assert doc.has_selection()
win.fill_selection(False)
assert px(250, 150).blue() == 255 and px(150, 150).alpha() == 0
win.set_tool("brush")
drag(v, (150, 250), (350, 250))   # outside selection: nothing painted
assert px(160, 250).alpha() == 0
doc.deselect()

# magic wand + bucket
win.set_tool("wand")
mouse(v, "press", (250, 150)); mouse(v, "release", (250, 150))
assert doc.has_selection()
b = doc.selection.boundingRect()
assert abs(b.width() - 100) <= 1 and abs(b.height() - 100) <= 1, b
doc.deselect()
win.set_tool("fill")
win.opts.set_color(QColor("#00ff00"))
mouse(v, "press", (250, 150)); mouse(v, "release", (250, 150))
assert px(250, 150).green() == 255

# gradient, shapes, move
doc.add_layer()
win.set_tool("gradient"); drag(v, (0, 0), (400, 0))
assert px(5, 5).alpha() == 255
doc.undo()
win.set_tool("rect"); win.opts.set(shape_mode="fill"); drag(v, (10, 10), (40, 40))
assert px(25, 25).green() == 255
win.set_tool("move"); drag(v, (25, 25), (75, 25))
assert px(75, 25).green() == 255 and px(15, 25).alpha() == 0
win.set_tool("ellipse"); drag(v, (100, 100), (150, 150))
win.set_tool("line"); drag(v, (100, 10), (200, 10))
win.set_tool("arrow"); drag(v, (100, 20), (200, 60))

# clone
win.set_tool("clone")
mouse(v, "press", (75, 25), Qt.AltModifier); mouse(v, "release", (75, 25), Qt.AltModifier)
drag(v, (300, 25), (305, 25))
assert px(300, 25).green() > 200, px(300, 25).name()

# eyedropper
win.set_tool("eyedropper"); mouse(v, "press", (100, 50)); mouse(v, "release", (100, 50))
assert win.opts.primary.red() > 200

# adjustments / filters (direct)
arr = ops.to_array(doc.flattened())
for key, (title, fn, params, checks) in ADJUSTMENTS.items():
    kw = {p[0]: p[4] for p in params or []}
    kw.update({c[0]: c[2] for c in checks or []})
    t0 = time.time(); out = fn(arr, **kw); assert out.shape == arr.shape and out.dtype == arr.dtype, key
for key, (title, fn) in INSTANT.items():
    out = fn(arr); assert out.shape == arr.shape, key
win.instant("invert"); win.instant("invert")

# layer ops
doc.duplicate_layer(); doc.merge_down(); doc.move_layer(doc.active, 0); doc.merge_visible()
doc.set_layer_props(doc.active, "Blend Mode", blend="multiply"); doc.end_prop_edit()
win.layers.refresh(); win.history.refresh()

# transforms
doc.rotate(90); assert (doc.width, doc.height) == (300, 400)
doc.rotate(270); doc.flip(True); doc.flip(False)
doc.resize_image(200, 150); assert doc.width == 200
doc.resize_canvas(300, 300, 0.5, 0.5, None); assert doc.height == 300
doc.select_all(); doc.flip_layer(True); doc.rotate_layer(45); doc.deselect()
win.set_tool("crop"); drag(v, (10, 10), (110, 90)); v.apply_crop(); assert (doc.width, doc.height) == (100, 80), (doc.width, doc.height)
win.trim()

# text
win.set_tool("text")
from easel import dialogs as dlg
from easel import text as textlib
assert textlib.render(dict(textlib.default_info("black"), text="Hello")) is not None

# save / load ORA and PNG
doc.add_layer(); win.set_tool("brush"); drag(v, (5, 5), (50, 50))
ora = os.path.join(tmp, "t.ora")
fileio.save_ora(doc, ora)
d2 = fileio.load(ora)
assert len(d2.layers) == len(doc.layers) and (d2.width, d2.height) == (doc.width, doc.height)
assert [l.blend for l in d2.layers] == [l.blend for l in doc.layers]
assert d2.flattened().pixelColor(20, 20) == doc.flattened().pixelColor(20, 20)
png = os.path.join(tmp, "t.png"); fileio.save_flat(doc, png)
jpg = os.path.join(tmp, "t.jpg"); fileio.save_flat(doc, jpg, 80)
d3 = fileio.load(png); assert d3.width == doc.width
win.open_paths([png])
assert win.tabs.count() == 2

# history jump
labels, cur = doc.history_labels()
doc.jump_to(0); assert not doc.can_undo(); doc.jump_to(cur)

# flood fill speed on a big noisy image
import numpy as np
big = np.random.default_rng(1).integers(0, 255, (2000, 3000, 4), dtype=np.uint8); big[..., 3] = 255
t0 = time.time(); m = ops.flood_mask(big, 10, 10, 60); t1 = time.time()
from easel.document import mask_to_path
pth = mask_to_path(m); t2 = time.time()
print(f"flood {t1 - t0:.2f}s, path {t2 - t1:.2f}s, selected {m.mean():.2%}")
t0 = time.time(); ops.gaussian_blur(big[:1000, :1000], 10); print(f"blur 1MP {time.time() - t0:.2f}s")
t0 = time.time(); ops.hue_saturation(big[:1000, :1000], 20, 10, 0); print(f"hue 1MP {time.time() - t0:.2f}s")

# modal dialogs: accept them as soon as they open
from PySide6.QtCore import QTimer


def accept_modal(setup=None):
    def go():
        w = QApplication.activeModalWidget()
        if w is None:
            QTimer.singleShot(50, go)
            return
        if setup:
            setup(w)
        QTimer.singleShot(250, w.accept)
    QTimer.singleShot(50, go)


win.tabs.setCurrentWidget(v)
before = doc.layer.image.cacheKey()
accept_modal(lambda w: w.controls["hue"][0].setValue(90)); win.adjust("hue")
assert doc.layer.image.cacheKey() != before and doc.history_labels()[0][-1] == "Hue / Saturation"
accept_modal(lambda w: w.controls["radius"][0].setValue(3)); win.adjust("gaussian")
accept_modal(lambda w: w.w.setValue(200)); win.image_size(); assert doc.width == 200
accept_modal(lambda w: w.w.setValue(260)); win.canvas_size(); assert doc.width == 260
n = len(doc.layers)
accept_modal(lambda w: w.angle.setValue(30)); win.transform(); assert len(doc.layers) == n
win.set_tool("text"); v.begin_text(QPointF(10, 10)); v.text_edit.insert("Hi there"); v.commit_text()
assert len(doc.layers) == n + 1 and doc.layer.name.startswith("Text")
win.set_theme("dark"); win.set_theme("light")
win.grab().save(os.path.join(tmp, "shot.png"))
assert not ERRORS, ERRORS
print("screenshot", os.path.join(tmp, "shot.png"))
for i in range(win.tabs.count()):
    win.tabs.widget(i).doc.mark_saved()
win.close()
print("OK")
