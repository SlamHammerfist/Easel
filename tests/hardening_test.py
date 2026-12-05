"""Memory, safety and speed: closed images and dialogs are freed, the undo history keeps to a memory budget,
damaged or hostile files can't hang or crash Easel, big images reopen, updates only come over HTTPS and
can't write outside Easel's folder, and only the changed part of the image is redrawn after a stroke or undo."""
import gc
import hashlib
import http.server
import json
import os
import sys
import tempfile
import threading
import weakref
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EASEL_SETTINGS"] = os.path.join(tempfile.mkdtemp(), "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QTimer
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication, QDialog, QWidget

app = QApplication([])

from easel import adjustments as adjlib
from easel import document as D
from easel import fileio
from easel import fx as fxlib
from easel import imageops as ops
from easel import smart as smartlib
from easel import text as textlib
from easel import update_helper as helper
from easel import updater as U
from easel.app import MainWindow
from easel.document import Document, new_image

passed = failed = 0
TMP = tempfile.mkdtemp()


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


def flush():
    for _ in range(3):
        app.processEvents()
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
    gc.collect()


win = MainWindow()
win.resize(1200, 800)
win.show()
flush()

# ---------------------------------------------------------------- memory: closed images, dialogs, the options bar
refs = []
for k in range(3):
    d = Document(800, 600, "#ffffff")
    win.add_document(d)
    d.add_layer()
    d.mark_saved()
    flush()
    refs.append(weakref.ref(d))
    del d
    win.close_tab(win.tabs.currentIndex())
flush()
check(all(r() is None for r in refs), "a closed image is freed, with its undo history")

d = Document(400, 300, "#ffffff")
win.add_document(d)
d.add_layer()
flush()


def cancel_dialogs():
    for w in QApplication.topLevelWidgets():
        if isinstance(w, QDialog) and w.isVisible():
            w.reject()


for _ in range(3):
    QTimer.singleShot(30, cancel_dialogs)
    win.adjust_actions["gaussian"].trigger()
    flush()
check(not [w for w in QApplication.allWidgets() if isinstance(w, QDialog)], "a closed dialog is freed")

widgets = len(QApplication.allWidgets())
for _ in range(3):
    for a in win.tool_actions.values():
        a.trigger()
        app.processEvents()
flush()
check(len(QApplication.allWidgets()) <= widgets + 10, "switching tools doesn't pile up options-bar controls")

# ---------------------------------------------------------------- undo history: a memory budget
saved = D.HISTORY_BYTES
D.HISTORY_BYTES = 3 * 400 * 300 * 4          # room for about three changed copies of the layer
h = Document(400, 300, "#ffffff")
h.add_layer()
for k in range(10):
    h.checkpoint(f"Fill {k}")
    img = new_image(400, 300)
    img.fill(QColor.fromHsv(k * 30, 200, 200))
    h.set_layer_image(img)
check(2 <= len(h.undo_stack) <= 5 and h.history_bytes() <= D.HISTORY_BYTES + 400 * 300 * 4,
      "the oldest steps are forgotten once the history holds more than its share of memory")
check(h.history_labels()[0][-1] == "Fill 9", "the newest steps are kept")
D.HISTORY_BYTES = saved
check(D.HISTORY_BYTES >= 512 << 20, "the budget is at least 512 MB")
h2 = Document(400, 300, "#ffffff")
for k in range(5):
    h2.checkpoint("Nothing")                  # steps that share their pixels with the image cost nothing
check(h2.history_bytes() == 0 and len(h2.undo_stack) == 5, "unchanged pixels aren't counted")

# ---------------------------------------------------------------- redrawing only what changed
dd = Document(600, 400, "#ffffff")
dd.add_layer()
win.add_document(dd)
dd.add_adjustment_layer("hue", {"hue": 40, "saturation": 0, "lightness": 0, "colorize": False})
dd.active = 1
flush()
v = win.view
v.tool = "brush"
rects = []
dd.changed.connect(lambda r: rects.append(QRect(r)))
v._begin_stroke(QPointF(100, 100), False, pressure=1.0)
v._stroke_to(QPointF(150, 110), pressure=1.0)
drag, v.drag = v.drag, None
rects.clear()
v._commit(drag["label"], drag["img"], drag.get("bounds"))
check(rects and not rects[0].isNull() and rects[0].width() < 120 and rects[0].contains(QRect(110, 100, 30, 10)),
      "the end of a stroke redraws only its area")
