"""Content-aware fill: the algorithm (structure carried through, outside untouched, cancel, edge cases)
and Edit > Content-Aware Fill in the app (dialog options, new layer, locked transparency, undo)."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EASEL_SETTINGS"] = os.path.join(tempfile.mkdtemp(), "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QRectF, QTimer
from PySide6.QtGui import QPainterPath
from PySide6.QtWidgets import QApplication

app = QApplication([])

from easel import dialogs as dlg
from easel import imageops as ops
from easel.app import MainWindow
from easel.document import Document, new_image
from easel.fill import content_aware_fill

passed = failed = 0


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


def stripes(h, w, seed=0, noise=6):
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w]
    s = ((x // 10) % 2).astype(np.float32)
    a = np.zeros((h, w, 4), np.uint8)
    a[..., 0] = np.clip(60 + 140 * s + rng.normal(0, noise, (h, w)), 0, 255)
    a[..., 1] = np.clip(80 + 60 * y / h + rng.normal(0, noise, (h, w)), 0, 255)
    a[..., 2] = np.clip(200 - 140 * s + rng.normal(0, noise, (h, w)), 0, 255)
    a[..., 3] = 255
    return a


def disc(h, w, cy, cx, r):
    y, x = np.mgrid[0:h, 0:w]
    return (y - cy) ** 2 + (x - cx) ** 2 < r * r


def err(a, b, m):
    return float(np.abs(a[m].astype(int) - b[m].astype(int))[:, :3].mean())


# ------------------------------------------------------------------ the algorithm
truth = stripes(240, 320)
hole = disc(240, 320, 120, 160, 40)
bad = truth.copy()
bad[hole] = (255, 0, 255, 255)
out = content_aware_fill(bad, hole)
check(out.shape == bad.shape and out.dtype == np.uint8, "same shape and type")
check((out[~hole] == bad[~hole]).all(), "pixels outside the area are untouched")
check(not ((out[hole][:, 0] == 255) & (out[hole][:, 1] == 0)).any(), "none of the old content is left")
check(err(out, truth, hole) < 15, f"the stripes carry through the area (error {err(out, truth, hole):.1f})")
# a column of the filled area alternates like the stripes do
row = out[120, 125:195, 0].astype(int)
check(((row > 130).sum() > 20) and ((row < 130).sum() > 20), "both stripe colours appear in the fill")
check(content_aware_fill(bad, hole, seed=1).tobytes() == out.tobytes(), "the same seed gives the same result")

# soft edges blend
soft = hole.astype(np.float32) * 0.5
half = content_aware_fill(bad, soft)
check(np.abs(half[hole].astype(int) - (bad[hole].astype(int) + out[hole].astype(int)) / 2).max() <= 40,
      "a half-strength mask blends halfway")

# nothing to fill
check(content_aware_fill(bad, np.zeros_like(hole)) is bad, "an empty mask returns the image itself")

# an area at the image's edge
edge = disc(240, 320, 230, 5, 30)
bad2 = truth.copy()
bad2[edge] = (255, 0, 255, 255)
out2 = content_aware_fill(bad2, edge)
check(err(out2, truth, edge) < 15, f"an area at the edge fills (error {err(out2, truth, edge):.1f})")

# the whole image selected: no texture to sample, but no crash, and something sensible
allm = np.ones((40, 50), bool)
flat = np.full((40, 50, 4), 128, np.uint8)
out3 = content_aware_fill(flat, allm)
check(out3.shape == flat.shape, "the whole image selected doesn't crash")

# a small image (smaller than the pyramid's limit)
small = stripes(20, 20)
sm = disc(20, 20, 10, 10, 4)
out4 = content_aware_fill(small, sm)
check((out4[~sm] == small[~sm]).all() and err(out4, small, sm) < 60, "a tiny image fills")

# transparent pixels: premultiplied, so no colour fringes from transparent areas
ta = truth.copy()
ta[:, :100, 3] = 0
ta[:, :100, :3] = (0, 255, 0)
tout = content_aware_fill(ta, hole)
check(tout[hole][:, 3].min() == 255 and not ((tout[hole][:, 1] > 200) & (tout[hole][:, 0] < 50)).any(),
      "transparent areas don't leak their hidden colour")

# sampling limited to an area
smp = np.zeros_like(hole)
smp[:, 200:] = True
lim = content_aware_fill(bad, hole, sample=smp)
check(err(lim, truth, hole) < 20, "a sampling area still fills well")

# cancel
calls = []
check(content_aware_fill(bad, hole, progress=lambda f: calls.append(f) or False) is None, "cancelling returns None")
calls2 = []
content_aware_fill(bad, hole, progress=lambda f: calls2.append(f) or True)
check(len(calls2) > 3 and calls2[-1] >= 0.99 and calls2 == sorted(calls2), "progress goes up to the end")

# ------------------------------------------------------------------ the app
win = MainWindow()
win.resize(1300, 850)
win.settings.setValue("auto_update", False)
win.show()
app.processEvents()


def make_doc():
    d = Document(320, 240, "#ffffff")
    d.layers[0].image = ops.to_qimage(bad.copy())
    return d


def select_disc(d):
    path = QPainterPath()
    path.addEllipse(QRectF(160 - 42, 120 - 42, 84, 84))
    d.set_selection(path)


def on_dialog(fn):
    def run():
        w = QApplication.activeModalWidget()
        if isinstance(w, dlg.ContentAwareFillDialog):
            fn(w)
        else:
            QTimer.singleShot(20, run)
    QTimer.singleShot(0, run)


doc = make_doc()
win.add_document(doc)
app.processEvents()
check(not win.act_caf.isEnabled(), "needs a selection")
select_disc(doc)
win._update_actions()
check(win.act_caf.isEnabled(), "enabled with a selection")
check(win.act_caf.shortcut().toString() == "Shift+Backspace", "Shift+Backspace")

seen = {}


def accept_defaults(w):
    seen["values"] = w.values()
    w.accept()


n0 = len(doc.undo_stack)
on_dialog(accept_defaults)
win.act_caf.trigger()
app.processEvents()
check(seen["values"] == dict(all_layers=False, whole=False, expand=2, new_layer=False), "the defaults")
res = ops.to_array(doc.layers[0].image)
check(err(res, truth, hole) < 15, "the layer is filled")
check(doc.undo_stack[-1][0] == "Content-Aware Fill" and len(doc.undo_stack) == n0 + 1, "as one undo step")
check(doc.selection is not None, "the selection stays")
doc.undo()
check((ops.to_array(doc.layers[0].image) == bad).all(), "undo brings the old pixels back")


# cancelling the dialog changes nothing
def cancel(w):
    w.reject()


n0 = len(doc.undo_stack)
on_dialog(cancel)
win.act_caf.trigger()
app.processEvents()
check(len(doc.undo_stack) == n0 and (ops.to_array(doc.layers[0].image) == bad).all(), "Cancel changes nothing")


# on a new layer, sampling all layers
def new_layer_all(w):
    w.source.setCurrentIndex(1)
    w.new_layer.setChecked(True)
    w.accept()


on_dialog(new_layer_all)
win.act_caf.trigger()
app.processEvents()
check(len(doc.layers) == 2 and doc.layers[1].name == "Content-Aware Fill", "a new layer above")
check((ops.to_array(doc.layers[0].image) == bad).all(), "the original layer is untouched")
nl = ops.to_array(doc.layers[1].image)
check(nl[0, 0, 3] == 0 and nl[120, 160, 3] == 255, "the new layer holds just the fill")
check(err(ops.to_array(doc.composite()), truth, hole) < 15, "and the picture looks filled")
check(win._caf_opts["new_layer"] and win._caf_opts["all_layers"], "the options are remembered")


# an empty layer above: the dialog switches to all layers and a new layer by itself
d2 = make_doc()
win.add_document(d2)
d2.add_layer("Empty", new_image(320, 240))
select_disc(d2)
app.processEvents()


def empty_check(w):
    v = w.values()
    seen["empty"] = v["all_layers"] and v["new_layer"]
    w.accept()


win._caf_opts = None
on_dialog(empty_check)
win.act_caf.trigger()
app.processEvents()
check(seen.get("empty"), "an empty layer samples all layers onto a new layer")
check(len(d2.layers) == 3 and err(ops.to_array(d2.composite()), truth, hole) < 15, "and it fills")

# locked transparency keeps the layer's alpha
d3 = Document(320, 240, None)
half_alpha = bad.copy()
half_alpha[..., 3] = 200
d3.layers[0].image = ops.to_qimage(half_alpha)
win.add_document(d3)
d3.layers[0].locked = True
select_disc(d3)
app.processEvents()
on_dialog(accept_defaults)
win.act_caf.trigger()
app.processEvents()
r3 = ops.to_array(d3.layers[0].image)
check(d3.target_locked, "the layer's transparency is locked")
check((r3[..., 3] == 200).all(), "locked transparency keeps the alpha")
check(err(r3, truth, hole) < 20, "a half-transparent layer fills")

# adjustment layer and mask editing get a hint, not a fill
d4 = make_doc()
win.add_document(d4)
d4.add_adjustment_layer("invert")
select_disc(d4)
n = len(d4.undo_stack)
win.act_caf.trigger()
app.processEvents()
check(len(d4.undo_stack) == n, "an adjustment layer isn't filled")

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed")
sys.exit(1 if failed else 0)
