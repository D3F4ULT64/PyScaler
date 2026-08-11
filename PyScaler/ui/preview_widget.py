"""A widget that displays an image, scaled to fit, with an optional
checkerboard background to make transparency visible.
"""

from __future__ import annotations

from PIL import Image
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPixmap
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

from PyScaler.core.scaler import image_has_transparency


def pil_image_to_qpixmap(image: Image.Image) -> QPixmap:
    """Convert a Pillow image to a QPixmap for display purposes.

    This is intentionally separate from
    :func:`PyScaler.core.clipboard.pil_image_to_qimage` -- they solve
    related but different problems (display vs. clipboard interchange) and
    keeping them independent avoids coupling the preview widget to
    clipboard-specific code.
    """
    if image.mode not in ("RGB", "RGBA"):
        converted = image.convert("RGBA" if image_has_transparency(image) else "RGB")
    else:
        converted = image

    from PySide6.QtGui import QImage

    if converted.mode == "RGBA":
        fmt = QImage.Format.Format_RGBA8888
    else:
        fmt = QImage.Format.Format_RGB888

    raw = converted.tobytes("raw", converted.mode)
    qimage = QImage(raw, converted.width, converted.height, fmt)
    return QPixmap.fromImage(qimage)


class ImagePreviewWidget(QWidget):
    """Displays an image centered and scaled-to-fit within its available area.

    Scaling here is purely visual (via QPixmap scaling for display) and
    never touches the underlying full-resolution Pillow image, so it has no
    effect on the actual scaling operation the user requests.

    When the displayed image has transparency, a checkerboard pattern is
    drawn behind it so transparent regions are visually obvious rather than
    silently blending with the widget's background color.
    """

    CHECKER_SIZE = 12
    CHECKER_LIGHT = QColor(235, 235, 235)
    CHECKER_DARK = QColor(210, 210, 210)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pixmap: QPixmap | None = None
        self._has_transparency = False
        self._placeholder_text = "No image loaded"
        self.setMinimumSize(200, 200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_image(self, image: Image.Image | None) -> None:
        """Set the image to display, or clear the preview with ``None``."""
        if image is None:
            self._pixmap = None
            self._has_transparency = False
        else:
            self._pixmap = pil_image_to_qpixmap(image)
            self._has_transparency = image_has_transparency(image)
        self.update()

    def set_placeholder_text(self, text: str) -> None:
        self._placeholder_text = text
        self.update()

    def clear(self) -> None:
        self.set_image(None)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt override)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        widget_rect = self.rect()

        if self._pixmap is None or self._pixmap.isNull():
            painter.fillRect(widget_rect, self.palette().window())
            painter.setPen(self.palette().placeholderText().color())
            painter.drawText(widget_rect, Qt.AlignmentFlag.AlignCenter, self._placeholder_text)
            return

        # Compute the scaled-to-fit target rect, preserving the pixmap's own
        # aspect ratio within the widget's available space.
        scaled = self._pixmap.scaled(
            widget_rect.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        target_rect = QRect(0, 0, scaled.width(), scaled.height())
        target_rect.moveCenter(widget_rect.center())

        painter.fillRect(widget_rect, self.palette().window())

        if self._has_transparency:
            self._draw_checkerboard(painter, target_rect)

        painter.drawPixmap(target_rect, scaled)

    def _draw_checkerboard(self, painter: QPainter, rect: QRect) -> None:
        size = self.CHECKER_SIZE
        painter.save()
        painter.setClipRect(rect)
        painter.setPen(Qt.PenStyle.NoPen)

        y = rect.top()
        row = 0
        while y < rect.bottom():
            x = rect.left()
            col = 0
            while x < rect.right():
                is_light = (row + col) % 2 == 0
                painter.setBrush(self.CHECKER_LIGHT if is_light else self.CHECKER_DARK)
                painter.drawRect(x, y, size, size)
                x += size
                col += 1
            y += size
            row += 1

        painter.restore()


class DimensionLabel(QLabel):
    """Small helper label for showing '<width> x <height> px' text consistently."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.set_dimensions(None, None)

    def set_dimensions(self, width: int | None, height: int | None) -> None:
        if width is None or height is None:
            self.setText("-- x -- px")
        else:
            self.setText(f"{width} x {height} px")
