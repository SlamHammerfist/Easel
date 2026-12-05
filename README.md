# Easel — a lightweight image editor for Windows

Edit photos and make images without Photoshop. Free and open source (AGPL-3.0). A sibling of Folio,
with the same look: a slim top bar with all menus behind ☰, a floating tool palette, and light / dark themes.

## Download

Get **`Easel-Setup-<version>.exe`** from the [latest release](https://github.com/SlamHammerfist/Easel/releases/latest)
and run it. It installs for your user without admin rights (or for all users if you choose), adds a
Start Menu entry, an optional desktop shortcut, "Open with" entries for common image types, and an
uninstaller under *Settings → Apps*.

> **Windows may warn about the installer.** It isn't code-signed, so SmartScreen can show "Windows
> protected your PC" (choose *More info → Run anyway*), and PCs with **Smart App Control** turned on may
> block it outright. Once Easel is installed, updates don't need a new installer (see below), so this
> only affects the first install.

## Updates

Easel checks GitHub for a new release when it starts and every 6 hours while it's open (turn it off under
*☰ → Help → Check for Updates Automatically*, or check any time with *☰ → Help → Check for Updates*).
The check reads the latest release's small `update.json` download, which isn't subject to GitHub's limit
on anonymous API requests; the API is used only to fetch release notes when there is an update. When one
is available it shows the release notes and offers **Download and Install**, **Remind Me Later** or
**Skip This Version**.

Normal updates are small (a few hundred KB): Easel downloads a package with only its own code, verifies
its SHA-256 against the published value, then closes and lets its update helper swap in the new code and
restart Easel. The helper runs on Easel's own signed Python, so no new program has to be started, and
Windows asks for administrator approval only when Easel is installed in Program Files. Releases that
change the bundled runtime (Python, Qt or NumPy) fall back to the full, checksum-verified installer.
Update checks are logged (*☰ → Help → Open Log Folder*).

## Features

**Documents**
- Several images at once, each in its own tab with its own zoom and undo history
- Opens PNG, JPEG, WebP, BMP, GIF, TIFF, ICO and OpenRaster (.ora); drop files on the window to open them
- **Save** keeps layers in OpenRaster (.ora), which GIMP, Krita and MyPaint also open; **Export As** writes
  PNG, JPEG / WebP (with quality), BMP, TIFF, GIF or ICO
- **Crash recovery**: every couple of minutes Easel keeps a copy of each image with unsaved changes (written
  in the background, never over your own file). If Easel or Windows crashes, the next start offers them back,
  with all their layers; *File → Recover Unsaved Images…* opens the list again later. Saving or closing an
  image deletes its copy. Turn it off under *File → Save Recovery Copies Automatically*
- New image presets (HD, 4K, A4/Letter @ 300 dpi, social sizes…), new from clipboard, open as layers
- History panel: click any step to go back to it
- **Customisable sidebar**: the right-hand panels sit in rows of tabs (Color and Swatches; Properties;
  Layers, Paths and History to start with). Drag a tab along its row to reorder it, onto another row's tabs to move it there, or
  onto a panel to give it a new row above or below. Drag a row's ⠿ grip to move the whole row, and the lines
  between rows to resize them. Right-click a tab (or click the grip) for the same moves and *Reset Sidebar
  Layout*. The arrangement is remembered
- **Swatches panel**: sets of saved colours (Basic, Greys, Pastels, Earth Tones, Skin Tones, and your own).
  Click a swatch for the foreground colour, Alt+click for the background; **+** adds the foreground colour.
  Drag swatches to reorder them, double-click to name one, right-click to delete it. New, rename and delete
  sets from the ⚙ menu, or *Reset Swatches*. Everything is remembered
- **Properties panel**: one **Transform** section for the selected layer: width, height and position (type
  new values to resize, keeping proportions or not, or move it), an angle to rotate it, Flip H / Flip V / 90°,
  and **Align** to the canvas (or the selection). A few **quick actions** suit the layer (Free Transform, Select
  Pixels, Layer Style, Liquify, Edit Text, Rasterize, Edit Adjustment, Ungroup, Add / Edit / Delete Mask)
