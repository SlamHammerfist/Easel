"""Opening and saving: flat images through Qt, layered documents as OpenRaster (.ora), which GIMP,
Krita and MyPaint also read and write."""
import json
import os
import zipfile
from concurrent.futures import ThreadPoolExecutor
import xml.etree.ElementTree as ET

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage, QImageReader, QPainter

from .document import BLEND_ORA, ORA_BLEND, PASS, Document, Layer, new_group, new_image, new_mask
from . import adjustments as adjlib
from . import fills as filllib
from . import smart as smartlib
from . import fx as fxlib
from . import paths as pathlib
from . import text as textlib
from .imageops import LAYER_FORMAT

NATIVE_EXT = ".ora"
MAX_SIDE = 30000             # the biggest image Easel makes (New Image, Image Size, Canvas Size)
MAX_PART = 2 << 30           # a part of an .ora bigger than this unpacked isn't read (a "zip bomb")
# Qt won't decode an image over 256 MB unless told otherwise, so a big image (about 8000 x 8000 and up)
# Easel saved itself wouldn't open again. Allow up to the biggest image Easel makes.
QImageReader.setAllocationLimit(MAX_SIDE * MAX_SIDE * 4 // (1 << 20) + 64)
FLAT_SAVE = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".bmp": "BMP", ".webp": "WEBP",
             ".tif": "TIFF", ".tiff": "TIFF", ".gif": "GIF", ".ico": "ICO"}
LOSSY = {"JPEG", "WEBP"}
NO_ALPHA = {"JPEG", "BMP"}


def open_filter():
    exts = sorted({"*." + bytes(f).decode() for f in QImageReader.supportedImageFormats()} | {"*.ora"})
    return (f"Images ({' '.join(exts)});;OpenRaster (*.ora);;PNG (*.png);;JPEG (*.jpg *.jpeg);;"
            "WebP (*.webp);;All files (*)")


SAVE_FILTER = "OpenRaster - keeps layers (*.ora)"
EXPORT_FILTER = ("PNG (*.png);;JPEG (*.jpg *.jpeg);;WebP (*.webp);;BMP (*.bmp);;TIFF (*.tif *.tiff);;"
                 "GIF (*.gif);;Icon (*.ico)")


def is_native(path):
    return os.path.splitext(path)[1].lower() == NATIVE_EXT


def _check_size(w, h):
    if not (1 <= w <= MAX_SIDE and 1 <= h <= MAX_SIDE):
        raise IOError(f"It's {w} × {h} pixels; Easel opens images up to {MAX_SIDE} × {MAX_SIDE}.")


def read_image(path):
    reader = QImageReader(path)
    reader.setAutoTransform(True)   # honour EXIF orientation
    size = reader.size()
    if size.isValid():
        _check_size(size.width(), size.height())
    img = reader.read()
    if img.isNull():
        raise IOError(reader.errorString() or "Unsupported or damaged image")
    return img.convertToFormat(LAYER_FORMAT)


def load(path):
    if is_native(path):
        doc = load_ora(path)
    else:
        img = read_image(path)
        doc = Document(img.width(), img.height(), None)
        doc.layers = [Layer("Background", img)]
    doc.path = path
    doc.base_label = "Open"
    return doc


def from_image(img, name="Background"):
    img = img.convertToFormat(LAYER_FORMAT)
    doc = Document(img.width(), img.height(), None)
    doc.layers = [Layer(name, img)]
    return doc


