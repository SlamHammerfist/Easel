"""Easel main window."""
import json
import os
import sys
import time

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSettings, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QAction, QActionGroup, QColor, QDesktopServices, QFont, QGuiApplication, QImage, QKeySequence, QPainter,
    QIcon, QPixmap, QTransform,
)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QFileDialog, QFontComboBox, QFrame, QHBoxLayout, QInputDialog, QLabel, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPushButton, QSlider, QSpinBox, QSplitter, QStackedWidget,
    QTabWidget, QToolBar, QToolButton, QVBoxLayout, QWidget, QSizePolicy, QGridLayout, QWidgetAction,
)

from . import APP_NAME, APP_VERSION
from . import dialogs as dlg
from . import fileio
from . import imageops as ops
from . import theme
from . import text as textlib
from .log import log, log_dir
from .canvas import PAINT_TOOLS, PATH_TOOLS, SHAPE_TOOLS, SYM_TOOLS, CanvasView, ToolOptions, ViewPrefs
from . import paths as pathlib
from .retouch import STRENGTH_TOOLS
from . import fx as fxlib
from .adjustments import ADJUSTMENTS, INSTANT
from . import gradients as gradlib
from . import adjustments as adjlib
from . import fills as filllib
from . import patterns as patlib
from . import smart as smartlib
from . import recovery as reclib
from . import shapes as shapelib
from . import warp as warplib
from .swatches import SwatchesPanel, SwatchStore
from .chrome import FloatPanel, HintLabel, ToolGroupButton, WheelGuard, icon_file
from .document import Document, mask_to_path, new_image, rect_path
from .icons import app_icon, icon
from .updater import UpdateChecker, current_version, install_root, launch_app_update, launch_installer
from .panels import BrushPresetButton, BrushSettings, ColorPanel, HistoryPanel, LayersPanel, PathsPanel, \
    SymmetrySettings
from .properties import PropertiesPanel
from .sidebar import Sidebar
from . import brushes

TOOLS = {
    # key: (label, tooltip)
    "move": ("Move", "Move the layer or the selected pixels (V)"),
    "rect_select": ("Rectangular Marquee", "Select a rectangle (M). Shift adds, Alt subtracts"),
    "ellipse_select": ("Elliptical Marquee", "Select an ellipse (M). Shift adds, Alt subtracts"),
    "lasso": ("Lasso", "Select freehand (L). Shift adds, Alt subtracts"),
    "poly_lasso": ("Polygonal Lasso", "Select with straight edges: click corners, double-click or Enter to close (L)"),
    "wand": ("Magic Wand", "Select similar colours (W). Shift adds, Alt subtracts"),
    "quick_select": ("Quick Selection", "Paint over an area to select it; the selection grows to its edges (W). "
                                        "Alt subtracts"),
    "object_select": ("Object Selection", "Drag a box or a lasso round an object to select it (W). "
                                          "Shift adds, Alt subtracts"),
    "crop": ("Crop", "Crop the image (C): drag a box, then press Enter"),
    "eyedropper": ("Eyedropper", "Pick a colour (I). Alt+click picks the background colour"),
    "brush": ("Brush", "Paint with a soft or hard brush (B). Shift+click draws a straight line"),
    "pencil": ("Pencil", "Paint hard-edged pixels (B)"),
    "clone": ("Clone Stamp", "Copy pixels from one place to another (S). Alt+click sets the source"),
    "eraser": ("Eraser", "Erase to transparency (E)"),
    "bg_eraser": ("Background Eraser", "Erase the colour under the brush centre, keeping edges of other colours (E)"),
    "magic_eraser": ("Magic Eraser", "Click to erase an area of similar colour (E)"),
    "heal": ("Spot Healing Brush", "Paint over blemishes and specks to blend them away (J)"),
    "blur": ("Blur", "Soften the pixels you paint over (R)"),
    "sharpen": ("Sharpen", "Sharpen the pixels you paint over (R)"),
    "smudge": ("Smudge", "Push and smear colours as you drag (R)"),
    "dodge": ("Dodge", "Lighten the pixels you paint over (O). Alt burns instead"),
    "burn": ("Burn", "Darken the pixels you paint over (O). Alt dodges instead"),
    "sponge": ("Sponge", "Add or remove colour saturation by painting (O)"),
    "fill": ("Paint Bucket", "Fill an area of similar colour (G)"),
    "gradient": ("Gradient", "Drag to draw a gradient (G). Shift snaps to 45°"),
    "text": ("Text", "Click to add text on a new layer (T)"),
    "pen": ("Pen", "Draw paths (P): click for corners, drag for curves, click the first point to close"),
    "path_select": ("Path Selection", "Select and move whole shapes of a path (A). Alt+drag copies"),
    "direct_select": ("Direct Selection", "Move anchor points and their handles (A). Shift+click adds points"),
    "rect": ("Rectangle", "Draw a rectangle (U). Shift makes a square"),
    "round_rect": ("Rounded Rectangle", "Draw a rectangle with rounded corners (U). Shift makes a square"),
    "ellipse": ("Ellipse", "Draw an ellipse (U). Shift makes a circle"),
    "polygon": ("Polygon", "Draw a regular polygon (U). Shift keeps it even, Alt draws from the centre"),
    "star": ("Star", "Draw a star (U). Shift keeps it even, Alt draws from the centre"),
    "line": ("Line", "Draw a line (U). Shift snaps to 45°"),
    "arrow": ("Arrow", "Draw an arrow (U)"),
    "custom": ("Custom Shape", "Draw a shape from the set: heart, speech bubble, check mark… (U)"),
    "hand": ("Hand", "Scroll by dragging (H, or hold Space)"),
    "zoom": ("Zoom", "Click to zoom in, Alt+click to zoom out (Z)"),
}
TOOL_GROUPS = [["move"], None, ["rect_select", "ellipse_select"], ["lasso", "poly_lasso"], ["object_select", "quick_select", "wand"], ["crop"], None,
               ["brush", "pencil"], ["heal"], ["clone"], ["eraser", "bg_eraser", "magic_eraser"], ["fill", "gradient"],
               ["blur", "sharpen", "smudge"], ["dodge", "burn", "sponge"], None,
               ["text"], ["pen"], ["path_select", "direct_select"], ["rect", "round_rect", "ellipse", "polygon", "star", "line", "arrow", "custom"], ["eyedropper"], None, ["hand"], ["zoom"]]
TOOL_KEYS = {"V": ["move"], "M": ["rect_select", "ellipse_select"], "L": ["lasso", "poly_lasso"], "W": ["object_select", "quick_select", "wand"], "C": ["crop"],
             "I": ["eyedropper"], "B": ["brush", "pencil"], "S": ["clone"], "E": ["eraser", "bg_eraser", "magic_eraser"],
             "J": ["heal"],
             "R": ["blur", "sharpen", "smudge"], "O": ["dodge", "burn", "sponge"],
             "G": ["fill", "gradient"], "T": ["text"], "P": ["pen"],
             "A": ["path_select", "direct_select"], "U": ["rect", "round_rect", "ellipse", "polygon", "star", "line", "arrow", "custom"], "H": ["hand"],
             "Z": ["zoom"]}

def settings():
    path = os.environ.get("EASEL_SETTINGS")
    return QSettings(path, QSettings.IniFormat) if path else QSettings("Easel", "Easel")


class WelcomePage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        self.title = QLabel(APP_NAME)
        self.title.setAlignment(Qt.AlignCenter)
        self.sub = QLabel("Create a new image, open one, or drop files here.")
        self.sub.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.title)
        lay.addWidget(self.sub)
        row = QHBoxLayout()
        row.setAlignment(Qt.AlignCenter)
        self.btns = []
        for text, fn in (("New Image…", win.new_image), ("Open…", win.open_dialog),
                         ("Paste from Clipboard", win.new_from_clipboard)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            b.setCursor(Qt.PointingHandCursor)
            row.addWidget(b)
            self.btns.append(b)
        lay.addSpacing(16)
        lay.addLayout(row)
        self.recent_label = QLabel("Recent")
        self.recent_label.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.recent_label)
        self.recent = QListWidget()
        self.recent.setFixedSize(520, 220)
        self.recent.itemActivated.connect(lambda it: win.open_paths([it.data(Qt.UserRole)]))
        self.recent.itemClicked.connect(lambda it: win.open_paths([it.data(Qt.UserRole)]))
        lay.addWidget(self.recent, 0, Qt.AlignHCenter)

    def refresh(self, recent):
        self.recent.clear()
        for p in recent:
            it = QListWidgetItem(f"{os.path.basename(p)}   —   {os.path.dirname(p)}")
            it.setData(Qt.UserRole, p)
            it.setToolTip(p)
            self.recent.addItem(it)
        self.recent.setVisible(bool(recent))
        self.recent_label.setVisible(bool(recent))

    def restyle(self):
        t = theme.current
        self.title.setStyleSheet(f"font-size:30px; font-weight:600; color:{t['text']};")
        self.sub.setStyleSheet(f"color:{t['subtext']}; font-size:14px;")
        self.recent_label.setStyleSheet(f"color:{t['muted']}; margin-top:18px;")
        self.recent.setStyleSheet(f"QListWidget {{ border:1px solid {t['border']}; border-radius:12px; padding:4px;"
                                  f" background:{t['base']}; color:{t['text']}; }}"
                                  "QListWidget::item { padding:6px 8px; border-radius:6px; }"
                                  f"QListWidget::item:hover {{ background:{t['hover']}; }}")
        for i, b in enumerate(self.btns):
            primary = i == 0
            b.setStyleSheet(
                f"QPushButton {{ padding:9px 18px; border-radius:10px; font-size:13px;"
                f" background:{t['accent'] if primary else t['base']}; color:{t['accent_text'] if primary else t['text']};"
                f" border:1px solid {t['accent'] if primary else t['border']}; }}"
                f"QPushButton:hover {{ background:{t['checked_fg'] if primary else t['hover']}; }}")


def _shape_icon(key):
    from .theme import current
    pm = QPixmap(36, 36)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.fillPath(shapelib.shape_path("custom", QRectF(3, 3, 30, 30), custom=key), QColor(current["icon"]))
    p.end()
    return QIcon(pm)