- **No layer selected**: click below the layers in the Layers panel (or *Select → Deselect Layers*). Properties
  then shows the **canvas**: W and H change the canvas size, Flip and 90° turn the whole image, with Image Size,
  Canvas Size, Trim and Crop to Selection. Painting and layer commands wait until you click a layer
- **Scrolling is safe**: the mouse wheel never changes a number box, slider or drop-down list it passes over;
  it scrolls the panel instead. Type a value, drag the slider or use the arrows to change them

**Layers**
- Add, duplicate, delete, rename, drag to reorder, show/hide, opacity, lock transparent pixels
- 13 blend modes: Normal, Multiply, Screen, Overlay, Darken, Lighten, Color Dodge/Burn, Hard/Soft Light,
  Difference, Exclusion, Linear Dodge (Add)
- **Free Transform** (Ctrl+T): handles on the canvas to move, resize, rotate, skew and distort (perspective) the
  layer, the selected pixels or a layer mask. *Keep proportions* (or Shift, which switches it for one drag) resizes
  width and height together from corners and edges; Shift rotates in 15° steps, Alt resizes from
  the centre, Ctrl+drag a corner distorts; Flip H, Flip V, 90° Left and 90° Right buttons; Enter applies, Esc
  cancels. Numeric Transform… takes exact values.
  Or turn on the Move tool's *Show Transform Controls* and drag a handle directly
- **Warp** (*Edit → Warp*, or the **Warp** button in Free Transform): bend the layer, the selected pixels or a
  mask with a 3 × 3 grid. Drag any of its 16 points, or the picture between them; a corner brings its handles
  along (Alt: the corner alone). Ready-made styles with a Bend amount: Arc, Arch, Bulge, Flag, Rise, Squeeze.
  The selection and the layer's mask bend too; text becomes pixels. Reset takes the bend out
- **Editable text**, typed straight on the canvas: click with the Text tool and type (select with the mouse or
  Shift+arrows; Ctrl+A / C / X / V / Z work inside the text). Esc, Ctrl+Enter, *Done* or a click outside
  finishes it. Click existing text (or double-click its thumbnail, or *Layer → Edit Text…*) to type into it
  again. The options bar sets the font, size, bold, italic, alignment, colour and smoothing, for the text being
  typed or the selected text layer. Moving, Free Transform, rotating, image size, canvas size and crop keep it
  editable and sharp; painting or filters turn it into pixels (undo to get the text back), as does
  *Rasterize Text*. .ora files keep the text
- Merge down, merge visible, flatten, layer via cut, flip & rotate layer
- **Layer groups**: *Layer → Group Layer* (Ctrl+G) puts the current layer in a group, *New Group* (or the folder
  button) adds an empty one, *Ungroup* (Ctrl+Shift+G) takes the layers back out. Drag layers onto a group to put
  them in, or above / below it to take them out; groups can hold groups. The arrow folds a group away. A group
  has its own eye, opacity and blend mode: *Pass Through* (the default) blends its layers as if they weren't
  grouped, any other mode makes the group on its own first, so adjustment layers inside change only the group.
  The Move tool moves a whole group; duplicate, delete and Merge Group work on all of it. .ora files keep groups
  (GIMP and Krita open them as groups too)
- **Clipping masks**: Alt+click a layer in the Layers panel (or *Layer → Create Clipping Mask*, Ctrl+Alt+G) to show
  it only where the layer below has pixels. Clipped layers are stepped in with an arrow and their base's name is
  underlined; several layers (adjustment layers too) can clip to one base, whose eye, opacity and blend mode
  apply to all of them. Deleting the base releases them; .ora files keep them
- **Adjustment layers** (*Layer → New Adjustment Layer*, or the ◐ button in the Layers panel): Brightness /
  Contrast, Levels, Curves, Exposure, Vibrance, Hue / Saturation, Color Balance, Black & White, Sepia, Invert,
  Posterize, Threshold and Gradient Map as layers that change everything below them without touching its pixels. Change the
  settings any time (*Edit Adjustment…* or double-click its icon); paint its mask to choose where it shows (with a
  selection, it starts out showing only there); opacity, blend mode and hiding work as for any layer. Merge Down
  applies it to the layer below; .ora files keep it