# ---------------------------------------------------------------- OpenRaster
# OpenRaster has no layer masks, so Easel keeps them in its own namespaced attributes, which other
# programs ignore (they show the layer unmasked; mergedimage.png still shows the masked result).
EASEL_NS = "https://github.com/SlamHammerfist/Easel/ora"
ET.register_namespace("easel", EASEL_NS)
MASK_ATTR, MASK_ON_ATTR = f"{{{EASEL_NS}}}mask", f"{{{EASEL_NS}}}mask-enabled"
TEXT_ATTR = f"{{{EASEL_NS}}}text"     # a text layer's settings as JSON (other programs see its pixels)
FX_ATTR = f"{{{EASEL_NS}}}effects"   # the layer style as JSON (other programs show the layer without it)
ADJ_ATTR = f"{{{EASEL_NS}}}adjustment"  # an adjustment layer's kind and settings (elsewhere: an empty layer)
FILL_ATTR = f"{{{EASEL_NS}}}fill"      # a fill layer's kind and settings (other programs see its pixels)
SMART_ATTR = f"{{{EASEL_NS}}}smart"    # a smart object's placement and filters (other programs see its pixels)
SMART_SRC_ATTR = f"{{{EASEL_NS}}}smart-src"   # ... and where its original pixels are kept in the file
COLLAPSED_ATTR = f"{{{EASEL_NS}}}collapsed"  # a group folded away in the Layers panel
CLIP_ATTR = f"{{{EASEL_NS}}}clip"     # clipping mask (other programs show the layer unclipped)
GUIDES_ATTR = f"{{{EASEL_NS}}}guides"  # guide lines as JSON [["h", y], ["v", x], ...] on <image>
PATHS_ATTR = f"{{{EASEL_NS}}}paths"    # vector paths (Pen tool) as JSON, see paths.py, on <image>

def _workers():
    return max(1, min(8, (os.cpu_count() or 2)))


def _decode(data):
    """A picture from a file's bytes (a null QImage if it can't be read). Through QImageReader, which lets
    other threads run while it decodes, so the layers of an .ora are read side by side."""
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.ReadOnly)
    img = QImageReader(buf).read()
    buf.close()
    return img


def _png_bytes(img):
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba)


