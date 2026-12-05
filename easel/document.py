"""The image document: a stack of raster layers (and groups of them), a selection, and undo history."""
import itertools

import numpy as np
from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QBitmap, QColor, QImage, QPainter, QPainterPath, QRegion, QTransform

from . import adjustments as adjlib
from . import fills as filllib
from . import fx as fxlib
from . import paths as pathlib
from . import smart as smartlib
from . import text as textlib
from .imageops import LAYER_FORMAT

BLEND_MODES = [
    # (key, label, QPainter mode, OpenRaster name)
    ("normal", "Normal", QPainter.CompositionMode_SourceOver, "svg:src-over"),
    ("multiply", "Multiply", QPainter.CompositionMode_Multiply, "svg:multiply"),
    ("screen", "Screen", QPainter.CompositionMode_Screen, "svg:screen"),
    ("overlay", "Overlay", QPainter.CompositionMode_Overlay, "svg:overlay"),
    ("darken", "Darken", QPainter.CompositionMode_Darken, "svg:darken"),
    ("lighten", "Lighten", QPainter.CompositionMode_Lighten, "svg:lighten"),
    ("color_dodge", "Color Dodge", QPainter.CompositionMode_ColorDodge, "svg:color-dodge"),
    ("color_burn", "Color Burn", QPainter.CompositionMode_ColorBurn, "svg:color-burn"),
    ("hard_light", "Hard Light", QPainter.CompositionMode_HardLight, "svg:hard-light"),
    ("soft_light", "Soft Light", QPainter.CompositionMode_SoftLight, "svg:soft-light"),
    ("difference", "Difference", QPainter.CompositionMode_Difference, "svg:difference"),
    ("exclusion", "Exclusion", QPainter.CompositionMode_Exclusion, "svg:exclusion"),
    ("add", "Linear Dodge (Add)", QPainter.CompositionMode_Plus, "svg:plus"),
]
BLEND_QT = {k: m for k, _, m, _ in BLEND_MODES}
BLEND_ORA = {k: o for k, _, _, o in BLEND_MODES}
ORA_BLEND = {o: k for k, _, _, o in BLEND_MODES}

HISTORY_LIMIT = 60


