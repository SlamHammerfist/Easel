"""The right-hand sidebar: rows of tabbed panels (Color, Properties, Layers, Paths, History) that you arrange.

- Drag a tab along its row to reorder it, onto another row's tabs to move it there, or onto a panel's body to
  make a new row above or below that one.
- Drag a row by its grip (⠿) to move the whole row up or down.
- Drag the line between rows to change their heights.
- Right-click a tab for the same moves as menu commands, and Reset Sidebar Layout.

The arrangement is saved to the settings file and comes back next time.
"""
import json

from PySide6.QtCore import QByteArray, QMimeData, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QDrag, QMouseEvent
from PySide6.QtWidgets import QFrame, QMenu, QSplitter, QTabBar, QTabWidget, QToolButton, QVBoxLayout, QWidget

PANEL_MIME = "application/x-easel-panel"
ROW_MIME = "application/x-easel-row"
DEFAULT_LAYOUT = [["color", "swatches"], ["properties"], ["layers", "paths", "history"]]
COMPACT = {"color", "swatches"}      # rows of only these stay short; the rest share the height


class PanelTabBar(QTabBar):
    """A row's tabs: sortable by dragging along the row; dragged away from the row, a tab can go to another row."""

    def __init__(self, row):
        super().__init__()
        self.row = row
        self.setMovable(True)
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setUsesScrollButtons(True)
        self._press = None
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: self.row.sidebar._tab_menu(self, pos))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press = (e.position().toPoint(), self.tabAt(e.position().toPoint()))
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._press is not None and e.buttons() & Qt.LeftButton:
            start, index = self._press
            off = abs(e.position().y() - start.y())
            if index >= 0 and off > max(16, self.height() * 0.8):
                # left the row: finish the in-row move Qt started, then drag the panel itself
                self._press = None
                super().mouseReleaseEvent(QMouseEvent(QMouseEvent.MouseButtonRelease, e.position(),
                                                      e.globalPosition(), Qt.LeftButton, Qt.NoButton, e.modifiers()))
                pid = self.row.tab_id(self.tabAt(start) if self.tabAt(start) >= 0 else index)
                if pid:
                    self.row.sidebar._drag_panel(pid, self)
                return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._press = None
        super().mouseReleaseEvent(e)


class RowGrip(QToolButton):
    """The handle at the start of a row: drag it to move the row; click it for the row's menu."""

    def __init__(self, row):
        super().__init__()
        self.row = row
        self.setText("⠿")
        self.setObjectName("rowGrip")
        self.setToolTip("Drag to move this row up or down. Click for more.")
        self.setCursor(Qt.OpenHandCursor)
        self.setAutoRaise(True)
        self._press = None

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._press is not None and (e.position().toPoint() - self._press).manhattanLength() > 6:
            self._press = None
            self.setDown(False)
            self.row.sidebar._drag_row(self.row)
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        was = self._press is not None
        self._press = None
        super().mouseReleaseEvent(e)
        if was and e.button() == Qt.LeftButton:
            self.row.sidebar._row_menu(self.row, self.mapToGlobal(QPoint(0, self.height())))


