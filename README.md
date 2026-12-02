# Easel — a lightweight image editor for Windows

Edit photos and make images without Photoshop. Free and open source (AGPL-3.0). A sibling of Folio,
with the same look: a slim top bar with all menus behind ☰, a floating tool palette, and light / dark themes.

## Features

**Documents**
- Several images at once, each in its own tab with its own zoom and undo history
- Opens PNG, JPEG, WebP, BMP, GIF, TIFF, ICO and OpenRaster (.ora); drop files on the window to open them
- **Save** keeps layers in OpenRaster (.ora), which GIMP, Krita and MyPaint also open; **Export As** writes
  PNG, JPEG / WebP (with quality), BMP, TIFF, GIF or ICO
- New image presets (HD, 4K, A4/Letter @ 300 dpi, social sizes…), new from clipboard, open as layers
- History panel: click any step to go back to it

**Layers**
- Add, duplicate, delete, rename, drag to reorder, show/hide, opacity, lock transparent pixels
- 13 blend modes: Normal, Multiply, Screen, Overlay, Darken, Lighten, Color Dodge/Burn, Hard/Soft Light,
  Difference, Exclusion, Linear Dodge (Add)
- Merge down, merge visible, flatten, layer via cut, transform (scale / rotate / move), flip & rotate layer

**Tools** (Photoshop-style shortcuts; Shift+letter cycles a group)
- Move (V), Rectangular / Elliptical Marquee (M), Lasso (L), Magic Wand (W, tolerance, contiguous,
  sample all layers), Crop (C)
- Brush and Pencil (B), Clone Stamp (S), Eraser (E), Paint Bucket and Gradient (G: linear, radial,
  reflected, angle), Text (T), Rectangle / Ellipse / Line / Arrow (U), Eyedropper (I), Hand (H / Space), Zoom (Z)
- Selections combine: Shift adds, Alt subtracts, Shift+Alt intersects; grow, shrink, feather, inverse,
  select layer pixels. Painting, fills and filters stay inside the selection.

**Adjustments & filters** (with live preview, applied to the selection or the whole layer)
- Brightness/Contrast, Levels, Exposure, Hue/Saturation (with Colorize), Color Balance, Vibrance,
  Auto Levels, Desaturate, Sepia, Invert, Threshold, Posterize
- Gaussian / Box / Motion blur, Sharpen, Unsharp Mask, Add Noise, Median, Pixelate, Emboss,
  Find Edges, Vignette

**Image**
- Image size (smooth or pixel-art resampling), canvas size with anchor, rotate / flip, crop to selection,
  trim transparent edges

Press **F1** in the app for the full list of keyboard shortcuts.

## Run from source

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python easel_main.py
```

## Build the installer

```powershell
.\build.ps1 -Installer
```

This stages `dist\EaselApp` (the signed Python runtime, Qt, NumPy and Easel) and builds
`dist\Easel-Setup-<version>.exe` with Inno Setup 6 (`winget install JRSoftware.InnoSetup`). As with Folio,
Easel is launched by the signed `pythonw.exe`, so Smart App Control doesn't block it.

## Tests

```powershell
.\.venv\Scripts\python tests\smoke_test.py
```
