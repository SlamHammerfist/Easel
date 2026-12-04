"""The mouse wheel never changes a number box, slider or drop-down list it passes over; it scrolls the panel
they're in instead. Scroll bars, the canvas zoom and the layer list still use the wheel as before."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")   # never the real settings
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QComboBox, QSlider, QSpinBox

app = QApplication([])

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


def wheel(w, up=True, n=3):
    for _ in range(n):
        pos = QPointF(w.width() / 2, w.height() / 2)
        e = QWheelEvent(pos, QPointF(w.mapToGlobal(pos.toPoint())), QPoint(), QPoint(0, 120 if up else -120),
                        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(w, e)
    app.processEvents()


win = MainWindow()
win.resize(1300, 700)
win.show()
doc = Document(400, 300, "#ffffff")
win.add_document(doc)
app.processEvents()

# ------------------------------------------------------------------ the options bar
win.set_tool("brush")
app.processEvents()
spins = [s for s in win.opts_bar.findChildren(QSpinBox) if s.isVisible()]
check(spins, "the options bar has number boxes")
size_box = [s for s in spins if s.suffix() == " px"][0]
v0, s0 = size_box.value(), win.opts.size
wheel(size_box)
wheel(size_box.lineEdit())
check(size_box.value() == v0 and win.opts.size == s0, "the wheel doesn't change the brush Size box")
sl = [s for s in win.opts_bar.findChildren(QSlider) if s.isVisible()][0]
v = sl.value()
wheel(sl, up=False)
check(sl.value() == v and win.opts.size == s0, "nor its slider")
win.set_tool("dodge")
app.processEvents()
combo = [c for c in win.opts_bar.findChildren(QComboBox) if c.isVisible()][0]
i = combo.currentIndex()
wheel(combo, up=False)
check(combo.currentIndex() == i and win.opts.tone == "midtones", "nor a drop-down list (Dodge's Range)")
win.set_tool("brush")
app.processEvents()

# typing and the arrows still work
size_box = [s for s in win.opts_bar.findChildren(QSpinBox) if s.isVisible() and s.suffix() == " px"][0]
size_box.stepUp()
check(win.opts.size == s0 + 1, "the arrows still change it")
size_box.setValue(s0)

# ------------------------------------------------------------------ panels: the wheel scrolls them instead
P = win.properties
win.sidebar.show_panel("properties")
win.sidebar.split.setSizes([100, 140, 300])        # a short Properties row, so it has to scroll
app.processEvents()
P.refresh()
app.processEvents()
bar = P.verticalScrollBar()
check(bar.maximum() > 0, "the Properties panel is taller than its row")
bar.setValue(0)
w_box = P.fields["w"]
before = w_box.value()
wheel(w_box, up=False)
check(w_box.value() == before, "the wheel doesn't change Properties' W box")
check(bar.value() > 0, "it scrolls the Properties panel instead")
check(len(doc.undo_stack) == 0, "and nothing was resized")
ang = P.fields["angle"]
wheel(ang, up=False)
check(ang.value() == 0 and len(doc.undo_stack) == 0, "nor the Rotate box")

# layers panel
blend = win.layers.blend
i = blend.currentIndex()
wheel(blend, up=False)
check(blend.currentIndex() == i and doc.layer.blend == "normal", "nor the Layers blend mode")
op = win.layers.opacity
wheel(op, up=False)
check(op.value() == 100 and doc.layer.opacity == 1.0, "nor the Layers opacity")
wheel(win.layers.slider, up=False)
check(doc.layer.opacity == 1.0, "nor the opacity slider")

# ------------------------------------------------------------------ what still uses the wheel
bar.setValue(0)
wheel(bar, up=False)
check(bar.value() > 0, "scroll bars still scroll")
from easel import liquifydlg
import numpy as np
d = liquifydlg.LiquifyDialog(None, np.zeros((50, 50, 4), np.uint8))
d.show()
app.processEvents()
z = d.canvas.zoom
wheel(d.canvas)
check(d.canvas.zoom > z, "Liquify's picture still zooms with the wheel")
before = d.spins["size"].value()
wheel(d.spins["size"])
check(d.spins["size"].value() == before, "but its Brush Size box doesn't change")
d.reject()

# Alt + wheel sizes the brush
def awheel(w, dy=120, dx=0, mods=Qt.AltModifier):
    pos = QPointF(w.width() / 2, w.height() / 2)
    e = QWheelEvent(pos, QPointF(w.mapToGlobal(pos.toPoint())), QPoint(), QPoint(dx, dy),
                    Qt.NoButton, mods, Qt.NoScrollPhase, False)
    QApplication.sendEvent(w, e)
    app.processEvents()


vp = win.view.viewport()
for tool in ("brush", "eraser"):
    win.set_tool(tool)
    win.opts.set(size=50)
    z = win.view.zoom
    awheel(vp)
    check(win.opts.size == 55 and win.view.zoom == z, f"{tool}: Alt + wheel up makes the brush bigger, no zoom")
    awheel(vp, -120)
    awheel(vp, -120)
    check(win.opts.size < 50, f"{tool}: Alt + wheel down makes it smaller")
    box = [b for b in win.opts_bar.findChildren(QSpinBox) if b.isVisible() and b.suffix() == " px"][0]
    check(box.value() == win.opts.size, f"{tool}: the options bar's Size follows")
win.opts.set(size=1)
awheel(vp, -120)
check(win.opts.size == 1, "never below 1 px")
awheel(vp)
check(win.opts.size == 2, "small brushes still grow a pixel at a time")
win.opts.set(size=2000)
awheel(vp)
check(win.opts.size == 2000, "never above 2000 px")
win.opts.set(size=50)
awheel(vp, 0, 120)                 # Windows sends Alt + wheel sideways
check(win.opts.size == 55, "works when the wheel arrives sideways too")
for _ in range(4):
    awheel(vp, 30)                 # a touchpad's small steps add up to one notch
check(win.opts.size == 61, "small touchpad steps add up (to one notch, 10% bigger)")
sz = win.opts.size
z = win.view.zoom
awheel(vp, 120, 0, Qt.ControlModifier)
check(win.view.zoom > z and win.opts.size == sz, "Ctrl + wheel still zooms")
win.set_tool("move")
z = win.view.zoom
awheel(vp)
check(win.view.zoom > z and win.opts.size == sz, "tools without a brush: Alt + wheel still zooms")
win.set_tool("brush")
win.opts.set(size=20)

# dialogs too
from easel import dialogs as dlg
ad = dlg.AdjustDialog(None, "Test", [("amount", "Amount", 0, 100, 50, 0)])
ad.show()
app.processEvents()
sp = ad.controls["amount"][0]
wheel(sp)
check(sp.value() == 50, "dialogs' number boxes ignore the wheel too")
ds = [w for w in ad.findChildren(QSlider)][0]
wheel(ds)
check(sp.value() == 50, "and their sliders")
ad.reject()

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed", flush=True)
os._exit(1 if failed else 0)
