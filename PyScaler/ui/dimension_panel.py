"""The width/height/aspect-lock control cluster.

Kept as its own widget (rather than inlined in the main window) because it
has real internal state-management logic -- avoiding feedback loops between
the width and height fields when aspect-ratio lock is enabled -- that
deserves to be isolated and easy to reason about on its own.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QLineEdit,
    QWidget,
)

from PyScaler.core.scaler import (
    MAX_DIMENSION_PX,
    calculate_locked_height,
    calculate_locked_width,
)


class DimensionPanel(QGroupBox):
    """Width / height entry fields plus a "Keep Aspect Ratio" toggle.

    Emits :attr:`dimensions_changed` whenever the user-facing width/height
    values change, so the parent window can enable/disable the Scale button
    without polling.
    """

    dimensions_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Target Dimensions", parent)

        self._original_width: int | None = None
        self._original_height: int | None = None
        #: Guards against re-entrant updates while we're programmatically
        #: setting a field in response to the *other* field changing.
        self._updating_programmatically = False

        self.width_input = QLineEdit()
        self.height_input = QLineEdit()
        validator = QIntValidator(1, MAX_DIMENSION_PX)
        self.width_input.setValidator(validator)
        self.height_input.setValidator(validator)
        self.width_input.setPlaceholderText("Width")
        self.height_input.setPlaceholderText("Height")

        self.lock_aspect_checkbox = QCheckBox("Keep Aspect Ratio")
        self.lock_aspect_checkbox.setChecked(True)

        layout = QFormLayout()
        layout.addRow("Width (px):", self.width_input)
        layout.addRow("Height (px):", self.height_input)
        layout.addRow(self.lock_aspect_checkbox)
        self.setLayout(layout)

        self.width_input.textEdited.connect(self._on_width_edited)
        self.height_input.textEdited.connect(self._on_height_edited)
        self.width_input.textChanged.connect(self.dimensions_changed)
        self.height_input.textChanged.connect(self.dimensions_changed)

        self.set_enabled_state(False)

    # -- public API ---------------------------------------------------

    def set_original_dimensions(self, width: int | None, height: int | None) -> None:
        """Tell the panel what the source image's dimensions are.

        This is required for aspect-ratio locking to compute the paired
        dimension, and is also used to pre-fill the fields with the
        original size as a sensible starting point.
        """
        self._original_width = width
        self._original_height = height

        self._updating_programmatically = True
        try:
            if width is not None and height is not None:
                self.width_input.setText(str(width))
                self.height_input.setText(str(height))
            else:
                self.width_input.clear()
                self.height_input.clear()
        finally:
            self._updating_programmatically = False

        self.dimensions_changed.emit()

    def set_enabled_state(self, enabled: bool) -> None:
        self.width_input.setEnabled(enabled)
        self.height_input.setEnabled(enabled)
        self.lock_aspect_checkbox.setEnabled(enabled)

    def get_target_dimensions(self) -> tuple[int | None, int | None]:
        """Return the currently-entered (width, height), or ``None`` for a
        field that is empty or not a valid positive integer.
        """
        return (self._parse_field(self.width_input), self._parse_field(self.height_input))

    def is_aspect_locked(self) -> bool:
        return self.lock_aspect_checkbox.isChecked()

    def reset(self) -> None:
        self._original_width = None
        self._original_height = None
        self._updating_programmatically = True
        try:
            self.width_input.clear()
            self.height_input.clear()
            self.lock_aspect_checkbox.setChecked(True)
        finally:
            self._updating_programmatically = False
        self.set_enabled_state(False)
        self.dimensions_changed.emit()

    # -- internal -------------------------------------------------------

    @staticmethod
    def _parse_field(field: QLineEdit) -> int | None:
        text = field.text().strip()
        if not text:
            return None
        try:
            value = int(text)
        except ValueError:
            return None
        return value if value > 0 else None

    def _on_width_edited(self, text: str) -> None:
        if self._updating_programmatically:
            return
        if not self.lock_aspect_checkbox.isChecked():
            return
        if self._original_width is None or self._original_height is None:
            return

        width = self._parse_field(self.width_input)
        if width is None:
            return

        try:
            locked_height = calculate_locked_height(
                self._original_width, self._original_height, width
            )
        except Exception:
            return

        self._updating_programmatically = True
        try:
            self.height_input.setText(str(locked_height))
        finally:
            self._updating_programmatically = False

    def _on_height_edited(self, text: str) -> None:
        if self._updating_programmatically:
            return
        if not self.lock_aspect_checkbox.isChecked():
            return
        if self._original_width is None or self._original_height is None:
            return

        height = self._parse_field(self.height_input)
        if height is None:
            return

        try:
            locked_width = calculate_locked_width(
                self._original_width, self._original_height, height
            )
        except Exception:
            return

        self._updating_programmatically = True
        try:
            self.width_input.setText(str(locked_width))
        finally:
            self._updating_programmatically = False