full = dd.composite()
check(ops.to_array(full).tolist() == ops.to_array(v.comp).tolist(), "and the picture is the same as redrawing it all")
rects.clear()
dd.undo()
check(rects and not rects[-1].isNull() and rects[-1].width() < 120, "undo redraws only what it changes")
check(ops.to_array(dd.composite()).tolist() == ops.to_array(v.comp).tolist(), "(correctly)")
rects.clear()
dd.redo()
dd.layers[1].opacity = 0.5
dd.checkpoint("Opacity")
dd.layers[1].opacity = 1.0
dd.undo()
check(rects and rects[-1].isNull(), "anything else (here, opacity) still redraws everything")
a = new_image(50, 40)
b = QImage(a)
check(ops.diff_rect(a, b) is None, "diff_rect: the same picture")
b.setPixelColor(7, 9, QColor("#ff0000"))
b.setPixelColor(30, 20, QColor("#00ff00"))
check(ops.diff_rect(a, b) == (7, 9, 24, 12), "diff_rect: the box round the changed pixels")

# ---------------------------------------------------------------- files: big, damaged and hostile ones
big = Document(8500, 8200, "#3366cc")
path = os.path.join(TMP, "big.ora")
fileio.save_ora(big, path)
del big
gc.collect()
e = fileio.load_ora(path)
check(e.layers[0].image.pixelColor(10, 10).name() == "#3366cc", "a big image (8500 × 8200) reopens, not blank")
del e
gc.collect()


def ora(path, stack, parts=None, w=100, h=80):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "image/openraster")
        z.writestr("stack.xml", f'<image w="{w}" h="{h}"><stack>{stack}</stack></image>')
        for name, data in (parts or {}).items():
            z.writestr(name, data)
    return path


def fails(path, words):
    try:
        fileio.load_ora(path)
    except Exception as ex:
        return words in str(ex)
    return False


check(fails(ora(os.path.join(TMP, "huge.ora"), "", w=90000, h=90000), "up to 30000"),
      "a file claiming to be enormous is refused, not allocated")
check(fails(ora(os.path.join(TMP, "bad.ora"), '<layer name="Sky" src="data/a.png"/>', {"data/a.png": b"garbage"}),
            "Sky"), "a damaged layer is reported, not opened blank")
with zipfile.ZipFile(os.path.join(TMP, "nostack.ora"), "w") as z:
    z.writestr("mimetype", "image/openraster")
check(fails(os.path.join(TMP, "nostack.ora"), "stack.xml"), "a zip that isn't an image says so")


def json_attr(d):
    return json.dumps(d).replace("&", "&amp;").replace('"', "&quot;")


png = fileio._png_bytes(new_image(100, 80, "#ffffff"))
adj = json_attr({"kind": "posterize", "params": {"levels_": 1e12}})
fxj = json_attr({"drop_shadow": {"on": True, "size": 1e9, "distance": "Infinity", "opacity": 7},
                 "stroke": {"on": True, "size": float("inf")}})
smart = json_attr({"ops": [{"m": [1, 0, 0, 0, 1, 0, 0, 0, 1]}],
                   "filters": [{"kind": "gaussian", "params": {"radius": 1e9}, "on": True},
                               {"kind": "curves", "params": {"rgb": [[0, 0], ["x", 3]]}, "on": True}]})
txt = json_attr({"text": "Hi", "size": 10 ** 9, "matrix": [float("nan")] * 9})
stack = (f'<layer name="A" src="data/a.png" easel:adjustment="{adj}" xmlns:easel="{fileio.EASEL_NS}"/>'
         f'<layer name="B" src="data/a.png" easel:effects="{fxj}" easel:smart="{smart}" '
         f'easel:smart-src="data/a.png" xmlns:easel="{fileio.EASEL_NS}"/>'
         f'<layer name="C" src="data/a.png" easel:text="{txt}" xmlns:easel="{fileio.EASEL_NS}"/>')