class PanelRow(QTabWidget):
    """One row of the sidebar."""

    def __init__(self, sidebar):
        super().__init__()
        self.sidebar = sidebar
        self.setTabBar(PanelTabBar(self))
        self.setDocumentMode(True)
        self.setAcceptDrops(True)
        self.grip = RowGrip(self)
        self.setCornerWidget(self.grip, Qt.TopLeftCorner)
        self.setObjectName("sidebarRow")
        self.tabBar().tabMoved.connect(lambda *a: self.sidebar._changed())
        self.currentChanged.connect(lambda *a: self.sidebar._changed())

    def tab_id(self, i):
        w = self.widget(i)
        return w.property("panel_id") if w is not None else None

    def ids(self):
        return [self.tab_id(i) for i in range(self.count())]

    # ------------------------------------------------------------ drops
    def _where(self, pos):
        """Where a drop at `pos` would go: ("tabs", index) or ("row", before?)."""
        bar = self.tabBar()
        bp = bar.mapFrom(self, pos)
        if pos.y() <= bar.geometry().bottom() + 4:
            i = bar.tabAt(QPoint(max(0, bp.x()), max(0, min(bar.height() - 1, bp.y()))))
            if i < 0:
                i = self.count()
            elif bp.x() > bar.tabRect(i).center().x():
                i += 1
            return "tabs", i
        return "row", pos.y() < self.height() / 2

    def dragEnterEvent(self, e):
        md = e.mimeData()
        if md.hasFormat(PANEL_MIME) or md.hasFormat(ROW_MIME):
            e.acceptProposedAction()
            self.sidebar._show_drop(self, e.position().toPoint(), md)
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        self.dragEnterEvent(e)

    def dragLeaveEvent(self, e):
        self.sidebar._hide_drop()

    def dropEvent(self, e):
        md = e.mimeData()
        self.sidebar._hide_drop()
        pos = e.position().toPoint()
        rows = self.sidebar.rows
        me = rows.index(self)
        if md.hasFormat(ROW_MIME):
            src = int(bytes(md.data(ROW_MIME)).decode())
            before = pos.y() < self.height() / 2
            self.sidebar.move_row(src, me if before else me + 1)
        elif md.hasFormat(PANEL_MIME):
            pid = bytes(md.data(PANEL_MIME)).decode()
            kind, where = self._where(pos)
            if kind == "tabs":
                self.sidebar.move_tab(pid, me, where)
            else:
                self.sidebar.new_row(pid, me if where else me + 1)
        e.acceptProposedAction()


