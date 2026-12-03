"""How the canvas shows the image at different zooms: smooth when zoomed out or at in-between zooms,
crisp at exact multiples and close up, and up to date while the image changes."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtCore import QPointF, QRect
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication

from easel import imageops as ops
from easel.app import MainWindow
from easel.document import Document

app = QApplication(sys.argv)
ERRORS = []
sys.excepthook = lambda *a: (ERRORS.append(a), sys.__excepthook__(*a))
win = MainWindow()
win.resize(1300, 850)
win.settings.setValue("auto_update", False)
win.show()
app.processEvents()
passed = 0


def check(cond, what):
    global passed
    if not cond:
        raise AssertionError(what)
    passed += 1


def shown(x0, y0, x1, y1):
    """The canvas's on-screen pixels for an image rectangle (grey levels)."""
    v.viewport().repaint()
    img = v.viewport().grab().toImage()
    tl = v.to_view(QPointF(x0, y0))
    br = v.to_view(QPointF(x1, y1))
    r = QRect(int(tl.x()) + 2, int(tl.y()) + 2, int(br.x() - tl.x()) - 4, int(br.y() - tl.y()) - 4)
    a = ops.to_array(img.copy(r).convertToFormat(img.format()))
    return a[..., :3].mean(-1)


# 1-pixel black and white stripes on the left; a hard black / white edge on the right
w, h = 600, 400
a = np.full((h, w, 4), 255, np.uint8)
a[:, :300:2, :3] = 0
a[:, 450:, :3] = 0
doc = Document(w, h, "#ffffff")
doc.layers[0].image = ops.to_qimage(a)
v = win.add_document(doc)
app.processEvents()

# zoomed out: the stripes average to grey instead of breaking into black / white bands
v.set_zoom(0.3)
app.processEvents()
g = shown(20, 20, 280, 380)
check(abs(g.mean() - 127) < 20 and g.std() < 40, f"stripes at 30% show as even grey (mean {g.mean():.0f}, sd {g.std():.0f})")

# an in-between zoom smooths edges: a hard edge gets in-between greys
v.set_zoom(1.05)
app.processEvents()
g = shown(440, 100, 460, 300)
mid = ((g > 40) & (g < 215)).any(axis=1).mean()
check(mid > 0.5, "105% draws edges smoothly")

# exact zooms stay crisp: no in-between greys at the edge
for z in (1.0, 2.0, 4.0):
    v.set_zoom(z)
    app.processEvents()
    g = shown(440, 100, 460, 120)
    check(not ((g > 40) & (g < 215)).any(), f"{z * 100:.0f}% stays crisp")

# the zoomed-out view follows changes to the image (painting, undo)
v.set_zoom(0.5)
app.processEvents()
before = shown(320, 50, 420, 150).mean()
doc.checkpoint("Paint")
img = doc.layer.image.copy()
p = QPainter(img)
p.fillRect(300, 0, 150, 400, QColor("black"))
p.end()
doc.set_layer_image(img)
app.processEvents()
after = shown(320, 50, 420, 150).mean()
check(before > 240 and after < 15, f"zoomed-out view shows the change ({before:.0f} -> {after:.0f})")
win._undo()
app.processEvents()
check(shown(320, 50, 420, 150).mean() > 240, "and the undo")

check(not ERRORS, ERRORS)
doc.mark_saved()
win.close()
print(f"OK {passed} checks")
