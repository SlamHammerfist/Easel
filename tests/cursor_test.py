"""Painting tools' pointer is the brush outline at its size on screen, not crosshairs."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EASEL_SETTINGS"] = os.path.join(tempfile.mkdtemp(), "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

app = QApplication([])

from easel.app import MainWindow
from easel.document import Document
from easel import canvas

passed = failed = 0


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


win = MainWindow()
win.resize(1200, 800)
win.show()
doc = Document(400, 300, "#ffffff")
win.add_document(doc)
app.processEvents()
v = win.view
v.set_zoom(1.0)


def cur():
    app.processEvents()
    return v.viewport().cursor()


def ring_width(c):
    """How wide the drawn ring is, in screen pixels (the pixmap's opaque columns)."""
    img = c.pixmap().toImage()
    cols = [x for x in range(img.width()) if any(img.pixelColor(x, y).alpha() > 40 for y in range(img.height()))]
    return (cols[-1] - cols[0] + 1) / c.pixmap().devicePixelRatio() if cols else 0


for tool in ("brush", "eraser"):
    win.set_tool(tool)
    win.opts.set(size=40)
    c = cur()
    check(c.shape() == Qt.BitmapCursor, f"{tool}: the pointer is a picture, not crosshairs")
    check(abs(ring_width(c) - 41) <= 2, f"{tool}: as wide as the brush ({ring_width(c)})")
    hs = c.hotSpot()
    check(abs(hs.x() - c.pixmap().width() / c.pixmap().devicePixelRatio() / 2) <= 1, f"{tool}: centred on the point")
    win.opts.set(size=80)
    check(abs(ring_width(cur()) - 81) <= 2, f"{tool}: follows the Size")
    v.set_zoom(0.5)
    check(abs(ring_width(cur()) - 41) <= 2, f"{tool}: and the zoom")
    v.set_zoom(1.0)
    win.opts.set(size=1)
    c = cur()
    check(c.shape() == Qt.BitmapCursor and ring_width(c) >= canvas.BRUSH_CURSOR_MIN,
          f"{tool}: a 1 px brush is still a small circle, not crosshairs")
    win.opts.set(size=2000)
    check(cur().shape() == Qt.BlankCursor, f"{tool}: brushes too big for a pointer draw their outline on the canvas")
    win.opts.set(size=20)

# a flat, angled brush shows its shape
win.set_tool("brush")
win.opts.set(size=60, roundness=0.3, angle=0)
img = cur().pixmap().toImage()
dpr = cur().pixmap().devicePixelRatio()
rows = [y for y in range(img.height()) if any(img.pixelColor(x, y).alpha() > 40 for x in range(img.width()))]
check((rows[-1] - rows[0] + 1) / dpr < 30, "a flat brush's pointer is flat too")
win.opts.set(roundness=1.0)

# other tools keep their own pointers
win.set_tool("move")
check(cur().shape() == Qt.SizeAllCursor, "Move keeps its arrows")
win.set_tool("eyedropper")
check(cur().shape() == Qt.CrossCursor, "the Eyedropper keeps its crosshairs")
win.set_tool("brush")
check(cur().shape() == Qt.BitmapCursor, "back to the brush outline")

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
