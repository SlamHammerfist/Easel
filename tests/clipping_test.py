"""Clipping masks: drawing, the clip commands, how they survive edits, and saving them in .ora."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication

app = QApplication([])

from easel import imageops as ops
from easel import fileio
from easel.document import Document, new_image

passed = failed = 0


def check(name, ok):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


def solid(color, rect, ellipse=False):
    img = new_image(100, 100)
    p = QPainter(img)
    p.setBrush(QColor(color))
    p.setPen(QColor(0, 0, 0, 0))
    (p.drawEllipse if ellipse else p.drawRect)(*rect)
    p.end()
    return img


def px(d, x, y):
    return tuple(int(c) for c in ops.to_array(d.composite())[y, x, :3])


def near(a, b, tol=3):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


WHITE, RED, BLUE, GREEN = (255, 255, 255), (255, 0, 0), (0, 0, 255), (0, 255, 0)


def setup():
    d = Document(100, 100, "#ffffff")
    d.add_layer("Shape", solid("#0000ff", (20, 20, 60, 60)))      # square 20..80
    d.add_layer("Stripe", solid("#ff0000", (0, 40, 100, 20)))     # band y 40..60
    return d


# ---------------------------------------------------------------- basics
d = setup()
check("stripe across before clipping", px(d, 5, 50) == RED)
check("bottom layer can't clip", not d.can_clip(0))
check("stripe can clip", d.can_clip(2))
check("set_clip", d.set_clip(True))
check("clip flag", d.layer.clip)
check("clip base is the shape", d.clip_base(2) == 1)
check("shape is a clip base", d.is_clip_base(1))
check("background isn't a base", not d.is_clip_base(0))
check("stripe hidden outside shape", px(d, 5, 50) == WHITE)
check("stripe shown inside shape", px(d, 50, 50) == RED)
check("shape shown elsewhere", px(d, 50, 30) == BLUE)

check("setting again is a no-op", not d.set_clip(True))
d.undo()
check("undo releases", not d.layers[2].clip and px(d, 5, 50) == RED)
d.redo()
check("redo clips", d.layers[2].clip and px(d, 5, 50) == WHITE)
check("release", d.set_clip(False) and px(d, 5, 50) == RED)
d.set_clip(True)

# a stack of clipped layers shares one base
d.add_layer("Dot", solid("#00ff00", (0, 0, 30, 30)))
check("second clip", d.set_clip(True) and d.clip_base(3) == 1)
check("dot clipped to shape, not stripe", px(d, 25, 25) == GREEN and px(d, 5, 5) == WHITE)
check("base still a base", d.is_clip_base(1) and not d.is_clip_base(2))

# base opacity and visibility apply to the whole clipping group
d.set_layer_props(1, "Opacity", opacity=0.5)
check("half-opacity base fades the clipped layer too", near(px(d, 50, 50), (255, 128, 128)))
d.set_layer_props(1, "Opacity", opacity=1.0)
d.set_layer_props(1, "Hide", visible=False)
check("hidden base hides its clipped layers", px(d, 50, 50) == WHITE and px(d, 25, 25) == WHITE)
d.set_layer_props(1, "Show", visible=True)
d.set_layer_props(2, "Hide", visible=False)
check("hidden clipped layer drops out", px(d, 50, 50) == BLUE and px(d, 25, 25) == GREEN)
d.set_layer_props(2, "Show", visible=True)

# clipped layer's own opacity and blend
d.set_layer_props(2, "Opacity", opacity=0.5)
check("clipped layer opacity", near(px(d, 50, 50), (128, 0, 128)))
d.set_layer_props(2, "Opacity", opacity=1.0)
d.set_layer_props(2, "Blend", blend="multiply")
check("clipped layer blends with its base", near(px(d, 50, 50), (0, 0, 0)))
d.set_layer_props(2, "Blend", blend="normal")

# masked base: clipped layers follow the masked pixels
d2 = setup()
d2.set_clip(True, 2)
d2.set_active(1)
d2.add_mask(from_selection=False)
m = d2.layers[1].mask
p = QPainter(m)
p.fillRect(0, 0, 50, 100, QColor(0, 0, 0))
p.end()
d2.layers[1].mask = m
d2.changed.emit(d2.rect)
check("clipped layer follows base mask", px(d2, 30, 50) == WHITE and px(d2, 70, 50) == RED)

# ---------------------------------------------------------------- adjustment layers
d = setup()
d.set_clip(True, 2)
d.add_adjustment_layer("invert")
check("adjustment clips", d.set_clip(True))
check("clipped invert hits only the base", px(d, 5, 5) == WHITE and px(d, 50, 30) == (255, 255, 0)
      and px(d, 50, 50) == (0, 255, 255))
d.set_clip(False)
check("unclipped invert hits everything", px(d, 5, 5) == (0, 0, 0))
d.set_active(3)
d.add_layer("Above adj", solid("#00ff00", (0, 0, 100, 100)))
check("can't clip to an adjustment layer", not d.can_clip())

# ---------------------------------------------------------------- groups
d = setup()
d.set_active(1)
d.group_layer()
g = d.active
check("group created", d.layers[g].is_group)
check("layer in a new group isn't clipped", not any(l.clip for l in d.layers if l.parent == d.layers[g].uid))
d.set_active(len(d.layers) - 1)                 # the stripe, above the group
check("stripe clips to a group", d.set_clip(True) and d.clip_base(d.active) == g)
check("clipped to the group's pixels", px(d, 5, 50) == WHITE and px(d, 50, 50) == RED)
# inside a group the bottom layer can't clip
d = setup()
d.set_active(2)
d.group_layer()
inner = [i for i, l in enumerate(d.layers) if l.name == "Stripe"][0]
check("bottom of group can't clip", not d.can_clip(inner))

# ---------------------------------------------------------------- delete, merge, duplicate
d = setup()
d.set_clip(True, 2)
d.set_active(1)
d.delete_layer()
check("deleting the base releases its clipped layers", not d.layers[1].clip and px(d, 5, 50) == RED)
d.undo()
check("undo restores clip", d.layers[2].clip)

d = setup()
d.set_clip(True, 2)
d.set_active(2)
check("clipped layer merges down", d.can_merge_down())
d.merge_down()
check("merge keeps only what showed", len(d.layers) == 2 and px(d, 5, 50) == WHITE and px(d, 50, 50) == RED)

d = setup()
d.set_clip(True, 2)
d.set_active(2)
d.duplicate_layer()
check("duplicate of a clipped layer is clipped", d.layer.clip and d.clip_base(d.active) == 1)

d = setup()
d.set_clip(True, 2)
d.merge_visible()
check("merge visible flattens the clip", px(d, 5, 50) == WHITE and px(d, 50, 50) == RED)

# ---------------------------------------------------------------- save / load
d = setup()
d.set_clip(True, 2)
d.set_active(1)
d.group_layer()
d.set_active(len(d.layers) - 1)
path = os.path.join(tempfile.mkdtemp(), "clip.ora")
fileio.save_ora(d, path)
e = fileio.load_ora(path)
check("clip survives .ora", [l.clip for l in e.layers] == [l.clip for l in d.layers])
check("loaded composite matches", px(e, 5, 50) == px(d, 5, 50) and px(e, 50, 50) == px(d, 50, 50))

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed")
sys.exit(1 if failed else 0)
