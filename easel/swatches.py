"""The Swatches panel: sets of saved colours you click to paint with."""
import json
import math

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QComboBox, QHBoxLayout, QMenu, QScrollArea, QSizePolicy, QToolButton, QToolTip, QVBoxLayout,
    QWidget,
)

from . import theme
from .icons import icon

BUILTIN_SETS = [
    ("Basic", ["#000000", "#ffffff", "#7f7f7f", "#c3c3c3", "#ef4444", "#f97316", "#f59e0b", "#eab308",
               "#84cc16", "#22c55e", "#10b981", "#14b8a6", "#06b6d4", "#3b82f6", "#6366f1", "#8b5cf6",
               "#a855f7", "#d946ef", "#ec4899", "#f43f5e", "#7c2d12", "#365314", "#1e3a8a", "#4c1d95"]),
    ("Greys", ["#000000", "#1a1a1a", "#333333", "#4d4d4d", "#666666", "#808080", "#999999", "#b3b3b3",
               "#cccccc", "#e6e6e6", "#f2f2f2", "#ffffff"]),
    ("Pastels", ["#fbcfe8", "#fecdd3", "#fed7aa", "#fef08a", "#d9f99d", "#bbf7d0", "#a7f3d0", "#99f6e4",
                 "#a5f3fc", "#bfdbfe", "#c7d2fe", "#ddd6fe", "#f5d0fe", "#e7e5e4"]),
    ("Earth Tones", ["#3b2f2f", "#5c4033", "#7b5b3a", "#8b6c42", "#a0522d", "#b5835a", "#c19a6b", "#d2b48c",
                     "#e3c9a1", "#556b2f", "#6b8e23", "#8f9779", "#708090", "#4a5d23"]),
    ("Skin Tones", ["#ffe0bd", "#ffd1a4", "#f1c27d", "#e0ac69", "#c68642", "#a5694f", "#8d5524", "#704214",
                    "#5a3825", "#3d2314"]),
]
MAX_SETS = 50
MAX_SWATCHES = 500


def _hex(c):
    c = QColor(c)
    return c.name() if c.isValid() else None


def default_sets():
    return [{"name": n, "swatches": [{"color": c, "name": ""} for c in cols]} for n, cols in BUILTIN_SETS]


def _clean_sets(raw):
    """Saved sets as read back from the settings, with anything broken left out."""
    out, names = [], set()
    for s in raw if isinstance(raw, list) else []:
        if not isinstance(s, dict) or not isinstance(s.get("name"), str) or not s["name"].strip():
            continue
        name = s["name"].strip()[:60]
        if name.lower() in names:
            continue
        sw = []
        for e in s.get("swatches") if isinstance(s.get("swatches"), list) else []:
            if isinstance(e, dict) and isinstance(e.get("color"), str) and _hex(e["color"]):
                n = e.get("name")
                sw.append({"color": _hex(e["color"]), "name": n.strip()[:60] if isinstance(n, str) else ""})
        names.add(name.lower())
        out.append({"name": name, "swatches": sw[:MAX_SWATCHES]})
        if len(out) >= MAX_SETS:
            break
    return out


class SwatchStore(QObject):
    """Every swatch set and which one is showing, kept in the settings file."""
    changed = Signal()
    KEY = "swatches/sets"
    CURRENT = "swatches/current"

    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.sets = []
        raw = settings.value(self.KEY)
        if raw:
            try:
                self.sets = _clean_sets(json.loads(raw))
            except (TypeError, ValueError):
                self.sets = []
        if not self.sets:
            self.sets = default_sets()
        try:
            cur = int(settings.value(self.CURRENT, 0))
        except (TypeError, ValueError):
            cur = 0
        self.current = max(0, min(cur, len(self.sets) - 1))

    # ------------------------------------------------------------ reading
    @property
    def swatches(self):
        return self.sets[self.current]["swatches"]

    def names(self):
        return [s["name"] for s in self.sets]

    def has_name(self, name, but=None):
        return any(s["name"].lower() == name.strip().lower() for i, s in enumerate(self.sets) if i != but)

    # ------------------------------------------------------------ changes
    def _save(self):
        self.settings.setValue(self.KEY, json.dumps(self.sets))
        self.settings.setValue(self.CURRENT, self.current)
        self.changed.emit()

    def set_current(self, i):
        if 0 <= i < len(self.sets) and i != self.current:
            self.current = i
            self._save()

    def add(self, color, name=""):
        if len(self.swatches) >= MAX_SWATCHES:
            return False
        self.swatches.append({"color": _hex(color), "name": name.strip()})
        self._save()
        return True

    def remove(self, i):
        if 0 <= i < len(self.swatches):
            del self.swatches[i]
            self._save()

    def rename(self, i, name):
        if 0 <= i < len(self.swatches):
            self.swatches[i]["name"] = name.strip()[:60]
            self._save()

    def move(self, i, to):
        """Move swatch i so it sits before what is now swatch `to` (len for the end)."""
        sw = self.swatches
        if not 0 <= i < len(sw):
            return
        to = max(0, min(to, len(sw)))
        if to in (i, i + 1):
            return
        e = sw.pop(i)
        sw.insert(to - 1 if to > i else to, e)
        self._save()

    def new_set(self, name):
        name = name.strip()
        if not name or self.has_name(name) or len(self.sets) >= MAX_SETS:
            return False
        self.sets.append({"name": name, "swatches": []})
        self.current = len(self.sets) - 1
        self._save()
        return True

    def rename_set(self, name):
        name = name.strip()
        if not name or self.has_name(name, but=self.current):
            return False
        self.sets[self.current]["name"] = name
        self._save()
        return True

    def delete_set(self):
        if len(self.sets) <= 1:
            return False
        del self.sets[self.current]
        self.current = max(0, self.current - 1)
        self._save()
        return True

    def reset(self):
        self.sets = default_sets()
        self.current = 0
        self._save()


