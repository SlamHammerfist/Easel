"""Crash recovery: copies of unsaved work, written every few minutes, offered back if Easel didn't close
properly.

Each running Easel has a session folder in <data dir>/Recovery, named after its process, holding:
- `lock`: kept open while Easel runs. Windows won't delete an open file, so a session folder whose lock
  *can* be deleted belongs to an Easel that is no longer running: it crashed, was killed, or the PC
  lost power.
- `<key>.ora` and `<key>.json` for each image with unsaved changes: the image (all layers, masks, text,
  effects...) and where it came from.
Saving or closing an image deletes its copy; closing Easel normally deletes the whole folder.
"""
import json
import os
import shutil
import threading
import time
import uuid

from PySide6.QtCore import QObject, Signal

from . import APP_VERSION
from .log import data_dir, log

LOCK = "lock"


def root():
    d = os.path.join(data_dir(), "Recovery")
    os.makedirs(d, exist_ok=True)
    return d


def new_key():
    return uuid.uuid4().hex[:12]


def snapshot(doc):
    """A copy of doc's content that's safe to save on another thread while editing carries on (layer
    images are shared, not copied, until either side changes them)."""
    from .document import Document
    snap = Document(doc.width, doc.height, None)
    snap.layers = [l.copy() for l in doc.layers]
    snap.active = min(doc.active, len(snap.layers) - 1)
    snap.guides = list(doc.guides)
    from .paths import copy_paths
    snap.paths = copy_paths(doc.paths)
    return snap


class Session(QObject):
    """This Easel's recovery folder. Writes happen on a background thread, one at a time."""
    written = Signal(str, bool)          # key, ok

    def __init__(self, folder=None):
        super().__init__()
        self.dir = folder or os.path.join(root(), f"{os.getpid()}-{int(time.time())}-{new_key()[:6]}")
        self._lock = None
        self._busy = False
        self._gone = set()               # keys dropped while being written

    def _open(self):
        if self._lock is None:
            os.makedirs(self.dir, exist_ok=True)
            self._lock = open(os.path.join(self.dir, LOCK), "w", encoding="utf-8")
            self._lock.write(f"{os.getpid()}\n")
            self._lock.flush()

    @property
    def busy(self):
        return self._busy

    def write(self, key, doc, meta):
        """Save a snapshot of doc in the background. Returns False if a write is already running."""
        if self._busy:
            return False
        self._open()
        self._busy = True
        self._gone.discard(key)
        snap = snapshot(doc)
        meta = dict(meta, saved=time.time(), version=APP_VERSION, width=doc.width, height=doc.height,
                    layers=sum(1 for l in doc.layers if not l.is_group))
        threading.Thread(target=self._write, args=(key, snap, meta), daemon=True).start()
        return True

    def write_now(self, key, doc, meta):
        """The same, on this thread (for tests and for moving recovered work into this session)."""
        self._open()
        self._gone.discard(key)
        meta = dict(meta, saved=time.time(), version=APP_VERSION, width=doc.width, height=doc.height,
                    layers=sum(1 for l in doc.layers if not l.is_group))
        return self._save(key, snapshot(doc), meta)

    def _write(self, key, snap, meta):
        ok = self._save(key, snap, meta)
        self._busy = False
        self.written.emit(key, ok)

    def _save(self, key, snap, meta):
        from . import fileio
        ora = os.path.join(self.dir, key + ".ora")
        info = os.path.join(self.dir, key + ".json")
        try:
            fileio.save_ora(snap, ora)
            tmp = info + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False)
            os.replace(tmp, info)
        except Exception as e:                       # a full disk or the like: try again later
            log(f"Recovery copy failed: {e}")
            return False
        if key in self._gone:                        # saved or closed while it was being written
            self.drop(key)
        return True

    def drop(self, key):
        """Forget an image's copy (it was saved, or closed without saving)."""
        self._gone.add(key)
        for ext in (".ora", ".json"):
            try:
                os.remove(os.path.join(self.dir, key + ext))
            except OSError:
                pass

    def has(self, key):
        return os.path.exists(os.path.join(self.dir, key + ".json"))

    def close(self):
        """Easel is closing normally: nothing needs recovering."""
        if self._lock is not None:
            self._lock.close()
            self._lock = None
        shutil.rmtree(self.dir, ignore_errors=True)


def _alive(folder):
    """Whether the Easel that owns a session folder is still running (its lock file is held open)."""
    lock = os.path.join(folder, LOCK)
    if not os.path.exists(lock):
        return False
    try:
        os.remove(lock)
    except PermissionError:
        return True
    except OSError:
        return False
    return False


def orphaned(exclude=None):
    """Recovery copies left by Easels that are no longer running, newest first: a list of dicts with the
    saved metadata plus `ora` (the file to open), `info` (its .json) and `dir`."""
    out = []
    try:
        names = os.listdir(root())
    except OSError:
        return out
    for name in names:
        folder = os.path.join(root(), name)
        if not os.path.isdir(folder) or (exclude and os.path.normcase(folder) == os.path.normcase(exclude)):
            continue
        if _alive(folder):
            continue
        found = False
        for f in os.listdir(folder):
            if not f.endswith(".json"):
                continue
            info = os.path.join(folder, f)
            ora = info[:-5] + ".ora"
            if not os.path.exists(ora):
                continue
            try:
                with open(info, encoding="utf-8") as fh:
                    meta = json.load(fh)
            except (OSError, ValueError):
                continue
            meta.update(ora=ora, info=info, dir=folder)
            out.append(meta)
            found = True
        if not found:
            shutil.rmtree(folder, ignore_errors=True)  # an empty folder from an earlier session
    out.sort(key=lambda m: m.get("saved", 0), reverse=True)
    return out


def discard(entry):
    """Delete one recovered copy (and its session folder once that's empty)."""
    for p in (entry["ora"], entry["info"]):
        try:
            os.remove(p)
        except OSError:
            pass
    try:
        if not any(f.endswith(".json") for f in os.listdir(entry["dir"])):
            shutil.rmtree(entry["dir"], ignore_errors=True)
    except OSError:
        pass