- **Fill layers** (*Layer → New Fill Layer*, or the ◐ button in the Layers panel): a **Solid Color**, a
  **Gradient** (any preset or your own; linear, radial, angle, reflected or diamond, with angle, scale, offset,
  Reverse and Dither) or a **Pattern** (one of your own, or checkerboard, stripes, dots, grid, bricks, waves… in two
  colours or one on transparent, at any scale) that fills the canvas and stays editable: *Edit Fill…* or double-click its
  thumbnail. Paint its mask to choose where it shows (with a selection, it starts out showing only there); it
  takes opacity, blend modes and layer styles, refills the canvas after Image Size, Canvas Size, Crop or Rotate,
  and .ora files keep it. *Rasterize Fill Layer* makes it ordinary pixels
- **Smart objects** (*Layer → Smart Objects → Convert to Smart Object*, or the Properties panel): the layer keeps
  its original pixels, so you can scale, rotate, skew, distort and warp it as often as you like (Free Transform,
  Warp, the Move tool, Image Size, Rotate, Crop…) and it's redrawn from the original each time, never blurring.
  Filters and adjustments you apply to it become **smart filters**, listed in the Properties panel, where you can
  change (*Edit…*), hide (untick) or remove (✕) them later. *Edit Contents* (or double-click the thumbnail)
  opens its original pixels in a tab of their own; Save there (Ctrl+S) updates the smart object, transforms and
  filters redone. Painting on one makes it ordinary pixels (with a note;
  undo brings the smart object back); *Rasterize Smart Object* does it on purpose. *File → Place Embedded…*
  (or Shift+drag files onto the window) brings image files in as smart objects, scaled down to fit if they're
  too big, with Free Transform ready. .ora files keep them
- **Patterns**: *Edit → Define Pattern…* keeps the selected area of the current layer (up to 1024 × 1024) as a
  pattern of your own; the ⋯ menu beside any pattern list adds one from an image file, and renames or deletes yours.
  Fill with them using *Edit → Fill with Pattern…* (scale and opacity, previewed), the Paint Bucket (*Fill:
  Pattern* in its options bar), pattern fill layers, or the **Pattern Overlay** layer style. Patterns repeat from
  the canvas's corner, so separate fills line up, and images that use one keep it even if you delete it
- **Layer effects** (*Layer → Layer Style…*): Drop Shadow (colour, opacity, angle, distance, spread, size), Outer
  Glow, Stroke (outside, inside or centred), Colour Overlay and Pattern Overlay, previewed live. They follow the layer as you
  paint, move or transform it and can be changed or cleared any time; the layer shows **fx** (double-click it to
  edit). Merging bakes them into pixels, and .ora files keep them (other programs show the layer without them)
- **Layer masks**: hide parts of a layer without erasing them. Paint black to hide and white to show (grey
  for partly); every brush, fill, gradient, filter and adjustment works on the mask. Start from the selection
  (Reveal/Hide Selection) or Reveal/Hide All. Click a thumbnail (or Ctrl+\) to choose pixels or mask;
  Shift+click the mask to turn it off. Apply, delete or load it as a selection. Masks move and transform with
  their layer and are saved in .ora files (other programs show those layers unmasked)

**Tools** (Photoshop-style shortcuts; Shift+letter cycles a group)
- Move (V), Rectangular / Elliptical Marquee (M), Lasso (L), Magic Wand (W, tolerance, contiguous,
  sample all layers), Crop (C)
- Brush and Pencil (B), Clone Stamp (S), Eraser (E), Paint Bucket and Gradient (G: linear, radial,
  reflected, angle), Text (T), Eyedropper (I), Hand (H / Space), Zoom (Z)
- **Gradients**: the Gradient tool's picker offers presets (Foreground to Background, Foreground to
  Transparent, Spectrum, Sunset, Copper, Chrome…) and **Reverse**; click it for the **Gradient Editor**: add,
  drag and delete colour stops (fixed colours, or following the foreground or background colour) and opacity
  stops, and save your own presets