def _ask_name(parent, title, label, text=""):
    from . import panels
    return panels._ask_name(parent, title, label, text)


def _confirm(parent, title, text, yes="OK"):
    from . import panels
    return panels._confirm(parent, title, text, yes)


def _tell(parent, title, text):
    from . import panels
    return panels._tell(parent, title, text)


class SwatchGrid(QWidget):
    """The swatches of the set that's showing. Click: foreground; Alt+click: background; drag to reorder;
    double-click to rename; right-click for more."""
    CELL = 20
    GAP = 3

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.store = panel.store
        self.opts = panel.opts
        self.press = None           # (index, pos) of a press that may become a drag
        self.drag_to = None         # where a dragged swatch would land
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMinimumWidth(0)

    def cols(self):
        return max(1, (self.width() + self.GAP) // (self.CELL + self.GAP))

    def rows_needed(self, width=None):
        w = self.width() if width is None else width
        cols = max(1, (w + self.GAP) // (self.CELL + self.GAP))
        return max(1, math.ceil(len(self.store.swatches) / cols))

    def relayout(self):
        h = self.rows_needed() * (self.CELL + self.GAP) - self.GAP + 2
        if self.height() != h:
            self.setFixedHeight(h)
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()

    def rect_of(self, i):
        r, c = divmod(i, self.cols())
        return QRectF(1 + c * (self.CELL + self.GAP), 1 + r * (self.CELL + self.GAP), self.CELL, self.CELL)

    def index_at(self, pos):
        for i in range(len(self.store.swatches)):
            if self.rect_of(i).adjusted(-1, -1, 1, 1).contains(pos):
                return i
        return None

    def slot_at(self, pos):
        """The gap a dragged swatch would drop into."""
        n = len(self.store.swatches)
        cols = self.cols()
        r = max(0, int((pos.y() - 1) // (self.CELL + self.GAP)))
        c = int(round((pos.x() - 1) / (self.CELL + self.GAP)))
        c = max(0, min(c, cols))
        return max(0, min(n, r * cols + c))

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        t = theme.current
        fg = self.opts.primary.name()
        for i, s in enumerate(self.store.swatches):
            r = self.rect_of(i)
            p.setPen(QPen(QColor(t["float_border"]), 1))
            p.setBrush(QColor(s["color"]))
            p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
            if s["color"] == fg:
                p.setPen(QPen(QColor(t["accent"]), 2))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(r.adjusted(-0.5, -0.5, 0.5, 0.5), 5, 5)
        if self.drag_to is not None:
            n = len(self.store.swatches)
            k = self.drag_to
            if k < n:
                r = self.rect_of(k)
                x, y = r.left() - self.GAP / 2 - 0.5, r.top()
            else:
                r = self.rect_of(n - 1)
                x, y = r.right() + self.GAP / 2 + 0.5, r.top()
            p.setPen(QPen(QColor(t["accent"]), 2))
            p.drawLine(QRectF(x, y, 0, self.CELL).topLeft(), QRectF(x, y, 0, self.CELL).bottomLeft())
        if not self.store.swatches:
            p.setPen(QColor(t["icon_soft"]))
            p.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter, "  Empty: + adds the foreground colour")
        p.end()

    def event(self, e):
        if e.type() == QEvent.ToolTip:
            i = self.index_at(e.position() if hasattr(e, "position") else e.pos())
            if i is not None:
                s = self.store.swatches[i]
                tip = (s["name"] + "  ·  " if s["name"] else "") + s["color"].upper()
                QToolTip.showText(e.globalPos(), tip, self)
            else:
                QToolTip.hideText()
            return True
        return super().event(e)

    def mousePressEvent(self, e):
        i = self.index_at(e.position())
        if e.button() == Qt.LeftButton and i is not None:
            self.press = (i, e.position())
        elif e.button() == Qt.RightButton:
            self.panel.context_menu(i, e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self.press and e.buttons() & Qt.LeftButton:
            if (e.position() - self.press[1]).manhattanLength() >= QApplication.startDragDistance():
                self.drag_to = self.slot_at(e.position())
                self.setCursor(Qt.ClosedHandCursor)
                self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or not self.press:
            return
        i = self.press[0]
        self.press = None
        if self.drag_to is not None:
            to = self.drag_to
            self.drag_to = None
            self.unsetCursor()
            self.store.move(i, to)
            return
        self.panel.use(i, bool(e.modifiers() & Qt.AltModifier))

    def mouseDoubleClickEvent(self, e):
        i = self.index_at(e.position())
        if i is not None and e.button() == Qt.LeftButton:
            self.press = None
            self.panel.rename(i)


class SwatchesPanel(QWidget):
    def __init__(self, opts, store):
        super().__init__()
        self.opts = opts
        self.store = store
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(6)
        bar = QHBoxLayout()
        bar.setSpacing(2)
        self.sets = QComboBox()
        self.sets.setToolTip("Swatch set")
        self.sets.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.sets.setMinimumWidth(0)
        self.sets.activated.connect(self.store.set_current)
        bar.addWidget(self.sets, 1)
        self.buttons = {}
        for name, tip, fn in (("add", "Add the foreground colour as a swatch", self.add_foreground),
                              ("options", "Swatch sets", self.sets_menu)):
            b = QToolButton()
            b.setIcon(icon(name))
            b.setProperty("icon_name", name)
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.clicked.connect(fn)
            self.buttons[name] = b
            bar.addWidget(b)
        lay.addLayout(bar)
        self.grid = SwatchGrid(self)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.grid)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        lay.addWidget(self.scroll, 1)
        store.changed.connect(self.refresh)
        opts.colors_changed.connect(self.grid.update)
        self.refresh()

    def sizeHint(self):
        return QSize(260, 40 + 3 * (SwatchGrid.CELL + SwatchGrid.GAP) + 16)

    def minimumSizeHint(self):
        return QSize(0, 40)

    def refresh(self):
        self.sets.blockSignals(True)
        self.sets.clear()
        self.sets.addItems(self.store.names())
        self.sets.setCurrentIndex(self.store.current)
        self.sets.blockSignals(False)
        self.grid.relayout()

    # ------------------------------------------------------------ actions
    def use(self, i, background=False):
        if 0 <= i < len(self.store.swatches):
            self.opts.set_color(QColor(self.store.swatches[i]["color"]), background)

    def add_foreground(self):
        if not self.store.add(self.opts.primary):
            _tell(self, "Swatches", "This set is full.")

    def rename(self, i):
        s = self.store.swatches[i]
        name = _ask_name(self, "Rename Swatch", "Swatch name:", s["name"])
        if name is not None:
            self.store.rename(i, name)

    def delete(self, i):
        self.store.remove(i)

    def new_set(self):
        name = _ask_name(self, "New Swatch Set", "Name:", "My Swatches")
        if name is None:
            return
        if not name.strip():
            return
        if self.store.has_name(name):
            _tell(self, "New Swatch Set", f"There's already a set called “{name.strip()}”.")
            return
        self.store.new_set(name)

    def rename_set(self):
        old = self.store.sets[self.store.current]["name"]
        name = _ask_name(self, "Rename Swatch Set", "Name:", old)
        if name is None or not name.strip() or name.strip() == old:
            return
        if not self.store.rename_set(name):
            _tell(self, "Rename Swatch Set", f"There's already a set called “{name.strip()}”.")

    def delete_set(self):
        name = self.store.sets[self.store.current]["name"]
        if _confirm(self, "Delete Swatch Set", f"Delete the set “{name}” and its swatches?", "Delete"):
            self.store.delete_set()

    def reset(self):
        if _confirm(self, "Reset Swatches", "Put back the built-in swatch sets? Sets and swatches you added are "
                    "deleted.", "Reset"):
            self.store.reset()

    # ------------------------------------------------------------ menus
    def exec_menu(self, m, pos):
        """Show a menu (tests replace this to read it without waiting for a click)."""
        m.exec(pos)
        m.deleteLater()

    def _set_actions(self, m):
        m.addAction("New Set…", self.new_set)
        m.addAction("Rename Set…", self.rename_set)
        a = m.addAction("Delete Set…", self.delete_set)
        a.setEnabled(len(self.store.sets) > 1)
        m.addSeparator()
        m.addAction("Reset Swatches…", self.reset)

    def sets_menu(self):
        m = QMenu(self)
        self._set_actions(m)
        b = self.buttons["options"]
        self.exec_menu(m, b.mapToGlobal(QPoint(0, b.height())))

    def context_menu(self, i, pos):
        m = QMenu(self)
        if i is not None:
            m.addAction("Use as Foreground", lambda: self.use(i))
            m.addAction("Use as Background", lambda: self.use(i, True))
            m.addSeparator()
            m.addAction("Rename Swatch…", lambda: self.rename(i))
            m.addAction("Delete Swatch", lambda: self.delete(i))
        else:
            m.addAction("Add Foreground Colour", self.add_foreground)
        m.addSeparator()
        self._set_actions(m)
        self.exec_menu(m, pos)
