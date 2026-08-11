"""Clipboard integration for PyScaler.

Isolated from the main window so the (Qt-specific, but not widget-specific)
clipboard logic can be reasoned about and swapped out independently of the
rest of the UI.
"""

from __future__ import annotations

from PIL import Image
from PySide6.QtGui import QGuiApplication, QImage


class ClipboardError(Exception):
    """Raised when an image cannot be copied to the system clipboard."""


def pil_image_to_qimage(image: Image.Image) -> QImage:
    """Convert a Pillow image to a QImage, handling common modes explicitly.

    Goes through RGBA8888 in all cases -- simplest way to be correct for
    RGB, RGBA, L, LA, and P source modes without hand-rolling per-mode byte
    layouts, at the cost of a small conversion allocation.
    """
    if image.mode != "RGBA":
        rgba = image.convert("RGBA")
    else:
        rgba = image

    # Qt reads image data lazily from the buffer we hand it, so the bytes
    # object must stay alive for as long as the QImage might be used. Since
    # QImage(bytes, ...) with a `bytes` (not `bytearray`/memoryview) input
    # copies the data internally, this is safe once the constructor returns.
    raw = rgba.tobytes("raw", "RGBA")
    qimage = QImage(raw, rgba.width, rgba.height, QImage.Format.Format_RGBA8888)
    # Force a deep copy so the QImage is fully independent of `raw`
    # regardless of Qt's internal buffering behaviour.
    return qimage.copy()


def copy_image_to_clipboard(image: Image.Image) -> None:
    """Copy a Pillow image to the system clipboard.

    Raises:
        ClipboardError: if no clipboard is available or the copy fails.
    """
    clipboard = QGuiApplication.clipboard()
    if clipboard is None:
        raise ClipboardError("No system clipboard is available on this platform.")

    try:
        qimage = pil_image_to_qimage(image)
        if qimage.isNull():
            raise ClipboardError("Failed to prepare the image for the clipboard.")
        clipboard.setImage(qimage)
    except ClipboardError:
        raise
    except Exception as exc:
        raise ClipboardError(f"Could not copy image to clipboard: {exc}") from exc
