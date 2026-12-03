"""Crash recovery: recovery copies of unsaved work (written in the background, dropped on save / close /
normal exit), finding copies left by an Easel that crashed (a real crashed process), and restoring or
deleting them."""
import os
import subprocess
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = tempfile.mkdtemp()
os.environ["EASEL_SETTINGS"] = os.path.join(tmp, "settings.ini")   # never the real settings or data
os.environ["EASEL_AUTOSAVE_SECS"] = "0.3"
os.environ["EASEL_AUTOSAVE_CHECK_SECS"] = "0.1"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QMessageBox

app = QApplication([])

from easel import dialogs as dlg
from easel import fileio
from easel import imageops as ops
from easel import recovery as reclib
from easel.app import MainWindow
from easel.document import Document, new_image

passed = failed = 0


def check(ok, name):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


def wait(cond, secs=10):
    end = time.time() + secs
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def paint(doc, color, label="Paint"):
    doc.checkpoint(label)
    img = new_image(doc.width, doc.height, color)
    doc.set_layer_image(img)


def px(doc, x=5, y=5):
    return tuple(int(c) for c in ops.to_array(doc.composite())[y, x, :3])


# ------------------------------------------------------------------ the session folder
s = reclib.Session()
d = Document(40, 30, "#ffffff")
paint(d, "#ff0000")
check(s.write_now("k1", d, dict(title="One", path=None)), "a copy is written")
check(s.has("k1") and os.path.exists(os.path.join(s.dir, reclib.LOCK)), "with its info, and the lock")
check(reclib.orphaned() == [], "a running session's copies aren't offered")
s2 = reclib.Session()
s2._open()
check(reclib._alive(s2.dir), "an open lock means alive")
s._lock.close()                          # as if that Easel had crashed: the lock is let go, the files stay
s._lock = None
found = reclib.orphaned(exclude=s2.dir)
check(len(found) == 1 and found[0]["title"] == "One" and found[0]["width"] == 40, "a crashed session is found")
e = fileio.load_ora(found[0]["ora"])
check(px(e) == (255, 0, 0), "and its copy holds the image")
reclib.discard(found[0])
check(reclib.orphaned(exclude=s2.dir) == [] and not os.path.exists(s.dir), "discarding deletes it and its folder")

# a background write doesn't see later changes, and dropping during a write wins
d = Document(40, 30, "#ffffff")
paint(d, "#00ff00")
done = []
s2.written.connect(lambda k, ok: done.append((k, ok)))
check(s2.write("k2", d, dict(title="Two", path=None)), "a background write starts")
check(not s2.write("k3", d, {}), "only one at a time")
paint(d, "#0000ff")                      # carries on editing straight away
check(wait(lambda: done), "the write finishes")
check(done[0] == ("k2", True), "and reports success")
check(px(fileio.load_ora(os.path.join(s2.dir, "k2.ora"))) == (0, 255, 0), "it saved the image as it was")
s2.write("k2", d, dict(title="Two", path=None))
s2.drop("k2")                            # saved while being written
wait(lambda: not s2.busy)
check(not s2.has("k2"), "a copy dropped while being written doesn't linger")
s2.close()
check(not os.path.exists(s2.dir), "a normal close removes the folder")

# empty leftover folders are tidied up
os.makedirs(os.path.join(reclib.root(), "123-1"), exist_ok=True)
reclib.orphaned()
check(not os.path.exists(os.path.join(reclib.root(), "123-1")), "an empty old folder is removed")

# ------------------------------------------------------------------ the app writes copies
win = MainWindow()
win.settings.setValue("auto_update", False)
win.show()
app.processEvents()
check(win.act_autosave.isChecked(), "recovery copies are on by default")
doc = Document(60, 40, "#ffffff")
v = win.add_document(doc)
app.processEvents()
key = doc.recovery_key
time.sleep(0.5)
wait(lambda: False, 0.3)
check(not win.recovery.has(key), "an unchanged image gets no copy")
paint(doc, "#ff00ff")
check(wait(lambda: win.recovery.has(key)), "a changed image gets a copy after a while")
check(px(fileio.load_ora(os.path.join(win.recovery.dir, key + ".ora"))) == (255, 0, 255), "of what it looks like")

# mid-stroke: wait
paint(doc, "#ffff00")
v.drag = {"kind": "paint"}
wait(lambda: False, 0.8)
check(px(fileio.load_ora(os.path.join(win.recovery.dir, key + ".ora"))) == (255, 0, 255), "not during a stroke")
v.drag = None
check(wait(lambda: px(fileio.load_ora(os.path.join(win.recovery.dir, key + ".ora"))) == (255, 255, 0)),
      "but right after it")

# saving drops it; undoing back past the save makes one again
path = os.path.join(tmp, "saved.ora")
fileio.save_ora(doc, path)
doc.path = path
doc.mark_saved()
check(not win.recovery.has(key), "saving drops the copy")
doc.undo()
check(wait(lambda: win.recovery.has(key)), "undoing past the save makes it unsaved again")
doc.redo()
check(not doc.dirty and not win.recovery.has(key), "redo back to the saved state drops it")

# closing without saving drops it
paint(doc, "#000000")
check(wait(lambda: win.recovery.has(key)), "changed again")
orig = QMessageBox.question
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Discard)
win.close_tab(win.tabs.indexOf(v))
QMessageBox.question = orig
check(not win.recovery.has(key), "closing without saving drops it")