- **Brush Settings** (options bar) for the Brush, Pencil, Eraser, Clone Stamp and Spot Healing Brush:
  spacing, angle and roundness (flat, calligraphy-style tips), scatter, and **pen pressure** from a graphics
  tablet on size (down to a smallest size) and on opacity (Brush, Pencil and Eraser), with a preview stroke
- **Brush presets** (options bar, beside Size): Hard Round, Soft Round, Soft Airbrush, Inking Pen, Calligraphy,
  Spray and Stipple, each shown with a sample stroke. *Save as Preset…* keeps the current size, hardness and
  Brush Settings under a name of your own; rename or delete yours from the same menu
- **Brush-sized pointer**: the Brush, Pencil, Eraser and other painting tools show the brush's outline as the
  pointer, at its size on screen (flat tips show their shape), instead of crosshairs
- **Alt + mouse wheel** over the canvas changes the brush size (about 10% a notch) for the painting tools;
  Ctrl + wheel zooms
- **Symmetry** (the options bar's *Symmetry* drop-down, Brush, Pencil and Eraser): paint mirrored Left ↔ Right, Top ↕ Bottom, both ways
  at once, or **Radial** (2–32 times round a centre, with *Mirror* for a kaleidoscope). Dashed lines show the
  axes; drag the round handle where they meet to move them (it snaps to the middle; Shift or *Centre* puts it
  back). Each stroke and its copies are one undo step
- Shapes (U): Rectangle, Rounded Rectangle (corner radius), Ellipse, Polygon (3–64 sides), Star (points and
  indent), Line, Arrow and **Custom Shape** (heart, speech bubble, check mark, cross, plus, block arrow,
  lightning bolt, cloud, drop, banner). Outline, fill or both; Shift keeps the proportions even, Alt while
  dragging draws from the centre
- Retouching by painting: Blur / Sharpen / Smudge (R) and Dodge / Burn / Sponge (O), with a strength setting,
  a tonal range for Dodge and Burn, and Saturate / Desaturate for Sponge. Alt swaps Dodge and Burn
- **Spot Healing Brush** (J): paint over a blemish or speck and it blends away when you let go, using texture
  from nearby with the colour matched to its surroundings
- **Content-Aware Fill** (*Edit → Content-Aware Fill…*, Shift+Backspace): select something to remove (a person,
  a wire, a sign) and it's filled with texture from around it, with lines and edges carried through. Sample
  this layer or all layers, around the selection or the whole image, and fill in place or on a new layer
- **Background Eraser** and **Magic Eraser** (E, with the Eraser): the Background Eraser erases the colour under
  the brush centre while keeping edges of other colours (tolerance, sampling Continuous / Once, Contiguous /
  Discontiguous, Protect foreground colour); the Magic Eraser erases an area of similar colour with one click
- **Polygonal Lasso** (L, with the Lasso): click corners for straight-edged selections; click the first corner,
  double-click or press Enter to close, Backspace removes the last corner, Shift snaps to 45°
- **Object Selection** (W): drag a box, or draw a lasso, round an object and Easel selects the object; it
  learns the colours of the object and its background and follows the picture's edges. Shift adds, Alt
  subtracts
- **Quick Selection** (W, with the Magic Wand): paint over an area and the selection grows out to its edges;
  further strokes add, Alt subtracts
- **Select → Color Range…**: select by a colour picked from a preview (with fuzziness), a hue range (Reds,
  Greens, Blues…) or by brightness (Highlights, Midtones, Shadows), as a new selection or added, subtracted or
  intersected
- **Select → Select and Mask…** (Alt+Ctrl+R): refine a selection's edge in a window with a live preview
  (Overlay, On Black, On White, Black & White, Original). **Radius** and the **Refine Edge Brush** work out
  see-through edges such as hair and fur from the colours; **Smooth**, **Feather**, **Contrast** and **Shift
  Edge** tidy the result, and the **Brush** paints the selection in or out (Alt). Output to a selection (soft
  edges kept), a layer mask, a new layer, or a new layer with a layer mask; **Decontaminate Colours** takes the
  background's colour out of the edges of a new layer
- Selections combine: Shift adds, Alt subtracts, Shift+Alt intersects; grow, shrink, feather, inverse,
  select layer pixels. Painting, fills and filters stay inside the selection.

**Pen & paths**
- **Pen** (P): click to place corner points, drag to pull out handles for smooth curves, click the first point
  to close the shape; Enter, Esc or a double-click finishes an open one, Backspace removes the last point.
  Click an open end to carry on drawing from it. With *Auto Add/Delete*, clicking a curve adds a point on it
  and clicking a point deletes it. Alt+click a point switches it between corner and curve; hold Ctrl to move
  points without leaving the Pen. Shift keeps lines and handles at 45° steps; points snap like other tools
- **Path Selection** and **Direct Selection** (A): select and move whole shapes (Alt+drag copies one), or
  individual points and their handles. Drag a box to select points, Shift adds, arrow keys nudge, Delete
  removes. Dragging one handle of a smooth point turns the other with it; Alt+drag bends one side only
- **Paths panel**: every path in the image, with a thumbnail. Choose one to show and edit it, click below the
  list (or press Esc) to put it away; double-click to rename; new, duplicate and delete
- **Free Transform Path** (Ctrl+T with a path tool): the same box and handles scale, rotate, skew, distort and
  flip the whole path, or with Direct Selection just the selected points, with their handles
- **Fill Path** (foreground colour), **Stroke Path…** (paint along it with the Brush, Pencil or Eraser,
  optionally tapering the ends with simulated pen pressure),
  **Load Path as Selection** (Ctrl+Enter) and **Make Path from Selection**, which fits smooth curves to the
  selection's outline (pixel steps included) and keeps square corners sharp
- Paths are saved in .ora files and recovery copies, can be undone step by step, and follow crops,
  rotations, flips and resizes

**Adjustments & filters** (with live preview, applied to the selection or the whole layer)
- Brightness/Contrast, Levels, **Curves** (Ctrl+M: drag points on a graph over the histogram, for RGB or
  each colour channel, with presets), Exposure, Hue/Saturation (with Colorize), Color Balance, Vibrance,
  Auto Levels, Desaturate, Sepia, Invert, Threshold, Posterize, **Gradient Map** (each pixel's brightness picks
  a colour along a gradient: duotones, false colour, toning)
- Gaussian / Box / Motion blur, Sharpen, Unsharp Mask, Add Noise, Median, Pixelate, Emboss,
  Find Edges, Vignette
- **Liquify** (*Filter → Liquify…*, Ctrl+Shift+X): a window of its own where you paint with Forward Warp,
  Reconstruct, Twirl, Pucker and Bloat (Alt reverses the last three). Brush size, density and pressure, pen
  pressure from a tablet, undo for each stroke, Restore All, and zoom and pan. Applied to the selection or the
  whole layer as one undo step

**Image**
- Image size (smooth or pixel-art resampling), canvas size with anchor, rotate / flip, crop to selection,
  trim transparent edges

**Rulers, guides & snapping** (*View* menu)
- **Rulers** (Ctrl+R) along the top and left of the image, in pixels, with a marker following the mouse
- **Guides**: drag one out of a ruler onto the image, or add one at an exact position with *New Guide…*.
  Drag a guide with the Move tool to move it, or back onto a ruler to remove it. Ctrl+; hides and shows them,
  *Lock Guides* (Ctrl+Alt+;) keeps them in place, *Clear Guides* removes them all. Adding, moving and removing
  guides can be undone; guides are saved in .ora files and follow crops, rotations, flips and resizes
- **Snapping** (Ctrl+Shift+;): the Move tool, Free Transform handles, marquees, shapes, gradients, the
  Polygonal Lasso and Crop snap to guides, the canvas edges and centre, and other layers' edges and centres
  (choose which under *Snap To*). A dashed line shows what something snapped to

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

Staging also writes `dist\Easel-Update-<version>.zip` and `dist\update.json` for in-app updates.

## Release

1. Bump `APP_VERSION` in `easel\__init__.py` and write `release-notes\<version>.md`.
2. Commit, then run `.\release.ps1` (or `.\release.ps1 -Draft` to review the release on GitHub first).

It builds the installer, writes its `.sha256`, tags `v<version>`, pushes, and creates the GitHub release with
the installer, its checksum, the update package and `update.json`. If a release changes the bundled runtime
in a way the Python / Qt / NumPy versions don't show, bump `RUNTIME_REV` in `installer\stage.py` so
existing installs take the full installer instead.

## Tests

```powershell
.\.venv\Scripts\python tests\smoke_test.py         # the editor
.\.venv\Scripts\python tests\mask_test.py          # layer masks
.\.venv\Scripts\python tests\transform_test.py     # free transform
.\.venv\Scripts\python tests\warp_test.py          # Warp
.\.venv\Scripts\python tests\symmetry_test.py      # symmetry painting
.\.venv\Scripts\python tests\selectmask_test.py    # Select and Mask
.\.venv\Scripts\python tests\objectselect_test.py  # Object Selection
.\.venv\Scripts\python tests\gradient_test.py      # gradients, the Gradient Editor, Gradient Map
.\.venv\Scripts\python tests\fill_test.py          # fill layers (colour, gradient, pattern)
.\.venv\Scripts\python tests\pattern_test.py       # patterns: Define Pattern, Fill with Pattern, bucket, overlay
.\.venv\Scripts\python tests\smart_test.py         # smart objects and smart filters
.\.venv\Scripts\python tests\controls_test.py      # the Move tool's transform controls
.\.venv\Scripts\python tests\text_test.py          # editable text layers
.\.venv\Scripts\python tests\curves_test.py        # curves
.\.venv\Scripts\python tests\delete_test.py        # the Delete key
.\.venv\Scripts\python tests\retouch_test.py       # blur, sharpen, smudge, dodge, burn, sponge
.\.venv\Scripts\python tests\heal_test.py          # spot healing, background and magic erasers
.\.venv\Scripts\python tests\select_test.py        # polygonal lasso, quick selection, colour range
.\.venv\Scripts\python tests\shapes_test.py        # rounded rectangle, polygon, star, custom shapes
.\.venv\Scripts\python tests\view_test.py          # how the canvas draws the image at each zoom
.\.venv\Scripts\python tests\effects_test.py       # layer effects (drop shadow, glow, stroke, overlay)
.\.venv\Scripts\python tests\adjlayers_test.py     # adjustment layers
.\.venv\Scripts\python tests\groups_test.py        # layer groups
.\.venv\Scripts\python tests\clipping_test.py      # clipping masks
.\.venv\Scripts\python tests\fill_test.py          # content-aware fill
.\.venv\Scripts\python tests\recovery_test.py      # crash recovery (crashes a real Easel process)
.\.venv\Scripts\python tests\guides_test.py        # rulers, guides and snapping
.\.venv\Scripts\python tests\paths_test.py         # Pen tool, path selection tools, Paths panel
.\.venv\Scripts\python tests\pathxform_test.py     # Free Transform for paths
.\.venv\Scripts\python tests\brushes_test.py       # brush settings and pen pressure
.\.venv\Scripts\python tests\presets_test.py       # brush presets
.\.venv\Scripts\python tests\liquify_test.py       # Filter > Liquify
.\.venv\Scripts\python tests\properties_test.py    # the Properties panel
.\.venv\Scripts\python tests\sidebar_test.py       # the customisable sidebar
.\.venv\Scripts\python tests\swatches_test.py      # the Swatches panel
.\.venv\Scripts\python tests\wheel_test.py         # the wheel: scrolls panels, never changes inputs; Alt sizes brushes
.\.venv\Scripts\python tests\cursor_test.py        # the brush-sized pointer
.\.venv\Scripts\python tests\updater_test.py       # update checks and downloads, against a local fake GitHub
.\.venv\Scripts\python tests\update_apply_test.py  # the real update helper on a copy of dist\EaselApp
.\.venv\Scripts\python tests\hardening_test.py     # memory freed, undo memory budget, damaged/hostile files, safe updates
```