# (ViewPrefs attribute, settings key, default)
VIEW_PREFS = [("rulers", "rulers", False), ("guides", "show_guides", True), ("lock_guides", "lock_guides", False),
              ("snap", "snap", True), ("snap_guides", "snap_guides", True), ("snap_canvas", "snap_canvas", True),
              ("snap_layers", "snap_layers", True)]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = settings()
        # the mouse wheel scrolls panels; it never changes a number box, slider or list it passes over
        self.wheel_guard = WheelGuard(self)
        QApplication.instance().installEventFilter(self.wheel_guard)
        self.opts = ToolOptions()
        self._load_tool_settings()
        self.brush_presets = brushes.PresetStore(self.settings)
        self.gradient_store = gradlib.GradientStore(self.settings)
        self.pattern_store = patlib.PatternStore(self.settings)
        self.theme_mode = self.settings.value("theme", "system")
        theme.apply(QApplication.instance(), self.theme_mode)
        self.setWindowIcon(app_icon())
        self.setAcceptDrops(True)
        self.tool = "brush"
        self.group_last = {}
        self.actions_with_icons = []
        self._build_actions()
        self._build_menu()
        self._build_ui()
        self._apply_styles()
        self.set_tool("brush")
        self._doc_switched()
        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        else:
            self.resize(1440, 900)
        self._updating = False
        self.updater = UpdateChecker(self)
        self.updater.found.connect(self._update_found)
        self.updater.up_to_date.connect(self._update_none)
        self.updater.failed.connect(self._update_failed)
        self.updater.progress.connect(self._update_progress)
        self.updater.downloaded.connect(self._update_downloaded)
        self.updater.download_failed.connect(self._update_download_failed)
        self._manual_update_check = False
        QTimer.singleShot(5000, self._auto_update_check)
        self._update_timer = QTimer(self)  # keep checking while Easel stays open
        self._update_timer.setInterval(int(os.environ.get("EASEL_UPDATE_PERIOD_SECS", str(6 * 3600))) * 1000)
        self._update_timer.timeout.connect(self._auto_update_check)
        self._update_timer.start()
        # crash recovery: copies of unsaved work every few minutes (see recovery.py)
        self.recovery = reclib.Session()
        self.recovery.written.connect(self._autosave_written)
        self.autosave_secs = float(os.environ.get("EASEL_AUTOSAVE_SECS", "120"))
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(int(float(os.environ.get("EASEL_AUTOSAVE_CHECK_SECS", "15")) * 1000))
        self._autosave_timer.timeout.connect(self._autosave_tick)
        self._autosave_timer.start()
        QTimer.singleShot(600, self._offer_recovery)

    # ------------------------------------------------------------ helpers
    @property
    def view(self):
        w = self.tabs.currentWidget() if hasattr(self, "tabs") else None
        return w if isinstance(w, CanvasView) else None

    @property
    def doc(self):
        v = self.view
        return v.doc if v else None

    def _act(self, text, fn, shortcut=None, icon_name=None, tip=None, checkable=False):
        a = QAction(text, self)
        if shortcut:
            if isinstance(shortcut, (list, tuple)):
                a.setShortcuts([QKeySequence(s) for s in shortcut])
            else:
                a.setShortcut(QKeySequence(shortcut))
        if icon_name:
            a.setIcon(icon(icon_name))
            a.setProperty("icon_name", icon_name)
            self.actions_with_icons.append(a)
        if tip:
            a.setToolTip(tip)
        a.setCheckable(checkable)
        a.triggered.connect(lambda checked=False, a=a: (self._settle_transform(a), fn()))
        self.addAction(a)
        return a

    def _settle_transform(self, action):
        v = self.view
        if v is None or action in getattr(self, "_view_actions", ()):
            return
        if v.text_edit is not None:
            v.commit_text()
        if v.xform is not None:
            v.apply_transform()

    def _need_doc(fn):
        def wrapper(self, *a, **kw):
            if self.doc is None:
                return
            return fn(self, *a, **kw)
        wrapper.__name__ = fn.__name__
        return wrapper

    def _need_pixels(fn):
        """For commands that change a layer's pixels: a group has none, so say so instead."""
        def wrapper(self, *a, **kw):
            if self.doc is None:
                return
            if not self.doc.layer_selected:
                self.no_layer_hint()
                return
            if self.doc.layer.is_group:
                self.group_hint()
                return
            return fn(self, *a, **kw)
        wrapper.__name__ = fn.__name__
        return wrapper

    def toggle_clip(self, index=None):
        """Layer > Create / Release Clipping Mask (Ctrl+Alt+G, or Alt+click the layer in the Layers panel):
        show the layer only where the layer below it has pixels."""
        d = self.doc
        if d is None:
            return
        i = d.active if index is None else index
        self.layers._settle()
        l = d.layers[i]
        if not l.clip and not d.can_clip(i):
            self.hint("There's no layer below it in its group to clip it to." if d.block_start(i) == 0 or
                      d.layers[d.block_start(i) - 1].parent != l.parent else
                      "A layer can't be clipped to an adjustment layer.")
            return
        d.set_clip(not l.clip, i)
        if l.clip:
            b = d.clip_base(i)
            self.hint(f"“{l.name}” now shows only where “{d.layers[b].name}” has pixels. "
                      "Alt+click it again (or Ctrl+Alt+G) to release it.")

    def no_layer_hint(self):
        self.hint("No layer is selected. Click a layer in the Layers panel to work on it.")

    def group_hint(self):
        self.hint(f"“{self.doc.layer.name}” is a group. Choose one of its layers to change pixels.")

    # ------------------------------------------------------------ actions & menus
    def _build_actions(self):
        A = self._act
        self.act_new = A("&New…", self.new_image, "Ctrl+N", "new", "New image (Ctrl+N)")
        self.act_new_clip = A("New from &Clipboard", self.new_from_clipboard, "Ctrl+Alt+N")
        self.act_open = A("&Open…", self.open_dialog, "Ctrl+O", "open", "Open (Ctrl+O)")
        self.act_open_layers = A("Open as &Layers…", self.open_as_layers, "Ctrl+Shift+O")
        self.act_place = A("&Place Embedded…", lambda: self.place_embedded(), "Ctrl+Alt+Shift+P")
        self.act_save = A("&Save", self.save, "Ctrl+S", "save", "Save (Ctrl+S)")
        self.act_save_as = A("Save &As…", self.save_as, "Ctrl+Shift+S")
        self.act_export = A("&Export As…", self.export, "Ctrl+Alt+S", "export", "Export as PNG, JPEG, WebP… (Ctrl+Alt+S)")
        self.act_close = A("&Close", self.close_tab, "Ctrl+W")
        self.act_close_all = A("Close A&ll", self.close_all, "Ctrl+Shift+W")
        self.act_quit = A("E&xit", self.close, "Ctrl+Q")
        self.act_undo = A("&Undo", lambda: self.doc and self._undo(), "Ctrl+Z", "undo", "Undo (Ctrl+Z)")
        self.act_redo = A("&Redo", lambda: self.doc and self._redo(), ["Ctrl+Y", "Ctrl+Shift+Z"], "redo",
                          "Redo (Ctrl+Y)")
        self.act_cut = A("Cu&t", self.cut, "Ctrl+X")
        self.act_copy = A("&Copy", self.copy, "Ctrl+C")
        self.act_copy_merged = A("Copy &Merged", lambda: self.copy(merged=True), "Ctrl+Shift+C")
        self.act_paste = A("&Paste as New Layer", self.paste, "Ctrl+V")
        self.act_clear = A("C&lear", self.clear)
        self.act_delete_key = A("Delete", self.delete_key, "Delete")
        self.act_fill_fg = A("Fill with &Foreground Colour", lambda: self.fill_selection(False), "Alt+Backspace")
        self.act_fill_bg = A("Fill with &Background Colour", lambda: self.fill_selection(True), "Ctrl+Backspace")
        self.act_fill_pattern = A("Fill with Pa&ttern…", lambda: self.fill_with_pattern())
        self.act_define_pattern = A("Define &Pattern…", lambda: self.define_pattern())
        self.act_stroke = A("&Stroke Selection…", self.stroke_selection)
        self.act_caf = A("Content-&Aware Fill…", self.content_aware_fill, "Shift+Backspace")
        self.act_liquify = A("&Liquify…", self.liquify, "Ctrl+Shift+X")
        # paths
        self.act_fill_path = A("Fill &Path", self.fill_path)
        self.act_stroke_path = A("Stro&ke Path…", self.stroke_path)
        self.act_path_sel = A("Load &Path as Selection", self.path_to_selection, ["Ctrl+Return", "Ctrl+Enter"])
        self.act_sel_path = A("Make Pat&h from Selection", self.selection_to_path)
        self.act_new_path = A("&New Path", self.new_path)
        self.act_dup_path = A("&Duplicate Path", self.duplicate_path)
        self.act_rename_path = A("&Rename Path…", self.rename_path)
        self.act_delete_path = A("De&lete Path", self.delete_path)
        # image
        self.act_image_size = A("&Image Size…", self.image_size, "Ctrl+Alt+I")
        self.act_canvas_size = A("&Canvas Size…", self.canvas_size, "Ctrl+Alt+C")
        self.act_rot_cw = A("Rotate 90° &Clockwise", lambda: self.doc and self.doc.rotate(90))
        self.act_rot_ccw = A("Rotate 90° C&ounter-clockwise", lambda: self.doc and self.doc.rotate(270))
        self.act_rot_180 = A("Rotate &180°", lambda: self.doc and self.doc.rotate(180))
        self.act_flip_h = A("Flip &Horizontal", lambda: self.doc and self.doc.flip(True))
        self.act_flip_v = A("Flip &Vertical", lambda: self.doc and self.doc.flip(False))
        self.act_crop_sel = A("Crop to &Selection", self.crop_to_selection)
        self.act_trim = A("&Trim Transparent Edges", self.trim)
        # layer
        self.act_new_layer = A("&New Layer", lambda: self.doc and self.doc.add_layer(), "Ctrl+Shift+N")
        self.act_dup_layer = A("&Duplicate Layer", lambda: self.doc and self.doc.duplicate_layer(), "Ctrl+J")
        self.act_layer_from_sel = A("Layer via C&ut", self.layer_via_cut, "Ctrl+Shift+J")
        self.act_rename_layer = A("&Rename Layer…", lambda: self.layers.rename(), "F2")
        self.act_delete_layer = A("De&lete Layer", lambda: self.doc and self.doc.delete_layer())
        self.act_merge_down = A("&Merge Down", lambda: self.doc and self.doc.merge_down(), "Ctrl+E")
        self.act_merge_visible = A("Merge &Visible", lambda: self.doc and self.doc.merge_visible(), "Ctrl+Shift+E")
        self.act_flatten = A("&Flatten Image", lambda: self.doc and self.doc.flatten())
        self.act_raise = A("Bring &Forward", lambda: self.doc and (self.layers._settle(), self.doc.raise_layer()),
                           "Ctrl+]")
        self.act_lower = A("Send &Backward", lambda: self.doc and (self.layers._settle(), self.doc.lower_layer()),
                           "Ctrl+[")
        # groups
        self.act_new_group = A("New &Group", lambda: self.doc and (self.layers._settle(), self.doc.new_group()))
        self.act_group = A("&Group Layer", lambda: self.doc and (self.layers._settle(), self.doc.group_layer()),
                           "Ctrl+G")
        self.act_ungroup = A("&Ungroup", lambda: self.doc and (self.layers._settle(), self.doc.ungroup()),
                             "Ctrl+Shift+G")
        self.act_clip = A("Create &Clipping Mask", self.toggle_clip, "Ctrl+Alt+G")
        self.act_transform = A("Free &Transform", self.free_transform, "Ctrl+T")
        self.act_numeric_transform = A("&Numeric Transform…", self.transform)
        self.act_warp = A("&Warp", self.warp_layer)
        self.act_layer_flip_h = A("Flip Layer Horizontal", lambda: self.doc and self.doc.flip_layer(True))
        self.act_layer_flip_v = A("Flip Layer Vertical", lambda: self.doc and self.doc.flip_layer(False))
        self.act_layer_rot_cw = A("Rotate Layer 90° Clockwise", lambda: self.doc and self.doc.rotate_layer(90))
        self.act_layer_rot_ccw = A("Rotate Layer 90° Counter-clockwise", lambda: self.doc and self.doc.rotate_layer(-90))
        self.act_lock_layer = A("Lock &Transparent Pixels", lambda: self.doc and self.layers._toggle_lock(), "/")
        self.act_edit_text = A("&Edit Text…", lambda: self.edit_text())
        self.act_rasterize_text = A("Rasteri&ze Text", lambda: self.doc and self.doc.rasterize_text())
        self.act_layer_style = A("Layer &Style…", lambda: self.layer_style())
        # adjustment layers
        self.adjust_layer_actions = {}
        for kind, title in adjlib.LAYER_KINDS.items():
            a = QAction(title + ("…" if adjlib.has_settings(kind) else ""), self)
            a.triggered.connect(lambda c=False, k=kind: self.new_adjustment_layer(k))
            self.adjust_layer_actions[kind] = a
        self.act_edit_adjust = A("Edit &Adjustment…", lambda: self.edit_adjustment())
        # fill layers
        self.fill_layer_actions = {}
        for kind, title in (("solid", "&Solid Color…"), ("gradient", "&Gradient…"), ("pattern", "&Pattern…")):
            a = QAction(title, self)
            a.triggered.connect(lambda c=False, k=kind: self.new_fill_layer(k))
            self.fill_layer_actions[kind] = a
        self.act_to_smart = A("&Convert to Smart Object", lambda: self.convert_to_smart())
        self.act_edit_contents = A("&Edit Contents", lambda: self.edit_smart_contents())
        self.act_rasterize_smart = A("&Rasterize Smart Object", lambda: self.doc and (
            self.layers._settle(), self.doc.rasterize_smart()))
        self.act_edit_fill = A("Edit &Fill…", lambda: self.edit_fill())
        self.act_rasterize_fill = A("Rasterize Fill La&yer", lambda: self.doc and (
            self.layers._settle(), self.doc.rasterize_fill()))
        self.act_clear_style = A("&Clear Layer Style", lambda: self.doc and (
            self.layers._settle(), self.doc.set_effects(None, label="Clear Layer Style")))
        # layer masks
        self.act_mask_reveal = A("&Reveal All", lambda: self.add_mask(True))
        self.act_mask_hide = A("&Hide All", lambda: self.add_mask(False))
        self.act_mask_edit = A("&Edit Mask", self.toggle_edit_mask, "Ctrl+\\", checkable=True)
        self.act_mask_disable = A("&Disable Mask", lambda: self.doc and self.doc.set_mask_enabled(
            not self.doc.layer.mask_enabled), checkable=True)
        self.act_mask_apply = A("&Apply Mask", lambda: self.doc and self.doc.delete_mask(apply=True))
        self.act_mask_delete = A("De&lete Mask", lambda: self.doc and self.doc.delete_mask())
        self.act_mask_select = A("Load Mask as &Selection", lambda: self.doc and self.doc.selection_from_mask())
        # select
        self.act_sel_all = A("&All", lambda: self.doc and self.doc.select_all(), "Ctrl+A")
        self.act_deselect = A("&Deselect", lambda: self.doc and self.doc.deselect(), "Ctrl+D")
        self.act_color_range = A("&Color Range…", self.color_range)
        self.act_select_mask = A("Select and &Mask…", self.select_and_mask, "Alt+Ctrl+R")
        self.act_select_mask.setToolTip("Refine the selection's edge – hair, fur, soft edges – and output it as a "
                                        "selection, a layer mask or a new layer")
        self.act_sel_inv = A("&Inverse", lambda: self.doc and self.doc.invert_selection(), "Ctrl+Shift+I")
        self.act_sel_opaque = A("Select Layer &Pixels", self.select_opaque)
        self.act_deselect_layers = A("Deselect &Layers", lambda: self.doc and (
            self.layers._settle(), self.doc.deselect_layers()))
        self.act_sel_grow = A("&Grow…", lambda: self.modify_selection(True))
        self.act_sel_shrink = A("&Shrink…", lambda: self.modify_selection(False))
        self.act_sel_feather = A("&Feather…", self.feather_selection, "Shift+F6")
        # adjustments / filters
        self.adjust_actions = {}
        shortcuts = {"brightness": None, "levels": "Ctrl+L", "curves": "Ctrl+M", "hue": "Ctrl+U", "balance": "Ctrl+B"}
        for key, (title, *_rest) in ADJUSTMENTS.items():
            self.adjust_actions[key] = A(title + "…", lambda k=key: self.adjust(k), shortcuts.get(key))
        inst_short = {"invert": "Ctrl+I", "desaturate": "Ctrl+Shift+U", "auto_levels": "Ctrl+Shift+L"}
        for key, (title, fn) in INSTANT.items():
            self.adjust_actions[key] = A(title, lambda k=key: self.instant(k), inst_short.get(key))
        # view
        self.act_zoom_in = A("Zoom &In", lambda: self.view and self.view.zoom_in(), ["Ctrl++", "Ctrl+="], "zoom_in",
                             "Zoom in (Ctrl++)")
        self.act_zoom_out = A("Zoom &Out", lambda: self.view and self.view.zoom_out(), "Ctrl+-", "zoom_out",
                              "Zoom out (Ctrl+-)")
        self.act_fit = A("&Fit on Screen", lambda: self.view and self.view.fit(), "Ctrl+0", "fit", "Fit on screen (Ctrl+0)")
        self.act_actual = A("&Actual Pixels (100%)", lambda: self.view and self.view.set_zoom(1.0), "Ctrl+1")
        self.act_grid = A("Pixel &Grid", self.toggle_grid, checkable=True)
        self.act_grid.setChecked(self.settings.value("pixel_grid", True, type=bool))
        # rulers, guides, snapping (shared by every open image, remembered)
        self.view_prefs = ViewPrefs(**{k: self.settings.value(s, dflt, type=bool) for k, s, dflt in VIEW_PREFS})
        self.view_pref_actions = {}
        for key, text, sc in (("rulers", "&Rulers", "Ctrl+R"), ("guides", "&Guides", "Ctrl+;"),
                              ("lock_guides", "&Lock Guides", "Ctrl+Alt+;"), ("snap", "Sn&ap", "Ctrl+Shift+;"),
                              ("snap_guides", "&Guides", None), ("snap_canvas", "&Canvas Edges && Centre", None),
                              ("snap_layers", "&Layers", None)):
            a = A(text, lambda k=key: self._toggle_view_pref(k), sc, checkable=True)
            self.view_pref_actions[key] = a
        self.view_prefs.changed.connect(self._view_prefs_changed)
        self.act_new_guide = A("&New Guide…", self.new_guide)
        self.act_clear_guides = A("&Clear Guides", self.clear_guides)
        self.act_fullscreen = A("&Full Screen", self.toggle_fullscreen, "F11")
        self.theme_group = QActionGroup(self)
        self.theme_actions = {}
        for mode, label in (("system", "Match &Windows"), ("light", "&Light"), ("dark", "&Dark")):
            a = QAction(label, self, checkable=True)
            a.setChecked(mode == self.theme_mode)
            a.triggered.connect(lambda c=False, m=mode: self.set_theme(m))
            self.theme_group.addAction(a)
            self.theme_actions[mode] = a
        self.act_theme_toggle = A("Toggle Theme", self.toggle_theme, None, "moon", "Light / dark theme")
        self.act_shortcuts = A("&Keyboard Shortcuts", self.show_shortcuts, "F1")
        self.act_about = A(f"&About {APP_NAME}", self.about)
        # colour / brush keys
        A("Swap Colours", self.opts.swap, "X")
        A("Default Colours", self.opts.reset_colors, "D")
        A("Smaller Brush", lambda: self._brush_size(-1), "[")
        A("Bigger Brush", lambda: self._brush_size(1), "]")
        A("Softer Brush", lambda: self._hardness(-0.25), "Shift+[")
        A("Harder Brush", lambda: self._hardness(0.25), "Shift+]")
        for n in range(10):
            A(f"Opacity {n or 10}0%", lambda n=n: self._set_opacity((n or 10) / 10), str(n))
        # tools
        self.tool_actions = {}
        self.tool_group = QActionGroup(self)
        for key, (label, tip) in TOOLS.items():
            a = QAction(label, self, checkable=True)
            a.setIcon(icon(key))
            a.setProperty("icon_name", key)
            a.setToolTip(tip)
            a.triggered.connect(lambda c=False, k=key: self.set_tool(k))
            self.tool_group.addAction(a)
            self.tool_actions[key] = a
            self.actions_with_icons.append(a)
        for letter, group in TOOL_KEYS.items():
            A(f"Tool {letter}", lambda g=group: self._tool_key(g, False), letter)
            if len(group) > 1:
                A(f"Cycle tool {letter}", lambda g=group: self._tool_key(g, True), "Shift+" + letter)
        self.act_menu = A("Menu", lambda: self.menu_btn.showMenu(), ["Alt+F", "F10"])
        # commands that leave a free transform running (view changes, brush settings, undo cancels it)
        self._view_actions = {self.act_zoom_in, self.act_zoom_out, self.act_fit, self.act_actual, self.act_grid,
                              self.act_fullscreen, self.act_theme_toggle, self.act_shortcuts, self.act_about,
                              self.act_menu, self.act_undo, self.act_redo, self.act_transform, self.act_warp,
                              self.act_new_guide, self.act_clear_guides, *self.view_pref_actions.values()}
        self._view_prefs_changed()
        self._view_actions.update(a for a in self.actions() if a.text().startswith(
            ("Swap", "Default", "Smaller", "Bigger", "Softer", "Harder", "Opacity")))

    def _build_menu(self):
        m = QMenu(self)
        self.app_menu = m
        f = m.addMenu("&File")
        f.addActions([self.act_new, self.act_new_clip, self.act_open])
        self.recent_menu = f.addMenu("Open &Recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        f.addActions([self.act_open_layers, self.act_place])
        f.addSeparator()
        f.addActions([self.act_save, self.act_save_as, self.act_export])
        f.addSeparator()
        self.act_autosave = f.addAction("Save Recovery Copies Automatically")
        self.act_autosave.setCheckable(True)
        self.act_autosave.setChecked(self.settings.value("autosave", True, bool))
        self.act_autosave.setToolTip("Every couple of minutes, keep a copy of images with unsaved changes, "
                                     "so they can be restored if Easel or Windows crashes")
        self.act_autosave.toggled.connect(self._set_autosave)
        self.act_recover = f.addAction("Recover &Unsaved Images…", lambda: self._offer_recovery(manual=True))
        f.addSeparator()
        f.addActions([self.act_close, self.act_close_all])
        f.addSeparator()
        f.addAction(self.act_quit)
        e = m.addMenu("&Edit")
        e.addActions([self.act_undo, self.act_redo])
        e.addSeparator()
        e.addActions([self.act_cut, self.act_copy, self.act_copy_merged, self.act_paste, self.act_clear])
        e.addSeparator()
        e.addActions([self.act_fill_fg, self.act_fill_bg, self.act_fill_pattern, self.act_caf, self.act_stroke])
        e.addAction(self.act_define_pattern)
        e.addSeparator()
        e.addActions([self.act_fill_path, self.act_stroke_path, self.act_transform, self.act_warp])
        i = m.addMenu("&Image")
        adj = i.addMenu("&Adjustments")
        for k in ("brightness", "levels", "curves", "exposure", None, "hue", "balance", "vibrance", None, "auto_levels",
                  "desaturate", "sepia", "invert", None, "threshold", "posterize", "gradient_map"):
            adj.addSeparator() if k is None else adj.addAction(self.adjust_actions[k])
        i.addSeparator()
        i.addActions([self.act_image_size, self.act_canvas_size])
        rot = i.addMenu("&Rotate && Flip")
        rot.addActions([self.act_rot_cw, self.act_rot_ccw, self.act_rot_180])
        rot.addSeparator()
        rot.addActions([self.act_flip_h, self.act_flip_v])
        i.addSeparator()
        i.addActions([self.act_crop_sel, self.act_trim])
        i.addSeparator()
        i.addAction(self.act_flatten)
        l = m.addMenu("&Layer")
        l.addActions([self.act_new_layer, self.act_dup_layer, self.act_layer_from_sel, self.act_rename_layer,
                      self.act_delete_layer])
        l.addSeparator()
        l.addActions([self.act_new_group, self.act_group, self.act_ungroup])
        l.addSeparator()
        l.addAction(self.act_clip)
        l.addSeparator()
        l.addActions([self.act_raise, self.act_lower])
        l.addSeparator()
        l.addActions([self.act_transform, self.act_warp, self.act_numeric_transform])
        tr = l.addMenu("Rotate && Flip Layer")
        tr.addActions([self.act_layer_rot_cw, self.act_layer_rot_ccw, self.act_layer_flip_h, self.act_layer_flip_v])
        l.addAction(self.act_lock_layer)
        l.addSeparator()
        self.fill_menu = l.addMenu("New &Fill Layer")
        self.fill_menu.addActions(list(self.fill_layer_actions.values()))
        self.adjust_menu = l.addMenu(icon("adjust"), "New &Adjustment Layer")
        self.adjust_menu.addActions(list(self.adjust_layer_actions.values()))
        l.addActions([self.act_edit_fill, self.act_rasterize_fill, self.act_edit_adjust])
        so = l.addMenu("Smart &Objects")
        so.addActions([self.act_to_smart, self.act_edit_contents, self.act_rasterize_smart])
        # the Layers panel's button offers both, as in Photoshop
        self.fill_adjust_menu = QMenu(self)
        self.fill_adjust_menu.addActions(list(self.fill_layer_actions.values()))
        self.fill_adjust_menu.addSeparator()
        self.fill_adjust_menu.addActions(list(self.adjust_layer_actions.values()))
        l.addSeparator()
        l.addActions([self.act_edit_text, self.act_rasterize_text])
        l.addActions([self.act_layer_style, self.act_clear_style])
        mk = l.addMenu("Layer &Mask")
        mk.addActions([self.act_mask_reveal, self.act_mask_hide])
        mk.addSeparator()
        mk.addActions([self.act_mask_edit, self.act_mask_disable])
        mk.addSeparator()
        mk.addActions([self.act_mask_apply, self.act_mask_delete])
        mk.addSeparator()
        mk.addAction(self.act_mask_select)
        l.addSeparator()
        l.addActions([self.act_merge_down, self.act_merge_visible, self.act_flatten])
        s = m.addMenu("&Select")
        s.addActions([self.act_sel_all, self.act_deselect, self.act_sel_inv])
        s.addSeparator()
        s.addAction(self.act_sel_opaque)
        s.addAction(self.act_deselect_layers)
        s.addAction(self.act_color_range)
        s.addAction(self.act_select_mask)
        mod = s.addMenu("&Modify")
        mod.addActions([self.act_sel_grow, self.act_sel_shrink, self.act_sel_feather])
        s.addSeparator()
        s.addActions([self.act_path_sel, self.act_sel_path])
        fl = m.addMenu("Fi&lter")
        fl.addAction(self.act_liquify)
        fl.addSeparator()
        blur = fl.addMenu("&Blur")
        blur.addActions([self.adjust_actions[k] for k in ("gaussian", "box", "motion")])
        sharp = fl.addMenu("&Sharpen")
        sharp.addActions([self.adjust_actions[k] for k in ("sharpen", "unsharp")])
        noise = fl.addMenu("&Noise")
        noise.addActions([self.adjust_actions[k] for k in ("noise", "median")])
        sty = fl.addMenu("S&tylize")
        sty.addActions([self.adjust_actions[k] for k in ("emboss", "edges", "pixelate", "vignette")])
        v = m.addMenu("&View")
        v.addActions([self.act_zoom_in, self.act_zoom_out, self.act_fit, self.act_actual])
        v.addSeparator()
        v.addAction(self.act_grid)
        va = self.view_pref_actions
        v.addAction(va["rulers"])
        v.addAction(va["guides"])
        v.addAction(va["lock_guides"])
        v.addAction(self.act_new_guide)
        v.addAction(self.act_clear_guides)
        v.addSeparator()
        v.addAction(va["snap"])
        snap_to = v.addMenu("Snap &To")
        snap_to.addActions([va["snap_guides"], va["snap_canvas"], va["snap_layers"]])
        v.addSeparator()
        th = v.addMenu("&Theme")
        th.addActions(list(self.theme_actions.values()))
        v.addAction(self.act_fullscreen)
        h = m.addMenu("&Help")
        h.addAction(self.act_shortcuts)
        h.addSeparator()
        h.addAction("Check for &Updates…", lambda: self.check_for_updates(manual=True))
        self.act_auto_update = h.addAction("Check for Updates Automatically")
        self.act_auto_update.setCheckable(True)
        self.act_auto_update.setChecked(self.settings.value("auto_update", True, bool))
        self.act_auto_update.toggled.connect(lambda on: self.settings.setValue("auto_update", on))
        h.addAction("Open &Log Folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(log_dir())))
        h.addSeparator()
        h.addAction(self.act_about)

    def _build_ui(self):
        # ---- slim top bar
        tb = QToolBar("Main")
        tb.setObjectName("mainToolbar")
        tb.setMovable(False)
        tb.setIconSize(QSize(18, 18))
        self.menu_btn = QToolButton()
        self.menu_btn.setToolTip("Menu (Alt+F)")
        self.menu_btn.setPopupMode(QToolButton.InstantPopup)
        self.menu_btn.setProperty("icon_name", "menu")
        self.menu_btn.setIcon(icon("menu"))
        self.menu_btn.setMenu(self.app_menu)
        tb.addWidget(self.menu_btn)
        title = QLabel(APP_NAME)
        title.setObjectName("appTitle")
        tb.addWidget(title)
        tb.addSeparator()
        tb.addActions([self.act_new, self.act_open, self.act_save, self.act_export])
        tb.addSeparator()
        tb.addActions([self.act_undo, self.act_redo])
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        tb.addAction(self.act_zoom_out)
        self.zoom_label = QLabel("")
        self.zoom_label.setObjectName("zoomLabel")
        self.zoom_label.setAlignment(Qt.AlignCenter)
        self.zoom_label.setMinimumWidth(56)
        tb.addWidget(self.zoom_label)
        tb.addAction(self.act_zoom_in)
        tb.addAction(self.act_fit)
        tb.addSeparator()
        tb.addAction(self.act_theme_toggle)
        self.addToolBar(Qt.TopToolBarArea, tb)
        self.main_tb = tb
        self.addToolBarBreak()
        # ---- tool options bar
        self.opts_bar = QToolBar("Tool Options")
        self.opts_bar.setObjectName("optsBar")
        self.opts_bar.setMovable(False)
        self.addToolBar(Qt.TopToolBarArea, self.opts_bar)
        # ---- tool palette
        self.palette = FloatPanel(vertical=True)
        self.tool_buttons = []
        self._palette_items = []          # buttons, with None between groups
        for group in TOOL_GROUPS:
            if group is None:
                self._palette_items.append(None)
                continue
            b = ToolGroupButton([self.tool_actions[k] for k in group])
            self.tool_buttons.append(b)
            self._palette_items.append(b)
        self._palette_seps = []
        self.palette_grid = QGridLayout()
        self.palette_grid.setSpacing(2)
        self.palette_grid.setContentsMargins(0, 0, 0, 0)
        self.palette.lay.addLayout(self.palette_grid)
        self.palette.lay.addStretch(1)
        self._palette_cols = 0
        self._layout_palette(1)
        left = QWidget()
        left.setMinimumHeight(1)          # a short window gets a two-column palette instead of growing
        ll = QVBoxLayout(left)
        ll.setContentsMargins(2, 0, 0, 0)
        ll.addWidget(self.palette)
        ll.addStretch(1)
        left.installEventFilter(self)
        self.palette_host = left
        # ---- documents
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(lambda i: self.close_tab(i))
        self.tabs.currentChanged.connect(lambda i: self._doc_switched())
        self.welcome = WelcomePage(self)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.welcome)
        self.stack.addWidget(self.tabs)
        # ---- right panels
        right = QWidget()
        right.setObjectName("rightPanel")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        self.color_panel = ColorPanel(self.opts)
        self.swatch_store = SwatchStore(self.settings)
        self.swatches = SwatchesPanel(self.opts, self.swatch_store)
        self.layers = LayersPanel()
        self.history = HistoryPanel()
        self.paths_panel = PathsPanel()
        self.properties = PropertiesPanel({
            "transform": self.act_transform, "sel_opaque": self.act_sel_opaque, "layer_style": self.act_layer_style,
            "liquify": self.act_liquify, "dup_layer": self.act_dup_layer, "clip": self.act_clip,
            "edit_text": self.act_edit_text, "rasterize_text": self.act_rasterize_text,
            "edit_adjust": self.act_edit_adjust, "ungroup": self.act_ungroup,
            "edit_fill": self.act_edit_fill, "rasterize_fill": self.act_rasterize_fill,
            "warp": self.act_warp, "to_smart": self.act_to_smart, "rasterize_smart": self.act_rasterize_smart,
            "edit_contents": self.act_edit_contents,
            "mask_edit": self.act_mask_edit, "mask_disable": self.act_mask_disable,
            "mask_select": self.act_mask_select, "mask_apply": self.act_mask_apply,
            "mask_delete": self.act_mask_delete, "mask_reveal": self.act_mask_reveal,
            "image_size": self.act_image_size, "canvas_size": self.act_canvas_size, "trim": self.act_trim,
            "crop_sel": self.act_crop_sel, "rot_ccw": self.act_rot_ccw, "rot_cw": self.act_rot_cw})
        # rows of tabs you can rearrange by dragging (see sidebar.py); the arrangement is remembered
        self.sidebar = Sidebar([("color", "Color", self.color_panel), ("swatches", "Swatches", self.swatches),
                                ("properties", "Properties", self.properties),
                                ("layers", "Layers", self.layers), ("paths", "Paths", self.paths_panel),
                                ("history", "History", self.history)])
        self.sidebar.restore(self.settings.value("sidebar/layout", ""))
        self.sidebar.layout_changed.connect(
            lambda: self.settings.setValue("sidebar/layout", self.sidebar.to_json()))
        rl.addWidget(self.sidebar, 1)
        right.setMinimumWidth(270)
        self.split = QSplitter(Qt.Horizontal)
        self.split.addWidget(self.stack)
        self.split.addWidget(right)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 0)
        self.split.setSizes([1100, 300])
        self.split.setChildrenCollapsible(False)
        central = QWidget()
        cl = QHBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(left)
        cl.addWidget(self.split, 1)
        self.setCentralWidget(central)
        # ---- status
        sb = self.statusBar()
        self.st_size = QLabel()
        self.st_cursor = QLabel()
        self.st_hint = QLabel()
        sb.addWidget(self.st_size)
        sb.addWidget(self.st_cursor)
        sb.addWidget(self.st_hint, 1)
        self.hint_timer = QTimer(self, singleShot=True, interval=6000, timeout=lambda: self.st_hint.setText(""))
        self.opts.changed.connect(self._save_tool_settings)
        self.opts.colors_changed.connect(self._save_tool_settings)
        self._refresh_recent()

    def _layout_palette(self, cols):
        """Tools in one column, or two (side by side within each group) when the window is too short."""
        if cols == self._palette_cols:
            return
        g = self.palette_grid
        while g.count():
            g.takeAt(0)
        for sep in self._palette_seps:
            sep.deleteLater()
        self._palette_seps = []
        row = col = 0
        for item in self._palette_items:
            if item is None:
                if col:
                    row, col = row + 1, 0
                sep = QFrame()
                sep.setObjectName("floatSep")
                sep.setFixedHeight(1)
                g.addWidget(sep, row, 0, 1, cols)
                self._palette_seps.append(sep)
                row += 1
                continue
            g.addWidget(item, row, col)
            col += 1
            if col == cols:
                row, col = row + 1, 0
        self._palette_cols = cols
        self.palette.adjustSize()

    def eventFilter(self, obj, e):
        if obj is getattr(self, "palette_host", None) and e.type() == QEvent.Resize:
            if self._palette_cols == 1:
                self._palette_one_col_h = self.palette.sizeHint().height()
            need = getattr(self, "_palette_one_col_h", 0)
            self._layout_palette(2 if obj.height() < need else 1)
        return super().eventFilter(obj, e)

    # ------------------------------------------------------------ styles
    def _apply_styles(self):
        t = theme.current
        close = icon_file("close", t["icon_soft"])
        close_hover = icon_file("close", t["text"])
        spin = (f"background:{t['input']}; border:1px solid {t['border']}; border-radius:6px; padding:3px 6px;"
                f" color:{t['text']};")
        self.setStyleSheet(
            f"QMainWindow {{ background:{t['chrome']}; }}"
            f"QToolBar {{ background:{t['toolbar']}; border:none; spacing:2px; padding:5px 8px 3px 8px; }}"
            f"QToolBar#optsBar {{ border-bottom:1px solid {t['border']}; padding:3px 10px 5px 10px; spacing:6px; }}"
            f"QToolBar::separator {{ background:{t['border']}; width:1px; margin:6px 6px; }}"
            f"QToolBar QToolButton {{ padding:5px; border:none; border-radius:8px; color:{t['text']}; }}"
            f"QToolBar QToolButton:hover {{ background:{t['hover']}; }}"
            f"QToolBar QToolButton:pressed {{ background:{t['checked_bg']}; }}"
            f"QToolBar QToolButton:checked {{ background:{t['checked_bg']}; color:{t['checked_fg']}; }}"
            "QToolBar QToolButton::menu-indicator { image:none; width:0; }"
            f"QToolBar QLabel {{ color:{t['subtext']}; }}"
            f"QLabel#appTitle {{ color:{t['text']}; font-size:14px; font-weight:600; padding:0 6px 0 2px; }}"
            f"QLabel#zoomLabel {{ color:{t['text']}; }}"
            f"QLabel#toolName {{ color:{t['text']}; font-weight:600; padding-right:6px; }}"
            f"QLabel#mutedLabel {{ color:{t['muted']}; font-size:11px; }}"
            f"QSpinBox, QDoubleSpinBox, QLineEdit#hexEdit {{ {spin} }}"
            "QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button"
            " { width:0; border:none; }"
            f"QComboBox {{ {spin} padding:3px 8px; }}"
            "QComboBox::drop-down { border:none; width:18px; }"
            f"QComboBox QAbstractItemView {{ background:{t['base']}; color:{t['text']}; border:1px solid {t['border']};"
            f" selection-background-color:{t['hover']}; selection-color:{t['text']}; }}"
            f"QCheckBox {{ color:{t['text']}; }}"
            f"QSlider::groove:horizontal {{ height:4px; background:{t['border']}; border-radius:2px; }}"
            f"QSlider::sub-page:horizontal {{ background:{t['accent']}; border-radius:2px; }}"
            f"QSlider::handle:horizontal {{ background:{t['base']}; border:1px solid {t['thumb_frame']}; width:12px;"
            " height:12px; margin:-5px 0; border-radius:7px; }"
            f"QWidget#rightPanel {{ background:{t['panel']}; border-left:1px solid {t['border']}; }}"
            f"QSplitter::handle {{ background:{t['border']}; width:1px; }}"
            f"QStatusBar {{ background:{t['chrome']}; border:none; color:{t['muted']}; font-size:12px; }}"
            "QStatusBar::item { border:none; }"
            "QStatusBar QLabel { padding:2px 10px; }"
            f"QMenu {{ background:{t['base']}; color:{t['text']}; border:1px solid {t['border']}; padding:5px 4px; }}"
            "QMenu::item { padding:6px 28px 6px 12px; border-radius:6px; margin:0 2px; }"
            "QMenu::item:has-icon, QMenu::item:checkable { padding-left:6px; }"
            f"QMenu::item:selected {{ background:{t['hover']}; color:{t['text']}; }}"
            f"QMenu::item:disabled {{ color:{t['icon_disabled']}; }}"
            f"QMenu::separator {{ height:1px; background:{t['border']}; margin:5px 10px; }}"
            f"QToolTip {{ background:{t['tooltip_bg']}; color:{t['tooltip_text']}; border:none; padding:5px 8px;"
            " border-radius:6px; }"
            f"QScrollBar:vertical {{ background:transparent; width:12px; margin:2px; }}"
            f"QScrollBar:horizontal {{ background:transparent; height:12px; margin:2px; }}"
            f"QScrollBar::handle {{ background:{t['scroll']}; border-radius:4px; min-height:30px; min-width:30px; }}"
            f"QScrollBar::handle:hover {{ background:{t['muted']}; }}"
            "QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }"
            "QScrollBar::add-page, QScrollBar::sub-page { background:transparent; }"
        )
        tabcss = (
            f"QTabWidget::pane {{ border:none; }}"
            f"QTabBar {{ background:{t['chrome']}; }}"
            f"QTabBar::tab {{ padding:6px 8px 6px 10px; min-width:90px; max-width:240px; background:{t['tab_bg']};"
            f" border:none; border-radius:8px; margin:2px 2px 6px 2px; color:{t['subtext']}; }}"
            f"QTabBar::tab:first {{ margin-left:8px; }}"
            f"QTabBar::tab:selected {{ background:{t['tab_sel']}; color:{t['text']}; border:1px solid {t['border']}; }}"
            f"QTabBar::tab:hover:!selected {{ background:{t['tab_hover']}; }}"
            f"QTabBar::close-button {{ image:url({close}); subcontrol-position:right; margin:2px; padding:2px;"
            " border-radius:4px; width:10px; height:10px; }"
            f"QTabBar::close-button:hover {{ image:url({close_hover}); background:{t['hover']}; }}"
            f"QTabBar QToolButton {{ background:{t['chrome']}; border:none; }}")
        self.tabs.setStyleSheet(tabcss)
        self.sidebar.set_row_style(
            f"QTabWidget::pane {{ border:none; border-top:1px solid {t['border']}; }}"
            f"QTabBar {{ background:{t['panel']}; }}"
            f"QTabBar::tab {{ padding:7px 14px; background:transparent; border:none; color:{t['muted']};"
            " margin:4px 2px 0 2px; }"
            f"QTabBar::tab:first {{ margin-left:2px; }}"
            f"QTabBar::tab:selected {{ color:{t['text']}; border-bottom:2px solid {t['accent']}; }}"
            f"QTabBar::tab:hover:!selected {{ color:{t['text']}; }}"
            f"QToolButton#rowGrip {{ color:{t['muted']}; border:none; padding:4px 2px 0 8px; font-size:14px; }}"
            f"QToolButton#rowGrip:hover {{ color:{t['text']}; }}")
        self.sidebar.split.setStyleSheet(
            f"QSplitter::handle:vertical {{ background:{t['border']}; margin:2px 0; }}"
            f"QSplitter::handle:vertical:hover {{ background:{t['accent']}; }}")
        self.sidebar.marker.setStyleSheet(f"background:{t['accent']}; border-radius:2px;")
        self.palette.restyle()
        self.layers.restyle()
        self.paths_panel.restyle()
        self.history.restyle()
        self.welcome.restyle()
        self.welcome.setStyleSheet(f"background:{t['canvas']};")
        for a in self.actions_with_icons:
            a.setIcon(icon(a.property("icon_name")))
        self.menu_btn.setIcon(icon("menu"))
        self.act_theme_toggle.setIcon(icon("sun" if t["name"] == "dark" else "moon"))
        for i in range(self.tabs.count()):
            self.tabs.widget(i).viewport().update()
        self.color_panel.update()

    def set_theme(self, mode):
        self.theme_mode = mode
        self.settings.setValue("theme", mode)
        theme.apply(QApplication.instance(), mode)
        self.theme_actions[mode].setChecked(True)
        self._apply_styles()
        self._build_options()

    def toggle_theme(self):
        self.set_theme("light" if theme.current["name"] == "dark" else "dark")

    # ------------------------------------------------------------ tools
    def set_tool(self, key):
        self.tool = key
        self.tool_actions[key].setChecked(True)
        for g in TOOL_GROUPS:
            if g and key in g:
                self.group_last[tuple(g)] = key
        for i in range(self.tabs.count()):
            self.tabs.widget(i).set_tool(key)
        self._build_options()
        self._update_path_actions()

    def _tool_key(self, group, cycle):
        cur = self.group_last.get(tuple(group), group[0])
        if cycle and self.tool in group:
            cur = group[(group.index(self.tool) + 1) % len(group)]
        elif cycle:
            cur = group[0]
        self.set_tool(cur)

    def _brush_size(self, direction):
        s = self.opts.size
        step = 1 if s < 10 else 5 if s < 50 else 10 if s < 100 else 25 if s < 200 else 50
        self.opts.set(size=max(1, min(2000, s + direction * step)))
        self._build_options()

    def _hardness(self, d):
        self.opts.set(hardness=max(0.0, min(1.0, self.opts.hardness + d)))
        self._build_options()

    def _set_opacity(self, v):
        if self.tool in STRENGTH_TOOLS:
            self.opts.set(strength=v)
        else:
            self.opts.set(opacity=v)
        self._build_options()

    def _build_options(self):
        self._fill_options()
        self._steady_options_height()

    def _steady_options_height(self):
        """Keep the options bar one height for every tool, so the canvas doesn't jump when tools change.
        The height is the tallest control any tool can put there, measured with the current theme."""
        key = self.styleSheet()
        if getattr(self, "_opts_h_key", None) != key:
            probe = QToolBar(self)
            probe.setObjectName("optsBar")
            probe.hide()
            name = QLabel("Free Transform")
            name.setObjectName("toolName")
            for w in (name, QSpinBox(), QSlider(Qt.Horizontal), QComboBox(), QFontComboBox(), QPushButton("Apply"),
                      QCheckBox("Smooth"), QToolButton()):
                probe.addWidget(w)
            probe.ensurePolished()
            for w in probe.findChildren(QWidget):
                w.ensurePolished()
            self._opts_h = probe.sizeHint().height()
            self._opts_h_key = key
            probe.deleteLater()
        bar = self.opts_bar
        self._opts_h = max(self._opts_h, bar.sizeHint().height())
        bar.setFixedHeight(self._opts_h)

    @staticmethod
    def _clear_bar(bar):
        """Empty a tool bar, deleting the controls and separators it made (QToolBar.clear only hides them,
        so rebuilding the options bar on every tool switch kept them all). Shared actions are only removed."""
        for a in bar.actions():
            w = bar.widgetForAction(a)
            bar.removeAction(a)
            if a.parent() is bar:
                if w is not None:
                    w.deleteLater()
                a.deleteLater()

    def _fill_options(self):
        bar = self.opts_bar
        self._clear_bar(bar)
        o = self.opts
        tool = self.tool
        v = self.view
        xform = v is not None and v.xform is not None
        path_x = xform and v.xform.get("kind") == "path"
        warping = xform and v.xform.get("warp") is not None
        name = QLabel(("Transform Points" if v.xform["points"] else "Transform Path") if path_x
                      else "Warp" if warping else "Free Transform" if xform else TOOLS[tool][0])
        name.setObjectName("toolName")
        bar.addWidget(name)
        bar.addSeparator()
        if xform:
            apply_b = QPushButton("Apply")
            apply_b.setDefault(True)
            apply_b.clicked.connect(lambda: self.view and self.view.apply_transform())
            cancel_b = QPushButton("Cancel")
            cancel_b.clicked.connect(lambda: self.view and self.view.cancel_transform())
            bar.addWidget(apply_b)
            bar.addWidget(cancel_b)
            if not path_x:
                sm = QCheckBox("Smooth")
                sm.setToolTip("Smooth (bilinear) resampling. Turn off for crisp pixel art.")
                sm.setChecked(v.xform["smooth"])
                sm.toggled.connect(lambda on: self.view and self.view.set_transform_smooth(on))
                bar.addWidget(sm)
                wb = QPushButton("Warp")
                wb.setObjectName("xform_warp")
                wb.setCheckable(True)
                wb.setChecked(warping)
                wb.setToolTip("Bend the picture with a grid of points instead of a box.\n"
                              "Switching back to the box keeps its corners and drops the bend.")
                wb.toggled.connect(lambda on: self.view and self.view.set_warp(on))
                bar.addWidget(wb)
            if warping:
                w = v.xform["warp"]
                bar.addSeparator()
                bar.addWidget(QLabel("Style"))
                st = QComboBox()
                st.setObjectName("warp_style")
                st.addItems(warplib.STYLES)
                st.setCurrentText(w["style"])
                st.setToolTip("A ready-made bend of the box. Dragging a point makes it Custom.")
                bar.addWidget(st)
                bar.addWidget(QLabel("Bend"))
                bend = QSpinBox()
                bend.setObjectName("warp_bend")
                bend.setRange(-100, 100)
                bend.setSuffix("%")
                bend.setValue(int(w["bend"]))
                bend.setFixedWidth(70)
                bend.setEnabled(w["style"] != "Custom")
                bar.addWidget(bend)
                st.currentTextChanged.connect(lambda t: (self.view and self.view.set_warp_style(t, bend.value()),
                                                         bend.setEnabled(t != "Custom")))
                bend.valueChanged.connect(lambda b: self.view and self.view.set_warp_style(st.currentText(), b))
                rb = QPushButton("Reset")
                rb.setObjectName("warp_reset")
                rb.setToolTip("Take the bend out")
                rb.clicked.connect(lambda: self.view and self.view.reset_warp())
                bar.addWidget(rb)
                bar.addSeparator()
                bar.addWidget(HintLabel(
                    "Drag points or the picture · a corner brings its handles (Alt: alone)",
                    "Drag any of the 16 points, or the picture between them, to bend it. Dragging a corner moves "
                    "its handles too; hold Alt to move the corner alone.\nArrow keys nudge. Enter or double-click "
                    "applies, Esc cancels."))
                return
            lock = QCheckBox("Keep proportions")
            lock.setToolTip("Width and height resize together, from corners and edges.\n"
                            "Hold Shift while dragging to do the opposite.")
            lock.setChecked(o.keep_aspect)
            lock.toggled.connect(lambda on: o.set(keep_aspect=on))
            bar.addWidget(lock)
            bar.addSeparator()
            for key, text, tip, fn in (
                    ("flip_h", "Flip H", "Flip horizontal", lambda: self.view and self.view.flip_transform(True)),
                    ("flip_v", "Flip V", "Flip vertical", lambda: self.view and self.view.flip_transform(False)),
                    ("rot_ccw", "90° Left", "Rotate 90° counter-clockwise",
                     lambda: self.view and self.view.rotate_transform(-90)),
                    ("rot_cw", "90° Right", "Rotate 90° clockwise", lambda: self.view and self.view.rotate_transform(90))):
                tb = QPushButton(text)
                tb.setObjectName("xform_" + key)
                tb.setToolTip(tip)
                tb.clicked.connect(fn)
                bar.addWidget(tb)
            bar.addSeparator()
            bar.addWidget(HintLabel(
                "Shift: switch proportions / 15° steps · Alt: from the centre · Ctrl: distort / skew",
                "Drag a corner or edge to resize, outside the box to rotate, inside to move; arrow keys nudge.\n"
                "Shift switches Keep proportions for that drag (and rotates in 15° steps), Alt resizes from the "
                "centre, Ctrl+drag a corner distorts and an edge skews.\nEnter or double-click applies, Esc "
                "cancels."))
            return

        def spin(label, lo, hi, val, suffix, fn, width=78, slider=False):
            bar.addWidget(QLabel(label))
            s = QSpinBox()
            s.setRange(lo, hi)
            s.setValue(int(val))
            s.setSuffix(suffix)
            s.setFixedWidth(width)
            s.valueChanged.connect(fn)
            bar.addWidget(s)
            if slider:
                sl = QSlider(Qt.Horizontal)
                sl.setRange(lo, min(hi, 500))
                sl.setValue(int(val))
                sl.setFixedWidth(110)
                sl.valueChanged.connect(s.setValue)
                s.valueChanged.connect(lambda v: (sl.blockSignals(True), sl.setValue(v), sl.blockSignals(False)))
                bar.addWidget(sl)
            return s

        def check(label, val, fn, tip=None):
            c = QCheckBox(label)
            c.setChecked(val)
            if tip:
                c.setToolTip(tip)
            c.toggled.connect(fn)
            bar.addWidget(c)

        def hint(text):
            bar.addWidget(HintLabel(text))

        def sel_modes():
            bar.addWidget(QLabel("Mode"))
            grp = QActionGroup(bar)
            for key, label in (("new", "New"), ("add", "Add"), ("subtract", "Subtract"), ("intersect", "Intersect")):
                a = QAction(label, bar, checkable=True)
                a.setChecked(o.sel_mode == key)
                a.setToolTip({"new": "New selection", "add": "Add to selection (or hold Shift)",
                              "subtract": "Subtract from selection (or hold Alt)",
                              "intersect": "Intersect with selection (or hold Shift+Alt)"}[key])
                a.triggered.connect(lambda c=False, k=key: o.set(sel_mode=k))
                grp.addAction(a)
                bar.addAction(a)

        if tool in PAINT_TOOLS:
            if brushes.shaped(tool):
                # the Size and Hardness boxes are rebuilt to show the preset's (after the menu closes)
                bar.addWidget(BrushPresetButton(self.brush_presets, o, tool,
                                                on_apply=lambda: QTimer.singleShot(0, self._build_options)))
            spin("Size", 1, 2000, o.size, " px", lambda v: o.set(size=v), slider=True)
            if tool != "pencil":
                spin("Hardness", 0, 100, o.hardness * 100, "%", lambda v: o.set(hardness=v / 100))
            if brushes.shaped(tool):
                b = QPushButton("Brush Settings")
                b.setObjectName("brushSettingsButton")
                b.setToolTip("Spacing, angle, roundness, scatter and pen pressure")
                m = QMenu(b)
                wa = QWidgetAction(m)
                wa.setDefaultWidget(BrushSettings(o, tool, store=self.brush_presets))
                m.addAction(wa)
                b.setMenu(m)
                bar.addWidget(b)
            if tool == "heal":
                bar.addSeparator()
                hint("Paint over a spot or blemish; it blends away when you let go.  [ ] change size.")
                return
            if tool == "bg_eraser":
                def combo(label, items, cur, key, tip):
                    bar.addWidget(QLabel(label))
                    c = QComboBox()
                    for k, text in items:
                        c.addItem(text, k)
                    c.setCurrentIndex(max(0, c.findData(cur)))
                    c.setToolTip(tip)
                    c.currentIndexChanged.connect(lambda i, c=c: o.set(**{key: c.currentData()}))
                    bar.addWidget(c)
                spin("Tolerance", 0, 255, o.bg_tolerance, "", lambda v: o.set(bg_tolerance=v))
                combo("Sampling", (("continuous", "Continuous"), ("once", "Once")), o.bg_sampling, "bg_sampling",
                      "Continuous: erase whatever colour is under the brush centre as you move.\n"
                      "Once: keep erasing the colour you first clicked on.")
                combo("Limits", (("contiguous", "Contiguous"), ("discontiguous", "Discontiguous")), o.bg_limits,
                      "bg_limits", "Contiguous: only matching areas touching the brush centre.\n"
                                   "Discontiguous: every matching pixel under the brush.")
                check("Protect colour", o.protect_fg, lambda v: o.set(protect_fg=v),
                      "Protect the foreground colour: never erase pixels that match it")
                return
            if tool in STRENGTH_TOOLS:
                spin("Strength", 1, 100, o.strength * 100, "%", lambda v: o.set(strength=v / 100))
                if tool in ("dodge", "burn"):
                    bar.addWidget(QLabel("Range"))
                    c = QComboBox()
                    for key, label in (("shadows", "Shadows"), ("midtones", "Midtones"), ("highlights", "Highlights")):
                        c.addItem(label, key)
                    c.setCurrentIndex(max(0, c.findData(o.tone)))
                    c.setToolTip("Which tones are affected most")
                    c.currentIndexChanged.connect(lambda i, c=c: o.set(tone=c.currentData()))
                    bar.addWidget(c)
                elif tool == "sponge":
                    bar.addWidget(QLabel("Mode"))
                    c = QComboBox()
                    for key, label in (("desaturate", "Desaturate"), ("saturate", "Saturate")):
                        c.addItem(label, key)
                    c.setCurrentIndex(max(0, c.findData(o.sponge)))
                    c.currentIndexChanged.connect(lambda i, c=c: o.set(sponge=c.currentData()))
                    bar.addWidget(c)
                bar.addSeparator()
                hint({"smudge": "Drag to push colours along.  [ ] change size, 1–0 strength.",
                      "dodge": "Alt paints Burn instead.  [ ] change size, 1–0 strength.",
                      "burn": "Alt paints Dodge instead.  [ ] change size, 1–0 strength."}.get(
                    tool, "Paint over an area, again to build it up.  [ ] change size, 1–0 strength."))
                return
            spin("Opacity", 1, 100, o.opacity * 100, "%", lambda v: o.set(opacity=v / 100))
            if tool in SYM_TOOLS:
                self._symmetry_options(bar)
            bar.addSeparator()
            hint({"clone": "Alt+click to set the source.  [ ] change size.",
                  "eraser": "Erases to transparency.  [ ] change size."}.get(
                tool, "[ ] change size, Shift+[ ] hardness, Alt+click picks a colour, Shift+click draws a line."))
        elif tool in ("rect_select", "ellipse_select", "lasso", "poly_lasso"):
            sel_modes()
            bar.addSeparator()
            hint("Click corners; click the first one, double-click or press Enter to close. Backspace removes "
                 "a corner, Shift snaps to 45°." if tool == "poly_lasso" else "Ctrl+D deselects, Ctrl+Shift+I inverts.")
        elif tool == "quick_select":
            sel_modes()
            bar.addSeparator()
            spin("Size", 1, 2000, o.size, " px", lambda v: o.set(size=v), slider=True)
            check("Sample all layers", o.sample_merged, lambda v: o.set(sample_merged=v))
            bar.addSeparator()
            hint("Paint to add to the selection, Alt to subtract.  [ ] change size.")
        elif tool == "object_select":
            sel_modes()
            bar.addSeparator()
            bar.addWidget(QLabel("Draw"))
            c = QComboBox()
            c.setObjectName("objectMode")
            for key, label in (("rect", "Rectangle"), ("lasso", "Lasso")):
                c.addItem(label, key)
            c.setToolTip("Drag a box round the object, or draw round it freehand")
            c.setCurrentIndex(max(0, c.findData(o.object_mode)))
            c.currentIndexChanged.connect(lambda i, c=c: o.set(object_mode=c.currentData()))
            bar.addWidget(c)
            check("Sample all layers", o.sample_merged, lambda v: o.set(sample_merged=v))
            bar.addSeparator()
            hint("Take in all of the object, with a little background round it. Then Select and Mask "
                 "(Alt+Ctrl+R) can refine hair and soft edges.")
        elif tool == "wand":
            sel_modes()
            bar.addSeparator()
            spin("Tolerance", 0, 255, o.tolerance, "", lambda v: o.set(tolerance=v))
            check("Contiguous", o.contiguous, lambda v: o.set(contiguous=v))
            check("Sample all layers", o.sample_merged, lambda v: o.set(sample_merged=v))
        elif tool == "magic_eraser":
            spin("Tolerance", 0, 255, o.tolerance, "", lambda v: o.set(tolerance=v))
            spin("Opacity", 1, 100, o.opacity * 100, "%", lambda v: o.set(opacity=v / 100))
            check("Contiguous", o.contiguous, lambda v: o.set(contiguous=v))
            check("Sample all layers", o.sample_merged, lambda v: o.set(sample_merged=v))
            check("Smooth edges", o.antialias, lambda v: o.set(antialias=v))
        elif tool == "fill":
            bar.addWidget(QLabel("Fill"))
            c = QComboBox()
            c.setObjectName("fillSource")
            c.addItem("Foreground", "fg")
            c.addItem("Pattern", "pattern")
            c.setCurrentIndex(max(0, c.findData(o.fill_source)))
            c.setToolTip("Fill with the foreground colour, or with a pattern (a shape pattern uses the "
                         "foreground and background colours)")
            bar.addWidget(c)
            from .patternui import PatternChooser
            pc = PatternChooser(self.pattern_store, o.fill_pattern)
            pc.setObjectName("bucketPattern")
            pc.combo.setIconSize(QSize(18, 18))
            pc.setMaximumWidth(230)
            pc.setVisible(o.fill_source == "pattern")
            pc.changed.connect(lambda pc=pc: o.set(fill_pattern=pc.value()))
            c.currentIndexChanged.connect(lambda i, c=c, pc=pc: (o.set(fill_source=c.currentData()),
                                                                 pc.setVisible(c.currentData() == "pattern")))
            bar.addWidget(pc)
            spin("Tolerance", 0, 255, o.tolerance, "", lambda v: o.set(tolerance=v))
            spin("Opacity", 1, 100, o.opacity * 100, "%", lambda v: o.set(opacity=v / 100))
            check("Contiguous", o.contiguous, lambda v: o.set(contiguous=v))
            check("Sample all layers", o.sample_merged, lambda v: o.set(sample_merged=v))
        elif tool == "gradient":
            bar.addWidget(QLabel("Type"))
            c = QComboBox()
            for key, label in (("linear", "Linear"), ("radial", "Radial"), ("reflected", "Reflected"),
                               ("conical", "Angle")):
                c.addItem(label, key)
            c.setCurrentIndex(max(0, c.findData(o.gradient)))
            c.currentIndexChanged.connect(lambda i, c=c: o.set(gradient=c.currentData()))
            bar.addWidget(c)
            spin("Opacity", 1, 100, o.opacity * 100, "%", lambda v: o.set(opacity=v / 100))
            from .gradienteditor import GradientButton
            gb = GradientButton(o.gradient_def, self.gradient_store, lambda: (o.primary, o.secondary),
                                colour_signal=o.colors_changed)
            gb.changed.connect(lambda g: o.set(gradient_def=g))
            bar.addWidget(gb)
            check("Reverse", o.gradient_reverse, lambda v: o.set(gradient_reverse=v))
        elif tool in SHAPE_TOOLS:
            if tool == "custom":
                bar.addWidget(QLabel("Shape"))
                c = QComboBox()
                c.setIconSize(QSize(18, 18))
                for key, label in shapelib.CUSTOM_SHAPES:
                    c.addItem(_shape_icon(key), label, key)
                c.setCurrentIndex(max(0, c.findData(o.custom_shape)))
                c.currentIndexChanged.connect(lambda i, c=c: o.set(custom_shape=c.currentData()))
                bar.addWidget(c)
            elif tool == "round_rect":
                spin("Radius", 0, 1000, o.corner_radius, " px", lambda v: o.set(corner_radius=v))
            elif tool == "polygon":
                spin("Sides", 3, 64, o.sides, "", lambda v: o.set(sides=v), width=60)
            elif tool == "star":
                spin("Points", 3, 64, o.star_points, "", lambda v: o.set(star_points=v), width=60)
                spin("Indent", 5, 95, round((1 - o.star_inner) * 100), "%",
                     lambda v: o.set(star_inner=1 - v / 100), width=70)
            if tool not in ("line", "arrow"):
                c = QComboBox()
                for key, label in (("stroke", "Outline"), ("fill", "Fill"), ("both", "Fill + outline (bg colour)")):
                    c.addItem(label, key)
                c.setCurrentIndex(max(0, c.findData(o.shape_mode)))
                c.currentIndexChanged.connect(lambda i, c=c: o.set(shape_mode=c.currentData()))
                bar.addWidget(c)
            spin("Width", 1, 500, o.line_width, " px", lambda v: o.set(line_width=v))
            spin("Opacity", 1, 100, o.opacity * 100, "%", lambda v: o.set(opacity=v / 100))
            check("Anti-alias", o.antialias, lambda v: o.set(antialias=v))
        elif tool == "crop":
            apply_b = QPushButton("Crop")
            apply_b.clicked.connect(lambda: self.view and self.view.apply_crop())
            cancel_b = QPushButton("Cancel")
            cancel_b.clicked.connect(lambda: self.view and self.view.cancel_crop())
            bar.addWidget(apply_b)
            bar.addWidget(cancel_b)
            self._crop_buttons = (apply_b, cancel_b)
            on = bool(self.view and self.view.crop_rect is not None)
            apply_b.setEnabled(on)
            cancel_b.setEnabled(on)
            bar.addSeparator()
            hint("Drag a box (Shift for a square), then press Enter or double-click.")
        elif tool == "move":
            check("Show Transform Controls", o.show_controls, lambda v: o.set(show_controls=v))
            lock = QCheckBox("Keep proportions")
            lock.setToolTip("Transform handles resize width and height together, from corners and edges.\n"
                            "Hold Shift while dragging to do the opposite. Also used by Free Transform (Ctrl+T).")
            lock.setChecked(o.keep_aspect)
            lock.toggled.connect(lambda on: o.set(keep_aspect=on))
            bar.addWidget(lock)
            bar.addSeparator()
            hint("Drag to move the layer or the selected pixels; drag a handle to transform. Arrows nudge.")
        elif tool in PATH_TOOLS:
            if tool == "pen":
                check("Auto Add/Delete", o.pen_auto, lambda v: o.set(pen_auto=v))
                bar.widgetForAction(bar.actions()[-1]).setToolTip(
                    "Click a curve to add a point to it, click a point to delete it")
                bar.addSeparator()
            bar.addWidget(QLabel("Make"))
            for text, fn, tip in (("Selection", self.path_to_selection, "Load the path as a selection (Ctrl+Enter)"),
                                  ("Fill", self.fill_path, "Fill the path with the foreground colour"),
                                  ("Stroke…", self.stroke_path, "Paint along the path with a brush")):
                b = QPushButton(text)
                b.setToolTip(tip)
                b.clicked.connect(fn)
                bar.addWidget(b)
            bar.addSeparator()
            hint({"pen": "Ctrl: adjust points · Alt+click a point: corner / curve · Enter: finish · Esc: put away",
                  "path_select": "Click a shape to select it, drag to move · Alt+drag copies · Delete removes",
                  "direct_select": "Drag points and handles · Alt+drag a handle: bend one side only · "
                                   "Delete removes points"}[tool])
        elif tool == "eyedropper":
            hint("Click: foreground colour.  Alt+click: background colour.  Samples all visible layers.")
        elif tool == "text":
            self._build_text_options(bar)
        elif tool in ("hand", "zoom"):
            for text, fn in (("100%", self.act_actual.trigger), ("Fit", self.act_fit.trigger)):
                b = QPushButton(text)
                b.clicked.connect(fn)
                bar.addWidget(b)
            bar.addSeparator()
            hint("Hold Space for the hand anywhere; Ctrl+wheel zooms.")

    def _symmetry_options(self, bar):
        """Brush, Pencil and Eraser: one button whose drop-down sets the symmetry (see SymmetrySettings)."""
        b = QPushButton()
        b.setObjectName("symmetryButton")
        b.setToolTip("Mirror each stroke as you paint.\nDrag the round handle on the canvas to move the axes "
                     "(Shift: back to the middle).")
        m = QMenu(b)
        self.sym_settings = SymmetrySettings(self.opts, lambda: self.view and self.view.set_sym_centre(
            QPointF(self.doc.width / 2, self.doc.height / 2)))
        wa = QWidgetAction(m)
        wa.setDefaultWidget(self.sym_settings)
        m.addAction(wa)
        b.setMenu(m)
        settings = self.sym_settings

        def label():
            try:
                b.setText(settings.summary())
            except RuntimeError:        # the bar was rebuilt
                pass
        settings.changed.connect(label)
        label()
        bar.addWidget(b)

    def _crop_state(self, on):
        if self.tool == "crop" and hasattr(self, "_crop_buttons"):
            for b in self._crop_buttons:
                try:
                    b.setEnabled(on)
                except RuntimeError:
                    pass

    def _load_tool_settings(self):
        s = self.settings
        o = self.opts
        for key, typ in (("size", int), ("hardness", float), ("opacity", float), ("tolerance", int),
                         ("contiguous", bool), ("sample_merged", bool), ("line_width", int), ("shape_mode", str),
                         ("gradient", str), ("gradient_transparent", bool), ("antialias", bool),
                         ("show_controls", bool), ("keep_aspect", bool), ("text_family", str),
                         ("text_size", int), ("text_bold", bool), ("text_italic", bool), ("text_align", str),
                         ("text_aa", bool), ("strength", float), ("tone", str), ("sponge", str),
                         ("bg_sampling", str), ("bg_limits", str), ("bg_tolerance", int), ("protect_fg", bool),
                         ("corner_radius", int), ("sides", int), ("star_points", int), ("star_inner", float),
                         ("custom_shape", str), ("symmetry", str), ("sym_count", int),
                         ("sym_mirror", bool), ("object_mode", str), ("gradient_reverse", bool),
                         ("fill_source", str)) + tuple(brushes.TYPES.items()):
            v = s.value("tools/" + key)
            if v is not None:
                try:
                    setattr(o, key, (v in (True, "true", "1")) if typ is bool else typ(v))
                except (TypeError, ValueError):
                    pass
        for key in ("primary", "secondary"):
            v = s.value("tools/" + key)
            if v and QColor(v).isValid():
                setattr(o, key, QColor(v))
        try:
            fp = patlib.clean_spec(json.loads(s.value("tools/fill_pattern") or "null"))
            o.fill_pattern = {"pattern": fp["pattern"], "image": fp["image"]}
        except (TypeError, ValueError):
            pass
        if o.fill_source not in ("fg", "pattern"):
            o.fill_source = "fg"
        g = gradlib.from_json(s.value("tools/gradient_def") or "")
        if g is not None:
            o.gradient_def = g
        elif o.gradient_transparent:        # the old "Foreground to transparent" box
            o.gradient_def = gradlib.builtin("Foreground to Transparent")

    def _save_tool_settings(self):
        o = self.opts
        for key in ("size", "hardness", "opacity", "tolerance", "contiguous", "sample_merged", "line_width",
                    "shape_mode", "gradient", "gradient_transparent", "antialias", "show_controls",
                    "keep_aspect", "text_family", "text_size", "text_bold", "text_italic", "text_align", "text_aa",
                    "strength", "tone", "sponge", "bg_sampling", "bg_limits", "bg_tolerance", "protect_fg",
                    "corner_radius", "sides", "star_points", "star_inner", "custom_shape", "symmetry", "sym_count",
                    "sym_mirror", "object_mode", "gradient_reverse", "fill_source") + tuple(brushes.TYPES):
            self.settings.setValue("tools/" + key, getattr(o, key))
        self.settings.setValue("tools/primary", o.primary.name())
        self.settings.setValue("tools/gradient_def", gradlib.to_json(o.gradient_def))
        self.settings.setValue("tools/fill_pattern", json.dumps(o.fill_pattern))
        self.settings.setValue("tools/secondary", o.secondary.name())

    # ------------------------------------------------------------ documents
    def add_document(self, doc, fit=True):
        v = CanvasView(doc, self.opts, self.view_prefs)
        v.pixel_grid = self.act_grid.isChecked()
        v.set_tool(self.tool)
        v.zoom_changed.connect(lambda z, v=v: v is self.view and self._update_zoom_label())
        v.cursor_info.connect(lambda s, v=v: v is self.view and self.st_cursor.setText(s))
        v.brush_size_wheeled.connect(lambda v=v: v is self.view and self._build_options())
        v.tool_hint.connect(self.hint)
        v.crop_state.connect(self._crop_state)
        v.transform_state.connect(lambda on, v=v: v is self.view and self._build_options())
        v.warp_changed.connect(lambda v=v: v is self.view and self._build_options())
        v.text_state.connect(lambda on, v=v: v is self.view and QTimer.singleShot(0, self._build_options))
        doc.layers_changed.connect(lambda v=v: v is self.view and self._text_bar_check())
        doc.dirty_changed.connect(lambda d, v=v: self._update_tab_title(v))
        doc.notice.connect(lambda msg, v=v: v is self.view and self.hint(msg))
        doc.history_changed.connect(self._update_actions)
        doc.recovery_key = reclib.new_key()
        doc.autosave_due = None                 # when its oldest change not yet in a recovery copy was made
        doc.history_changed.connect(lambda doc=doc: self._autosave_mark(doc))
        doc.dirty_changed.connect(lambda on, doc=doc: on or self._autosave_clean(doc))
        doc.selection_changed.connect(self._update_actions)
        doc.layers_changed.connect(self._update_actions)
        doc.paths_changed.connect(lambda v=v: v is self.view and self._update_path_actions())
        doc.size_changed.connect(self._update_status)
        i = self.tabs.addTab(v, doc.title())
        self.tabs.setCurrentIndex(i)
        self._update_tab_title(v)
        self.stack.setCurrentWidget(self.tabs)
        if fit:
            QTimer.singleShot(0, lambda: v.fit(cap=1.0))
        return v

    def _update_tab_title(self, v):
        i = self.tabs.indexOf(v)
        if i < 0:
            return
        t = v.doc.title() + (" •" if v.doc.dirty else "")
        self.tabs.setTabText(i, t)
        link = self._smart_link(v.doc)
        self.tabs.setTabToolTip(i, f"A smart object's contents: Save (Ctrl+S) updates “{link[1].name}” in "
                                   f"{link[0].title()}" if link else (v.doc.path or "Not saved yet"))
        if v is self.view:
            self._update_window_title()

    def _update_window_title(self):
        d = self.doc
        self.setWindowTitle(f"{d.title()}{' •' if d.dirty else ''} — {APP_NAME}" if d else APP_NAME)

    def _doc_switched(self):
        d = self.doc
        self.layers.set_document(d)
        self.paths_panel.set_document(d)
        self.history.set_document(d)
        self.properties.set_document(d)
        if d is None:
            self.stack.setCurrentWidget(self.welcome)
            self._refresh_recent()
        self._update_actions()
        self._update_status()
        self._update_zoom_label()
        self._update_window_title()
        if self.view:
            self.view.setFocus()
        self._build_options()

    def _update_status(self):
        d = self.doc
        self.st_size.setText(f"{d.width} × {d.height} px" if d else "")
        if d is None:
            self.st_cursor.setText("")

    def _update_zoom_label(self):
        v = self.view
        self.zoom_label.setText(f"{v.zoom * 100:.0f}%" if v and v.zoom >= 0.1 else f"{v.zoom * 100:.1f}%" if v else "")

    def _update_actions(self):
        d = self.doc
        has = d is not None
        for a in self.actions():
            if a in (self.act_new, self.act_new_clip, self.act_open, self.act_quit, self.act_menu, self.act_shortcuts,
                     self.act_about, self.act_theme_toggle, self.act_fullscreen, self.act_grid) \
                    or a in self.view_pref_actions.values() \
                    or a in self.tool_actions.values() or a.text().startswith(("Tool ", "Cycle tool", "Swap", "Default",
                                                                              "Smaller", "Bigger", "Softer", "Harder",
                                                                              "Opacity")):
                continue
            a.setEnabled(has)
        if has:
            self.act_undo.setEnabled(d.can_undo())
            self.act_redo.setEnabled(d.can_redo())
            sel = d.has_selection()
            for a in (self.act_deselect, self.act_crop_sel, self.act_sel_inv, self.act_layer_from_sel,
                      self.act_stroke, self.act_caf, self.act_sel_grow, self.act_sel_shrink,
                      self.act_sel_feather):
                a.setEnabled(sel)
            self.act_sel_inv.setEnabled(True)
            self.act_merge_down.setEnabled(d.can_merge_down())
            self.act_merge_down.setText("&Merge Group" if d.layer.is_group else "&Merge Down")
            s0 = d.block_start(d.active)
            self.act_delete_layer.setEnabled(any(not x.is_group for k, x in enumerate(d.layers)
                                                 if k < s0 or k > d.active))
            self.act_ungroup.setEnabled(d.layer.is_group)
            self.act_clip.setText("Release &Clipping Mask" if d.layer.clip else "Create &Clipping Mask")
            self.act_clip.setEnabled(d.can_clip())
            grp = d.layer.is_group
            for a in (self.act_transform, self.act_warp, self.act_numeric_transform, self.act_layer_style,
                      self.act_mask_reveal,
                      self.act_mask_hide, self.act_lock_layer):
                a.setEnabled(not grp)
            self.act_lock_layer.setText("Unlock Transparent Pixels" if d.layer.locked else "Lock Transparent Pixels")
            has_mask = d.layer.mask is not None
            sel_word = "Selection" if sel else "All"
            self.act_mask_reveal.setText(f"&Reveal {sel_word}")
            self.act_mask_hide.setText(f"&Hide {sel_word}")
            for a in (self.act_mask_reveal, self.act_mask_hide):
                a.setEnabled(not has_mask and not d.layer.is_group)
            for a in (self.act_mask_edit, self.act_mask_disable, self.act_mask_apply, self.act_mask_delete,
                      self.act_mask_select):
                a.setEnabled(has_mask)
            self.act_mask_edit.setChecked(d.editing_mask)
            for a in (self.act_edit_text, self.act_rasterize_text):
                a.setEnabled(d.layer.text is not None)
            self.act_clear_style.setEnabled(d.layer.has_effects)
            adj = d.layer.adjust is not None
            is_fill = d.layer.fill is not None
            self.act_layer_style.setEnabled(not adj and not d.layer.is_group)
            self.act_edit_adjust.setEnabled(adj and adjlib.has_settings(d.layer.adjust["kind"]))
            self.act_edit_fill.setEnabled(is_fill)
            self.act_rasterize_fill.setEnabled(is_fill)
            self.act_to_smart.setEnabled(d.can_convert_to_smart())
            self.act_rasterize_smart.setEnabled(d.layer.smart is not None)
            self.act_edit_contents.setEnabled(d.layer.smart is not None)
            for a in (self.act_mask_edit, self.act_mask_apply, self.act_mask_delete):
                a.setEnabled(has_mask and not adj and not is_fill)
            self.act_mask_disable.setChecked(has_mask and not d.layer.mask_enabled)
            self._update_path_actions()
            self.act_deselect_layers.setEnabled(d.layer_selected)
            if not d.layer_selected:
                # nothing to act on until a layer is chosen (Free Transform of a path still works)
                for a in (self.act_dup_layer, self.act_delete_layer, self.act_merge_down, self.act_rename_layer,
                          self.act_raise, self.act_lower, self.act_group, self.act_ungroup, self.act_clip,
                          self.act_numeric_transform, self.act_warp, self.act_layer_flip_h, self.act_layer_flip_v,
                          self.act_layer_rot_cw, self.act_layer_rot_ccw, self.act_lock_layer, self.act_edit_text,
                          self.act_rasterize_text, self.act_layer_style, self.act_edit_adjust, self.act_clear_style,
                          self.act_edit_fill, self.act_rasterize_fill, self.act_to_smart, self.act_rasterize_smart,
                          self.act_edit_contents,
                          self.act_mask_reveal, self.act_mask_hide, self.act_mask_edit, self.act_mask_disable,
                          self.act_mask_apply, self.act_mask_delete, self.act_mask_select, self.act_layer_from_sel,
                          self.act_liquify, self.act_clear, self.act_fill_fg, self.act_fill_bg, self.act_caf,
                          self.act_fill_pattern,
                          self.act_stroke, self.act_cut, self.act_sel_opaque, *self.adjust_actions.values()):
                    a.setEnabled(False)
                if not (self.view is not None and self.view.transforming_path()):
                    self.act_transform.setEnabled(False)
        for a in self.theme_actions.values():
            a.setEnabled(True)

    def _update_path_actions(self):
        d = self.doc
        if d is None:
            return
        vp = d.vpath
        drawn = vp is not None and not pathlib.is_empty(vp)
        for a in (self.act_fill_path, self.act_stroke_path, self.act_path_sel):
            a.setEnabled(drawn)
        for a in (self.act_dup_path, self.act_rename_path, self.act_delete_path):
            a.setEnabled(vp is not None)
        self.act_sel_path.setEnabled(d.selection is not None)
        on_path = self.view is not None and self.view.transforming_path()
        self.act_transform.setText("Free Transform &Path" if on_path else "Free &Transform")
        self.act_transform.setEnabled(on_path or not d.layer.is_group)

    def hint(self, text):
        self.st_hint.setText(text)
        self.hint_timer.start()

    def _undo(self):
        v = self.view
        if v and v.text_edit is not None:
            if v.text_edit.undo():
                v._text_updated()
            return
        if v and v.xform is not None:
            v.cancel_transform()
            return
        if v and v.drag is not None:
            return
        if v and v.crop_rect is not None:
            v.cancel_crop()
            return
        self.doc.undo()

    def _redo(self):
        v = self.view
        if v and v.text_edit is not None:
            if v.text_edit.redo():
                v._text_updated()
            return
        if v and (v.drag is not None or v.xform is not None):
            return
        self.doc.redo()

    # ------------------------------------------------------------ files
    def new_image(self):
        clip = QGuiApplication.clipboard().image()
        clip_size = (clip.width(), clip.height()) if not clip.isNull() else None
        w = self.settings.value("new_w", 1920, type=int)
        h = self.settings.value("new_h", 1080, type=int)
        d = dlg.NewImageDialog(self, w, h, clip_size)
        if d.exec() != dlg.QDialog.Accepted:
            return
        w, h, bg = d.values()
        self.settings.setValue("new_w", w)
        self.settings.setValue("new_h", h)
        if bg == "secondary":
            bg = self.opts.secondary.name()
        doc = Document(w, h, bg)
        doc.base_label = "New"
        self.add_document(doc)

    def new_from_clipboard(self):
        img = QGuiApplication.clipboard().image()
        if img.isNull():
            self.hint("There's no image on the clipboard.")
            return
        doc = fileio.from_image(img)
        doc.base_label = "Paste"
        self.add_document(doc)

    def open_dialog(self):
        start = self.settings.value("last_dir", os.path.expanduser("~/Pictures"))
        paths, _ = QFileDialog.getOpenFileNames(self, "Open", start, fileio.open_filter())
        if paths:
            self.open_paths(paths)

    def open_paths(self, paths):
        for p in paths:
            p = os.path.abspath(p)
            for i in range(self.tabs.count()):
                v = self.tabs.widget(i)
                if v.doc.path and os.path.normcase(v.doc.path) == os.path.normcase(p):
                    self.tabs.setCurrentIndex(i)
                    break
            else:
                try:
                    QApplication.setOverrideCursor(Qt.WaitCursor)
                    try:
                        doc = fileio.load(p)
                    finally:
                        QApplication.restoreOverrideCursor()
                except Exception as e:
                    QMessageBox.warning(self, APP_NAME, f"Couldn't open {os.path.basename(p)}.\n\n{e}")
                    self._forget_recent(p)
                    continue
                self.add_document(doc)
                self._add_recent(p)
                self.settings.setValue("last_dir", os.path.dirname(p))

    @_need_doc
    def open_as_layers(self):
        start = self.settings.value("last_dir", os.path.expanduser("~/Pictures"))
        paths, _ = QFileDialog.getOpenFileNames(self, "Open as Layers", start, fileio.open_filter())
        for p in paths:
            try:
                if fileio.is_native(p):
                    img = fileio.load_ora(p).flattened()
                else:
                    img = fileio.read_image(p)
            except Exception as e:
                QMessageBox.warning(self, APP_NAME, f"Couldn't open {os.path.basename(p)}.\n\n{e}")
                continue
            self._place_as_layer(img, os.path.splitext(os.path.basename(p))[0], "Place Image")

    def _read_for_place(self, p):
        """The pixels of an image file to bring into this one (a layered .ora as it looks), or None."""
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                return fileio.load_ora(p).flattened() if fileio.is_native(p) else fileio.read_image(p)
            finally:
                QApplication.restoreOverrideCursor()
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"Couldn't open {os.path.basename(p)}.\n\n{e}")
            return None

    @_need_doc
    def place_embedded(self, paths=None):
        """File > Place Embedded (or Shift+drop files on the window): each image comes in as a smart object,
        centred and scaled down to fit if it's too big, then Free Transform starts on the last one so it can
        be sized and turned straight away. Returns the layers placed."""
        if paths is None:
            start = self.settings.value("last_dir", os.path.expanduser("~/Pictures"))
            paths, _ = QFileDialog.getOpenFileNames(self, "Place Embedded", start, fileio.open_filter())
        d = self.doc
        v = self.view
        if v is not None and v.xform is not None:
            v.apply_transform()              # finish a transform in progress first
        placed = []
        for p in paths:
            img = self._read_for_place(p)
            if img is None:
                continue
            layer = d.place_smart(img, os.path.splitext(os.path.basename(p))[0])
            if layer is not None:
                placed.append(layer)
                self.settings.setValue("last_dir", os.path.dirname(os.path.abspath(p)))
        if placed and self.view is not None:
            self.layers._settle()
            if self.view.begin_transform(whole=True):
                self.hint("Placed as a smart object: size and turn it, then Enter to apply (it stays sharp "
                          "if you resize it later).")
        return placed

    def _place_as_layer(self, img, name, label):
        d = self.doc
        layer = new_image(d.width, d.height)
        p = QPainter(layer)
        if d.has_selection():
            at = d.selection_bounds().center() - QPoint(img.width() // 2, img.height() // 2)
        else:
            at = QPoint((d.width - img.width()) // 2, (d.height - img.height()) // 2)
        p.drawImage(at, img)
        p.end()
        d.add_layer(name, layer, label=label)

    def _save_to(self, doc, path):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            if fileio.is_native(path):
                fileio.save_ora(doc, path)
            else:
                fileio.save_flat(doc, path)
        finally:
            QApplication.restoreOverrideCursor()

    def save(self, doc=None):
        doc = doc or self.doc
        if doc is None:
            return False
        if doc.smart_parent is not None:
            return self._save_smart_contents(doc)
        path = doc.path
        if not path:
            return self.save_as(doc)
        if not fileio.is_native(path) and len(doc.layers) > 1:
            box = QMessageBox(self)
            box.setAttribute(Qt.WA_DeleteOnClose)
            box.setWindowTitle(APP_NAME)
            box.setIcon(QMessageBox.Question)
            ext = os.path.splitext(path)[1].upper().lstrip(".")
            box.setText(f"{os.path.basename(path)} is a {ext} file, which can't hold layers.")
            box.setInformativeText("Save a layered copy (.ora) instead, or flatten the layers into the "
                                   f"{ext} file?")
            keep = box.addButton("Save Layered Copy…", QMessageBox.AcceptRole)
            flat = box.addButton(f"Flatten into {ext}", QMessageBox.DestructiveRole)
            box.addButton(QMessageBox.Cancel)
            box.setDefaultButton(keep)
            box.exec()
            if box.clickedButton() is keep:
                return self.save_as(doc, native=True)
            if box.clickedButton() is not flat:
                return False
        try:
            self._save_to(doc, path)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"Couldn't save {os.path.basename(path)}.\n\n{e}")
            return False
        doc.mark_saved()
        self.hint(f"Saved {os.path.basename(path)}")
        return True

    def save_as(self, doc=None, native=False):
        doc = doc or self.doc
        if doc is None:
            return False
        base = os.path.splitext(doc.path)[0] if doc.path else os.path.join(
            self.settings.value("last_dir", os.path.expanduser("~/Pictures")), "Untitled")
        multi = len(doc.layers) > 1
        default = ".ora" if (native or multi or not doc.path) else os.path.splitext(doc.path)[1]
        filters = fileio.SAVE_FILTER + ";;" + fileio.EXPORT_FILTER
        sel = fileio.SAVE_FILTER if default == ".ora" else next(
            (f for f in filters.split(";;") if "*" + default.lower() in f), fileio.SAVE_FILTER)
        path, chosen = QFileDialog.getSaveFileName(self, "Save As", base + default, filters, sel)
        if not path:
            return False
        if not os.path.splitext(path)[1]:
            path += ".ora" if "ora" in chosen else "." + chosen.split("*.")[1].split(" ")[0].rstrip(")")
        try:
            self._save_to(doc, path)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"Couldn't save {os.path.basename(path)}.\n\n{e}")
            return False
        if doc.smart_parent is not None:
            doc.smart_parent = None          # a copy saved as a file of its own is no longer the contents
            self.hint("Saved as a file of its own: this tab no longer updates the smart object.")
        doc.path = path
        doc.mark_saved()
        self._update_tab_title(self.tabs.widget(self._tab_of(doc)))
        self._add_recent(path)
        self.settings.setValue("last_dir", os.path.dirname(path))
        note = " (layers flattened)" if multi and not fileio.is_native(path) else ""
        self.hint(f"Saved {os.path.basename(path)}{note}")
        return True

    @_need_doc
    def export(self):
        doc = self.doc
        last = doc.export_path or (os.path.splitext(doc.path)[0] + ".png" if doc.path else os.path.join(
            self.settings.value("last_dir", os.path.expanduser("~/Pictures")), "Untitled.png"))
        ext = os.path.splitext(last)[1].lower()
        sel = next((f for f in fileio.EXPORT_FILTER.split(";;") if "*" + ext in f), "PNG (*.png)")
        path, chosen = QFileDialog.getSaveFileName(self, "Export As", last, fileio.EXPORT_FILTER, sel)
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += "." + chosen.split("*.")[1].split(" ")[0].rstrip(")")
        fmt = fileio.FLAT_SAVE.get(os.path.splitext(path)[1].lower(), "PNG")
        quality = 92
        if fmt in fileio.LOSSY:
            quality, ok = QInputDialog.getInt(self, "Export Quality", f"{fmt} quality (1–100):",
                                              self.settings.value("jpeg_quality", 92, type=int), 1, 100)
            if not ok:
                return
            self.settings.setValue("jpeg_quality", quality)
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                fileio.save_flat(doc, path, quality)
            finally:
                QApplication.restoreOverrideCursor()
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"Couldn't export.\n\n{e}")
            return
        doc.export_path = path
        self.hint(f"Exported {os.path.basename(path)}")

    def _smart_link(self, doc):
        """(parent document, its layer) for a smart object's contents whose smart object is still there."""
        if doc is None or doc.smart_parent is None:
            return None
        parent, uid = doc.smart_parent
        if self._tab_of(parent) < 0:
            return None
        i = parent.index_of(uid)
        if i is None or parent.layers[i].smart is None:
            return None
        return parent, parent.layers[i]

    @_need_doc
    def edit_smart_contents(self, index=None):
        """Layer > Smart Objects > Edit Contents (or double-click a smart object's thumbnail): its original
        pixels open in a tab of their own; Save there updates the smart object."""
        d = self.doc
        index = d.active if index is None else index
        l = d.layers[index]
        if l.smart is None:
            return None
        self.layers._settle()
        for v in self._views():               # already open: go to it
            if v.doc.smart_parent == (d, l.uid):
                self.tabs.setCurrentWidget(v)
                return v.doc
        src = l.smart["source"]
        child = Document(src.width(), src.height(), None)
        child.layers[0].image = QImage(src)
        child.layers[0].name = l.name
        child.name_hint = f"{l.name} (contents)"
        child.smart_parent = (d, l.uid)
        self.add_document(child)
        self.hint(f"Editing the contents of “{l.name}”. Save (Ctrl+S) to update it in {d.title()}, with its "
                  "transforms and filters.")
        return child

    def _save_smart_contents(self, doc):
        link = self._smart_link(doc)
        if link is None:
            r = QMessageBox.question(self, APP_NAME, "The smart object these contents came from isn't open any "
                                     "more (its image was closed, or the layer was deleted or rasterized).\n\n"
                                     "Save them as a file of their own instead?",
                                     QMessageBox.Save | QMessageBox.Cancel, QMessageBox.Save)
            return r == QMessageBox.Save and self.save_as(doc)
        parent, layer = link
        img = doc.flattened()
        if img.width() < 1 or img.height() < 1:
            return False
        parent.set_smart_source(img, parent.index_of(layer.uid))
        doc.mark_saved()
        self.hint(f"Updated “{layer.name}” in {parent.title()}.")
        return True

    def _tab_of(self, doc):
        for i in range(self.tabs.count()):
            if self.tabs.widget(i).doc is doc:
                return i
        return -1

    def _confirm_close(self, v):
        if not v.doc.dirty:
            return True
        self.tabs.setCurrentWidget(v)
        r = QMessageBox.question(self, APP_NAME, f"Save changes to {v.doc.title()} before closing?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if r == QMessageBox.Save:
            return self.save(v.doc)
        return r == QMessageBox.Discard

    def close_tab(self, index=None):
        i = self.tabs.currentIndex() if index is None else index
        if i < 0:
            return True
        v = self.tabs.widget(i)
        if v.text_edit is not None:
            v.commit_text()
        if not self._confirm_close(v):
            return False
        self.recovery.drop(v.doc.recovery_key)       # saved or discarded: nothing to recover
        self.tabs.removeTab(i)
        v.doc.dispose()                               # otherwise the image and its history are never freed
        v.deleteLater()
        if self.tabs.count() == 0:
            self._doc_switched()
        return True

    def close_all(self):
        while self.tabs.count():
            if not self.close_tab(self.tabs.count() - 1):
                return False
        return True

    def closeEvent(self, e):
        if self._updating:  # unsaved work was already saved or discarded before the update started
            self.settings.setValue("geometry", self.saveGeometry())
            self.settings.setValue("sidebar/layout", self.sidebar.to_json())
            self.recovery.close()
            e.accept()
            return
        if not self.close_all():
            e.ignore()
            return
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("sidebar/layout", self.sidebar.to_json())
        self.recovery.close()                         # closed properly: nothing to recover next time
        e.accept()

    # ------------------------------------------------------------ crash recovery
    def _autosave_on(self):
        return self.act_autosave.isChecked()

    def _set_autosave(self, on):
        self.settings.setValue("autosave", on)
        if on:
            for v in self._views():
                self._autosave_mark(v.doc)
        else:
            for v in self._views():
                self.recovery.drop(v.doc.recovery_key)
                v.doc.autosave_due = None
            self.hint("Recovery copies are off: unsaved work will be lost if Easel crashes.")

    def _views(self):
        return [self.tabs.widget(i) for i in range(self.tabs.count())]

    def _autosave_mark(self, doc):
        if doc.dirty and doc.autosave_due is None:
            doc.autosave_due = time.monotonic()

    def _autosave_clean(self, doc):
        """Saved (or undone back to the saved state): its recovery copy isn't needed."""
        doc.autosave_due = None
        self.recovery.drop(doc.recovery_key)

    def _autosave_meta(self, doc):
        return dict(title=doc.title(), path=doc.path)

    def _autosave_tick(self, force=False):
        """Write a recovery copy of one image whose changes are old enough, unless something is mid-way
        (a brush stroke, text being typed). Runs every few seconds; one image at a time."""
        if not self._autosave_on() or self.recovery.busy:
            return
        now = time.monotonic()
        for v in self._views():
            doc = v.doc
            if not doc.dirty or doc.autosave_due is None:
                continue
            if not force and now - doc.autosave_due < self.autosave_secs:
                continue
            if v.drag is not None or v.text_edit is not None:
                continue                              # wait for the stroke or the text to be finished
            if self.recovery.write(doc.recovery_key, doc, self._autosave_meta(doc)):
                doc.autosave_due = None
            return

    def _autosave_written(self, key, ok):
        if ok:
            return
        for v in self._views():                       # try again later
            if v.doc.recovery_key == key and v.doc.dirty and v.doc.autosave_due is None:
                v.doc.autosave_due = time.monotonic()

    def _offer_recovery(self, manual=False):
        """Offer back what an Easel that didn't close properly left behind."""
        entries = reclib.orphaned(exclude=self.recovery.dir)
        if not entries:
            if manual:
                self.hint("There are no unsaved images to recover.")
            return
        dd = dlg.RecoveryDialog(self, entries, crashed=not manual)
        dd.exec()
        chosen = dd.selected()
        if dd.choice == "discard" and chosen:
            n = len(chosen)
            r = QMessageBox.question(self, APP_NAME,
                                     f"Delete the recovered {'copy' if n == 1 else f'copies of {n} images'}? "
                                     "This can't be undone.",
                                     QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
            if r == QMessageBox.Yes:
                for e in chosen:
                    reclib.discard(e)
                self.hint(f"Deleted {n} recovered {'copy' if n == 1 else 'copies'}.")
            return
        if dd.choice != "restore":
            return
        restored = 0
        for e in chosen:
            try:
                doc = fileio.load_ora(e["ora"])
            except Exception as ex:
                log(f"Couldn't restore {e.get('ora')}: {ex}")
                QMessageBox.warning(self, APP_NAME, f"Couldn't restore {e.get('title') or 'an image'}.\n\n{ex}")
                continue
            doc.path = e.get("path") or None
            doc.name_hint = None if doc.path else (e.get("title") or None)
            doc.base_label = "Recovered"
            doc.save_point = -1                       # unsaved until it's saved somewhere
            doc.set_dirty(True)
            self.add_document(doc)
            # it now belongs to this session: copy it here first, then let the old copy go
            if self.recovery.write_now(doc.recovery_key, doc, self._autosave_meta(doc)):
                reclib.discard(e)
            restored += 1
        if restored:
            self.hint(f"Restored {restored} image{'s' if restored != 1 else ''}. Save to keep "
                      f"{'it' if restored == 1 else 'them'}.")

    # recent files
    def _recent(self):
        r = self.settings.value("recent", []) or []
        return [r] if isinstance(r, str) else list(r)

    def _add_recent(self, p):
        r = [x for x in self._recent() if os.path.normcase(x) != os.path.normcase(p)]
        self.settings.setValue("recent", ([p] + r)[:12])
        self._refresh_recent()

    def _forget_recent(self, p):
        self.settings.setValue("recent", [x for x in self._recent() if x != p])
        self._refresh_recent()

    def _refresh_recent(self):
        if hasattr(self, "welcome"):
            self.welcome.refresh([p for p in self._recent() if os.path.exists(p)])

    def _fill_recent_menu(self):
        m = self.recent_menu
        m.clear()
        r = self._recent()
        for p in r:
            a = m.addAction(os.path.basename(p))
            a.setToolTip(p)
            a.triggered.connect(lambda c=False, p=p: self.open_paths([p]))
        if not r:
            a = m.addAction("(none)")
            a.setEnabled(False)
        else:
            m.addSeparator()
            m.addAction("Clear List", lambda: (self.settings.setValue("recent", []), self._refresh_recent()))

    # drag & drop
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasImage():
            e.acceptProposedAction()

    def dropEvent(self, e):
        md = e.mimeData()
        paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
        if paths and self.doc is not None and e.modifiers() & Qt.ShiftModifier:
            self.place_embedded(paths)       # Shift+drop: into the open image as smart objects
        elif paths:
            self.open_paths(paths)
        elif md.hasImage():
            img = QImage(md.imageData())
            if self.doc:
                self._place_as_layer(img, "Dropped image", "Place Image")
            else:
                self.add_document(fileio.from_image(img))

    # ------------------------------------------------------------ edit
    def _selected_pixels(self, merged=False):
        d = self.doc
        if merged:
            src = d.composite()
        elif d.layer.is_group:
            src = d.composite_group(d.active)    # a group copies as it looks
        else:
            src = d.target
        r = d.selection_bounds()
        if r.isEmpty():
            return None
        out = new_image(r.width(), r.height())
        p = QPainter(out)
        p.translate(-r.x(), -r.y())
        if d.selection is not None:
            p.setClipPath(d.selection)
        p.drawImage(0, 0, src)
        p.end()
        return out

    @_need_doc
    def copy(self, merged=False):
        img = self._selected_pixels(merged)
        if img is not None:
            QGuiApplication.clipboard().setImage(img)
            self.hint("Copied" + (" (all visible layers)" if merged else ""))

    @_need_doc
    def cut(self):
        self.copy()
        self.clear(label="Cut")

    def paste(self):
        img = QGuiApplication.clipboard().image()
        if img.isNull():
            self.hint("There's no image on the clipboard.")
            return
        if self.doc is None:
            self.new_from_clipboard()
            return
        self._place_as_layer(img.convertToFormat(ops.LAYER_FORMAT), "Pasted", "Paste")

    @_need_pixels
    def clear(self, label="Clear"):
        d = self.doc
        d.checkpoint(label)
        img = QImage(d.target)
        p = QPainter(img)
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        if d.selection is not None:
            p.setClipPath(d.selection)
        p.fillRect(d.rect, Qt.transparent)
        p.end()
        d.set_layer_image(img)

    @_need_doc
    def delete_key(self):
        """Delete: with a selection (or while editing a mask) clear those pixels, otherwise delete the
        active layer. In the Layers panel it always deletes the layer. The last layer can't be deleted,
        so it is cleared instead."""
        d = self.doc
        if not d.layer_selected:
            self.no_layer_hint()
            return
        f = QApplication.focusWidget()
        in_layers = f is not None and (f is self.layers or self.layers.isAncestorOf(f))
        if in_layers:
            if not d.delete_layer():
                self.clear()
        elif d.selection is not None or d.editing_mask or not d.delete_layer():
            self.clear()

    @_need_pixels
    def fill_selection(self, background):
        d = self.doc
        color = self.opts.secondary if background else self.opts.primary
        d.checkpoint("Fill")
        img = QImage(d.target)
        p = QPainter(img)
        if d.selection is not None:
            p.setClipPath(d.selection)
        if d.target_locked:
            p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
        p.fillRect(d.rect, color)
        p.end()
        d.set_layer_image(img)

    def _pattern_filled(self, values, base=None):
        """What Fill with Pattern makes of the current layer (or mask): the pattern over the selection (or
        everything)."""
        d = self.doc
        img = QImage(base if base is not None else d.target)
        pat = patlib.render_image(values["spec"], d.width, d.height, values["scale"])
        p = QPainter(img)
        if d.selection is not None:
            p.setClipPath(d.selection)
        if d.target_locked:
            p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
        p.setOpacity(values["opacity"])
        p.drawImage(0, 0, pat)
        p.end()
        return img

    @_need_pixels
    def fill_with_pattern(self):
        """Edit > Fill with Pattern: the selection (or the whole layer) filled with a pattern, previewed."""
        from .patternui import PatternFillDialog
        d = self.doc
        l = d.layer
        last = getattr(self, "_last_pattern_fill", None)
        dd = PatternFillDialog(self, self.pattern_store, last, self.opts.primary, self.opts.secondary)
        on_mask = l.editing_mask
        orig = l.mask if on_mask else l.image

        def put(img):
            if on_mask:
                l.mask = img
            else:
                l.image = img
            d.changed.emit(QRect())

        def show(values):
            put(self._pattern_filled(values, orig) if values else orig)
        dd.preview.connect(show)
        ok = dd.exec() == dlg.QDialog.Accepted
        put(orig)
        if ok:
            values = dd.values()
            self._last_pattern_fill = values
            img = self._pattern_filled(values)
            d.checkpoint("Fill with Pattern")
            d.set_layer_image(img)

    @_need_doc
    def define_pattern(self):
        """Edit > Define Pattern: the selected area (or the whole canvas) of the current layer, kept as a
        pattern you can fill with. A layer with nothing of its own to give (a group, a fill or adjustment layer,
        or none chosen) gives what you see."""
        from .patternui import _ask_name
        d = self.doc
        rect = d.selection_bounds()
        if rect.isEmpty():
            self.hint("The selection is empty. Select the area to make a pattern of.")
            return None
        if max(rect.width(), rect.height()) > patlib.MAX_SIDE:
            self.hint(f"A pattern can be up to {patlib.MAX_SIDE} × {patlib.MAX_SIDE} pixels. Select a smaller area "
                      f"(this one is {rect.width()} × {rect.height()}).")
            return None
        l = d.layer
        own = d.layer_selected and not l.is_group and l.adjust is None and l.fill is None
        arr = ops.to_array(l.masked_image() if own else d.composite())
        arr = arr[rect.y():rect.y() + rect.height(), rect.x():rect.x() + rect.width()]
        if not arr[..., 3].any():
            self.hint("There's nothing there to make a pattern of: the area is empty on this layer.")
            return None
        name = _ask_name("Define Pattern", "Pattern name:", self.pattern_store.unique_name(), self)
        if name is None:
            return None
        i = self.pattern_store.add(patlib.make_image(name.strip() or self.pattern_store.unique_name(), arr))
        self.hint(f"“{self.pattern_store.items[i]['name']}” is in your patterns: use it with Edit → Fill with "
                  "Pattern, the Paint Bucket, fill layers or Pattern Overlay.")
        return i

    @_need_pixels
    def content_aware_fill(self):
        """Edit > Content-Aware Fill (Shift+Backspace): fill the selection with texture from around it."""
        import numpy as np
        from .fill import content_aware_fill
        from .heal import _premul, _straight, dilate
        from PySide6.QtWidgets import QProgressDialog
        d = self.doc
        sel = d.selection_mask()
        if sel is None or not sel.any():
            self.hint("Select the area to fill first: draw a selection a little bigger than what you want gone.")
            return
        l = d.layer
        if l.adjust is not None:
            self.hint("An adjustment layer has no pixels to fill. Pick a pixel layer, or fill on a new layer "
                      "from a pixel layer with Sample from: All layers.")
            return
        if l.editing_mask:
            self.hint("Content-Aware Fill works on pixels, not on a mask. Click the layer's thumbnail to edit "
                      "its pixels.")
            return
        if not l.visible:
            self.hint("The current layer is hidden.")
            return
        mask = sel.astype(np.float32) / 255.0
        hard = mask > 0.5
        target = ops.to_array(d.target)
        near = dilate(hard, 24) & ~hard
        empty = not near.any() or int(target[..., 3][near].max()) == 0
        dd = dlg.ContentAwareFillDialog(self, getattr(self, "_caf_opts", None), empty_layer=empty)
        if dd.exec() != dlg.QDialog.Accepted:
            return
        o = dd.values()
        if not empty:
            self._caf_opts = o
        if o["expand"]:
            mask = np.maximum(mask, dilate(hard, o["expand"]).astype(np.float32))
        src = ops.to_array(d.composite()) if o["all_layers"] else target
        h, w = mask.shape
        pd = QProgressDialog("Filling the selection…", "Cancel", 0, 1000, self)
        pd.setWindowTitle("Content-Aware Fill")
        pd.setWindowModality(Qt.WindowModal)
        pd.setMinimumDuration(300)
        pd.setAutoClose(False)

        def progress(f):
            pd.setValue(int(f * 1000))
            QApplication.processEvents()
            return not pd.wasCanceled()

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            out = content_aware_fill(src, mask, margin=max(h, w) if o["whole"] else None, progress=progress)
        finally:
            QApplication.restoreOverrideCursor()
            pd.close()
        if out is None:
            return                                         # cancelled
        m = mask[..., None]
        if o["new_layer"]:
            piece = out.copy()
            piece[..., 3] = np.clip(out[..., 3] * mask + 0.5, 0, 255).astype(np.uint8)
            d.add_layer("Content-Aware Fill", ops.to_qimage(piece),
                        label="Content-Aware Fill")
            return
        if o["all_layers"]:
            # the fill was made from everything visible: put it into this layer's selected area
            out = _straight(_premul(target) * (1 - m) + _premul(out) * m)
        if d.target_locked:
            out[..., 3] = target[..., 3]                     # transparency locked: only colours change
        d.checkpoint("Content-Aware Fill")
        d.set_layer_image(ops.to_qimage(out))

    # ------------------------------------------------------------ paths
    def _show_paths(self):
        self.sidebar.show_panel("paths")

    @_need_doc
    def new_path(self):
        self.doc.add_path()
        self._show_paths()
        self.hint("Draw on it with the Pen tool (P).")

    @_need_doc
    def duplicate_path(self):
        self.doc.duplicate_path()

    @_need_doc
    def delete_path(self):
        self.doc.delete_path()

    @_need_doc
    def rename_path(self):
        if self.doc.vpath is not None:
            self._show_paths()
            self.paths_panel.rename()

    @_need_doc
    def fill_path(self):
        self.view.fill_path()

    @_need_doc
    def stroke_path_brush(self):
        self.view.stroke_path("brush")

    @_need_doc
    def stroke_path(self):
        vp = self.doc.vpath
        if vp is None or pathlib.is_empty(vp):
            self.hint("Draw a path with the Pen tool first, or choose one in the Paths panel.")
            return
        dlgw = dlg.StrokePathDialog(self, getattr(self, "_stroke_tool", "brush"), self.opts.size,
                                    getattr(self, "_stroke_simulate", False))
        if dlgw.exec() != dlg.QDialog.Accepted:
            return
        tool, size, simulate = dlgw.values()
        self._stroke_tool, self._stroke_simulate = tool, simulate
        self.view.stroke_path(tool, size, simulate)

    @_need_doc
    def path_to_selection(self):
        if not self.doc.selection_from_path():
            self.hint("Draw a path with the Pen tool first, or choose one in the Paths panel.")

    @_need_doc
    def selection_to_path(self):
        if self.doc.path_from_selection() is None:
            self.hint("Make a selection first.")
            return
        self._show_paths()
        self.hint("Made a path from the selection. Adjust it with the Direct Selection tool (A).")

    @_need_pixels
    def stroke_selection(self):
        d = self.doc
        if d.selection is None:
            return
        w, ok = QInputDialog.getInt(self, "Stroke Selection", "Width (px) — uses the foreground colour:",
                                    self.opts.line_width, 1, 500)
        if not ok:
            return
        d.checkpoint("Stroke")
        img = QImage(d.target)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        from PySide6.QtGui import QPen
        p.strokePath(d.selection, QPen(self.opts.primary, w))
        p.end()
        d.set_layer_image(img)

    @_need_doc
    def layer_via_cut(self):
        d = self.doc
        if d.selection is None:
            return
        piece = new_image(d.width, d.height)
        p = QPainter(piece)
        p.setClipPath(d.selection)
        p.drawImage(0, 0, d.layer.image)
        p.end()
        d.checkpoint("Layer via Cut")
        img = QImage(d.layer.image)
        p = QPainter(img)
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.setClipPath(d.selection)
        p.fillRect(d.rect, Qt.transparent)
        p.end()
        d.layer.image = img
        d._drop_text(d.layer)
        from .document import Layer
        d.layers.insert(d.active + 1, Layer(d._unique_name("Layer"), piece))
        d.active += 1
        d.layers_changed.emit()
        d.changed.emit(QRect())

    # ------------------------------------------------------------ image
    @_need_doc
    def image_size(self):
        d = self.doc
        dd = dlg.ImageSizeDialog(self, d.width, d.height)
        if dd.exec() == dlg.QDialog.Accepted:
            w, h, smooth = dd.values()
            if (w, h) != (d.width, d.height):
                d.resize_image(w, h, smooth)

    @_need_doc
    def canvas_size(self):
        d = self.doc
        dd = dlg.CanvasSizeDialog(self, d.width, d.height)
        if dd.exec() == dlg.QDialog.Accepted:
            w, h, ax, ay, fill = dd.values()
            if fill == "secondary":
                fill = self.opts.secondary.name()
            if (w, h) != (d.width, d.height):
                d.resize_canvas(w, h, ax, ay, fill)

    @_need_doc
    def crop_to_selection(self):
        d = self.doc
        if d.selection is not None:
            d.crop(d.selection_bounds(), "Crop to Selection")

    @_need_doc
    def trim(self):
        d = self.doc
        r = d.trim_bounds()
        if r is None:
            self.hint("The image is completely transparent.")
        elif r != d.rect:
            d.crop(r, "Trim")
        else:
            self.hint("Nothing to trim.")

    # ------------------------------------------------------------ adjustments & filters
    def _filter_target(self):
        d = self.doc
        if not d.layer_selected:
            self.no_layer_hint()
            return None
        if d.layer.is_group:
            self.group_hint()
            return None
        if not d.layer.visible:
            self.hint("The current layer is hidden.")
            return None
        return ops.to_array(d.target), d.selection_mask()

    @_need_doc
    def select_and_mask(self):
        """Select > Select and Mask: refine the selection's edge in a window of its own."""
        from .selectmask import SelectMaskDialog
        d = self.doc
        l = d.layer
        can_layer = not l.is_group and l.adjust is None
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            everything = ops.to_array(d.composite())
            src = ops.to_array(l.image) if can_layer else everything
            dd = SelectMaskDialog(self, src, d.selection_mask(), self.settings, everything, can_layer)
        finally:
            QApplication.restoreOverrideCursor()
        if dd.exec() != dlg.QDialog.Accepted:
            return
        out = dd.output()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            alpha = dd.result_alpha()
            pixels = dd.result_pixels() if out.startswith("new_") else None
            d.apply_refined(alpha, out, pixels)
        finally:
            QApplication.restoreOverrideCursor()

    @_need_doc
    def color_range(self):
        """Select > Color Range: select pixels by colour, hue range or brightness."""
        d = self.doc
        arr = ops.to_array(d.composite())
        dd = dlg.ColorRangeDialog(self, arr, self.opts.primary)
        if dd.exec() != dlg.QDialog.Accepted:
            return
        mask, mode = dd.result()
        if not mask.any():
            if mode == "new":
                d.deselect()
            elif mode == "intersect":
                d.deselect()
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            path = mask_to_path(mask)
        finally:
            QApplication.restoreOverrideCursor()
        d.combine_selection(path, mode, "Color Range")

    def adjust(self, key):
        title, fn, params, checks = ADJUSTMENTS[key]
        if self._smart_target():
            vals = self._run_smart_filter(key)
            if vals is not None:
                self.doc.add_smart_filter(key, vals)
            return
        tgt = self._filter_target()
        if tgt is None:
            return
        arr, mask = tgt
        v = self.view
        if key == "curves":
            dd = dlg.CurvesDialog(self, arr, mask)
        elif key == "gradient_map":
            from .gradienteditor import GradientMapDialog
            dd = GradientMapDialog(self, self.gradient_store, None, self.opts.primary, self.opts.secondary)
        else:
            dd = dlg.AdjustDialog(self, title, params, checks)
        result = {}

        def preview(values):
            if not values:
                v._cancel_preview()
                return
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                out = ops.apply_masked(arr, fn(arr, **values), mask)
            finally:
                QApplication.restoreOverrideCursor()
            result["img"] = ops.to_qimage(out)
            result["values"] = values
            v._set_preview(result["img"])

        dd.preview.connect(preview)
        ok = dd.exec() == dlg.QDialog.Accepted
        if ok:
            vals = dd.values()
            if result.get("values") != vals:
                preview(vals)
            v._commit(title, result.get("img"))
        else:
            v._cancel_preview()

    def _smart_target(self):
        """Whether filters go to the current layer as smart filters (it's a smart object, its pixels chosen)."""
        d = self.doc
        if d is None or not d.layer_selected:
            return False
        l = d.layer
        if l.smart is None or l.editing_mask:
            return False
        self.layers._settle()
        if d.selection is not None:
            self.hint("Smart filters work on the whole smart object; the selection is left out.")
        return True

    def _run_smart_filter(self, kind, values=None, at=None, index=None):
        """A filter's window for a smart object, previewed on the canvas: a new filter on top, or (`at`) the
        filter at that place in its list. Returns the chosen settings, or None on Cancel."""
        import copy
        d = self.doc
        index = d.active if index is None else index
        l = d.layers[index]
        s = l.smart
        orig, orig_img = copy.deepcopy(s["filters"]), l.image
        below = orig[:at] if at is not None else orig
        arr = ops.to_array(smartlib.apply_filters(smartlib.render_placed(s, d.width, d.height), below))
        if kind == "curves":
            dd = dlg.CurvesDialog(self, arr, None, values=values)
        elif kind == "gradient_map":
            from .gradienteditor import GradientMapDialog
            dd = GradientMapDialog(self, self.gradient_store, values, self.opts.primary, self.opts.secondary)
        else:
            title, _fn, params, checks = ADJUSTMENTS[kind]
            dd = dlg.AdjustDialog(self, title, params, checks, values=values)
        dd.setWindowTitle(f"{smartlib.filter_title({'kind': kind})} (Smart Filter)")

        def show(vals):
            fl = copy.deepcopy(orig)
            if vals:
                if at is None:
                    fl.append(smartlib.new_filter(kind, vals))
                else:
                    fl[at]["params"] = copy.deepcopy(vals)
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                s["filters"] = fl
                l.image = smartlib.render(s, d.width, d.height)
            finally:
                QApplication.restoreOverrideCursor()
            d.changed.emit(QRect())
        dd.preview.connect(show)
        ok = dd.exec() == dlg.QDialog.Accepted
        s["filters"], l.image = orig, orig_img
        d.changed.emit(QRect())
        return dd.values() if ok else None

    def edit_smart_filter(self, i, index=None):
        """Change the settings of a smart object's filter i in its window."""
        import copy
        d = self.doc
        if d is None:
            return False
        index = d.active if index is None else index
        l = d.layers[index]
        if l.smart is None or not 0 <= i < len(l.smart["filters"]):
            return False
        f = l.smart["filters"][i]
        if not adjlib.has_settings(f["kind"]):
            return False
        vals = self._run_smart_filter(f["kind"], f["params"], at=i, index=index)
        if vals is None:
            return False
        fl = copy.deepcopy(l.smart["filters"])
        fl[i]["params"] = vals
        d.set_smart_filters(fl, index, f"Edit {smartlib.filter_title(f)}")
        return True

    @_need_doc
    def convert_to_smart(self):
        d = self.doc
        self.layers._settle()
        if not d.can_convert_to_smart():
            self.hint("Only a pixel or text layer can become a smart object.")
            return False
        if not d.convert_to_smart():
            self.hint("The layer is empty, so there's nothing to keep.")
            return False
        self.hint("Now a smart object: transform, warp and filter it as often as you like; it's redrawn from its "
                  "original pixels each time.")
        return True

    @_need_doc
    def liquify(self):
        """Filter > Liquify: push, twirl, pucker and bloat the layer's pixels in a window of its own."""
        from .liquifydlg import LiquifyDialog
        tgt = self._filter_target()
        if tgt is None:
            return
        arr, mask = tgt
        if mask is not None and not mask.any():
            self.hint("The selection is empty.")
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            dd = LiquifyDialog(self, arr, self.settings, mask)
        finally:
            QApplication.restoreOverrideCursor()
        if dd.exec() != dlg.QDialog.Accepted:
            return
        out = dd.result_array()
        if out is None:
            return
        self.view._commit("Liquify", ops.to_qimage(ops.apply_masked(arr, out, mask)))

    @_need_doc
    def instant(self, key):
        title, fn = INSTANT[key]
        if self._smart_target():
            self.doc.add_smart_filter(key)
            return
        tgt = self._filter_target()
        if tgt is None:
            return
        arr, mask = tgt
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            out = ops.apply_masked(arr, fn(arr), mask)
        finally:
            QApplication.restoreOverrideCursor()
        self.view._commit(title, ops.to_qimage(out))

    # ------------------------------------------------------------ selection
    @_need_doc
    def select_opaque(self):
        d = self.doc
        a = ops.to_array(d.layer.image)[..., 3] > 0
        if not a.any():
            self.hint("The layer is empty.")
            return
        d.set_selection(mask_to_path(a), "Select Layer Pixels")

    @_need_doc
    def modify_selection(self, grow):
        d = self.doc
        if d.selection is None:
            return
        n, ok = QInputDialog.getInt(self, "Grow Selection" if grow else "Shrink Selection", "By (px):", 4, 1, 500)
        if not ok:
            return
        from PySide6.QtGui import QPainterPathStroker
        st = QPainterPathStroker()
        st.setWidth(2 * n)
        st.setJoinStyle(Qt.RoundJoin)
        ring = st.createStroke(d.selection)
        new = d.selection.united(ring) if grow else d.selection.subtracted(ring)
        d.set_selection(new.simplified(), "Grow" if grow else "Shrink")

    @_need_doc
    def feather_selection(self):
        d = self.doc
        if d.selection is None:
            return
        r, ok = QInputDialog.getInt(self, "Feather Selection",
                                    "Radius (px) — softens the edge for the next edit, then becomes a sharp "
                                    "selection again:", 8, 1, 250)
        if not ok:
            return
        # apply a feathered mask to the active layer contents as a one-off "soft delete outside" isn't
        # what users expect; instead store a soft mask that filters / fills use.
        import numpy as np
        m = d.selection_mask().astype(np.float32)[..., None]
        soft = ops.gaussian_blur_f(m, r)[..., 0]
        d.checkpoint("Feather")
        d._mask_cache = np.clip(soft + 0.5, 0, 255).astype(np.uint8)
        d._soft_selection = True
        d.selection_changed.emit()
        self.hint(f"Feathered by {r} px: adjustments and filters now fade out at the edge.")

    # ------------------------------------------------------------ layer masks
    @_need_pixels
    def add_mask(self, reveal=True):
        d = self.doc
        if d.layer.mask is not None:
            self.toggle_edit_mask(True)
            return
        d.add_mask(from_selection=True, reveal=reveal)
        self.hint("Editing the layer mask: paint black to hide, white to show. Ctrl+\\ switches back to the "
                  "layer's pixels.")

    @_need_doc
    def toggle_edit_mask(self, on=None):
        d = self.doc
        if d.layer.mask is None:
            return
        if on is None:
            on = not d.editing_mask
        d.set_edit_mask(on)
        self.hint("Editing the layer mask: black hides, white shows." if on else "Editing the layer's pixels.")

    # ------------------------------------------------------------ layers
    @_need_doc
    def free_transform(self):
        """Ctrl+T: the layer's pixels, or with a path tool, the active path (or its selected points)."""
        v = self.view
        if v is None:
            return
        if not v.transforming_path() and not self.doc.layer_selected:
            self.no_layer_hint()
            return
        if not v.transforming_path() and self.doc.layer.is_group:
            self.group_hint()
            return
        v.begin_transform()

    def warp_layer(self):
        """Edit → Warp: Free Transform, straight into bending the layer (or the selected pixels)."""
        v = self.view
        if v is None:
            return
        if not self.doc.layer_selected:
            self.no_layer_hint()
            return
        if self.doc.layer.is_group:
            self.group_hint()
            return
        if v.xform is None:
            # pixels, even with a path tool in hand
            tool, v.tool = v.tool, "move" if v.tool in ("pen", "path_select", "direct_select") else v.tool
            try:
                v.begin_transform()
            finally:
                v.tool = tool
        if v.can_warp():
            v.set_warp(True)

    @_need_pixels
    def transform(self):
        d = self.doc
        v = self.view
        b = QRectF(d.selection_bounds())
        c = b.center()
        dd = dlg.TransformDialog(self, d.has_selection())
        base = d.target

        def matrix(vals):
            return QTransform().translate(c.x() + vals["dx"], c.y() + vals["dy"]).rotate(vals["angle"]) \
                .scale(vals["sx"], vals["sy"]).translate(-c.x(), -c.y())

        def preview(vals):
            out = new_image(d.width, d.height)
            p = QPainter(out)
            if d.selection is not None:
                p.drawImage(0, 0, base)
                p.setClipPath(d.selection)
                p.setCompositionMode(QPainter.CompositionMode_Clear)
                p.fillRect(d.rect, Qt.transparent)
                p.setClipping(False)
                p.setCompositionMode(QPainter.CompositionMode_SourceOver)
                piece = new_image(d.width, d.height)
                q = QPainter(piece)
                q.setClipPath(d.selection)
                q.drawImage(0, 0, base)
                q.end()
            else:
                piece = base
            p.setRenderHint(QPainter.SmoothPixmapTransform, vals["smooth"])
            p.setTransform(matrix(vals))
            p.drawImage(0, 0, piece)
            p.end()
            v._set_preview(out)

        dd.preview.connect(preview)
        if dd.exec() == dlg.QDialog.Accepted:
            vals = dd.values()
            v._cancel_preview()
            if matrix(vals) != QTransform():
                d.transform_layer(matrix(vals), "Transform", vals["smooth"])
        else:
            v._cancel_preview()

    @_need_doc
    def new_adjustment_layer(self, kind):
        """Layer > New Adjustment Layer: add one above the active layer (shown only in the selection, if
        there is one) and set it up in its dialog; Cancel takes it away again."""
        d = self.doc
        if d is None:
            return
        self.layers._settle()
        d.add_adjustment_layer(kind)
        if adjlib.has_settings(kind) and not self.edit_adjustment(new=True):
            d.undo()
            d.redo_stack.pop()
            d.history_changed.emit()

    @_need_doc
    def new_fill_layer(self, kind):
        """Layer > New Fill Layer: a solid colour, gradient or pattern layer above the active layer (shown only in
        the selection, if there is one), set up in its window; Cancel takes it away again."""
        d = self.doc
        if d is None:
            return
        self.layers._settle()
        d.add_fill_layer(filllib.new(kind, fg=self.opts.primary, bg=self.opts.secondary))
        if not self.edit_fill(new=True):
            d.undo()
            d.redo_stack.pop()
            d.history_changed.emit()

    def edit_fill(self, index=None, new=False):
        """Change a fill layer's settings in its window, previewed on the canvas. Returns True on OK."""
        from .filldialog import FillDialog
        d = self.doc
        if d is None:
            return False
        index = d.active if index is None else index
        l = d.layers[index]
        if l.fill is None:
            return False
        d.set_active(index)
        orig, orig_img = filllib.copy_fill(l.fill), l.image
        dd = FillDialog(self, orig, self.gradient_store, self.opts.primary, self.opts.secondary, self.pattern_store)

        def show(fill):
            fill = fill or orig
            l.fill = filllib.copy_fill(fill)
            l.image = orig_img if fill == orig else filllib.render(fill, d.width, d.height)
            d.changed.emit(QRect())
        dd.preview.connect(show)
        ok = dd.exec() == dlg.QDialog.Accepted
        l.fill, l.image = orig, orig_img
        if ok and new:
            l.fill = dd.values()
            l.image = filllib.render(l.fill, d.width, d.height)
            d.layers_changed.emit()
        elif ok:
            d.set_fill(dd.values(), index)
        d.changed.emit(QRect())
        return ok

    def edit_adjustment(self, index=None, new=False):
        """Change an adjustment layer's settings in its dialog, previewed on the canvas. Returns True on OK."""
        d = self.doc
        if d is None:
            return False
        index = d.active if index is None else index
        l = d.layers[index]
        if l.adjust is None or not adjlib.has_settings(l.adjust["kind"]):
            return False
        d.set_active(index)
        kind, orig = l.adjust["kind"], adjlib.copy_adjust(l.adjust)
        if kind == "curves":
            dd = dlg.CurvesDialog(self, ops.to_array(d.composite_below(index)), None, values=orig["params"])
        elif kind == "gradient_map":
            from .gradienteditor import GradientMapDialog
            dd = GradientMapDialog(self, self.gradient_store, orig["params"], self.opts.primary, self.opts.secondary)
        else:
            title, _fn, params, checks = ADJUSTMENTS[kind]
            dd = dlg.AdjustDialog(self, title, params, checks, values=orig["params"])
        dd.setWindowTitle(f"{adjlib.title(orig)} (Adjustment Layer)")

        def show(values):
            l.adjust = adjlib.new(kind, values or orig["params"])
            d.changed.emit(QRect())
        dd.preview.connect(show)
        ok = dd.exec() == dlg.QDialog.Accepted
        l.adjust = orig
        if ok and new:
            l.adjust = adjlib.new(kind, dd.values())
            d.layers_changed.emit()
        elif ok:
            d.set_adjustment(dd.values(), index)
        d.changed.emit(QRect())
        return ok

    def layer_style(self, first=None, index=None):
        """Layer > Layer Style: add or change the active layer's effects, previewed on the canvas."""
        d = self.doc
        if d is None or (index is None and d.layer.is_group):
            return
        self.layers._settle()
        if index is not None:
            d.set_active(index)
        l = d.layer
        orig = fxlib.copy_effects(l.effects)
        dd = dlg.LayerStyleDialog(self, orig, first)

        def show(effects):
            l.effects = fxlib.copy_effects(orig if effects is None else effects)
            d.changed.emit(QRect())
        dd.preview.connect(show)
        ok = dd.exec() == dlg.QDialog.Accepted
        l.effects = orig
        if ok:
            d.set_effects(dd.effects())
        d.changed.emit(QRect())

    def edit_text(self, index=None):
        """Type into a text layer on the canvas (all of its text selected)."""
        d = self.doc
        index = d.active if index is None else index
        if d.layers[index].text is None:
            return
        if self.tool != "text":
            self.set_tool("text")
        self.view.begin_text(index=index, select_all=True)

    # the Text tool's options bar: what it shows and changes
    def _text_source(self):
        """(info, where) for the options bar: the text being typed, the active text layer, or the
        settings for new text."""
        v = self.view
        if v is not None and v.text_edit is not None:
            return v.text_edit.info, "editing"
        if v is not None and v.doc.layer.text is not None:
            return v.doc.layer.text, "layer"
        if v is not None:
            return v.new_text_info(), "new"
        o = self.opts
        info = textlib.default_info(o.primary, o.text_family or None, o.text_size)
        info.update(bold=o.text_bold, italic=o.text_italic, align=o.text_align, aa=o.text_aa)
        return info, "new"

    def _text_bar_key(self):
        v = self.view
        if v is None:
            return None
        return (id(v.doc), v.doc.active, v.doc.layer.text is not None, v.text_edit is not None)

    def _text_bar_check(self):
        # the active layer became / stopped being a text layer: show its settings
        if self.tool == "text" and getattr(self, "_text_bar_for", None) != self._text_bar_key():
            QTimer.singleShot(0, self._build_options)

    def text_style(self, refocus=True, **kw):
        """Apply a setting from the options bar to the text being typed, or to the active text layer, and
        remember it for new text."""
        o = self.opts
        names = {"family": "text_family", "size": "text_size", "bold": "text_bold", "italic": "text_italic",
                 "align": "text_align", "aa": "text_aa"}
        for k, val in kw.items():
            if k in names:
                setattr(o, names[k], val)
        v = self.view
        if v is None:
            return
        if v.text_edit is not None:
            v.set_text_style(**kw)
            if refocus:
                v.setFocus()
        elif v.doc.layer.text is not None:
            info = textlib.copy_info(v.doc.layer.text)
            info.update(kw)
            if any(info[k] != v.doc.layer.text[k] for k in kw):
                v.doc.set_text(info, label="Text Style", merge=True)

    def _text_color(self):
        info, where = self._text_source()
        if where == "new":
            c = QColorDialog.getColor(self.opts.primary, self, "Text Colour")
            if c.isValid():
                self.opts.set_color(c)
        else:
            c = QColorDialog.getColor(QColor(info["color"]), self, "Text Colour", QColorDialog.ShowAlphaChannel)
            if c.isValid():
                self.text_style(color=c.name(QColor.HexArgb))
        self._build_options()

    def _build_text_options(self, bar):
        info, where = self._text_source()
        self._text_bar_for = self._text_bar_key()
        font = QFontComboBox()
        font.setFixedWidth(180)
        font.setCurrentFont(QFont(info["family"]))
        font.setToolTip("Font")
        font.currentFontChanged.connect(lambda f: self.text_style(family=f.family()))
        bar.addWidget(font)
        size = QSpinBox()
        size.setRange(4, 2000)
        size.setSuffix(" px")
        size.setValue(int(info["size"]))
        size.setFixedWidth(84)
        size.setToolTip("Font size")
        size.valueChanged.connect(lambda val: self.text_style(refocus=False, size=val))
        size.editingFinished.connect(lambda: self.view and self.view.text_edit is not None and self.view.setFocus())
        if self.view is not None:
            self.view.doc.end_prop_edit()
        bar.addWidget(size)
        for key, label, tip in (("bold", "B", "Bold"), ("italic", "I", "Italic")):
            b = QToolButton()
            b.setText(label)
            b.setCheckable(True)
            b.setChecked(bool(info[key]))
            b.setToolTip(tip)
            f = b.font()
            f.setBold(key == "bold")
            f.setItalic(key == "italic")
            b.setFont(f)
            b.toggled.connect(lambda on, k=key: self.text_style(**{k: on}))
            bar.addWidget(b)
        align = QComboBox()
        for key, label in (("left", "Left"), ("center", "Center"), ("right", "Right")):
            align.addItem(label, key)
        align.setCurrentIndex(max(0, align.findData(info["align"])))
        align.setToolTip("Alignment")
        align.currentIndexChanged.connect(lambda i, c=align: self.text_style(align=c.currentData()))
        bar.addWidget(align)
        col = QToolButton()
        col.setObjectName("textColor")
        col.setFixedSize(28, 24)
        c = QColor(info["color"])
        col.setStyleSheet(f"QToolButton {{ background: {c.name()}; border: 1px solid #888; border-radius: 4px; }}")
        col.setToolTip("Text colour (for new text: the foreground colour)" if where == "new" else "Text colour")
        col.clicked.connect(self._text_color)
        bar.addWidget(col)
        aa = QCheckBox("Smooth")
        aa.setChecked(bool(info["aa"]))
        aa.setToolTip("Smooth (anti-aliased) edges")
        aa.toggled.connect(lambda on: self.text_style(aa=on))
        bar.addWidget(aa)
        bar.addSeparator()
        if where == "editing":
            ok = QPushButton("Done")
            ok.setToolTip("Finish typing (Esc, Ctrl+Enter or click outside the text)")
            ok.clicked.connect(lambda: self.view and self.view.commit_text())
            cancel = QPushButton("Cancel")
            cancel.setToolTip("Throw away this typing")
            cancel.clicked.connect(lambda: self.view and self.view.cancel_text())
            bar.addWidget(ok)
            bar.addWidget(cancel)
        else:
            bar.addWidget(HintLabel("Click to add text, or click text to edit it." if where == "new"
                                    else "Changes apply to the selected text layer. Click its text to type."))

    # ------------------------------------------------------------ view
    def toggle_grid(self):
        on = self.act_grid.isChecked()
        self.settings.setValue("pixel_grid", on)
        for i in range(self.tabs.count()):
            self.tabs.widget(i).pixel_grid = on
            self.tabs.widget(i).viewport().update()

    def _toggle_view_pref(self, key):
        on = self.view_pref_actions[key].isChecked()
        self.view_prefs.set(**{key: on})
        if key == "rulers" and on:
            self.hint("Drag from a ruler onto the image to add a guide. Drag a guide with the Move tool to move "
                      "it, or back onto a ruler to remove it.")

    def _view_prefs_changed(self):
        p = self.view_prefs
        for key, a in self.view_pref_actions.items():
            a.setChecked(getattr(p, key))
        for key in ("snap_guides", "snap_canvas", "snap_layers"):
            self.view_pref_actions[key].setEnabled(p.snap)
        for k, s, _d in VIEW_PREFS:
            self.settings.setValue(s, getattr(p, k))

    @_need_doc
    def new_guide(self):
        d = self.doc
        dlgw = dlg.NewGuideDialog(self, d.width, d.height, getattr(self, "_guide_orient", "v"))
        if dlgw.exec() != dlg.QDialog.Accepted:
            return
        orient, pos = dlgw.values()
        self._guide_orient = orient
        self.view_prefs.set(guides=True)
        d.add_guide(orient, pos)

    @_need_doc
    def clear_guides(self):
        if not self.doc.guides:
            self.hint("This image has no guides.")
            return
        self.doc.clear_guides()

    def toggle_fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def show_shortcuts(self):
        rows = [
            ("Tools", "V move · M marquee · L lasso · W magic wand · C crop · I eyedropper · B brush/pencil · "
                      "J spot healing · S clone · E eraser / background / magic eraser · R blur/sharpen/smudge · O dodge/burn/sponge · G bucket/gradient · T text · P pen · A path selection / direct selection · U shapes · H hand · Z zoom "
                      "(Shift+letter cycles a group)"),
            ("Brush", "[ / ] size · Shift+[ / ] hardness · 1–0 opacity · Alt+click picks a colour · "
                      "Shift+click draws a straight line"),
            ("Colours", "X swap · D default black/white · Alt+Backspace fill with foreground · "
                        "Ctrl+Backspace fill with background"),
            ("Selection", "Ctrl+A all · Ctrl+D deselect · Select › Color Range · Ctrl+Shift+I inverse · Shift adds · Alt subtracts · "
                          "Delete clears the selection"),
            ("Layers", "Ctrl+Shift+N new · Ctrl+J duplicate · Ctrl+Shift+J layer via cut · Ctrl+E merge down · "
                       "Ctrl+Shift+E merge visible · Delete deletes the layer (with no selection) · Ctrl+[ / ] move · Ctrl+T free transform · F2 rename · "
                       "Ctrl+\\ edit mask / pixels · Shift+click mask thumbnail turns it off"),
            ("Paths", "Pen: click for corners, drag for curves, click the first point to close, Enter finishes · "
                      "Ctrl edits points · Alt+click a point switches corner / curve · Ctrl+Enter loads the path "
                      "as a selection · Ctrl+T transforms the path (or the selected points)"),
            ("Adjust", "Ctrl+L levels · Ctrl+M curves · Ctrl+U hue/saturation · Ctrl+B colour balance · Ctrl+I invert · "
                       "Ctrl+Shift+U desaturate · Ctrl+Shift+L auto levels"),
            ("View", "Ctrl+wheel or Ctrl +/- zoom · Ctrl+0 fit · Ctrl+1 100% · hold Space to pan · F11 full screen · "
                     "Ctrl+R rulers · Ctrl+; guides · Ctrl+Alt+; lock guides · Ctrl+Shift+; snap"),
            ("File", "Ctrl+N new · Ctrl+O open · Ctrl+S save · Ctrl+Shift+S save as · Ctrl+Alt+S export · "
                     "Ctrl+V paste as layer · Ctrl+Alt+N new from clipboard"),
        ]
        html = "<table cellspacing=6>" + "".join(
            f"<tr><td valign=top><b>{a}</b></td><td>{b}</td></tr>" for a, b in rows) + "</table>"
        box = QMessageBox(self)
        box.setAttribute(Qt.WA_DeleteOnClose)
        box.setWindowTitle("Keyboard Shortcuts")
        box.setTextFormat(Qt.RichText)
        box.setText(html)
        box.exec()

    # ------------------------------------------------------------ updates
    UPDATE_REMIND_GAP = 12 * 3600  # automatic "update available" window: once per version every 12 hours

    def check_for_updates(self, manual=True):
        self._manual_update_check = manual
        if manual:
            self.hint("Checking for updates…")
        self.updater.check(thorough=manual)

    def _auto_update_check(self):
        """Runs at every start-up and every few hours while open. The first request reads the latest
        release's update.json, which has no rate limit; the GitHub API is used only when there's an update."""
        if not self.settings.value("auto_update", True, bool):
            return
        self.check_for_updates(manual=False)

    def _update_found(self, info):
        self.settings.setValue("last_update_check", time.time())  # failed checks don't count
        log(f"Update check: {info.version} available ({'manual' if self._manual_update_check else 'automatic'})")
        self.hint(f"{APP_NAME} {info.version} is available. Use Help > Check for Updates to install it.")
        if not self._manual_update_check:
            if self.settings.value("skip_version", "") == info.version:
                return
            # don't pop the window up on every start after "Remind Me Later"
            last_v = self.settings.value("reminded_version", "")
            last_t = float(self.settings.value("reminded_at", 0) or 0)
            if last_v == info.version and time.time() - last_t < self.UPDATE_REMIND_GAP:
                return
            self.settings.setValue("reminded_version", info.version)
            self.settings.setValue("reminded_at", time.time())
        d = dlg.UpdateDialog(info, current_version(), can_install=install_root() is not None, parent=self)
        d.exec()
        if d.choice == "skip":
            self.settings.setValue("skip_version", info.version)
        elif d.choice == "install":
            self._start_update_download(info)
        elif d.choice == "page" and info.page_url:
            QDesktopServices.openUrl(QUrl(info.page_url))

    def _update_none(self, latest):
        self.settings.setValue("last_update_check", time.time())
        log(f"Update check: up to date ({current_version()})")
        if self._manual_update_check:
            self.hint(f"{APP_NAME} is up to date.")
            QMessageBox.information(self, APP_NAME, f"You're up to date.\n\n{APP_NAME} {current_version()} "
                                                    f"is the latest version.")

    def _update_failed(self, msg):
        log(f"Update check failed: {msg}")
        if self._manual_update_check:
            self.hint("Couldn't check for updates.")
            QMessageBox.warning(self, APP_NAME, f"Couldn't check for updates.\n\n{msg}")

    def _start_update_download(self, info):
        from PySide6.QtWidgets import QProgressDialog
        self._update_info = info
        pd = QProgressDialog(f"Downloading {APP_NAME} {info.version}…", "Cancel", 0, 1000, self)
        pd.setWindowTitle(APP_NAME)
        pd.setWindowModality(Qt.WindowModal)
        pd.setMinimumDuration(0)
        pd.setAutoClose(False)
        pd.setAutoReset(False)
        pd.canceled.connect(self.updater.cancel)
        pd.setValue(0)
        self._update_progress_dlg = pd
        self.updater.download(info)

    def _update_progress(self, done, total):
        pd = getattr(self, "_update_progress_dlg", None)
        if pd is not None and total:
            pd.setValue(int(done * 1000 / total))
            pd.setLabelText(f"Downloading {APP_NAME} {self._update_info.version}…  "
                            f"{done / 1048576:.1f} of {total / 1048576:.1f} MB")

    def _close_update_progress(self):
        pd = getattr(self, "_update_progress_dlg", None)
        if pd is not None:
            pd.canceled.disconnect()
            pd.close()
            pd.deleteLater()
        self._update_progress_dlg = None

    def _update_download_failed(self, msg):
        self._close_update_progress()
        if msg:
            log(f"Update download failed: {msg}")
            QMessageBox.warning(self, APP_NAME, f"The update couldn't be downloaded.\n\n{msg}")

    def _update_downloaded(self, result):
        self._close_update_progress()
        # save (or deliberately discard) unsaved work before Easel closes for the update
        for i in range(self.tabs.count()):
            v = self.tabs.widget(i)
            if v.doc.dirty and not self._confirm_close(v):
                QMessageBox.information(self, APP_NAME, "Update postponed. Use Help > Check for Updates "
                                                        "when you're ready.")
                return
        kind, path, sha, version = result
        try:
            if kind == "package":
                launch_app_update(path, sha, install_root(), version)
            else:
                launch_installer(path, install_root())
        except Exception as e:
            log(f"Couldn't start the update: {e}")
            QMessageBox.critical(self, APP_NAME, f"Couldn't start the update:\n\n{e}")
            return
        log(f"Installing {version} ({kind})")
        self._updating = True
        self.close()

    def about(self):
        QMessageBox.about(self, f"About {APP_NAME}",
                          f"<h3>{APP_NAME} {APP_VERSION}</h3><p>A lightweight image editor for Windows: layers, "
                          "blend modes, selections, brushes, adjustments and filters.</p>"
                          "<p>Saves layered work as OpenRaster (.ora), which GIMP and Krita also open.</p>"
                          "<p>Free and open source (AGPL-3.0). Built with Qt for Python and NumPy.</p>")


def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Easel.Image.1")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setStyle("Fusion")
    win = MainWindow()
    win.show()
    files = [a for a in sys.argv[1:] if os.path.exists(a)]
    if files:
        win.open_paths(files)
    return app.exec()
