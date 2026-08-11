# PyScaler

PyScaler is a desktop image-scaling utility. Load an image, type in the
exact width and height you want, and PyScaler resizes it with high-quality
resampling. When you're happy with the result, copy it straight to your
clipboard or save it to disk.

It's built to feel like a small, focused image tool — not a scripting demo
with a window bolted on.

## Features

- **Open or drag-and-drop** an image into the window.
- **Exact-dimension scaling** — enter the width and height you want, in
  pixels, and get exactly that.
- **Aspect-ratio locking** — enable it and the other dimension is
  calculated automatically as you type.
- **High-quality resampling** using Pillow's LANCZOS filter.
- **Side-by-side preview** of the original and scaled image, with a
  checkerboard background behind transparent areas so you can actually see
  what's transparent.
- **Copy to clipboard** or **Save As…** for the scaled result.
- **Broad format support**: PNG, JPEG, WEBP, BMP, GIF, and TIFF (wherever
  Pillow supports them).
- **Transparency-safe saving** — saving a transparent image as JPEG or BMP
  automatically flattens it onto a white background instead of producing a
  broken file.
- **Friendly error handling** — bad input, corrupted files, permission
  errors, and clipboard failures show a dialog and a status message; they
  don't crash the app.

## Requirements

- Python 3.10 or later
- [PySide6](https://pypi.org/project/PySide6/) (Qt for Python)
- [Pillow](https://pypi.org/project/Pillow/)

## Installation

Clone the repository, then install the dependencies:

```bash
git clone https://github.com/yourusername/pyscaler.git
cd pyscaler
pip install -r requirements.txt
```

Or, if you prefer an editable install driven by `pyproject.toml`:

```bash
pip install -e .
```

## Running PyScaler

From the project root:

```bash
python -m PyScaler
```

## How to use it

1. **Open an image** — click **Open Image…** and pick a file, or just drag
   an image file into the window.
2. **Set your target size** — type a width and/or height in the
   *Target Dimensions* panel. With **Keep Aspect Ratio** checked (the
   default), changing one field automatically updates the other to match
   the original image's proportions.
3. **Click Scale Image** — the result appears in the *Scaled Preview* pane
   on the right, along with its final dimensions.
4. **Copy or Save**:
   - **Copy to Clipboard** puts the scaled image directly on your system
     clipboard, ready to paste elsewhere.
   - **Save As…** opens a normal save dialog. Pick a format and location.
5. **Reset** clears everything and returns PyScaler to its starting state
   so you can load another image.

Status messages (`Ready`, `Image loaded`, `Image scaled successfully`,
`Image copied to clipboard`, `Image saved successfully`) appear in the
status bar at the bottom of the window as you go.

## Running the tests

Install the development dependencies, then run pytest from the project
root:

```bash
pip install -r requirements-dev.txt
pytest
```

Tests that exercise the GUI construct a real `QApplication` but never
display an actual window — `tests/conftest.py` sets
`QT_QPA_PLATFORM=offscreen` automatically, so the full suite runs
headlessly (no display server or virtual framebuffer needed) in any
terminal, container, or CI environment.

The suite is split in two:

- `tests/test_scaler.py` — tests the core image-processing logic
  (`PyScaler/core/scaler.py`) directly, with no GUI involved at all.
- `tests/test_main_window_smoke.py` — wires up the real `MainWindow` and
  drives it the way a user would (loading an image, clicking Scale,
  triggering error paths) to catch integration and signal-wiring bugs.

## How the project is organized

```
PyScaler/
├── __init__.py          # Package version metadata
├── __main__.py           # Entry point for `python -m PyScaler`
├── core/                  # GUI-independent logic — no PySide6 imports except clipboard.py
│   ├── scaler.py          # Loading, validating, scaling, and saving images (Pillow)
│   └── clipboard.py       # Converting a Pillow image and copying it to the system clipboard
└── ui/                    # PySide6 widgets and the main window
    ├── main_window.py     # Top-level window: layout, wiring, error handling
    ├── dimension_panel.py # Width/height inputs + aspect-ratio-lock logic
    └── preview_widget.py  # Scaled-to-fit image preview with checkerboard transparency background

tests/
├── conftest.py                 # Sets QT_QPA_PLATFORM=offscreen for headless test runs
├── test_scaler.py              # Unit tests for core/scaler.py (no GUI)
└── test_main_window_smoke.py   # Integration tests driving the real MainWindow
```

The guiding idea is that **`PyScaler/core` has no dependency on the GUI
existing at all**. `scaler.py` only imports Pillow, so it can be tested,
reused, or even wrapped in a different interface (a CLI, say) without
touching a single Qt class. `clipboard.py` is the one exception — clipboard
access is inherently a GUI-toolkit concern, so it uses `PySide6.QtGui`
directly, but it still doesn't depend on any specific widget or window.

The `PyScaler/ui` package owns everything Qt-specific: layout, event
handling, dialogs, and translating raw exceptions from `core` into
user-facing dialogs and status-bar messages.

## Design decisions

- **PySide6 over Tkinter/Pygame** — PySide6 gives a native-feeling,
  themeable widget set (`QMainWindow`, `QFileDialog`, real drag-and-drop
  support) with far less custom-drawing code than Tkinter or Pygame would
  need to reach the same polish level.
- **Scaling logic is fully separated from the GUI.** `core/scaler.py`
  never imports PySide6. This is what makes `test_scaler.py` able to test
  scaling, aspect-ratio math, loading, and saving without ever starting a
  Qt application — those tests run in milliseconds and need no display.
- **LANCZOS resampling** is used for every resize, since it gives the best
  quality for both upscaling and downscaling of photographic images.
- **Palette ("P") mode images are converted to RGB/RGBA before scaling.**
  Resizing an indexed-color image directly with LANCZOS would resample
  *palette indices*, not colors, producing visible artifacts — converting
  first ensures smooth results.
- **Transparency is preserved through the pipeline** (RGBA in, RGBA out)
  and only flattened at the very last moment — during `save_image()` — and
  only when the chosen output format genuinely can't store alpha (JPEG,
  BMP). Everywhere else, including the clipboard, transparency is kept
  intact.
- **The preview never touches the real image data.** `ImagePreviewWidget`
  scales a `QPixmap` purely for on-screen display; the actual scaling
  operation always operates on the full, original-resolution Pillow image.
- **Dimension validation lives in one place** (`validate_dimensions` in
  `core/scaler.py`) and is shared by the Qt input validator, the
  aspect-ratio calculators, and `scale_image()` itself, so "what counts as
  a valid dimension" can't drift out of sync between the UI and the actual
  scaling logic.
- **All I/O failures are turned into one of three specific exception
  types** (`ImageLoadError`, `InvalidDimensionsError`, `ImageSaveError`),
  all inheriting from `PyScalerError`. `main_window.py` catches these
  specifically (with a broad `Exception` fallback as a last resort) so
  every failure path produces a clear dialog and a `statusBar()` message
  instead of an unhandled traceback.

## License

PyScaler is released under the [MIT License](LICENSE).
