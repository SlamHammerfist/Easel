"""Typing into a text layer on the canvas: the text, the caret, the selection, clipboard and undo.

`TextEditor` knows nothing about the canvas; it works on a text-layer `info` dict (see text.py) in the
text's own coordinates. The canvas draws it, maps mouse positions in, and feeds it key presses.
"""
import re

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QKeySequence

from . import text as textlib


class TextEditor:
    def __init__(self, info, index=None, select_all=False):
        self.info = textlib.copy_info(info)
        self.orig = textlib.copy_info(info)
        self.index = index                 # layer being edited, or None for new text
        n = len(self.info["text"])
        self.anchor, self.cursor = (0, n) if select_all else (n, n)
        self.goal_x = None                 # remembered x for Up / Down
        self._undo, self._redo = [], []
        self._typing = False               # consecutive typing merges into one undo step

    # ------------------------------------------------------------ state
    @property
    def text(self):
        return self.info["text"]

    def layout(self):
        return textlib.Layout(self.info)

    def changed(self):
        return any(self.info[k] != self.orig[k] for k in self.info if k != "matrix") \
            or self.info["matrix"] != self.orig["matrix"]

    def selection(self):
        return min(self.anchor, self.cursor), max(self.anchor, self.cursor)

    def has_selection(self):
        return self.anchor != self.cursor

    def selected_text(self):
        a, b = self.selection()
        return self.text[a:b]

    def _snapshot(self, typing=False):
        if typing and self._typing and not self.has_selection():
            return
        self._undo.append((self.text, self.anchor, self.cursor))
        del self._undo[:-200]
        self._redo.clear()
        self._typing = typing

    def undo(self):
        if not self._undo:
            return False
        self._redo.append((self.text, self.anchor, self.cursor))
        self.info["text"], self.anchor, self.cursor = self._undo.pop()
        self._typing = False
        return True

    def redo(self):
        if not self._redo:
            return False
        self._undo.append((self.text, self.anchor, self.cursor))
        self.info["text"], self.anchor, self.cursor = self._redo.pop()
        self._typing = False
        return True

    # ------------------------------------------------------------ editing
    def insert(self, s, typing=True):
        s = s.replace("\r\n", "\n").replace("\r", "\n")
        self._snapshot(typing and s != "\n")
        a, b = self.selection()
        self.info["text"] = self.text[:a] + s + self.text[b:]
        self.anchor = self.cursor = a + len(s)
        self.goal_x = None

    def backspace(self, word=False):
        if self.has_selection():
            return self.insert("", typing=False)
        if self.cursor == 0:
            return
        start = self._word_left(self.cursor) if word else self.cursor - 1
        self._snapshot()
        self.info["text"] = self.text[:start] + self.text[self.cursor:]
        self.anchor = self.cursor = start
        self.goal_x = None

    def delete(self, word=False):
        if self.has_selection():
            return self.insert("", typing=False)
        if self.cursor >= len(self.text):
            return
        end = self._word_right(self.cursor) if word else self.cursor + 1
        self._snapshot()
        self.info["text"] = self.text[:self.cursor] + self.text[end:]
        self.goal_x = None

    def select_all(self):
        self.anchor, self.cursor = 0, len(self.text)

    def set_cursor(self, i, extend=False):
        self.cursor = max(0, min(len(self.text), i))
        if not extend:
            self.anchor = self.cursor
        self._typing = False

    def select_word(self, i):
        """Select the word (or run of spaces / punctuation) at character index i."""
        for m in re.finditer(r"\w+|[^\w\s]+|\s+", self.text):
            if m.start() <= i < m.end() or (i == len(self.text) and m.end() == i):
                self.anchor, self.cursor = m.start(), m.end()
                return
        self.anchor = self.cursor = i

    def _word_left(self, i):
        m = list(re.finditer(r"\w+|[^\w\s]+", self.text[:i]))
        return m[-1].start() if m else 0

    def _word_right(self, i):
        m = re.search(r"\w+|[^\w\s]+", self.text[i:])
        return i + m.end() if m else len(self.text)

    def move(self, how, extend=False):
        """how: left, right, word_left, word_right, home, end, up, down, start, end_all"""
        lay = self.layout()
        if not extend and self.has_selection() and how in ("left", "right"):
            a, b = self.selection()
            self.set_cursor(a if how == "left" else b)
            return
        i = self.cursor
        line, col = lay.line_col(i)
        if how == "left":
            i -= 1
        elif how == "right":
            i += 1
        elif how == "word_left":
            i = self._word_left(i)
        elif how == "word_right":
            i = self._word_right(i)
        elif how == "home":
            i = lay.index(line, 0)
        elif how == "end":
            i = lay.index(line, len(lay.lines[line]))
        elif how == "start":
            i = 0
        elif how == "end_all":
            i = len(self.text)
        elif how in ("up", "down"):
            x = self.goal_x if self.goal_x is not None else lay.x_at(line, col)
            nl = line + (-1 if how == "up" else 1)
            if nl < 0:
                i = 0
            elif nl >= len(lay.lines):
                i = len(self.text)
            else:
                i = lay.hit(QPointF(x, lay.top(nl) + lay.ls / 2))
            keep = x
            self.set_cursor(i, extend)
            self.goal_x = keep
            return
        self.set_cursor(i, extend)
        self.goal_x = None

    # ------------------------------------------------------------ clipboard
    def copy(self):
        if self.has_selection():
            QGuiApplication.clipboard().setText(self.selected_text())

    def cut(self):
        if self.has_selection():
            self.copy()
            self.insert("", typing=False)

    def paste(self):
        s = QGuiApplication.clipboard().text()
        if s:
            self.insert(s, typing=False)

    # ------------------------------------------------------------ keys
    def key(self, e):
        """Handle a key press. Returns True if it was used."""
        k, mods = e.key(), e.modifiers()
        shift = bool(mods & Qt.ShiftModifier)
        ctrl = bool(mods & Qt.ControlModifier)
        if e.matches(QKeySequence.SelectAll):
            self.select_all()
        elif e.matches(QKeySequence.Copy):
            self.copy()
        elif e.matches(QKeySequence.Cut):
            self.cut()
        elif e.matches(QKeySequence.Paste):
            self.paste()
        elif e.matches(QKeySequence.Undo):
            self.undo()
        elif e.matches(QKeySequence.Redo) or (ctrl and shift and k == Qt.Key_Z):
            self.redo()
        elif k == Qt.Key_Backspace:
            self.backspace(word=ctrl)
        elif k == Qt.Key_Delete:
            self.delete(word=ctrl)
        elif k in (Qt.Key_Left, Qt.Key_Right):
            self.move(("word_" if ctrl else "") + ("left" if k == Qt.Key_Left else "right"), shift)
        elif k in (Qt.Key_Up, Qt.Key_Down):
            self.move("up" if k == Qt.Key_Up else "down", shift)
        elif k == Qt.Key_Home:
            self.move("start" if ctrl else "home", shift)
        elif k == Qt.Key_End:
            self.move("end_all" if ctrl else "end", shift)
        elif k == Qt.Key_Return and not ctrl:
            self.insert("\n", typing=False)
        elif e.text() and e.text().isprintable() and not ctrl:
            self.insert(e.text())
        else:
            return False
        return True

    # ------------------------------------------------------------ geometry (text coordinates)
    def caret_line(self):
        lay = self.layout()
        line, col = lay.line_col(self.cursor)
        x = lay.x_at(line, col)
        top = lay.top(line)
        return QPointF(x, top), QPointF(x, top + lay.ls)

    def selection_rects(self):
        if not self.has_selection():
            return []
        lay = self.layout()
        a, b = self.selection()
        (la, ca), (lb, cb) = lay.line_col(a), lay.line_col(b)
        out = []
        for line in range(la, lb + 1):
            c0 = ca if line == la else 0
            c1 = cb if line == lb else len(lay.lines[line])
            x0, x1 = lay.x_at(line, c0), lay.x_at(line, c1)
            if line != lb:
                x1 += lay.fm.averageCharWidth() / 2     # show the selected line break
            out.append(QRectF(x0, lay.top(line), max(1.0, x1 - x0), lay.ls))
        return out