# turned off: no copies, and existing ones go
d2 = Document(30, 30, "#ffffff")
win.add_document(d2)
paint(d2, "#123456")
check(wait(lambda: win.recovery.has(d2.recovery_key)), "another copy")
win.act_autosave.setChecked(False)
check(not win.recovery.has(d2.recovery_key) and win.settings.value("autosave", True, bool) is False,
      "turning it off deletes copies and is remembered")
paint(d2, "#654321")
wait(lambda: False, 0.6)
check(not win.recovery.has(d2.recovery_key), "and writes no more")
win.act_autosave.setChecked(True)
check(wait(lambda: win.recovery.has(d2.recovery_key)), "turning it back on catches up")

# ------------------------------------------------------------------ a real crash
crasher = os.path.join(tmp, "crash.py")
with open(crasher, "w", encoding="utf-8") as f:
    f.write(f"""
import os, sys, time
sys.path.insert(0, {HERE!r})
from PySide6.QtWidgets import QApplication
app = QApplication([])
from easel.app import MainWindow
from easel.document import Document, new_image
from easel import fileio
win = MainWindow()
win._offer_recovery = lambda *a, **k: None
win.show()
d = Document(50, 20, "#ffffff")
win.add_document(d)
d.checkpoint("Paint")
d.set_layer_image(new_image(50, 20, "#2080c0"))
d2 = Document(10, 10, "#ffffff")
p = os.path.join({tmp!r}, "named.ora")
fileio.save_ora(d2, p)
d2.path = p
win.add_document(d2)
d2.checkpoint("Paint")
d2.set_layer_image(new_image(10, 10, "#c02080"))
end = time.time() + 20
while time.time() < end and not (win.recovery.has(d.recovery_key) and win.recovery.has(d2.recovery_key)):
    app.processEvents()
    time.sleep(0.02)
print("copies", win.recovery.has(d.recovery_key), win.recovery.has(d2.recovery_key), flush=True)
os._exit(3)
""")
r = subprocess.run([sys.executable, crasher], capture_output=True, text=True, timeout=60, env=os.environ)
check(r.returncode == 3 and "copies True True" in r.stdout, f"the crashing Easel wrote copies ({r.stdout!r} {r.stderr[-300:]!r})")
found = reclib.orphaned(exclude=win.recovery.dir)
check(len(found) == 2, "both are found after the crash")
check({e["title"] for e in found} == {"Untitled", "named.ora"}, "with their names")


def on_dialog(fn):
    def run():
        w = QApplication.activeModalWidget()
        if isinstance(w, dlg.RecoveryDialog):
            fn(w)
        else:
            QTimer.singleShot(20, run)
    QTimer.singleShot(0, run)


# Decide Later keeps them
seen = {}


def later(w):
    seen["n"] = w.list.count()
    seen["crashed"] = "didn't close properly" in w.findChildren(dlg.QLabel)[0].text()
    w.reject()


on_dialog(later)
win._offer_recovery()
check(seen.get("n") == 2 and seen.get("crashed"), "the dialog lists both, saying Easel didn't close properly")
check(len(reclib.orphaned(exclude=win.recovery.dir)) == 2, "Decide Later keeps them")

# restore one (untick the other)
n_tabs = win.tabs.count()


def restore_named(w):
    for i, e in enumerate(w.entries):
        if e["title"] != "named.ora":
            w.list.item(i).setCheckState(dlg.Qt.Unchecked)
    w.restore_btn.click()


on_dialog(restore_named)
win._offer_recovery(manual=True)
check(win.tabs.count() == n_tabs + 1, "the ticked one opens")
rd = win.doc
check(rd.path == os.path.join(tmp, "named.ora") and rd.title() == "named.ora", "linked to its file again")
check(rd.dirty and px(rd) == (192, 32, 128), "as unsaved changes, with the work in it")
check(rd.history_labels()[0][0] == "Recovered", "its history starts at Recovered")
check(win.recovery.has(rd.recovery_key), "it's copied into this session straight away")
left = reclib.orphaned(exclude=win.recovery.dir)
check(len(left) == 1 and left[0]["title"] == "Untitled", "the old copy is gone, the other stays")
rd.undo()
check(rd.dirty, "undo can't make it look saved")

# restoring the never-saved one keeps its name
on_dialog(lambda w: w.restore_btn.click())
win._offer_recovery(manual=True)
ud = win.doc
check(ud.path is None and ud.title() == "Untitled" and px(ud) == (32, 128, 192), "a never-saved image comes back")
check(reclib.orphaned(exclude=win.recovery.dir) == [], "nothing left to recover")

# delete copies (after confirming)
s3 = reclib.Session()
s3.write_now("zz", Document(5, 5, "#ffffff"), dict(title="Old", path=None))
s3._lock.close()
s3._lock = None
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Cancel)
on_dialog(lambda w: w.discard_btn.click())
win._offer_recovery(manual=True)
check(len(reclib.orphaned(exclude=win.recovery.dir)) == 1, "cancelling the confirmation keeps them")
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
on_dialog(lambda w: w.discard_btn.click())
win._offer_recovery(manual=True)
QMessageBox.question = orig
check(reclib.orphaned(exclude=win.recovery.dir) == [], "confirming deletes them")

# ------------------------------------------------------------------ a normal exit leaves nothing
folder = win.recovery.dir
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Discard)
win.close()
QMessageBox.question = orig
check(not os.path.exists(folder), "closing Easel normally removes its copies")
check(reclib.orphaned() == [], "so nothing is offered next time")

print(f"OK {passed} checks" if not failed else f"{passed}/{passed + failed} passed")
sys.exit(1 if failed else 0)