def _history_budget():
    """How much memory one image's undo history may hold beyond the image itself: a quarter of the
    computer's memory, between 512 MB and 4 GB. (Sixty steps of a filter on a big photo would otherwise
    keep sixty full copies.)"""
    total = 8 << 30
    try:
        import ctypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MemoryStatus()
        m.dwLength = ctypes.sizeof(m)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            total = m.ullTotalPhys
    except (AttributeError, OSError):
        pass
    return max(512 << 20, min(4 << 30, total // 4))


HISTORY_BYTES = _history_budget()


def _images(layers):
    """(cacheKey, bytes) of every picture the layers hold. Copies that share their pixels share a key."""
    for l in layers:
        for img in (l.image, l.mask, l.smart["source"] if l.smart is not None else None):
            if img is not None:
                yield img.cacheKey(), img.sizeInBytes()
PASS = "pass"         # a group's default blend: its layers blend straight into what's below, as if ungrouped
PASS_AS = {PASS: "normal"}   # a pass-through group that has to be drawn on its own blends normally
_uids = itertools.count(1)


def new_image(w, h, fill=None):
    img = QImage(w, h, LAYER_FORMAT)
    img.fill(QColor(fill) if fill is not None else Qt.transparent)
    return img


def new_mask(w, h, reveal=True):
    """A layer mask: an opaque greyscale image in the layer format. White shows the layer, black hides it."""
    return new_image(w, h, "#ffffff" if reveal else "#000000")


class Layer:
    def __init__(self, name, image, visible=True, opacity=1.0, blend="normal", locked=False,
                 mask=None, mask_enabled=True, edit_mask=False, text=None, effects=None, adjust=None,
                 is_group=False, parent=None, uid=None, collapsed=False, clip=False, fill=None, smart=None):
        self.uid = uid if uid is not None else next(_uids)   # stays the same through undo, so groups can point at it
        self.parent = parent              # uid of the group this layer is in, or None at the top level
        self.is_group = is_group          # a group: its layers are the ones directly below it whose parent it is
        self.collapsed = collapsed        # a group's layers are folded away in the Layers panel
        self.clip = clip                  # clipping mask: shown only where its base (the layer below) has pixels
        self.name = name
        self.image = image
        self.visible = visible
        self.opacity = opacity
        self.blend = blend
        self.locked = locked   # lock transparent pixels (paint only where there is already paint)
        self.mask = mask                  # QImage (see new_mask) or None
        self.mask_enabled = mask_enabled  # Shift+click on the mask thumbnail turns it off without deleting it
        self.edit_mask = edit_mask        # painting / filters go to the mask instead of the pixels
        self.text = text                  # editable text settings (see text.py) or None for a pixel layer
        self.effects = effects            # layer style (see fx.py) or None
        self.adjust = adjust              # an adjustment layer's {"kind", "params"} (see adjustments.py) or None
        self.fill = fill                  # a fill layer's {"kind", "params"} (see fills.py) or None; its pixels
                                          # are drawn from it
        self.smart = smart                # a smart object (see smart.py) or None; its pixels are drawn from it
        self._fx_cache = None             # (key, styled image of the whole canvas)
        self._adj_cache = None            # an adjustment layer's (key, image so far, with it applied)

    def copy(self):
        # QImage copies share data until one side is painted on, so snapshots are cheap
        l = Layer(self.name, QImage(self.image), self.visible, self.opacity, self.blend, self.locked,
                     QImage(self.mask) if self.mask is not None else None, self.mask_enabled, self.edit_mask,
                     textlib.copy_info(self.text), fxlib.copy_effects(self.effects),
                     adjlib.copy_adjust(self.adjust), self.is_group, self.parent, self.uid, self.collapsed,
                     self.clip, filllib.copy_fill(self.fill), smartlib.copy_smart(self.smart))
        l._fx_cache = self._fx_cache      # still valid while the pixels, mask and style match its key
        l._adj_cache = self._adj_cache
        return l

    @property
    def editing_mask(self):
        # an adjustment or fill layer's pixels come from its settings: painting on it always changes its mask
        return (self.edit_mask or self.adjust is not None or self.fill is not None) and self.mask is not None

    @property
    def is_adjustment(self):
        return self.adjust is not None

    @property
    def is_fill(self):
        return self.fill is not None

    @property
    def is_smart(self):
        return self.smart is not None

    def state_key(self):
        """Everything about the layer that changes how the image looks."""
        m = self.mask
        return (self.uid, self.parent, self.is_group, self.clip, self.image.cacheKey(),
                m.cacheKey() if m is not None else None,
                self.mask_enabled, self.visible, self.opacity, self.blend,
                fxlib.to_json(self.effects) if self.effects else None,
                adjlib.to_json(self.adjust) if self.adjust else None,
                filllib.to_json(self.fill) if self.fill else None)

    def active_mask(self):
        return self.mask if self.mask is not None and self.mask_enabled else None

    def masked_image(self):
        """The layer's pixels with its mask applied."""
        m = self.active_mask()
        return self.image if m is None else apply_mask(self.image, m)

    @property
    def has_effects(self):
        return fxlib.active(self.effects) and self.adjust is None and not self.is_group

    def styled_image(self, img=None, mask=None, rect=None):
        """The layer as it's drawn: its pixels, masked, with its effects. With `img` / `mask` (a live
        preview) only `rect` is worked out; otherwise the whole canvas, cached until something changes.
        Returns (image, the rect of the canvas it covers)."""
        full = img is None
        img = self.image if full else img
        mask = self.active_mask() if full else mask
        size = QRect(0, 0, img.width(), img.height())
        if not self.has_effects:
            return (img if mask is None else apply_mask(img, mask)), size
        if not full:
            return render_effects(img, mask, self.effects, rect.intersected(size)), rect.intersected(size)
        key = (img.cacheKey(), mask.cacheKey() if mask is not None else None, fxlib.to_json(self.effects))
        if self._fx_cache is None or self._fx_cache[0] != key:
            self._fx_cache = (key, render_effects(img, mask, self.effects, size))
        return self._fx_cache[1], size


def new_group(name="Group"):
    """A layer group. It has no pixels of its own (a 1 x 1 placeholder image)."""
    return Layer(name, new_image(1, 1), blend=PASS, is_group=True)


class Document(QObject):
    changed = Signal(QRect)          # pixels changed (null rect = everything)
    notice = Signal(str)             # something worth a status-bar note (a text layer became pixels)
    layers_changed = Signal()        # layer list / properties / active layer
    selection_changed = Signal()
    history_changed = Signal()
    size_changed = Signal()
    dirty_changed = Signal(bool)
    guides_changed = Signal()
    paths_changed = Signal()         # vector paths (Pen tool) or which one is active

    def __init__(self, width, height, background="#ffffff"):
        super().__init__()
        self.width, self.height = width, height
        bg = Layer("Background", new_image(width, height, background))
        self.layers = [bg]
        self.active = 0
        self.selection = None          # QPainterPath in document pixels, or None
        self.guides = []               # [("h", y) | ("v", x)]: horizontal / vertical guide lines, in pixels
        self.paths = []                # vector paths (see paths.py)
        self.active_path = None        # index into paths of the one shown and edited, or None
        self._mask_cache = None
        self.path = None               # file it was opened from / saved to
        self.export_path = None
        self.undo_stack = []           # [(label, state)]
        self.redo_stack = []
        self.base_label = "Open" if background is None else "New"
        self.name_hint = None          # shown instead of "Untitled" when there's no path (a recovered image)
        self.smart_parent = None       # (document, layer uid) when this is a smart object's contents (Edit Contents)
        self._dirty = False
        self.save_point = 0

    # ------------------------------------------------------------ basics
    @property
    def rect(self):
        return QRect(0, 0, self.width, self.height)

    @property
    def layer(self):
        return self.layers[self.active]

    @property
    def target(self):
        """What painting, fills, filters and adjustments change: the active layer's mask while it's
        being edited, otherwise its pixels."""
        l = self.layer
        return l.mask if l.editing_mask else l.image

    @property
    def editing_mask(self):
        return self.layer.editing_mask

    @property
    def target_locked(self):
        return self.layer.locked and not self.layer.editing_mask

    # ------------------------------------------------------------ groups: structure
    # The list stays flat (bottom layer first). A group sits above its layers, which are the items
    # directly below it whose `parent` (or an ancestor's) is the group, so each group is one contiguous block.
    def has_groups(self):
        return any(l.is_group for l in self.layers)

    def _by_uid(self):
        return {l.uid: l for l in self.layers}

    def index_of(self, uid):
        for i, l in enumerate(self.layers):
            if l.uid == uid:
                return i
        return None

    def ancestors(self, i):
        """The groups layer i is in, innermost first."""
        by, out, l = self._by_uid(), [], self.layers[i]
        while l.parent is not None and l.parent in by:
            l = by[l.parent]
            out.append(l)
        return out

    def depth(self, i):
        return len(self.ancestors(i))

    def is_inside(self, j, group_uid):
        return any(g.uid == group_uid for g in self.ancestors(j))

    def block_start(self, i):
        """Index of the lowest item in item i's block (i itself, or a group's lowest layer)."""
        l = self.layers[i]
        s = i
        if l.is_group:
            while s > 0 and self.is_inside(s - 1, l.uid):
                s -= 1
        return s

    def layer_bounds(self, i=None):
        """The box round what layer i (default: the active one) shows: its pixels (or, for a group, its
        layers' pixels), ignoring masks. None if it's empty or has no pixels of its own (an adjustment layer)."""
        from .imageops import bbox, to_array
        i = self.active if i is None else i
        l = self.layers[i]
        if l.is_group:
            total = None
            for j in range(self.block_start(i), i):
                r = None if self.layers[j].is_group else self.layer_bounds(j)
                if r is not None:
                    total = r if total is None else total.united(r)
            return total
        if l.adjust is not None:
            return None
        b = bbox(to_array(l.image)[..., 3] > 0)
        return QRect(*b) if b else None

    def children(self, i):
        """Indices of a group's own layers (not deeper ones), bottom first."""
        uid = self.layers[i].uid
        return [j for j in range(self.block_start(i), i) if self.layers[j].parent == uid]

    def shown(self, i):
        """Whether layer i is visible, and every group it's in too."""
        return self.layers[i].visible and all(g.visible for g in self.ancestors(i))

    @property
    def dirty(self):
        return self._dirty

    def set_dirty(self, on):
        if on != self._dirty:
            self._dirty = on
            self.dirty_changed.emit(on)

    def title(self):
        import os
        return os.path.basename(self.path) if self.path else (self.name_hint or "Untitled")

    # ------------------------------------------------------------ history
    def _state(self):
        return {"w": self.width, "h": self.height, "layers": [l.copy() for l in self.layers],
                "active": self.active, "sel": QPainterPath(self.selection) if self.selection is not None else None,
                "guides": list(self.guides), "paths": pathlib.copy_paths(self.paths), "active_path": self.active_path,
                "soft": self._mask_cache if getattr(self, "_soft_selection", False) else None}

    @staticmethod
    def _changed_area(old, new):
        """The part of the image that looks different going from layers `old` to `new`: the area whose
        pixels differ when that's all that changed (a brush stroke, a filter on a selection), or a null
        QRect (everything) when anything else did (layers added, hidden, restyled...)."""
        from .imageops import diff_rect
        if len(old) != len(new):
            return QRect()
        area = QRect()
        for a, b in zip(old, new):
            ka, kb = a.state_key(), b.state_key()
            if ka[:4] + ka[6:] != kb[:4] + kb[6:]:
                return QRect()
            for x, y in ((a.image, b.image), (a.mask, b.mask)):
                if x is None or y is None:
                    if x is not y:
                        return QRect()
                    continue
                r = diff_rect(x, y)
                if r is not None:
                    area = area.united(QRect(*r))
        return area if not area.isNull() else QRect(0, 0, 1, 1)

    def _restore(self, s):
        resized = (s["w"], s["h"]) != (self.width, self.height)
        old = self.layers
        self.width, self.height = s["w"], s["h"]
        self.layers = [l.copy() for l in s["layers"]]
        self.active = min(s["active"], len(self.layers) - 1)
        self.selection = QPainterPath(s["sel"]) if s["sel"] is not None else None
        self.guides = list(s.get("guides", []))
        self.paths = pathlib.copy_paths(s.get("paths", []))
        ap = s.get("active_path")
        self.active_path = ap if ap is not None and ap < len(self.paths) else None
        self._mask_cache = s.get("soft")
        self._soft_selection = self._mask_cache is not None
        self.guides_changed.emit()
        self.paths_changed.emit()
        if resized:
            self.size_changed.emit()
        self.layers_changed.emit()
        self.selection_changed.emit()
        # with an adjustment layer above, redrawing the whole of a big image takes a good part of a second
        self.changed.emit(QRect() if resized else self._changed_area(old, self.layers))

    SIGNALS = ("changed", "notice", "layers_changed", "selection_changed", "history_changed", "size_changed",
               "dirty_changed", "guides_changed", "paths_changed")

    def dispose(self):
        """The image's tab was closed. Its signals are connected to functions that hold its view (and the view
        holds it): a loop that runs through Qt, so Python's garbage collector can't see it and nothing would ever
        be freed. Cut those connections and drop the undo history, so its memory comes back."""
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)       # "nothing to disconnect"
            for name in self.SIGNALS:
                try:
                    getattr(self, name).disconnect()
                except (RuntimeError, TypeError):
                    pass
        self.undo_stack.clear()
        self.redo_stack.clear()
        self._mask_cache = None

    def history_bytes(self):
        """Memory the undo and redo steps hold that the image itself doesn't (pixels they share with it, or
        with each other, count once or not at all)."""
        live = {k for k, _ in _images(self.layers)}
        held = {}
        for _, s in itertools.chain(self.undo_stack, self.redo_stack):
            for k, n in _images(s["layers"]):
                if k not in live:
                    held[k] = n
        return sum(held.values())

    def checkpoint(self, label):
        """Call *before* changing the document: records the current state as an undo step. The oldest steps
        are forgotten past HISTORY_LIMIT steps, or when the history holds more than HISTORY_BYTES."""
        self.undo_stack.append((label, self._state()))
        self.redo_stack.clear()
        while len(self.undo_stack) > HISTORY_LIMIT or (len(self.undo_stack) > 1 and
                                                       self.history_bytes() > HISTORY_BYTES):
            self.undo_stack.pop(0)
            self.save_point -= 1
        self.set_dirty(True)
        self.history_changed.emit()

    def can_undo(self):
        return bool(self.undo_stack)

    def can_redo(self):
        return bool(self.redo_stack)

    def undo(self):
        if not self.undo_stack:
            return
        label, state = self.undo_stack.pop()
        self.redo_stack.append((label, self._state()))
        self._restore(state)
        self._after_history()

    def redo(self):
        if not self.redo_stack:
            return
        label, state = self.redo_stack.pop()
        self.undo_stack.append((label, self._state()))
        self._restore(state)
        self._after_history()

    def _after_history(self):
        self.set_dirty(len(self.undo_stack) != self.save_point)
        self.history_changed.emit()

    def history_labels(self):
        """Labels for the History panel and the index of the current step."""
        labels = [self.base_label] + [l for l, _ in self.undo_stack] + [l for l, _ in reversed(self.redo_stack)]
        return labels, len(self.undo_stack)

    def jump_to(self, index):
        while len(self.undo_stack) > index and self.undo_stack:
            self.undo()
        while len(self.undo_stack) < index and self.redo_stack:
            self.redo()

    def mark_saved(self):
        self.save_point = len(self.undo_stack)
        self.set_dirty(False)

    # ------------------------------------------------------------ rendering
    def composite(self, rect=None, override=None, target=None, skip_hidden=True):
        """Blend visible layers into an image. `override` = {layer index: QImage} for live previews.
        With `target`, only `rect` of target is redrawn."""
        rect = (rect or self.rect).intersected(self.rect)
        # effects reach past the layer's pixels, so a change shows that far away too
        grow = max((fxlib.reach(l.effects) for l in self.layers if l.visible or not skip_hidden), default=0)
        if grow:
            rect = rect.adjusted(-grow, -grow, grow, grow).intersected(self.rect)
        if target is None:
            target = new_image(self.width, self.height)
        p = QPainter(target)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(rect, Qt.transparent)
        # an adjustment layer keeps its result for as long as it and everything below it stay the same,
        # so the layers up to the highest such layer needn't be worked out again
        keys = self._adjust_keys(skip_hidden) if any(l.adjust is not None for l in self.layers) else {}
        first_ov = min(override) if override else len(self.layers)
        start = 0
        for i in sorted(keys, reverse=True):
            c = self.layers[i]._adj_cache
            if i < first_ov and c is not None and c[0] == keys[i]:
                p.drawImage(rect.topLeft(), c[1], rect)
                start = i + 1
                break
        p.end()
        top = [i for i in range(start, len(self.layers)) if self.layers[i].parent is None
               or self.layers[i].parent not in self._by_uid()]
        ctx = {"rect": rect, "override": override, "skip_hidden": skip_hidden, "keys": keys, "first_ov": first_ov}
        self._draw_items(top, target, ctx)
        return target

    def _draw_items(self, indices, target, ctx):
        """Draw layers (and groups) `indices` (siblings, bottom first) onto `target`. A layer with clipped
        layers above it is drawn together with them first: they show only where it has pixels."""
        k = 0
        while k < len(indices):
            i = indices[k]
            l = self.layers[i]
            run = []
            if not l.clip and l.adjust is None:          # a base: collect the clipped layers right above it
                m = k + 1
                while m < len(indices) and self.layers[indices[m]].clip:
                    run.append(indices[m])
                    m += 1
            k += 1 + len(run)
            if ctx["skip_hidden"] and not l.visible:
                continue                                 # hiding the base hides what's clipped to it
            if ctx["skip_hidden"]:
                run = [j for j in run if self.layers[j].visible]
            if not run:
                self._draw_one(i, target, ctx)
                continue
            inner = dict(ctx, keys={})
            buf = new_image(self.width, self.height)
            shape = self._draw_one(i, buf, inner, base=True)
            for j in run:
                self._draw_one(j, buf, inner, shape=shape)
            p = QPainter(target)
            p.setCompositionMode(BLEND_QT.get(l.blend, QPainter.CompositionMode_SourceOver))
            p.setOpacity(l.opacity)
            p.drawImage(ctx["rect"].topLeft(), buf, ctx["rect"])
            p.end()

    def _layer_inputs(self, i, ctx):
        """(pixels, mask, preview override) for layer i, with any live preview in place."""
        l = self.layers[i]
        img, mask = l.image, l.active_mask()
        override = ctx["override"]
        ov = override.get(i) if override else None
        if isinstance(ov, tuple):           # (pixels, mask) previewed together, e.g. moving a masked layer
            img, mask = ov[0], (ov[1] if l.mask_enabled else None)
        elif ov is not None:                # the preview replaces whatever is being edited
            if l.editing_mask:
                mask = ov if l.mask_enabled else None
            else:
                img = ov
        return img, mask, ov

    def _draw_one(self, i, target, ctx, shape=None, base=False):
        """Draw item i onto `target`. `shape` (a rect-sized image): clip it to that image's alpha. `base`:
        draw it at full strength (its opacity and blend mode are applied to its clipping group later) and
        return the shape its clipped layers are limited to."""
        rect = ctx["rect"]
        l = self.layers[i]
        if l.is_group:
            kids = self.children(i)
            if shape is None and not base and l.blend == PASS and l.opacity >= 1:
                self._draw_items(kids, target, ctx)        # pass through: as if the layers weren't grouped
                return None
            buf = new_image(self.width, self.height)        # isolated: the group is made on its own first
            self._draw_items(kids, buf, dict(ctx, keys={}))
            piece = buf.copy(rect)
            outline = piece
        else:
            img, mask, ov = self._layer_inputs(i, ctx)
            if img is None:
                return None
            if l.adjust is not None:
                self._apply_adjustment(l, mask, rect, target)
                keys = ctx["keys"]
                if i in keys and i < ctx["first_ov"] and rect == self.rect:
                    l._adj_cache = (keys[i], target.copy())
                return None
            if shape is None and not base:
                p = QPainter(target)
                p.setCompositionMode(BLEND_QT.get(l.blend, QPainter.CompositionMode_SourceOver))
                p.setOpacity(l.opacity)
                if l.has_effects:
                    if ov is None:
                        styled, at = l.styled_image()
                        p.drawImage(rect.topLeft(), styled, rect)
                    else:
                        styled, at = l.styled_image(img, mask, rect)
                        p.drawImage(at.topLeft(), styled)
                elif mask is not None:
                    p.drawImage(rect.topLeft(), apply_mask(img.copy(rect), mask.copy(rect)))
                else:
                    p.drawImage(rect.topLeft(), img, rect)
                p.end()
                return None
            plain = apply_mask(img.copy(rect), mask.copy(rect)) if mask is not None else img.copy(rect)
            outline = plain                    # clipped layers follow the base's pixels, not its effects
            if l.has_effects:
                styled, at = l.styled_image() if ov is None else l.styled_image(img, mask, rect)
                piece = new_image(rect.width(), rect.height())
                q = QPainter(piece)
                q.drawImage(at.topLeft() - rect.topLeft(), styled)
                q.end()
            else:
                piece = plain
        if shape is not None:
            piece = QImage(piece)
            q = QPainter(piece)
            q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            q.drawImage(0, 0, shape)
            q.end()
        p = QPainter(target)
        if not base:
            p.setCompositionMode(BLEND_QT.get(PASS_AS.get(l.blend, l.blend), QPainter.CompositionMode_SourceOver))
            p.setOpacity(l.opacity)
        p.drawImage(rect.topLeft(), piece)
        p.end()
        return outline if base else None

    def _adjust_keys(self, skip_hidden=True):
        """{index of an adjustment layer: a key that changes whenever it or anything below it changes}."""
        keys, below = {}, [skip_hidden, self.width, self.height]
        for i, l in enumerate(self.layers):
            below.append(l.state_key())
            # only top-level ones: inside a group, "what's below" depends on how the group is drawn
            if l.adjust is not None and l.parent is None and not l.clip and (l.visible or not skip_hidden):
                keys[i] = tuple(below)
        return keys

    @staticmethod
    def _apply_adjustment(l, mask, rect, target):
        """Change `rect` of what's been composited so far (`target`) by an adjustment layer."""
        from .imageops import mask_values, to_array, to_qimage
        if rect.isEmpty() or l.opacity <= 0:
            return
        below = to_array(target.copy(rect))
        if not below[..., 3].any():
            return
        out = adjust_pixels(l.adjust, below, l.blend)
        w = np.float32(l.opacity)
        if mask is not None:
            w = mask_values(mask.copy(rect)).astype(np.float32)[..., None] * (l.opacity / 255.0)
        if mask is not None or l.opacity < 1:
            out = (below.astype(np.float32) + (out.astype(np.float32) - below) * w + 0.5).astype(np.uint8)
        out[..., 3] = below[..., 3]
        q = QPainter(target)
        q.setCompositionMode(QPainter.CompositionMode_Source)
        q.drawImage(rect.topLeft(), to_qimage(out))
        q.end()

    def composite_below(self, index):
        """The image made by the layers under layer `index` (what an adjustment layer there changes)."""
        saved = self.layers
        try:
            self.layers = saved[:index]
            return self.composite()
        finally:
            self.layers = saved

    def composite_group(self, i):
        """A group's layers made into one image on their own (without the group's opacity or blend)."""
        out = new_image(self.width, self.height)
        ctx = {"rect": self.rect, "override": None, "skip_hidden": True, "keys": {}, "first_ov": len(self.layers)}
        self._draw_items(self.children(i), out, ctx)
        return out

    def flattened(self, background=None):
        img = self.composite()
        if background is not None:
            out = new_image(self.width, self.height, background)
            p = QPainter(out)
            p.drawImage(0, 0, img)
            p.end()
            return out
        return img

    # ------------------------------------------------------------ layers
    def _unique_name(self, base):
        names = {l.name for l in self.layers}
        n = 1
        while f"{base} {n}" in names:
            n += 1
        return f"{base} {n}"

    # The current layer. Choosing one (or any command that picks a layer, such as New Layer or undo)
    # also selects it; deselect_layers() leaves it remembered but not selected, so nothing edits it.
    @property
    def active(self):
        return self._active

    @active.setter
    def active(self, i):
        self._active = i
        self.layer_selected = True

    def set_active(self, i):
        i = max(0, min(i, len(self.layers) - 1))
        if i != self.active or not self.layer_selected:
            self.active = i
            self.layers_changed.emit()

    def deselect_layers(self):
        """No layer selected (Select > Deselect Layers, or a click on the empty part of the Layers panel):
        painting and layer commands wait until one is chosen, and Properties shows the canvas."""
        if self.layer_selected:
            self.layer_selected = False
            self.layers_changed.emit()

    def is_current(self, i):
        """Whether layer i is the selected layer."""
        return self.layer_selected and i == self.active

    def _insert_point(self):
        """(index, parent) for a new layer: above the active one, in its group; into an open group that's
        selected, at its top."""
        l = self.layer
        if l.is_group and not l.collapsed:
            return self.active, l.uid
        return self.active + 1, l.parent

    def add_layer(self, name=None, image=None, index=None, label="New Layer"):
        self.checkpoint(label)
        layer = Layer(name or self._unique_name("Layer"), image if image is not None else new_image(self.width, self.height))
        if index is None:
            index, layer.parent = self._insert_point()
        self.layers.insert(index, layer)
        self.active = index
        self.layers_changed.emit()
        self.changed.emit(QRect())
        return layer

    def add_adjustment_layer(self, kind, params=None, label=None):
        """A new adjustment layer above the active layer; with a selection, it shows only there."""
        from .imageops import gray_image
        adj = adjlib.new(kind, params)
        layer = self.add_layer(adjlib.title(adj), new_image(self.width, self.height),
                               label=label or f"New {adjlib.title(adj)} Layer")
        sel = self.selection_mask()
        layer.mask = gray_image(sel) if sel is not None else new_mask(self.width, self.height)
        layer.edit_mask = True
        layer.adjust = adj
        if sel is not None:
            self.selection = None
            self._mask_cache = None
            self.selection_changed.emit()
        self.layers_changed.emit()
        self.changed.emit(QRect())
        return layer

    def add_fill_layer(self, fill, label=None):
        """A new fill layer above the active layer; with a selection, it shows only there."""
        from .imageops import gray_image
        fill = filllib.copy_fill(fill)
        title = filllib.title(fill)
        layer = self.add_layer(self._unique_name(title), filllib.render(fill, self.width, self.height),
                               label=label or f"New {title} Layer")
        sel = self.selection_mask()
        layer.mask = gray_image(sel) if sel is not None else new_mask(self.width, self.height)
        layer.edit_mask = True
        layer.fill = fill
        if sel is not None:
            self.selection = None
            self._mask_cache = None
            self.selection_changed.emit()
        self.layers_changed.emit()
        self.changed.emit(QRect())
        return layer

    def set_fill(self, fill, index=None, label=None, record=True):
        """Change a fill layer's fill (its kind may change too); its pixels are redrawn. Without `record`, no
        undo step (a live preview)."""
        index = self.active if index is None else index
        l = self.layers[index]
        if l.fill is None or l.fill == fill:
            return
        if record:
            self.checkpoint(label or f"Edit {filllib.title(fill)}")
        l.fill = filllib.copy_fill(fill)
        l.image = filllib.render(l.fill, self.width, self.height)
        self.layers_changed.emit()
        self.changed.emit(QRect())

    def rasterize_fill(self, index=None):
        """Turn a fill layer into a pixel layer (with the same mask)."""
        index = self.active if index is None else index
        l = self.layers[index]
        if l.fill is None:
            return False
        self.checkpoint("Rasterize Fill Layer")
        l.fill = None
        l.edit_mask = False
        self.layers_changed.emit()
        return True

    # ------------------------------------------------------------ smart objects
    def can_convert_to_smart(self, index=None):
        l = self.layers[self.active if index is None else index]
        return not (l.is_group or l.adjust is not None or l.fill is not None or l.smart is not None)

    def convert_to_smart(self, index=None):
        """Layer > Smart Objects > Convert to Smart Object: the layer keeps its pixels as they are now, so
        transforms, warps and filters can be redone from them without loss. False if it can't be."""
        index = self.active if index is None else index
        l = self.layers[index]
        if not self.can_convert_to_smart(index):
            return False
        b = self.layer_bounds(index)
        if b is None:
            return False                         # nothing to keep
        self.checkpoint("Convert to Smart Object")
        l.smart = smartlib.new(l.image.copy(b), QTransform.fromTranslate(b.x(), b.y()))
        l.text = None
        l.image = smartlib.render(l.smart, self.width, self.height)
        self.layers_changed.emit()
        self.changed.emit(QRect())
        return True

    def place_smart(self, img, name, label="Place Embedded"):
        """File > Place Embedded: `img` as a new smart object above the active layer, as one undo step.
        It's centred on the selection (or the image) and, if it's bigger than the image, scaled down to fit
        inside it, keeping its shape; the original pixels are kept whole, so scaling it back up loses nothing."""
        img = img.convertToFormat(LAYER_FORMAT)
        w, h = img.width(), img.height()
        if w < 1 or h < 1:
            return None
        k = min(1.0, self.width / w, self.height / h)
        c = QRectF(self.selection_bounds()).center() if self.has_selection() else QRectF(self.rect).center()
        placement = QTransform.fromTranslate(-w / 2, -h / 2) * QTransform.fromScale(k, k) * \
            QTransform.fromTranslate(c.x(), c.y())
        if k == 1.0:          # unscaled: keep it on whole pixels so it stays sharp
            placement = QTransform.fromTranslate(round(c.x() - w / 2), round(c.y() - h / 2))
        smart = smartlib.new(img, placement)
        layer = self.add_layer(name, smartlib.render(smart, self.width, self.height), label=label)
        layer.smart = smart
        self.layers_changed.emit()
        self.changed.emit(QRect())
        return layer

    def rasterize_smart(self, index=None):
        """Turn a smart object into an ordinary pixel layer that looks the same."""
        index = self.active if index is None else index
        l = self.layers[index]
        if l.smart is None:
            return False
        self.checkpoint("Rasterize Smart Object")
        l.smart = None
        self.layers_changed.emit()
        return True

    def set_smart_source(self, img, index=None, label="Edit Contents"):
        """Give a smart object new original pixels (from Edit Contents). Its transforms, warps and filters
        are redone on them; they're measured from the contents' top-left corner, so content added there or
        a different size shifts or grows it the same way."""
        index = self.active if index is None else index
        l = self.layers[index]
        if l.smart is None:
            return False
        self.checkpoint(label)
        l.smart = dict(smartlib.copy_smart(l.smart), source=img.convertToFormat(LAYER_FORMAT))
        l.image = smartlib.render(l.smart, self.width, self.height)
        self.changed.emit(QRect())
        self.layers_changed.emit()
        return True

    def warp_smart(self, src, ctrl, index=None, mask=None, label="Warp"):
        """Bend a smart object (the box `src` onto control points `ctrl`); it's redrawn from its source.
        `mask`: the layer's mask bent the same way (or None to leave it)."""
        index = self.active if index is None else index
        l = self.layers[index]
        self.checkpoint(label)
        smartlib.add_warp(l.smart, src, ctrl)
        l.image = smartlib.render(l.smart, self.width, self.height)
        if mask is not None:
            l.mask = mask
        self.changed.emit(QRect())
        self.layers_changed.emit()

    def set_smart_filters(self, filters, index=None, label="Smart Filters"):
        """Change a smart object's filters (add, edit, hide, reorder or remove them)."""
        import copy
        index = self.active if index is None else index
        l = self.layers[index]
        if l.smart is None or l.smart["filters"] == filters:
            return
        self.checkpoint(label)
        l.smart["filters"] = copy.deepcopy(filters)
        l.image = smartlib.render(l.smart, self.width, self.height)
        self.changed.emit(QRect())
        self.layers_changed.emit()

    def add_smart_filter(self, kind, params=None, index=None):
        index = self.active if index is None else index
        f = smartlib.new_filter(kind, params)
        self.set_smart_filters(self.layers[index].smart["filters"] + [f], index, smartlib.filter_title(f))

    def set_adjustment(self, params, index=None, label=None):
        """Change an adjustment layer's settings."""
        index = self.active if index is None else index
        l = self.layers[index]
        if l.adjust is None or l.adjust["params"] == params:
            return
        self.checkpoint(label or f"Edit {adjlib.title(l.adjust)}")
        l.adjust = adjlib.new(l.adjust["kind"], params)
        self.layers_changed.emit()
        self.changed.emit(QRect())

    def duplicate_layer(self):
        self.checkpoint("Duplicate Layer")
        i = self.active
        s = self.block_start(i)
        block = [l.copy() for l in self.layers[s:i + 1]]
        new_uid = {l.uid: next(_uids) for l in block}       # a duplicated group gets new ids all through
        for l in block:
            l.uid = new_uid[l.uid]
            l.parent = new_uid.get(l.parent, l.parent)
        block[-1].name = f"{self.layer.name} copy"
        self.layers[i + 1:i + 1] = block
        self.active = i + len(block)
        self.layers_changed.emit()
        self.changed.emit(QRect())

    def delete_layer(self):
        i = self.active
        s = self.block_start(i)
        rest = self.layers[:s] + self.layers[i + 1:]
        if not any(not l.is_group for l in rest):
            return False                         # always keep at least one layer
        self.checkpoint("Delete Group" if self.layers[i].is_group else "Delete Layer")
        if not self.layers[i].clip:
            for j in range(i + 1, len(self.layers)):
                if self.layers[j].parent == self.layers[i].parent:
                    if not self.layers[j].clip:
                        break
                    self.layers[j].clip = False
        self.layers = rest
        self.active = max(0, min(s - 1, len(rest) - 1)) if s > 0 else 0
        self.layers_changed.emit()
        self.changed.emit(QRect())
        return True

    def place(self, src, anchor, where, label="Move Layer"):
        """Move item `src` (a group with all its layers) next to item `anchor`: "above" or "below" it in the
        same group as it, or "into" it (a group) at the top. Returns False if that's not possible."""
        if src == anchor and where != "into" or src < 0 or anchor < 0:
            return False
        moving = self.layers[src]
        target = self.layers[anchor]
        if where == "into" and not target.is_group:
            return False
        if anchor == src and where == "into":
            return False
        if moving.is_group and (anchor == src or self.is_inside(anchor, moving.uid)):
            return False                         # not into itself
        s = self.block_start(src)
        block = self.layers[s:src + 1]
        rest = self.layers[:s] + self.layers[src + 1:]
        a = next(k for k, l in enumerate(rest) if l is target)
        if where == "above":
            at, parent = a + 1, target.parent
        elif where == "into":
            at, parent = a, target.uid
        else:
            saved = self.layers
            self.layers = rest
            at = self.block_start(a)
            self.layers = saved
            parent = target.parent
        new = rest[:at] + block + rest[at:]
        if [l.uid for l in new] == [l.uid for l in self.layers] and moving.parent == parent:
            return False
        self.checkpoint(label)
        moving.parent = parent
        self.layers = new
        self.active = at + len(block) - 1
        self.layers_changed.emit()
        self.changed.emit(QRect())
        return True

    def raise_layer(self):
        """Move the active layer (or group) up past the next layer or group, or out of the top of its group."""
        i = self.active
        if i + 1 >= len(self.layers):
            return False
        above = self.layers[i + 1]
        if above.uid == self.layer.parent:               # the top of its group: step out above it
            return self.place(i, i + 1, "above")
        # i + 1 is the bottom of the next block up (a layer, or the lowest layer of a group)
        j = i + 1
        while self.layers[j].parent != self.layer.parent:
            j = self.index_of(self.layers[j].parent)
        return self.place(i, j, "above")

    def lower_layer(self):
        """Move the active layer (or group) down past the next layer or group, or out of the bottom of its group."""
        i = self.active
        s = self.block_start(i)
        if s == 0:
            if self.layer.parent is not None:            # the bottom of a group at the bottom of the image
                return self.place(i, self.index_of(self.layer.parent), "below")
            return False
        # the item just below is the top of the next layer or group down, or (at the bottom of a group)
        # outside the group: then step out below the group
        below = s - 1
        if self.layers[below].parent == self.layer.parent:
            return self.place(i, below, "below")
        return self.place(i, self.index_of(self.layer.parent), "below")

    def move_layer(self, src, dst):
        dst = max(0, min(dst, len(self.layers) - 1))
        if src == dst:
            return
        if self.has_groups():
            if src == self.active and dst == src + 1:
                self.raise_layer()
            elif src == self.active and dst == src - 1:
                self.lower_layer()
            else:
                self.place(src, dst, "above" if dst > src else "below")
            return
        self.checkpoint("Move Layer")
        l = self.layers.pop(src)
        self.layers.insert(dst, l)
        self.active = dst
        self.layers_changed.emit()
        self.changed.emit(QRect())

    def set_layer_props(self, i, label, **props):
        l = self.layers[i]
        if all(getattr(l, k) == v for k, v in props.items()):
            return
        # repeated tweaks of the same property (dragging the opacity slider) share one undo step
        if not (self.undo_stack and self.undo_stack[-1][0] == label and not self.redo_stack
                and getattr(self, "_last_prop", None) == (i, label)):
            self.checkpoint(label)
        self._last_prop = (i, label)
        for k, v in props.items():
            setattr(l, k, v)
        self.layers_changed.emit()
        self.changed.emit(QRect())

    def set_effects(self, effects, index=None, label="Layer Style"):
        """Give a layer a new style (None removes it)."""
        index = self.active if index is None else index
        l = self.layers[index]
        effects = fxlib.copy_effects(effects) if fxlib.active(effects) else None
        if effects == l.effects:
            return
        self.checkpoint(label)
        l.effects = effects
        self.layers_changed.emit()
        self.changed.emit(QRect())

    def end_prop_edit(self):
        self._last_prop = None

    def can_merge_down(self):
        l = self.layer
        if l.is_group:
            return True                          # merging a group makes it one layer
        if self.active == 0:
            return False
        below = self.layers[self.active - 1]
        return below.adjust is None and not below.is_group and below.parent == l.parent

    def merge_down(self):
        if not self.can_merge_down():
            return False
        if self.layer.is_group:
            return self.merge_group()
        self.checkpoint("Merge Down")
        top, below = self.layers[self.active], self.layers[self.active - 1]
        img = QImage(below.image)
        if below.fill is not None:
            below.fill = None                    # what's merged into it is pixels, so the fill can't be redrawn
            below.edit_mask = False
        below.smart = None
        if top.adjust is not None:
            # the adjustment is applied to the layer below (only), as it showed through its mask
            if top.visible:
                img = below.image.convertToFormat(LAYER_FORMAT).copy()
                Document._apply_adjustment(top, top.active_mask(), self.rect, img)
            below.image = img
            below.text = None
            del self.layers[self.active]
            self.active -= 1
            self.layers_changed.emit()
            self.changed.emit(QRect())
            return True
        p = QPainter(img)
        if top.visible:
            piece = top.styled_image()[0]
            if top.clip and not below.clip:
                piece = QImage(piece)                # clipped to the layer it merges into
                q = QPainter(piece)
                q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
                q.drawImage(0, 0, below.masked_image())
                q.end()
            p.setCompositionMode(BLEND_QT.get(top.blend))
            p.setOpacity(top.opacity)
            p.drawImage(0, 0, piece)
        p.end()
        below.image = img
        below.text = None
        del self.layers[self.active]
        self.active -= 1
        self.layers_changed.emit()
        self.changed.emit(QRect())
        return True

    def merge_group(self, index=None):
        """Turn a group into one layer that looks the same (its opacity and blend mode carry over)."""
        i = self.active if index is None else index
        g = self.layers[i]
        if not g.is_group:
            return False
        self.checkpoint("Merge Group")
        img = self.composite_group(i)
        s = self.block_start(i)
        merged = Layer(g.name, img, g.visible, g.opacity, "normal" if g.blend == PASS else g.blend, parent=g.parent)
        self.layers[s:i + 1] = [merged]
        self.active = s
        self.layers_changed.emit()
        self.changed.emit(QRect())
        return True

    def merge_visible(self):
        self.checkpoint("Merge Visible")
        img = self.composite()
        # hidden layers stay (in their groups when those stay too); everything shown becomes one layer
        keep = [l for i, l in enumerate(self.layers) if not self.shown(i)]
        uids = {l.uid for l in keep}
        for l in keep:
            while l.parent is not None and l.parent not in uids:
                l.parent = self._by_uid()[l.parent].parent if l.parent in self._by_uid() else None
        merged = Layer("Merged", img)
        self.layers = keep + [merged]
        self.active = len(self.layers) - 1
        self.layers_changed.emit()
        self.changed.emit(QRect())

    def flatten(self):
        self.checkpoint("Flatten Image")
        self.layers = [Layer("Background", self.flattened("#ffffff"))]
        self.active = 0
        self.layers_changed.emit()
        self.changed.emit(QRect())

    def set_layer_image(self, img, rect=None, index=None):
        """Replace what's being edited on a layer: its mask while that's being edited, otherwise its
        pixels (call checkpoint first)."""
        index = self.active if index is None else index
        l = self.layers[index]
        if l.is_group:
            return                               # a group has no pixels of its own
        if l.editing_mask:
            l.mask = to_mask(img)
        else:
            l.image = img
            self._drop_text(l)
        self.changed.emit(rect or QRect())
        self.layers_changed.emit()

    # ------------------------------------------------------------ text layers
    def _drop_text(self, l):
        if l.smart is not None:
            l.smart = None
            self.notice.emit(f"“{l.name}” is now a pixel layer, so it's no longer a smart object "
                             "(undo to get the smart object back).")
        if l.text is not None:
            l.text = None
            self.notice.emit(f"“{l.name}” is now a pixel layer, so its text can't be edited any more "
                             "(undo to get the text back).")

    def add_text_layer(self, info, name=None):
        img = textlib.render_layer(info, self.width, self.height)
        layer = self.add_layer(name or f"Text: {textlib.summary(info)}", img, label="Text")
        layer.text = textlib.copy_info(info)
        return layer

    def set_text(self, info, index=None, label="Edit Text", merge=False):
        """Change a text layer's text or style; its pixels are redrawn. With `merge`, repeated changes to
        the same layer (stepping through font sizes) share one undo step."""
        index = self.active if index is None else index
        l = self.layers[index]
        if not (merge and self.undo_stack and self.undo_stack[-1][0] == label and not self.redo_stack
                and getattr(self, "_last_prop", None) == (index, label)):
            self.checkpoint(label)
        self._last_prop = (index, label) if merge else None
        if l.name.startswith("Text: ") and l.text is not None and l.name == f"Text: {textlib.summary(l.text)}":
            l.name = f"Text: {textlib.summary(info)}"    # keep an automatic name in step with the text
        l.text = textlib.copy_info(info)
        l.image = textlib.render_layer(l.text, self.width, self.height)
        self.changed.emit(QRect())
        self.layers_changed.emit()

    def rasterize_text(self, index=None):
        index = self.active if index is None else index
        l = self.layers[index]
        if l.text is None:
            return
        self.checkpoint("Rasterize Text")
        l.text = None
        self.layers_changed.emit()

    def _retext(self, l, transform):
        """Move a text layer's text by `transform` and redraw it."""
        l.text["matrix"] = l.text["matrix"] * transform
        l.image = textlib.render_layer(l.text, self.width, self.height)

    # ------------------------------------------------------------ layer masks
    def add_mask(self, from_selection=True, reveal=True):
        """Add a mask to the active layer. With a selection (and from_selection), the selection is
        shown and the rest hidden (or the reverse when reveal is False)."""
        l = self.layer
        if l.mask is not None:
            return False
        self.checkpoint("Add Layer Mask")
        sel = self.selection_mask() if from_selection else None
        if sel is not None:
            from .imageops import gray_image
            l.mask = gray_image(sel if reveal else 255 - sel)
            self.selection = None
            self._mask_cache = None
            self.selection_changed.emit()
        else:
            l.mask = new_mask(self.width, self.height, reveal)
        l.mask_enabled = True
        l.edit_mask = True
        self.layers_changed.emit()
        self.changed.emit(QRect())
        return True

    def delete_mask(self, apply=False):
        l = self.layer
        if l.mask is None or l.adjust is not None or l.fill is not None:
            return False
        self.checkpoint("Apply Layer Mask" if apply else "Delete Layer Mask")
        if apply and l.mask_enabled:
            l.image = apply_mask(l.image, l.mask)
            self._drop_text(l)
        l.mask = None
        l.edit_mask = False
        l.mask_enabled = True
        self.layers_changed.emit()
        self.changed.emit(QRect())
        return True

    def set_mask_enabled(self, on, index=None):
        index = self.active if index is None else index
        if self.layers[index].mask is not None:
            self.set_layer_props(index, "Enable Layer Mask" if on else "Disable Layer Mask", mask_enabled=on)
            self.end_prop_edit()

    def set_edit_mask(self, on, index=None):
        """Choose whether the layer's mask or its pixels are edited (not an undo step, as in Photoshop)."""
        index = self.active if index is None else index
        l = self.layers[index]
        on = bool(on and l.mask is not None) or l.adjust is not None or l.fill is not None
        if index != self.active or l.edit_mask != on:
            self.active = index
            l.edit_mask = on
            self.layers_changed.emit()

    def selection_from_mask(self):
        l = self.layer
        if l.mask is None:
            return
        from .imageops import mask_values
        m = mask_values(l.mask) >= 128
        self.set_selection(mask_to_path(m) if m.any() else None, "Load Mask as Selection")

    # ------------------------------------------------------------ selection
    def has_selection(self):
        return self.selection is not None

    def set_selection(self, path, label="Select", record=True):
        if path is not None:
            path = path.intersected(_rect_path(self.rect)) if not _rect_path(self.rect).contains(path.boundingRect()) else path
            if path.isEmpty() or path.boundingRect().width() < 0.5 or path.boundingRect().height() < 0.5:
                path = None
        if path is None and self.selection is None:
            return
        if record:
            self.checkpoint(label)
        self.selection = path
        self._mask_cache = None
        self._soft_selection = False
        self.selection_changed.emit()

    def set_soft_selection(self, values, label="Select"):
        """A selection with soft edges: (h, w) uint8, 0 = not selected … 255 = selected. Its outline (shown by
        the marching ants, and used by tools that need one) runs where it's half selected; fills, filters and
        adjustments use the soft values."""
        import numpy as np
        hard = values >= 128
        if not hard.any() and not (values > 0).any():
            self.set_selection(None, label)
            return
        self.checkpoint(label)
        self.selection = mask_to_path(hard) if hard.any() else None
        if self.selection is None:
            self._mask_cache = None
            self._soft_selection = False
        else:
            self._mask_cache = np.ascontiguousarray(values, dtype=np.uint8)
            self._soft_selection = not np.isin(values, (0, 255)).all()
        self.selection_changed.emit()

    def apply_refined(self, alpha, output, pixels=None):
        """Select and Mask's result, as one undo step. alpha: (h, w) uint8; output: 'selection' | 'layer_mask' |
        'new_layer' | 'new_layer_mask'; pixels: (h, w, 4) RGBA for the new layers (the layer's own, or with
        the edge colours cleaned up)."""
        from .imageops import gray_image, to_qimage
        import numpy as np
        if output == "selection":
            self.set_soft_selection(alpha, "Select and Mask")
            return
        l = self.layer
        self.checkpoint("Select and Mask")
        self.selection = None
        self._mask_cache = None
        self._soft_selection = False
        if output == "layer_mask":
            l.mask = gray_image(alpha)
            l.mask_enabled = True
            l.edit_mask = False
        else:
            rgba = np.array(pixels, dtype=np.uint8, copy=True)
            if output == "new_layer":
                rgba[..., 3] = (rgba[..., 3].astype(np.uint16) * alpha // 255).astype(np.uint8)
                mask = None
            else:
                mask = gray_image(alpha)
            new = Layer(f"{l.name} copy", to_qimage(rgba), opacity=l.opacity, blend=l.blend, mask=mask,
                        parent=l.parent)
            i = self.active
            self.layers.insert(i + 1, new)
            l.visible = False               # the original stays, hidden, in case it's needed again
            self.active = i + 1
        self.selection_changed.emit()
        self.layers_changed.emit()
        self.changed.emit(QRect())

    def combine_selection(self, path, mode, label="Select"):
        """mode: 'new' | 'add' | 'subtract' | 'intersect'"""
        cur = self.selection
        if mode == "new" or cur is None:
            if mode in ("subtract", "intersect"):
                return
            new = path
        elif mode == "add":
            new = cur.united(path)
        elif mode == "subtract":
            new = cur.subtracted(path)
        else:
            new = cur.intersected(path)
        self.set_selection(new.simplified() if new is not None else None, label)

    def select_all(self):
        self.set_selection(_rect_path(self.rect), "Select All")

    def deselect(self):
        self.set_selection(None, "Deselect")

    def invert_selection(self):
        full = _rect_path(self.rect)
        self.set_selection(full if self.selection is None else full.subtracted(self.selection), "Inverse")

    def selection_mask(self):
        """(h, w) uint8 mask of the selection (anti-aliased), or None when nothing is selected."""
        if self.selection is None:
            return None
        if self._mask_cache is None:
            self._mask_cache = path_to_mask(self.selection, self.width, self.height)
        return self._mask_cache

    def selection_bounds(self):
        if self.selection is None:
            return self.rect
        return self.selection.boundingRect().toAlignedRect().intersected(self.rect)

    # ------------------------------------------------------------ whole-image transforms
    def _transform_all(self, label, w, h, fn, sel_fn=None, mask_fn=None, matrix=None):
        """`matrix`: the same change as a QTransform, so text layers are redrawn instead of resampled."""
        self.checkpoint(label)
        for l in self.layers:
            if l.is_group:
                continue
            if l.mask is not None:
                l.mask = (mask_fn or fn)(l.mask)
            if l.fill is not None:
                l.image = filllib.render(l.fill, w, h)      # a fill always covers the whole canvas
            elif l.smart is not None and matrix is not None:
                smartlib.add_transform(l.smart, matrix)
                l.image = smartlib.render(l.smart, w, h)
            elif l.text is not None and matrix is not None:
                l.text["matrix"] = l.text["matrix"] * matrix
                l.image = textlib.render_layer(l.text, w, h)
            else:
                l.image = fn(l.image)
                l.text = None
                l.smart = None
        self.width, self.height = w, h
        if self.selection is not None:
            self.selection = sel_fn(self.selection) if sel_fn else None
            self._mask_cache = None
        if matrix is not None and self.guides:
            self.guides = [_map_guide(g, matrix) for g in self.guides]
            self.guides_changed.emit()
        if matrix is not None and self.paths:
            for p in self.paths:
                pathlib.transform(p, matrix)
            self.paths_changed.emit()
        self.size_changed.emit()
        self.layers_changed.emit()
        self.selection_changed.emit()
        self.changed.emit(QRect())

    def resize_image(self, w, h, smooth=True):
        mode = Qt.SmoothTransformation if smooth else Qt.FastTransformation
        sx, sy = w / self.width, h / self.height
        self._transform_all("Image Size", w, h,
                            lambda im: im.scaled(w, h, Qt.IgnoreAspectRatio, mode).convertToFormat(LAYER_FORMAT),
                            lambda p: QTransform.fromScale(sx, sy).map(p), matrix=QTransform.fromScale(sx, sy))

    def resize_canvas(self, w, h, ax=0.5, ay=0.5, fill=None):
        """ax, ay: anchor 0..1 (0.5, 0.5 = centre)."""
        dx, dy = round((w - self.width) * ax), round((h - self.height) * ay)

        def fn(im, mask=False):
            out = new_mask(w, h) if mask else new_image(w, h)   # new canvas area isn't hidden by masks
            p = QPainter(out)
            p.drawImage(dx, dy, im)
            p.end()
            return out
        self._transform_all("Canvas Size", w, h, fn, lambda p: p.translated(dx, dy), lambda im: fn(im, True),
                            matrix=QTransform.fromTranslate(dx, dy))
        if fill is not None and self.layers[0].fill is None and self.layers[0].adjust is None:
            bg = self.layers[0]           # (a fill layer at the bottom already covers the new area)
            bg.text = None
            bg.smart = None
            out = new_image(w, h, fill)
            p = QPainter(out)
            p.drawImage(0, 0, bg.image)
            p.end()
            bg.image = out
            self.changed.emit(QRect())

    def rotate(self, degrees):
        w, h = (self.height, self.width) if degrees % 180 else (self.width, self.height)
        t = QTransform().rotate(degrees)
        ow, oh = self.width, self.height
        # map selection through the same transform as the pixels
        tr = QTransform()
        if degrees == 90:
            tr = QTransform(0, 1, -1, 0, oh, 0)
        elif degrees == 180:
            tr = QTransform(-1, 0, 0, -1, ow, oh)
        elif degrees == 270:
            tr = QTransform(0, -1, 1, 0, 0, ow)
        self._transform_all(f"Rotate {degrees}°", w, h, lambda im: im.transformed(t).convertToFormat(LAYER_FORMAT),
                            lambda p: tr.map(p), matrix=tr)

    def flip(self, horizontal=True):
        w, h = self.width, self.height
        tr = QTransform(-1, 0, 0, 1, w, 0) if horizontal else QTransform(1, 0, 0, -1, 0, h)
        orient = Qt.Horizontal if horizontal else Qt.Vertical
        self._transform_all("Flip Horizontal" if horizontal else "Flip Vertical", w, h,
                            lambda im: im.flipped(orient), lambda p: tr.map(p), matrix=tr)

    def crop(self, rect, label="Crop"):
        rect = QRect(rect).normalized()
        if rect.width() < 1 or rect.height() < 1:
            return

        def fn(im):
            out = new_image(rect.width(), rect.height())
            p = QPainter(out)
            p.drawImage(-rect.x(), -rect.y(), im)
            p.end()
            return out
        self._transform_all(label, rect.width(), rect.height(), fn, lambda p: None,
                            matrix=QTransform.fromTranslate(-rect.x(), -rect.y()))

    # ------------------------------------------------------------ guides
    def add_guide(self, orient, pos, label="New Guide"):
        self.checkpoint(label)
        self.guides.append((orient, float(pos)))
        self.guides_changed.emit()

    def move_guide(self, i, pos):
        o, old = self.guides[i]
        if old == pos:
            return
        self.checkpoint("Move Guide")
        self.guides[i] = (o, float(pos))
        self.guides_changed.emit()

    def delete_guide(self, i):
        self.checkpoint("Delete Guide")
        del self.guides[i]
        self.guides_changed.emit()

    def clear_guides(self):
        if self.guides:
            self.checkpoint("Clear Guides")
            self.guides = []
            self.guides_changed.emit()

    # ------------------------------------------------------------ paths
    @property
    def vpath(self):
        """The active vector path (`path` is the file name), or None."""
        i = self.active_path
        return self.paths[i] if i is not None and 0 <= i < len(self.paths) else None

    def _path_name(self, base="Path"):
        names = {p["name"] for p in self.paths}
        n = 1
        while f"{base} {n}" in names:
            n += 1
        return f"{base} {n}"

    def add_path(self, path=None, label="New Path"):
        """Add a path (an empty one by default), make it the active one; returns its index."""
        self.checkpoint(label)
        self.paths.append(path if path is not None else pathlib.new_path(self._path_name()))
        self.active_path = len(self.paths) - 1
        self.paths_changed.emit()
        return self.active_path

    def set_active_path(self, i):
        """Show and edit path i (None: none). Not an undo step."""
        i = i if i is not None and 0 <= i < len(self.paths) else None
        if i != self.active_path:
            self.active_path = i
            self.paths_changed.emit()

    def path_edit(self, label):
        """Call before changing the active path's points in place; then call paths_changed.emit()."""
        self.checkpoint(label)

    def rename_path(self, i, name):
        name = name.strip()
        if not name or name == self.paths[i]["name"]:
            return
        self.checkpoint("Rename Path")
        self.paths[i]["name"] = name
        self.paths_changed.emit()

    def delete_path(self, i=None):
        i = self.active_path if i is None else i
        if i is None or not 0 <= i < len(self.paths):
            return
        self.checkpoint("Delete Path")
        del self.paths[i]
        if self.active_path is not None:
            if self.active_path == i:
                self.active_path = None
            elif self.active_path > i:
                self.active_path -= 1
        self.paths_changed.emit()

    def duplicate_path(self, i=None):
        i = self.active_path if i is None else i
        if i is None:
            return
        p = pathlib.copy_path(self.paths[i])
        p["name"] = self._path_name(p["name"].rstrip("0123456789 ") + " copy")             if not p["name"].endswith(" copy") else self._path_name(p["name"])
        self.checkpoint("Duplicate Path")
        self.paths.insert(i + 1, p)
        self.active_path = i + 1
        self.paths_changed.emit()

    def path_from_selection(self):
        """A new path tracing the selection's outline; returns its index (None without a selection)."""
        if self.selection is None:
            return None
        p = pathlib.from_qpath(self.selection.simplified(), self._path_name())
        if not p["subs"]:
            return None
        return self.add_path(p, "Make Path from Selection")

    def selection_from_path(self, i=None, mode="new"):
        i = self.active_path if i is None else i
        if i is None or not 0 <= i < len(self.paths) or pathlib.is_empty(self.paths[i]):
            return False
        qp = pathlib.fill_qpath(self.paths[i])
        if qp.boundingRect().width() < 0.5 or qp.boundingRect().height() < 0.5:
            return False
        self.combine_selection(qp.simplified(), mode, "Load Path as Selection")
        return True

    # ------------------------------------------------------------ layer transforms
    def transform_layer(self, transform, label="Transform", smooth=True, whole=False):
        """Apply a QTransform (document coordinates) to the active layer, or to the selected pixels
        (`whole`: the whole layer even when there's a selection). A group: all of its layers (whole)."""
        if self.layer.is_group:
            self._transform_group(transform, label, smooth)
            return
        self.checkpoint(label)
        l = self.layer
        sel = None if whole else self.selection
        carry_mask = l.mask is not None and not l.editing_mask and sel is None
        if l.smart is not None and not l.editing_mask and sel is None:
            smartlib.add_transform(l.smart, transform)
            l.image = smartlib.render(l.smart, self.width, self.height, smooth)
            if carry_mask:
                l.mask = transform_mask(l.mask, transform, smooth)
            self.changed.emit(QRect())
            self.layers_changed.emit()
            return
        if l.text is not None and not l.editing_mask and sel is None:
            self._retext(l, transform)
            if carry_mask:
                l.mask = transform_mask(l.mask, transform, smooth)
            self.changed.emit(QRect())
            self.layers_changed.emit()
            return
        src = self.target
        mask = sel
        out = QImage(src)
        p = QPainter(out)
        if mask is not None:
            # lift the selected pixels, clear them, and draw them transformed
            piece = new_image(self.width, self.height)
            q = QPainter(piece)
            q.setClipPath(mask)
            q.drawImage(0, 0, src)
            q.end()
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.setClipPath(mask)
            p.fillRect(self.rect, Qt.transparent)
            p.setClipping(False)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        else:
            piece = src
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.fillRect(self.rect, Qt.transparent)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        if l.editing_mask and mask is None:
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.fillRect(self.rect, Qt.white)       # mask area the transform uncovers keeps showing the layer
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.SmoothPixmapTransform, smooth)
        p.setTransform(transform)
        p.drawImage(0, 0, piece)
        p.end()
        if l.editing_mask:
            l.mask = to_mask(out)
        else:
            l.image = out
            self._drop_text(l)
        if carry_mask:
            l.mask = transform_mask(l.mask, transform, smooth)
        if mask is not None:
            self.selection = transform.map(mask)
            self._mask_cache = None
            self.selection_changed.emit()
        self.changed.emit(QRect())
        self.layers_changed.emit()

    def resize_layer(self, src, dst, label="Resize Layer"):
        """Scale the active layer's contents from box `src` to box `dst` (QRects). A pixel layer is resampled from
        just that box, so the result fills `dst` exactly instead of spilling a soft pixel over its edges."""
        t = QTransform().translate(dst.x(), dst.y()).scale(dst.width() / src.width(), dst.height() / src.height())             .translate(-src.x(), -src.y())
        l = self.layer
        if l.is_group or l.text is not None or l.editing_mask or l.adjust is not None or l.fill is not None \
                or l.smart is not None:
            self.transform_layer(t, label, True, whole=True)
            return
        self.checkpoint(label)
        piece = l.image.copy(src).scaled(dst.width(), dst.height(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        out = new_image(self.width, self.height)
        p = QPainter(out)
        p.drawImage(dst.topLeft(), piece)
        p.end()
        l.image = out
        if l.mask is not None:
            l.mask = transform_mask(l.mask, t, True)
        self.changed.emit(QRect())
        self.layers_changed.emit()

    def _transform_group(self, transform, label, smooth=True):
        self.checkpoint(label)
        g = self.active
        for j in range(self.block_start(g), g):
            l = self.layers[j]
            if l.is_group:
                continue
            if l.mask is not None:
                l.mask = transform_mask(l.mask, transform, smooth)
            if l.adjust is not None or l.fill is not None:
                continue                         # only its mask moves
            if l.text is not None:
                self._retext(l, transform)
                continue
            if l.smart is not None:
                smartlib.add_transform(l.smart, transform)
                l.image = smartlib.render(l.smart, self.width, self.height, smooth)
                continue
            out = new_image(self.width, self.height)
            p = QPainter(out)
            p.setRenderHint(QPainter.SmoothPixmapTransform, smooth)
            p.setTransform(transform)
            p.drawImage(0, 0, l.image)
            p.end()
            l.image = out
        self.changed.emit(QRect())
        self.layers_changed.emit()

    # ------------------------------------------------------------ groups: commands
    def group_layer(self):
        """Put the active layer (or group) into a new group in its place."""
        i = self.active
        self.checkpoint("Group Layers")
        g = new_group(self._unique_name("Group"))
        g.parent = self.layers[i].parent
        self.layers[i].parent = g.uid
        self.layers[i].clip = False
        self.layers.insert(i + 1, g)
        self.active = i + 1
        self.layers_changed.emit()
        self.changed.emit(QRect())
        return g

    def new_group(self):
        """An empty group above the active layer."""
        self.checkpoint("New Group")
        g = new_group(self._unique_name("Group"))
        index, g.parent = self._insert_point()
        self.layers.insert(index, g)
        self.active = index
        self.layers_changed.emit()
        self.changed.emit(QRect())
        return g

    def ungroup(self, index=None):
        """Take a group's layers out of it and remove the group."""
        i = self.active if index is None else index
        g = self.layers[i]
        if not g.is_group:
            return False
        self.checkpoint("Ungroup Layers")
        for j in self.children(i):
            self.layers[j].parent = g.parent
        del self.layers[i]
        self.active = max(0, i - 1)
        self.layers_changed.emit()
        self.changed.emit(QRect())
        return True

    def clip_base(self, i):
        """The layer (or group) that layer i is clipped to: the nearest unclipped one below it in the same
        group. None if it isn't clipped, or has nothing below it to clip to."""
        l = self.layers[i]
        if not l.clip:
            return None
        # the item right below a layer's block is the top of the next sibling block down (a layer or a
        # group), or something outside its group when it's at the bottom of the group
        j = self.block_start(i) - 1
        while j >= 0 and self.layers[j].parent == l.parent:
            b = self.layers[j]
            if not b.clip:
                return j if b.adjust is None else None
            j = self.block_start(j) - 1
        return None

    def is_clip_base(self, i):
        """Whether some layer is clipped to layer i."""
        l = self.layers[i]
        if l.clip or l.adjust is not None:
            return False
        for j in range(i + 1, len(self.layers)):
            o = self.layers[j]
            if o.parent == l.parent:        # the next sibling up (anything before it is inside it)
                return o.clip
            if o.uid == l.parent:           # reached its own group: it's the top layer in there
                return False
        return False

    def can_clip(self, i=None):
        """Whether layer i can be clipped to the layer below it."""
        i = self.active if i is None else i
        l = self.layers[i]
        if l.clip:
            return True
        saved, l.clip = l.clip, True
        try:
            return self.clip_base(i) is not None
        finally:
            l.clip = saved

    def set_clip(self, on, index=None):
        """Create (on) or release a clipping mask for a layer."""
        i = self.active if index is None else index
        l = self.layers[i]
        if l.clip == on or (on and not self.can_clip(i)):
            return False
        self.checkpoint("Create Clipping Mask" if on else "Release Clipping Mask")
        l.clip = on
        self.layers_changed.emit()
        self.changed.emit(QRect())
        return True

    def set_collapsed(self, i, on):
        """Fold a group's layers away in the Layers panel (not an undo step)."""
        l = self.layers[i]
        if l.is_group and l.collapsed != on:
            l.collapsed = on
            if on and self.is_inside(self.active, l.uid):
                self.active = i
            self.layers_changed.emit()

    def flip_layer(self, horizontal=True):
        b = QRectF(self.selection_bounds())
        c = b.center()
        t = QTransform().translate(c.x(), c.y()).scale(-1 if horizontal else 1, 1 if horizontal else -1) \
            .translate(-c.x(), -c.y())
        self.transform_layer(t, "Flip Layer Horizontal" if horizontal else "Flip Layer Vertical", smooth=False)

    def rotate_layer(self, degrees):
        b = QRectF(self.selection_bounds())
        c = b.center()
        t = QTransform().translate(c.x(), c.y()).rotate(degrees).translate(-c.x(), -c.y())
        self.transform_layer(t, f"Rotate Layer {degrees}°", smooth=degrees % 90 != 0)

    def trim_bounds(self):
        """Bounding rect of non-transparent pixels across all layers."""
        from .imageops import bbox, to_array
        total = None
        for l in self.layers:
            if l.is_group:
                continue
            a = to_array(l.image)[..., 3]
            b = bbox(a > 0)
            if b:
                r = QRect(*b)
                total = r if total is None else total.united(r)
        return total


def _map_guide(g, m):
    """A guide carried through a whole-image change (crop, canvas size, image size, rotate, flip)."""
    o, v = g
    a = m.map(QPointF(v, 0) if o == "v" else QPointF(0, v))
    b = m.map(QPointF(v, 1) if o == "v" else QPointF(1, v))
    if abs(a.x() - b.x()) < 1e-6:
        return ("v", round(a.x(), 4))
    return ("h", round(a.y(), 4))


def _rect_path(rect):
    p = QPainterPath()
    p.addRect(QRectF(rect))
    return p


def path_to_mask(path, w, h):
    img = QImage(w, h, QImage.Format_Alpha8)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.fillPath(path, QColor(0, 0, 0, 255))
    p.end()
    buf = np.frombuffer(img.constBits(), np.uint8, count=img.sizeInBytes())
    return buf.reshape(h, img.bytesPerLine())[:, :w].copy()


def mask_to_path(mask):
    """(h, w) bool -> QPainterPath outlining the True pixels."""
    h, w = mask.shape
    # QBitmap: set (1) bits become the region; in Format_Mono index 1 is black.
    data = np.where(mask, 0, 255).astype(np.uint8)
    data = np.ascontiguousarray(data)
    img = QImage(data.data, w, h, w, QImage.Format_Grayscale8).copy()
    bm = QBitmap.fromImage(img.convertToFormat(QImage.Format_Mono, Qt.ThresholdDither))
    region = QRegion(bm)
    path = QPainterPath()
    path.addRegion(region)
    return path.simplified()


def rect_path(rect):
    return _rect_path(rect)


def to_mask(img):
    """Any image -> an opaque greyscale mask (colours become their brightness; transparency = black)."""
    from .imageops import gray_image, mask_values
    return gray_image(mask_values(img))


def apply_mask(img, mask):
    """A copy of `img` (layer format) with `mask` (same size) multiplied into its alpha."""
    from .imageops import mask_values
    m = np.ascontiguousarray(mask_values(mask))
    h, w = m.shape
    alpha = QImage(m.data, w, h, w, QImage.Format_Alpha8)
    out = img.convertToFormat(LAYER_FORMAT).copy()
    p = QPainter(out)
    p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    p.drawImage(0, 0, alpha)
    p.end()
    return out


def transform_mask(mask, transform, smooth=True):
    out = new_mask(mask.width(), mask.height())
    p = QPainter(out)
    p.setRenderHint(QPainter.SmoothPixmapTransform, smooth)
    p.setTransform(transform)
    p.drawImage(0, 0, mask)
    p.end()
    return out


def render_effects(img, mask, effects, rect):
    """`rect` of a layer (pixels `img`, optional `mask`) drawn with its effects, as a QImage of that size."""
    from .imageops import bbox, to_array, to_qimage
    out = new_image(rect.width(), rect.height())
    if rect.isEmpty():
        return out
    r = fxlib.reach(effects)
    area = rect.adjusted(-r, -r, r, r).intersected(QRect(0, 0, img.width(), img.height()))
    piece = img.copy(area)
    if mask is not None:
        piece = apply_mask(piece, mask.copy(area))
    arr = to_array(piece)
    b = bbox(arr[..., 3] > 0)
    if b is None:
        return out
    # work only on the layer's content and the effects around it
    x0, y0 = max(0, b[0] - r), max(0, b[1] - r)
    x1, y1 = min(arr.shape[1], b[0] + b[2] + r), min(arr.shape[0], b[1] + b[3] + r)
    styled = fxlib.render(arr[y0:y1, x0:x1], effects, (area.x() + x0, area.y() + y0))
    p = QPainter(out)
    p.setCompositionMode(QPainter.CompositionMode_Source)
    p.drawImage(area.x() + x0 - rect.x(), area.y() + y0 - rect.y(), to_qimage(styled))
    p.end()
    return out


def adjust_pixels(adj, arr, blend="normal"):
    """(h, w, 4) straight RGBA changed by an adjustment, then (for other blend modes) blended with the
    original by that mode. Alpha is kept."""
    out = adjlib.apply(adj, arr)
    if blend != "normal":
        from .imageops import to_array, to_qimage
        img = to_qimage(arr)
        p = QPainter(img)
        p.setCompositionMode(BLEND_QT.get(blend, QPainter.CompositionMode_SourceOver))
        p.drawImage(0, 0, to_qimage(out))
        p.end()
        out = to_array(img)
    out[..., 3] = arr[..., 3]
    return out