def save_ora(doc, path):
    tmp = path + ".easel-tmp"
    root = ET.Element("image", w=str(doc.width), h=str(doc.height), version="0.0.3")
    if getattr(doc, "guides", None):
        root.set(GUIDES_ATTR, json.dumps([[o, v] for o, v in doc.guides]))
    if getattr(doc, "paths", None):
        root.set(PATHS_ATTR, json.dumps(pathlib.to_json(doc.paths), separators=(",", ":")))
    stack = ET.SubElement(root, "stack")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "image/openraster", compress_type=zipfile.ZIP_STORED)
        parents = {None: stack}       # group uid -> its <stack>
        pngs = []                     # (name in the file, picture): compressed together at the end
        for i, l in enumerate(reversed(doc.layers)):  # ORA lists the top layer first
            stack = parents.get(l.parent, parents[None])
            if l.is_group:
                attrs = {"name": l.name, "x": "0", "y": "0", "opacity": f"{l.opacity:.3f}",
                         "visibility": "visible" if l.visible else "hidden",
                         "composite-op": "svg:src-over" if l.blend == PASS else BLEND_ORA.get(l.blend, "svg:src-over"),
                         "isolation": "auto" if l.blend == PASS else "isolate"}
                if l.collapsed:
                    attrs[COLLAPSED_ATTR] = "true"
                if l.clip:
                    attrs[CLIP_ATTR] = "true"
                parents[l.uid] = ET.SubElement(stack, "stack", attrs)
                continue
            src = f"data/layer{i}.png"
            pngs.append((src, l.image))
            attrs = {"name": l.name, "src": src, "x": "0", "y": "0", "opacity": f"{l.opacity:.3f}",
                     "visibility": "visible" if l.visible else "hidden",
                     "composite-op": BLEND_ORA.get(l.blend, "svg:src-over")}
            if l.locked:
                attrs["alpha-preserve"] = "true"
            if l.mask is not None:
                msrc = f"data/mask{i}.png"
                pngs.append((msrc, l.mask.convertToFormat(QImage.Format_Grayscale8)))
                attrs[MASK_ATTR] = msrc
                attrs[MASK_ON_ATTR] = "true" if l.mask_enabled else "false"
            if l.text is not None:
                attrs[TEXT_ATTR] = json.dumps(textlib.to_json(l.text), ensure_ascii=False)
            if l.has_effects:
                attrs[FX_ATTR] = fxlib.to_json(l.effects)
            if l.adjust is not None:
                attrs[ADJ_ATTR] = adjlib.to_json(l.adjust)
            if l.fill is not None:
                attrs[FILL_ATTR] = filllib.to_json(l.fill)
            if l.smart is not None:
                ssrc = f"data/smart{i}.png"
                pngs.append((ssrc, l.smart["source"]))
                attrs[SMART_ATTR] = smartlib.to_json(l.smart)
                attrs[SMART_SRC_ATTR] = ssrc
            if l.clip:
                attrs[CLIP_ATTR] = "true"
            ET.SubElement(stack, "layer", attrs)
        z.writestr("stack.xml", ET.tostring(root, encoding="utf-8", xml_declaration=True))
        merged = doc.flattened()
        pngs.append(("mergedimage.png", merged))
        pngs.append(("Thumbnails/thumbnail.png", merged.scaled(256, 256, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
        with ThreadPoolExecutor(_workers()) as ex:
            for (name, _), data in zip(pngs, ex.map(lambda job: _png_bytes(job[1]), pngs)):
                z.writestr(name, data, compress_type=zipfile.ZIP_STORED)
    os.replace(tmp, path)


def load_ora(path):
    with zipfile.ZipFile(path) as z:
        parts = {i.filename: i for i in z.infolist()}

        def read(name):
            """A part of the file, or None if it isn't there. Refuses parts too big to be real."""
            info = parts.get(name) if name else None
            if info is None:
                return None
            if info.file_size > MAX_PART:
                raise IOError(f"Part of the file ({name}) is too big to be real; the file may be damaged.")
            return z.read(info)

        stack_xml = read("stack.xml")
        if stack_xml is None:
            raise IOError("It isn't an OpenRaster image (it has no stack.xml).")
        root = ET.fromstring(stack_xml)
        try:
            w, h = int(float(root.get("w"))), int(float(root.get("h")))
        except (TypeError, ValueError, OverflowError):
            raise IOError("Its size is missing or unreadable; the file may be damaged.") from None
        _check_size(w, h)
        doc = Document(w, h, None)
        layers = []
        names = {el.get(a) for el in root.iter() for a in ("src", MASK_ATTR, SMART_SRC_ATTR) if el.get(a)}
        blobs = {n: read(n) for n in names}
        blobs = {n: b for n, b in blobs.items() if b}
        with ThreadPoolExecutor(_workers()) as ex:
            pictures = dict(zip(blobs, ex.map(_decode, blobs.values())))

        def picture(name):
            """(decoded picture or a null one, whether the file had data for it)"""
            p = pictures.get(name)
            return (p if p is not None else QImage()), name in blobs

        def walk(stack, parent=None):
            for el in stack:               # top first
                vis = el.get("visibility", "visible") != "hidden"
                op = float(el.get("opacity", "1"))
                if el.tag == "stack":      # a group: it comes before (above) its layers
                    g = new_group(el.get("name") or "Group")
                    g.parent, g.visible, g.opacity = parent, vis, max(0.0, min(1.0, op))
                    mode = el.get("composite-op", "svg:src-over")
                    if mode == "svg:src-over" and el.get("isolation", "auto") != "isolate":
                        g.blend = PASS
                    else:
                        g.blend = ORA_BLEND.get(mode, "normal")
                    g.collapsed = el.get(COLLAPSED_ATTR) == "true"
                    g.clip = el.get(CLIP_ATTR) == "true"
                    layers.append(g)
                    walk(el, g.uid)
                elif el.tag == "layer":
                    src = el.get("src")
                    img, had = picture(src)
                    if had:
                        if img.isNull():        # not silently blank: saving over it would lose the layer
                            raise IOError(f"The layer “{el.get('name') or src}” couldn't be read; "
                                          "the file may be damaged.")
                    canvas = new_image(w, h)
                    if not img.isNull():
                        p = QPainter(canvas)
                        p.drawImage(int(float(el.get("x", 0))), int(float(el.get("y", 0))), img)
                        p.end()
                    layer = Layer(el.get("name") or "Layer", canvas, vis, max(0.0, min(1.0, op)),
                                  ORA_BLEND.get(el.get("composite-op", "svg:src-over"), "normal"),
                                  el.get("alpha-preserve") == "true", parent=parent)
                    layer.clip = el.get(CLIP_ATTR) == "true"
                    msrc = el.get(MASK_ATTR)
                    m, had = picture(msrc)
                    if had:
                        if not m.isNull():
                            mask = new_mask(w, h)
                            p = QPainter(mask)
                            p.drawImage(int(float(el.get("x", 0))), int(float(el.get("y", 0))),
                                        m.convertToFormat(LAYER_FORMAT))
                            p.end()
                            layer.mask = mask
                            layer.mask_enabled = el.get(MASK_ON_ATTR, "true") != "false"
                    tj = el.get(TEXT_ATTR)
                    if tj:
                        try:
                            layer.text = textlib.from_json(json.loads(tj))
                        except (ValueError, TypeError, KeyError):
                            layer.text = None     # unreadable: keep it as a pixel layer
                    fj = el.get(FX_ATTR)
                    if fj:
                        try:
                            layer.effects = fxlib.from_json(fj)
                        except (ValueError, TypeError, AttributeError):
                            layer.effects = None
                    aj = el.get(ADJ_ATTR)
                    if aj:
                        try:
                            layer.adjust = adjlib.from_json(aj)
                        except (ValueError, TypeError, AttributeError):
                            layer.adjust = None
                        if layer.adjust is not None:
                            if layer.mask is None:
                                layer.mask = new_mask(w, h)
                            layer.edit_mask = True
                    sj, ssrc = el.get(SMART_ATTR), el.get(SMART_SRC_ATTR)
                    if sj and ssrc and layer.adjust is None:
                        src_img, _ = picture(ssrc)
                        layer.smart = smartlib.from_json(sj, src_img)     # None if unreadable: it stays as pixels
                        if layer.smart is not None:
                            layer.text = None
                            layer.image = smartlib.render(layer.smart, w, h)
                    fl = el.get(FILL_ATTR)
                    if fl and layer.adjust is None:
                        layer.fill = filllib.from_json(fl)      # None if unreadable: it stays as pixels
                        if layer.fill is not None:
                            layer.image = filllib.render(layer.fill, w, h)
                            if layer.mask is None:
                                layer.mask = new_mask(w, h)
                            layer.edit_mask = True
                    layers.append(layer)
        top = root.find("stack")
        walk(top if top is not None else [])
    if not any(not l.is_group for l in layers):
        layers.append(Layer("Background", new_image(w, h)))
    doc.layers = list(reversed(layers))
    doc.active = len(doc.layers) - 1
    gj = root.get(GUIDES_ATTR)
    if gj:
        try:
            doc.guides = [(str(o), float(v)) for o, v in json.loads(gj) if o in ("h", "v")]
        except (ValueError, TypeError):
            doc.guides = []
    pj = root.get(PATHS_ATTR)
    if pj:
        try:
            doc.paths = pathlib.from_json(json.loads(pj))
        except (ValueError, TypeError, AttributeError):
            doc.paths = []
    return doc


def save_flat(doc, path, quality=92, background="#ffffff"):
    fmt = FLAT_SAVE.get(os.path.splitext(path)[1].lower(), "PNG")
    img = doc.flattened(background if fmt in NO_ALPHA else None)
    if fmt in NO_ALPHA:
        img = img.convertToFormat(QImage.Format_RGB32)
    if fmt == "ICO" and max(img.width(), img.height()) > 256:
        img = img.scaled(256, 256, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    tmp = path + ".easel-tmp"
    if not img.save(tmp, fmt, quality if fmt in LOSSY else -1):
        if os.path.exists(tmp):
            os.remove(tmp)
        raise IOError(f"Could not write {fmt} file")
    os.replace(tmp, path)
    return fmt