class Sidebar(QWidget):
    """Rows of tabbed panels in a vertical splitter. `panels`: [(id, title, widget)] in their default order."""
    layout_changed = Signal()

    def __init__(self, panels, parent=None):
        super().__init__(parent)
        self.panels = {pid: (title, w) for pid, title, w in panels}
        for pid, (title, w) in self.panels.items():
            w.setProperty("panel_id", pid)
        self.split = QSplitter(Qt.Vertical)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(5)
        self.split.splitterMoved.connect(lambda *a: self._changed())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.split)
        self.rows = []
        self._row_css = ""
        self._quiet = False
        self.marker = QFrame(self)
        self.marker.setObjectName("sidebarDropMarker")
        self.marker.hide()
        self._save_timer = QTimer(self, singleShot=True, interval=200, timeout=self.layout_changed.emit)
        self.apply_layout(DEFAULT_LAYOUT)

    # ------------------------------------------------------------ layout as data
    def layout_spec(self):
        return [r.ids() for r in self.rows]

    def state(self):
        return {"rows": [{"tabs": r.ids(), "current": r.tab_id(r.currentIndex())} for r in self.rows],
                "sizes": self.split.sizes()}

    def to_json(self):
        return json.dumps(self.state())

    def restore(self, text):
        """Bring back a saved arrangement; anything unreadable falls back to the default."""
        try:
            st = json.loads(text) if text else None
            rows = [r["tabs"] for r in st["rows"]]
            current = [r.get("current") for r in st["rows"]]
            sizes = st.get("sizes")
        except (TypeError, ValueError, KeyError, AttributeError):
            self.apply_layout(DEFAULT_LAYOUT)
            return False
        self.apply_layout(rows, current)
        if isinstance(sizes, list) and len(sizes) == len(self.rows) and all(isinstance(s, int) for s in sizes):
            self.split.setSizes(sizes)
        return True

    def apply_layout(self, rows, current=None):
        """Arrange the panels in these rows (lists of ids). Unknown ids are dropped, repeats ignored, panels left
        out join a panel they share a row with by default (or else the last row), and empty rows are removed."""
        seen = []
        clean = []
        for r in rows if isinstance(rows, list) else []:
            row = []
            for pid in r if isinstance(r, list) else []:
                if isinstance(pid, str) and pid in self.panels and pid not in seen:
                    seen.append(pid)
                    row.append(pid)
            if row:
                clean.append(row)
        missing = [pid for pid in self.panels if pid not in seen]
        for pid in missing:
            # a panel the saved layout doesn't know yet (one added in a newer Easel) joins a panel it shares a
            # row with by default; otherwise the last row
            home = next((r for r in DEFAULT_LAYOUT if pid in r), [])
            k = home.index(pid) if pid in home else 0
            near = [q for q in home[:k][::-1] + home[k + 1:] if any(q in r for r in clean)]
            if near:
                q = near[0]
                row = next(r for r in clean if q in r)
                row.insert(row.index(q) + (1 if q in home[:k] else 0), pid)
            elif clean:
                clean[-1].append(pid)
            else:
                clean = [[pid]]
        self._quiet = True
        try:
            for r in self.rows:
                while r.count():
                    w = r.widget(0)
                    r.removeTab(0)
                    w.setParent(None)        # out of the old row before it goes, so the panel survives
                r.setParent(None)
                r.deleteLater()
            self.rows = []
            for i, ids in enumerate(clean):
                row = self._make_row()
                for pid in ids:
                    title, w = self.panels[pid]
                    row.addTab(w, title)
                cur = current[i] if current and i < len(current) else None
                if cur in ids:
                    row.setCurrentIndex(ids.index(cur))
                self.split.addWidget(row)
                self.rows.append(row)
            self._default_sizes()
        finally:
            self._quiet = False
        self._changed()

    def _make_row(self):
        row = PanelRow(self)
        # a row may be squeezed down to little more than its tabs, so several rows never stop the window
        # getting shorter (its panel scrolls or clips instead)
        row.setMinimumHeight(60)
        row.setStyleSheet(self._row_css)
        return row

    def _default_sizes(self):
        """Rows that only hold the Color panel stay compact; the rest share the height."""
        sizes = []
        for r in self.rows:
            ids = r.ids()
            if self._compact(r):
                need = max(max(c.sizeHint().height(), c.minimumSizeHint().height())
                           for c in (self.panels[pid][1] for pid in ids))
                sizes.append(r.tabBar().sizeHint().height() + need + 16)
            else:
                sizes.append(400)
        self.split.setSizes(sizes)
        for i, r in enumerate(self.rows):
            self.split.setStretchFactor(i, 0 if self._compact(r) else 1)

    @staticmethod
    def _compact(row):
        return set(row.ids()) <= COMPACT

    def reset(self):
        self.apply_layout(DEFAULT_LAYOUT)

    # ------------------------------------------------------------ moves
    def row_of(self, pid):
        for i, r in enumerate(self.rows):
            if pid in r.ids():
                return i
        return None

    def show_panel(self, pid):
        """Bring a panel to the front of its row."""
        i = self.row_of(pid)
        if i is not None:
            self.rows[i].setCurrentWidget(self.panels[pid][1])

    def move_tab(self, pid, row, index=None):
        """Put panel `pid` in row `row` at `index` (default: the end)."""
        spec = self.layout_spec()
        src = self.row_of(pid)
        if src is None or not 0 <= row < len(spec):
            return
        old = spec[src].index(pid)
        spec[src].remove(pid)
        if index is None:
            index = len(spec[row])
        elif src == row and index > old:
            index -= 1
        spec[row].insert(max(0, min(index, len(spec[row]))), pid)
        self._relayout(spec, focus=pid)

    def new_row(self, pid, at):
        """Take panel `pid` out of its row and give it a row of its own at position `at`."""
        spec = self.layout_spec()
        src = self.row_of(pid)
        if src is None:
            return
        if spec[src] == [pid] and at in (src, src + 1):
            return              # already a row of its own, right there
        spec[src].remove(pid)
        spec.insert(max(0, min(at, len(spec))), [pid])
        self._relayout(spec, focus=pid)

    def move_row(self, src, to):
        """Move row `src` so it sits before what is now row `to` (len(rows) for the bottom)."""
        n = len(self.rows)
        if not 0 <= src < n:
            return
        to = max(0, min(to, n))
        if to in (src, src + 1):
            return
        sizes = self.split.sizes()
        row = self.rows.pop(src)
        size = sizes.pop(src)
        if to > src:
            to -= 1
        self.rows.insert(to, row)
        sizes.insert(to, size)
        self.split.insertWidget(to, row)
        self.split.setSizes(sizes)
        for i, r in enumerate(self.rows):
            self.split.setStretchFactor(i, 0 if self._compact(r) else 1)
        self._changed()

    def _relayout(self, spec, focus=None):
        current = [r.tab_id(r.currentIndex()) for r in self.rows]
        old_rows = [r.ids() for r in self.rows]
        old_sizes = dict(zip(map(tuple, old_rows), self.split.sizes()))
        spec_clean = [r for r in spec if r]
        cur = []
        for ids in spec_clean:
            c = focus if focus in ids else next((x for x in current if x in ids), None)
            cur.append(c)
        self.apply_layout(spec_clean, cur)
        # keep the heights of rows that didn't change
        sizes = self.split.sizes()
        for i, r in enumerate(self.rows):
            key = tuple(r.ids())
            if key in old_sizes:
                sizes[i] = old_sizes[key]
        self.split.setSizes(sizes)

    # ------------------------------------------------------------ dragging
    def _drag_panel(self, pid, source):
        drag = QDrag(source)
        md = QMimeData()
        md.setData(PANEL_MIME, QByteArray(pid.encode()))
        drag.setMimeData(md)
        idx = self.rows[self.row_of(pid)].ids().index(pid)
        drag.setPixmap(source.grab(source.tabRect(idx)))
        drag.exec(Qt.MoveAction)
        self._hide_drop()

    def _drag_row(self, row):
        drag = QDrag(row.grip)
        md = QMimeData()
        md.setData(ROW_MIME, QByteArray(str(self.rows.index(row)).encode()))
        drag.setMimeData(md)
        pm = row.grab()
        drag.setPixmap(pm.scaledToWidth(min(pm.width(), 220), Qt.SmoothTransformation))
        drag.exec(Qt.MoveAction)
        self._hide_drop()

    def _show_drop(self, row, pos, md):
        """A line (between rows, or between tabs) where the drop would land."""
        g = row.geometry()
        top = row.mapTo(self, QPoint(0, 0))
        if md.hasFormat(ROW_MIME):
            y = top.y() if pos.y() < row.height() / 2 else top.y() + row.height()
            self.marker.setGeometry(0, max(0, y - 2), self.width(), 4)
        else:
            kind, where = row._where(pos)
            if kind == "tabs":
                bar = row.tabBar()
                if where < bar.count():
                    x = bar.tabRect(where).left()
                else:
                    x = bar.tabRect(bar.count() - 1).right() if bar.count() else 0
                p = bar.mapTo(self, QPoint(x, 0))
                self.marker.setGeometry(max(0, p.x() - 2), p.y(), 4, bar.height())
            else:
                y = top.y() if where else top.y() + g.height()
                self.marker.setGeometry(0, max(0, y - 2), self.width(), 4)
        self.marker.show()
        self.marker.raise_()

    def _hide_drop(self):
        self.marker.hide()

    # ------------------------------------------------------------ menus
    def _tab_menu(self, bar, pos):
        i = bar.tabAt(pos)
        row = bar.row
        r = self.rows.index(row)
        m = QMenu(self)
        if i >= 0:
            pid = row.tab_id(i)
            title = self.panels[pid][0]
            a = m.addAction(f"Move “{title}” to the Row Above")
            a.setEnabled(r > 0)
            a.triggered.connect(lambda: self.move_tab(pid, r - 1))
            a = m.addAction(f"Move “{title}” to the Row Below")
            a.setEnabled(r < len(self.rows) - 1)
            a.triggered.connect(lambda: self.move_tab(pid, r + 1))
            a = m.addAction(f"Give “{title}” a Row of Its Own")
            a.setEnabled(row.count() > 1)
            a.triggered.connect(lambda: self.new_row(pid, r + 1))
            m.addSeparator()
        self._row_actions(m, row)
        self.exec_menu(m, bar.mapToGlobal(pos))

    def _row_menu(self, row, global_pos):
        m = QMenu(self)
        self._row_actions(m, row)
        self.exec_menu(m, global_pos)

    def exec_menu(self, m, pos):
        """Show a menu (tests replace this to read it without waiting for a click)."""
        m.exec(pos)
        m.deleteLater()

    def _row_actions(self, m, row):
        r = self.rows.index(row)
        a = m.addAction("Move Row Up")
        a.setEnabled(r > 0)
        a.triggered.connect(lambda: self.move_row(r, r - 1))
        a = m.addAction("Move Row Down")
        a.setEnabled(r < len(self.rows) - 1)
        a.triggered.connect(lambda: self.move_row(r, r + 2))
        m.addSeparator()
        m.addAction("Reset Sidebar Layout").triggered.connect(self.reset)

    # ------------------------------------------------------------ look
    def set_row_style(self, css):
        self._row_css = css
        for r in self.rows:
            r.setStyleSheet(css)

    def _changed(self):
        if not self._quiet:
            self._save_timer.start()