o = fileio.load_ora(ora(os.path.join(TMP, "hostile.ora"), stack, {"data/a.png": png}))
by = {l.name: l for l in o.layers}
check(by["A"].adjust["params"]["levels_"] == 64, "out-of-range adjustment settings are kept within range")
e = by["B"].effects
check(e["drop_shadow"]["size"] == fxlib.MAX_SIZE and e["drop_shadow"]["distance"] == 8 and
      e["drop_shadow"]["opacity"] == 1.0 and e["stroke"]["size"] == 3, "layer style sizes too (and nonsense ignored)")
f = by["B"].smart["filters"]
check(f[0]["params"]["radius"] == 250.0 and f[1]["params"]["rgb"] is None, "and smart filter settings")
check(by["C"].text["size"] == 2000 and by["C"].text["matrix"].isIdentity(), "and text settings")
check(adjlib.clean_params("hue", {"hue": "nan", "colorize": 1, "junk": 5}) ==
      {"hue": 0, "saturation": 0, "lightness": 0, "colorize": True}, "clean_params: defaults, bools, unknowns dropped")

# ---------------------------------------------------------------- updates
check(U._allowed("https://github.com/x") and U._allowed("http://127.0.0.1:8000/x") and
      not U._allowed("http://github.com/x") and not U._allowed("ftp://x") and not U._allowed(""),
      "updates only over HTTPS (plain HTTP only to this computer)")
try:
    U._get("http://example.com/update.json")
    refused = False
except ValueError:
    refused = True
check(refused, "an http:// update address is refused without connecting")


class Big(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"x" * 5000
        self.send_response(200)
        if self.path == "/sized":                 # the other one doesn't say how big it is
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), Big)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
saved_max = U.MAX_DOWNLOAD
U.MAX_DOWNLOAD = 1000
for p in ("/sized", "/unsized"):
    dest = os.path.join(TMP, "dl" + p.strip("/"))
    try:
        U.download(base + p, dest)
        stopped = False
    except RuntimeError as ex:
        stopped = "bigger" in str(ex)
    check(stopped and not os.path.exists(dest) and not os.path.exists(dest + ".part"),
          f"a download far bigger than an update is stopped ({p.strip('/')})")
U.MAX_DOWNLOAD = saved_max
srv.shutdown()

root = os.path.join(TMP, "install")
os.makedirs(os.path.join(root, "app"))
open(os.path.join(root, "app", "easel_main.py"), "w").write("old")
pkg = os.path.join(TMP, "pkg.zip")
with zipfile.ZipFile(pkg, "w") as z:
    z.writestr("app/easel_main.py", "new")
    z.writestr("app/easel/x.py", "x")
    z.writestr("app/../escaped.txt", "no")
    z.writestr("app/C:/escaped.txt", "no")
    z.writestr("app/sub/./y.txt", "no")
sha = hashlib.sha256(open(pkg, "rb").read()).hexdigest()
recorded = []
helper.record_version = lambda r, v: recorded.append(v)       # never the real Settings > Apps entry
helper.apply(pkg, sha, root, "9.9.9")
check(open(os.path.join(root, "app", "easel_main.py")).read() == "new" and
      os.path.exists(os.path.join(root, "app", "easel", "x.py")), "an update package is applied")
check(not os.path.exists(os.path.join(TMP, "escaped.txt")) and not os.path.exists("C:/escaped.txt") and
      not os.path.exists(os.path.join(root, "app", "sub")), "nothing in it can land outside the app folder")
try:
    helper.apply(pkg, "0" * 64, root, "9.9.9")
    ok = False
except RuntimeError as ex:
    ok = "integrity" in str(ex)
check(ok, "a package that fails its check changes nothing")

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(0 if not failed else 1)
