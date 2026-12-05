"""Smart objects: converting, transforming and warping without loss, smart filters, and keeping them in files."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EASEL_SETTINGS"] = os.path.join(tempfile.mkdtemp(), "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QTransform
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton

app = QApplication([])

from easel import dialogs as dlg
from easel import fileio
from easel import fills as F
from easel import imageops as ops
from easel import smart as SM
from easel import warp as W
from easel.app import MainWindow
from easel.document import Document, new_image
from easel.properties import layer_kind

passed = failed = 0
TMP = tempfile.mkdtemp()


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


def arr(img):
    return ops.to_array(img).astype(int)


def art_doc(w=200, h=120):
    """A document with a crisp-edged picture on a layer above a white background."""
    d = Document(w, h, "#ffffff")
    d.add_layer()
    img = new_image(w, h)
    p = QPainter(img)
    p.fillRect(40, 30, 60, 40, QColor("#d03030"))
    p.fillRect(70, 50, 30, 30, QColor("#3050d0"))
    p.fillRect(40, 30, 4, 4, QColor("#000000"))
    p.end()
    d.set_layer_image(img)
    return d


# ---------------------------------------------------------------- converting
d = art_doc()
before = arr(d.layer.image)
check(d.can_convert_to_smart() and d.convert_to_smart(), "a pixel layer converts")
l = d.layer
check(l.smart is not None and l.smart["source"].size().toTuple() == (60, 50) and layer_kind(l) == "smart",
      "it keeps its pixels (just the part with something in it)")
check((arr(l.image) == before).all(), "and looks the same")
check(d.history_labels()[0][-1] == "Convert to Smart Object", "one undo step")
check(not d.can_convert_to_smart() and not d.convert_to_smart(), "a smart object can't be converted again")
d.undo()
check(d.layer.smart is None and (arr(d.layer.image) == before).all(), "undo")
d.redo()
check(d.layer.smart is not None, "redo")

e = Document(50, 50, "#ffffff")
e.add_layer()
check(not e.convert_to_smart(), "an empty layer can't (nothing to keep)")
e.add_fill_layer(F.new("solid"))
check(not e.can_convert_to_smart(), "nor a fill layer")
e.add_adjustment_layer("invert")
check(not e.can_convert_to_smart(), "nor an adjustment layer")
e.new_group()
check(not e.can_convert_to_smart(), "nor a group")

# ---------------------------------------------------------------- transforms without loss
c = QRectF(40, 30, 60, 50).center()


def about_centre(t):
    return QTransform.fromTranslate(-c.x(), -c.y()) * t * QTransform.fromTranslate(c.x(), c.y())


pix = art_doc()
for _ in range(5):
    for dd in (d, pix):
        dd.transform_layer(about_centre(QTransform.fromScale(0.2, 0.2)), "Scale")
        dd.transform_layer(about_centre(QTransform.fromScale(5, 5)), "Scale")
check(len(d.layer.smart["ops"]) == 1, "transforms one after another are kept as one")
check(np.abs(arr(d.layer.image) - before).max() <= 1, "shrinking and growing a smart object five times loses nothing")
check(np.abs(arr(pix.layer.image) - before).max() > 100, "(a pixel layer the same way goes blurry)")
for _ in range(8):
    d.transform_layer(about_centre(QTransform().rotate(45)), "Rotate")
check(np.abs(arr(d.layer.image) - before).max() <= 2, "turning it right round in 45° steps loses nothing")
d.transform_layer(QTransform.fromTranslate(30, 10), "Move")
m = arr(d.layer.image)
check((m[40:90, 70:130] == before[30:80, 40:100]).all(), "moving it is exact")
d.undo()
check(np.abs(arr(d.layer.image) - before).max() <= 2, "undo puts it back")

# the whole image
d.resize_image(100, 60)
d.resize_image(200, 120)
check(d.layer.smart is not None and np.abs(arr(d.layer.image) - before).max() <= 2,
      "Image Size down and back up: still sharp")
d.rotate(90)
d.rotate(270)
d.flip(True)
d.flip(True)
check(np.abs(arr(d.layer.image) - before).max() <= 2, "Rotate and Flip Canvas keep it")
d.crop(QRect(20, 20, 160, 90))
check(d.layer.smart is not None and (arr(d.layer.image)[10:60, 20:80] == before[30:80, 40:100]).all(), "Crop keeps it")
d.undo()
d.resize_canvas(260, 120, 0, 0.5)
check((arr(d.layer.image)[30:80, 40:100] == before[30:80, 40:100]).all(), "Canvas Size keeps it")
d.undo()

# ---------------------------------------------------------------- warp
src = QRectF(40, 30, 60, 50)
ctrl = W.styled(W.grid_from_transform(src), "Arch", 60)
d.warp_smart(src, ctrl)
w1 = arr(d.layer.image)
check(d.layer.smart is not None and np.abs(w1 - before).max() > 100 and d.history_labels()[0][-1] == "Warp",
      "Warp bends a smart object and keeps it smart")
check(d.layer.smart["source"].size().toTuple() == (60, 50), "its original pixels are untouched")
d.transform_layer(QTransform.fromTranslate(10, 0), "Move")
check(len(d.layer.smart["ops"]) == 3 and np.abs(arr(d.layer.image)[:, 10:] - w1[:, :-10]).max() <= 40,
      "and it can still be moved after")
d.undo()
d.undo()
check(np.abs(arr(d.layer.image) - before).max() <= 2, "undo takes the warp out")

# ---------------------------------------------------------------- smart filters
d.add_smart_filter("gaussian", {"radius": 3.0})
b1 = arr(d.layer.image)
check(len(d.layer.smart["filters"]) == 1 and np.abs(b1 - before).max() > 50 and
      d.history_labels()[0][-1] == "Gaussian Blur", "a smart filter is applied, and kept")
d.add_smart_filter("invert")
check(arr(d.layer.image)[5, 5, 3] == 0 and arr(d.layer.image)[50, 60, 0] < 100, "filters stack")
fl = [dict(f) for f in d.layer.smart["filters"]]
fl[0] = dict(fl[0], on=False)
d.set_smart_filters(fl, label="Hide Smart Filter")
check(np.abs(arr(d.layer.image) - arr(SM.apply_filters(SM.render_placed(d.layer.smart, 200, 120),
                                                       [SM.new_filter("invert")]))).max() == 0,
      "a filter can be hidden")
d.set_smart_filters([d.layer.smart["filters"][0]], label="Delete Smart Filter")
d.set_smart_filters([dict(d.layer.smart["filters"][0], on=True)])
check(np.abs(arr(d.layer.image) - b1).max() == 0, "or removed")
d.transform_layer(about_centre(QTransform.fromScale(2, 2)), "Scale")
s2 = arr(d.layer.image)
check(np.abs(s2 - arr(SM.render(d.layer.smart, 200, 120))).max() == 0, "filters follow transforms (applied after)")
d.undo()
check(np.abs(arr(d.layer.image) - b1).max() == 0, "undo")

# ---------------------------------------------------------------- becoming pixels
notes = []
d.notice.connect(notes.append)
d.checkpoint("Paint")
d.set_layer_image(new_image(200, 120, "#00ff00"))
check(d.layer.smart is None and notes and "smart object" in notes[-1], "painting on it makes it pixels, with a note")
d.undo()
check(d.layer.smart is not None, "and undo brings it back")
pp = QPainterPath()
pp.addRect(40, 30, 20, 20)
d.set_selection(pp)
d.transform_layer(QTransform.fromTranslate(5, 5), "Move")
check(d.layer.smart is None, "transforming part of it (a selection) makes it pixels")
d.undo()
d.set_selection(None)
check(d.rasterize_smart() and d.layer.smart is None and d.history_labels()[0][-1] == "Rasterize Smart Object",
      "Rasterize Smart Object")
check(not d.rasterize_smart(), "only on smart objects")
d.undo()
d.duplicate_layer()
d.transform_layer(QTransform.fromTranslate(5, 0), "Move")
check(d.layers[1].smart["ops"] != d.layers[2].smart["ops"], "a copy is a smart object of its own")
d.delete_layer()
d.set_active(1)
d.add_layer()
d.merge_down()
check(d.layer.smart is None, "merging into it makes it pixels")
d.undo()
d.undo()
d.set_active(1)
d.merge_down()
check(len(d.layers) == 1 and d.layer.smart is None, "merging it down works as for any layer")
d.undo()
d.set_active(1)
d.group_layer()
d.transform_layer(QTransform.fromTranslate(10, 0), "Move")
check(d.layers[1].smart is not None and len(d.layers[1].smart["ops"]) == 1, "moving its group moves it as a smart object")
d.undo()
d.undo()

# ---------------------------------------------------------------- files
d.set_active(1)
d.warp_smart(src, ctrl)
d.add_smart_filter("hue", {"hue": 40, "saturation": 0, "lightness": 0, "colorize": False})
d.layer.smart["filters"][0]["on"] = True
path = os.path.join(TMP, "smart.ora")
fileio.save_ora(d, path)
back = fileio.load_ora(path)
bl = back.layers[1]
check(bl.smart is not None and bl.smart["ops"] == d.layer.smart["ops"] and bl.smart["filters"] == d.layer.smart["filters"],
      "a smart object saves and loads with its transforms and filters")
check((arr(bl.smart["source"]) == arr(d.layer.smart["source"])).all() and
      np.abs(arr(bl.image) - arr(d.layer.image)).max() <= 1, "and its original pixels")
import zipfile
bad = os.path.join(TMP, "bad.ora")
with zipfile.ZipFile(path) as zin, zipfile.ZipFile(bad, "w") as zout:
    for it in zin.infolist():
        data = zin.read(it.filename)
        if it.filename == "stack.xml":
            data = data.replace(b"&quot;ops&quot;", b"&quot;opz&quot;", 1)
        zout.writestr(it, data)
bb = fileio.load_ora(bad)
check(bb.layers[1].smart is None and arr(bb.layers[1].image)[50, 60, 3] == 255, "an unreadable one loads as pixels")
check(SM.from_json('{"ops": [{"m": [1, 0, 0, 0, 1, 0, 0, 0, "nan"]}]}', QImage(4, 4, QImage.Format_ARGB32)) is None,
      "nonsense numbers are refused")

# ---------------------------------------------------------------- in the app
win = MainWindow()
win.resize(1200, 760)
win.show()
dw = art_doc(400, 240)
win.add_document(dw)
app.processEvents()
check(win.act_to_smart.isEnabled() and not win.act_rasterize_smart.isEnabled(), "Layer → Smart Objects")
win.act_to_smart.trigger()
app.processEvents()
check(dw.layer.smart is not None and win.act_rasterize_smart.isEnabled() and not win.act_to_smart.isEnabled(),
      "Convert to Smart Object")
win.properties.refresh()
titles = [w.text() for w in win.properties.widget().findChildren(QLabel) if w.objectName() == "propertiesTitle"]
check(titles == ["Smart Object"], "Properties says what it is")
v = win.view
start = arr(dw.layer.image)
for k in range(4):
    win.act_transform.trigger()
    app.processEvents()
    v.rotate_transform(90)
    v.apply_transform()
    app.processEvents()
check(dw.layer.smart is not None and np.abs(arr(dw.layer.image) - start).max() <= 2,
      "Free Transform: four quarter turns and it's exactly as it was")
win.act_warp.trigger()
app.processEvents()
v.set_warp_style("Arch", 50)
v.apply_transform()
app.processEvents()
check(dw.layer.smart is not None and any("warp" in op for op in dw.layer.smart["ops"]),
      "Warp on the canvas keeps it a smart object")
dw.undo()


def run(cls, trigger, work, accept=True):
    def go():
        w = [x for x in QApplication.topLevelWidgets() if isinstance(x, cls) and x.isVisible()]
        if not w:
            QTimer.singleShot(20, go)
            return
        work(w[0])
        app.processEvents()
        w[0].accept() if accept else w[0].reject()
    QTimer.singleShot(0, go)
    trigger()


seen = {}


def blur_work(dd):
    dd.timer.stop()
    dd.preview.emit(dd.values())
    app.processEvents()
    seen["preview"] = arr(dw.layer.image)


n = len(dw.history_labels()[0])
run(dlg.AdjustDialog, lambda: win.adjust_actions["gaussian"].trigger(), blur_work, accept=False)
check(np.abs(seen["preview"] - start).max() > 20 and np.abs(arr(dw.layer.image) - start).max() <= 2 and
      len(dw.history_labels()[0]) == n, "a filter is previewed, and Cancel takes it away")
run(dlg.AdjustDialog, lambda: win.adjust_actions["gaussian"].trigger(), blur_work)
check(len(dw.layer.smart["filters"]) == 1 and dw.layer.smart["filters"][0]["kind"] == "gaussian",
      "Filter → Gaussian Blur on a smart object becomes a smart filter")
win.adjust_actions["invert"].trigger()
check([f["kind"] for f in dw.layer.smart["filters"]] == ["gaussian", "invert"], "instant filters too")
win.properties.refresh()
app.processEvents()
body = win.properties.widget()
cbs = [w for w in body.findChildren(QCheckBox) if w.objectName().startswith("smartFilter")]
check([w.text() for w in cbs] == ["Gaussian Blur", "Invert"], "Properties lists the smart filters")
cbs[1].setChecked(False)
app.processEvents()
check(dw.layer.smart["filters"][1]["on"] is False, "untick to hide one")


def bigger(dd):
    seen["opened_with"] = dict(dd.values())
    dd.controls["radius"][0].setValue(9.0)
    seen["edit"] = dict(dd.values())


win.properties.refresh()
app.processEvents()
edit = win.properties.widget().findChild(QPushButton, "smartFilterEdit0")
dw_before = dict(dw.layer.smart["filters"][0]["params"])
run(dlg.AdjustDialog, lambda: edit.click(), bigger)
check(seen["opened_with"] == dw_before and seen["edit"]["radius"] == 9.0 and
      dw.layer.smart["filters"][0]["params"]["radius"] == 9.0, "Edit… opens on a smart filter's settings and changes them")
win.properties.refresh()
app.processEvents()
win.properties.widget().findChild(QPushButton, "smartFilterDelete1").click()
check([f["kind"] for f in dw.layer.smart["filters"]] == ["gaussian"], "✕ removes one")
win.layers.refresh()
app.processEvents()
win.act_rasterize_smart.trigger()
check(dw.layer.smart is None, "Rasterize Smart Object")

# ---------------------------------------------------------------- Edit Contents
import easel.app as A
from PySide6.QtWidgets import QMessageBox
de = art_doc(300, 200)
win.add_document(de)
app.processEvents()
check(not win.act_edit_contents.isEnabled(), "Edit Contents is only for smart objects")
de.convert_to_smart()
de.transform_layer(QTransform.fromScale(2, 2), "Scale")          # the picture is drawn twice as big now
de.add_smart_filter("invert")
app.processEvents()
check(win.act_edit_contents.isEnabled(), "and a smart object has it")
parent_tab = win.view
tabs = win.tabs.count()
win.act_edit_contents.trigger()
app.processEvents()
child = win.doc
check(win.tabs.count() == tabs + 1 and child is not de and child.smart_parent == (de, de.layer.uid),
      "Edit Contents opens the original pixels in a tab of their own")
check((child.width, child.height) == (60, 50) and (arr(child.layer.image) == arr(de.layer.smart["source"])).all(),
      "exactly as they were kept (not transformed or filtered)")
check(child.title() == "Layer 1 (contents)" and "Save (Ctrl+S) updates" in win.tabs.tabToolTip(win.tabs.currentIndex()),
      "its tab says what it is")
check(not child.dirty, "it starts unchanged")
win.tabs.setCurrentWidget(parent_tab)
win.act_edit_contents.trigger()
app.processEvents()
check(win.tabs.count() == tabs + 1 and win.doc is child, "asking again goes to the same tab")
n = len(de.history_labels()[0])
child.checkpoint("Paint")
img = QImage(child.layer.image)
pp = QPainter(img)
pp.fillRect(0, 0, 60, 50, QColor("#00ff00"))
pp.end()
child.set_layer_image(img)
check(child.dirty and de.layer.smart["source"].pixelColor(5, 5).name() != "#00ff00",
      "editing the contents doesn't change the image until you save")
check(win.save() and not child.dirty, "Save")
check(de.layer.smart is not None and de.layer.smart["source"].pixelColor(5, 5).name() == "#00ff00" and
      de.history_labels()[0][-1] == "Edit Contents" and len(de.history_labels()[0]) == n + 1,
      "updates the smart object, as one undo step")
c = arr(de.layer.image)
check(tuple(c[70, 90, :3]) == (255, 0, 255) and tuple(c[70, 190, :3]) == (255, 0, 255) and c[150, 250, 3] == 0,
      "redrawn with its transforms and filters (scaled, inverted)")
de.undo()
check(de.layer.smart["source"].pixelColor(5, 5).name() != "#00ff00", "undo in the image takes the edit back")
de.redo()
child.resize_canvas(80, 50, 0, 0.5)
win.save(child)
check(de.layer.smart["source"].width() == 80 and arr(de.layer.image)[70, 230, 3] == 0 and
      arr(de.layer.image)[70, 90, 3] == 255, "bigger contents make it bigger")
de.undo()

# a double-click on the thumbnail opens it too
win.close_tab(win.tabs.indexOf(win.view))
win.tabs.setCurrentWidget(parent_tab)
app.processEvents()
count = win.tabs.count()
win.layers.list.smart_double_clicked.emit(de.active)
app.processEvents()
check(win.tabs.count() == count + 1 and win.doc.smart_parent is not None, "double-click a smart object's thumbnail")
child2 = win.doc

# closing with changes asks, and Save updates
child2.checkpoint("Paint")
child2.set_layer_image(QImage(child2.layer.image).flipped(Qt.Horizontal))
orig_q = QMessageBox.question
A.QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Save)
before_key = de.layer.smart["source"].cacheKey()
check(win.close_tab(win.tabs.indexOf(win.view)) and de.layer.smart["source"].cacheKey() != before_key,
      "closing changed contents offers to save, which updates the smart object")

# when the smart object has gone
win.tabs.setCurrentWidget(parent_tab)
child3 = win.edit_smart_contents()
child3.checkpoint("Paint")
child3.set_layer_image(QImage(child3.layer.image).flipped(Qt.Vertical))
de.rasterize_smart()
A.QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Cancel)
check(win.save(child3) is False and child3.dirty, "if the smart object has gone, saving asks instead (Cancel: nothing)")
asked = []
A.QMessageBox.question = staticmethod(lambda *a, **k: (asked.append(a[2]), QMessageBox.Save)[1])
out = os.path.join(TMP, "contents.ora")
orig_dlg = A.QFileDialog.getSaveFileName
A.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (out, "OpenRaster (*.ora)"))
check(win.save(child3) and os.path.exists(out) and child3.smart_parent is None and "isn't open any more" in asked[0],
      "or saves them as a file of their own")
A.QFileDialog.getSaveFileName = orig_dlg
A.QMessageBox.question = orig_q

# ---------------------------------------------------------------- Place Embedded
from PySide6.QtCore import QMimeData, QPoint, QPointF, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QMenu, QMessageBox as QMB


def picture(w, h, path):
    img = new_image(w, h)
    pp = QPainter(img)
    pp.fillRect(0, 0, w, h, QColor("#2a9d8f"))
    pp.fillRect(0, 0, w // 2, h // 2, QColor("#e76f51"))
    pp.fillRect(w - 3, h - 3, 3, 3, QColor("#000000"))
    pp.end()
    img.save(path)
    return img


big = os.path.join(TMP, "big.png")
small = os.path.join(TMP, "small.png")
picture(800, 500, big)
small_img = picture(40, 30, small)
dp = Document(400, 240, "#ffffff")
win.add_document(dp)
app.processEvents()
v = win.view
menus = {m.title(): m for m in win.app_menu.findChildren(QMenu)}
check(win.act_place in menus["&File"].actions() and win.act_place.isEnabled(), "File → Place Embedded…")
n = len(dp.layers)
got = win.place_embedded([big])
app.processEvents()
L = dp.layer
check(len(got) == 1 and got[0] is L and len(dp.layers) == n + 1 and L.name == "big" and L.smart is not None,
      "it comes in as a smart object named after the file")
check(L.smart["source"].width() == 800 and L.smart["source"].height() == 500, "with all its pixels kept")
b = dp.layer_bounds(dp.active)
check(b is not None and abs(b.width() - 384) <= 1 and abs(b.height() - 240) <= 1 and abs(b.x() - 8) <= 1,
      "too big: scaled down to fit inside the image, centred, same shape")
check(dp.history_labels()[0][-1] == "Place Embedded", "as one undo step")
check(v.xform is not None and v.xform["layer"] == dp.active, "Free Transform starts on it")
v.cancel_transform()
app.processEvents()
check(dp.layer.smart is not None and len(dp.layers) == n + 1, "Esc keeps it where it was placed")
dp.transform_layer(QTransform.fromTranslate(-200, -120) * QTransform.fromScale(800 / 384, 800 / 384) *
                   QTransform.fromTranslate(200, 120), "Scale")   # back to its own size, about its centre
c = arr(dp.layer.image)
check(tuple(c[118, 198, :3]) == (0xe7, 0x6f, 0x51) and tuple(c[122, 202, :3]) == (0x2a, 0x9d, 0x8f) and
      tuple(c[118, 202, :3]) == (0x2a, 0x9d, 0x8f),
      "scaled back up it's drawn from the original, not the shrunk copy (crisp edges)")
dp.undo()
dp.undo()
check(len(dp.layers) == n, "undo takes it away")

# small images come in at their own size, on whole pixels
win.place_embedded([small])
v.apply_transform()
app.processEvents()
c = arr(dp.layer.image)
check((c[105:135, 180:220] == arr(small_img)).all() and c[104, 180, 3] == 0 and c[135, 180, 3] == 0,
      "a small one keeps its size, centred and pixel-sharp")
dp.undo()

# centred on a selection, but the whole layer is transformed
path = QPainterPath()
path.addRect(QRectF(20, 20, 100, 60))
dp.set_selection(path)
win.place_embedded([small])
app.processEvents()
b = dp.layer_bounds(dp.active)
check(b == QRect(50, 35, 40, 30), "with a selection it's centred on it")
check(v.xform is not None and v.xform["sel"] is None and v.xform["src"] == QRectF(b) and dp.has_selection(),
      "and Free Transform takes all of it (the selection stays)")
v.cancel_transform()
dp.set_selection(None)

# several at once; a transform in progress is applied first
before = len(dp.layers)
dp.active = 0
win.act_transform.trigger()
app.processEvents()
check(v.xform is not None, "(a transform in progress)")
got = win.place_embedded([small, big])
app.processEvents()
check(len(got) == 2 and len(dp.layers) == before + 2 and [l.name for l in got] == ["small", "big"] and
      v.xform is not None and v.xform["layer"] == dp.active and dp.layer.name == "big",
      "several files: each placed, Free Transform on the last")
v.cancel_transform()

# a layered .ora comes in as it looks; a bad file is reported and skipped
ora = os.path.join(TMP, "art.ora")
fileio.save_ora(art_doc(), ora)
bad = os.path.join(TMP, "bad.png")
open(bad, "wb").write(b"not a picture")
warned = []
orig_w = A.QMessageBox.warning
A.QMessageBox.warning = staticmethod(lambda *a, **k: warned.append(a[2]))
before = len(dp.layers)
got = win.place_embedded([bad, ora])
v.cancel_transform()
A.QMessageBox.warning = orig_w
check(len(got) == 1 and len(dp.layers) == before + 1 and warned and "bad.png" in warned[0],
      "a file that can't be read is reported and skipped")
check(dp.layer.name == "art" and (dp.layer.smart["source"].width(), dp.layer.smart["source"].height()) == (200, 120)
      and dp.layer.smart["source"].pixelColor(50, 40).name() == "#d03030", "a layered .ora comes in flattened")

# the menu item asks for files
orig_open = A.QFileDialog.getOpenFileNames
A.QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([small], ""))
before = len(dp.layers)
win.act_place.trigger()
app.processEvents()
v.cancel_transform()
check(len(dp.layers) == before + 1 and dp.layer.name == "small", "the menu item asks which files")
A.QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([], ""))
win.act_place.trigger()
check(len(dp.layers) == before + 1, "(nothing chosen: nothing placed)")
A.QFileDialog.getOpenFileNames = orig_open


def drop(paths, mods):
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(x) for x in paths])
    ev = QDropEvent(QPointF(10, 10), Qt.CopyAction, md, Qt.LeftButton, mods)
    win.dropEvent(ev)
    app.processEvents()


before, tabs = len(dp.layers), win.tabs.count()
drop([small], Qt.ShiftModifier)
check(len(dp.layers) == before + 1 and dp.layer.smart is not None and win.tabs.count() == tabs,
      "Shift+drop a file on the window places it")
v.cancel_transform()
drop([small], Qt.NoModifier)
check(win.tabs.count() == tabs + 1 and win.doc.path and win.doc.path.endswith("small.png"),
      "an ordinary drop still opens it in a tab")

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
