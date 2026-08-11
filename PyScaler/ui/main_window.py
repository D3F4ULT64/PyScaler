"""PyScaler's main application window."""

from __future__ import annotations

from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from PyScaler.core.clipboard import ClipboardError, copy_image_to_clipboard
from PyScaler.core.scaler import (
    SUPPORTED_INPUT_EXTENSIONS,
    SUPPORTED_SAVE_FORMATS,
    ImageLoadError,
    ImageSaveError,
    InvalidDimensionsError,
    LoadedImage,
    load_image,
    save_image,
    scale_image,
)
from PyScaler.ui.dimension_panel import DimensionPanel
from PyScaler.ui.preview_widget import DimensionLabel, ImagePreviewWidget

STATUS_READY = "Ready"
STATUS_IMAGE_LOADED = "Image loaded"
STATUS_IMAGE_SCALED = "Image scaled successfully"
STATUS_IMAGE_COPIED = "Image copied to clipboard"
STATUS_IMAGE_SAVED = "Image saved successfully"

_OPEN_DIALOG_FILTER = (
    "Images ("
    + " ".join(f"*.{ext}" for ext in sorted(SUPPORTED_INPUT_EXTENSIONS))
    + ");;All Files (*)"
)

_SAVE_DIALOG_FILTER = ";;".join(
    f"{name} (*.{ext})"
    for ext, name in {
        "png": "PNG Image",
        "jpg": "JPEG Image",
        "webp": "WEBP Image",
        "bmp": "BMP Image",
        "gif": "GIF Image",
        "tiff": "TIFF Image",
    }.items()
)


class MainWindow(QMainWindow):
    """PyScaler's single top-level window.

    The window is deliberately a fairly plain orchestrator: it owns widget
    layout and wires user actions to functions in ``PyScaler.core``, but the
    actual image logic lives in that package and is unaware this window
    exists. This keeps the GUI replaceable and the core logic testable in
    isolation (see ``tests/test_scaler.py``).
    """

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PyScaler")
        self.resize(1080, 680)
        self.setAcceptDrops(True)
        self.setMinimumSize(760, 520)

        self._loaded: LoadedImage | None = None
        self._scaled_image: Image.Image | None = None

        self._build_ui()
        self._connect_signals()
        self._update_action_availability()

    # -- UI construction --------------------------------------------------

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(16, 16, 16, 16)
        root_layout.setSpacing(12)

        root_layout.addLayout(self._build_toolbar_row())
        root_layout.addLayout(self._build_preview_row(), stretch=1)
        root_layout.addLayout(self._build_controls_row())

        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage(STATUS_READY)

    def _build_toolbar_row(self) -> QHBoxLayout:
        row = QHBoxLayout()

        self.open_button = QPushButton("Open Image…")
        self.reset_button = QPushButton("Reset")

        self.drop_hint_label = QLabel("or drag and drop an image anywhere in this window")
        self.drop_hint_label.setStyleSheet("color: palette(placeholder-text);")

        row.addWidget(self.open_button)
        row.addWidget(self.drop_hint_label)
        row.addStretch(1)
        row.addWidget(self.reset_button)
        return row

    def _build_preview_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(16)

        row.addLayout(self._build_preview_column("Original", is_original=True), stretch=1)
        row.addWidget(self._vertical_separator())
        row.addLayout(self._build_preview_column("Scaled Preview", is_original=False), stretch=1)

        return row

    def _build_preview_column(self, title: str, *, is_original: bool) -> QVBoxLayout:
        column = QVBoxLayout()

        heading = QLabel(title)
        heading.setStyleSheet("font-weight: 600;")

        preview = ImagePreviewWidget()
        preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        dimension_label = DimensionLabel()
        dimension_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        column.addWidget(heading)
        column.addWidget(preview, stretch=1)
        column.addWidget(dimension_label)

        if is_original:
            preview.set_placeholder_text("No image loaded\n\nOpen a file or drag one in")
            self.original_preview = preview
            self.original_dimension_label = dimension_label
        else:
            preview.set_placeholder_text("Scaled result will appear here")
            self.scaled_preview = preview
            self.scaled_dimension_label = dimension_label

        return column

    @staticmethod
    def _vertical_separator() -> QFrame:
        line = QFrame()
        line.setFrameShape(QFrame.Shape.VLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        return line

    def _build_controls_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(16)

        self.dimension_panel = DimensionPanel()

        actions_layout = QGridLayout()
        actions_layout.setSpacing(8)

        self.scale_button = QPushButton("Scale Image")
        self.copy_button = QPushButton("Copy to Clipboard")
        self.save_button = QPushButton("Save As…")

        self.scale_button.setMinimumHeight(36)
        self.copy_button.setMinimumHeight(36)
        self.save_button.setMinimumHeight(36)

        actions_layout.addWidget(self.scale_button, 0, 0, 1, 2)
        actions_layout.addWidget(self.copy_button, 1, 0)
        actions_layout.addWidget(self.save_button, 1, 1)

        actions_container = QWidget()
        actions_container.setLayout(actions_layout)

        row.addWidget(self.dimension_panel)
        row.addWidget(actions_container, stretch=1)
        return row

    def _connect_signals(self) -> None:
        self.open_button.clicked.connect(self._on_open_clicked)
        self.reset_button.clicked.connect(self._on_reset_clicked)
        self.scale_button.clicked.connect(self._on_scale_clicked)
        self.copy_button.clicked.connect(self._on_copy_clicked)
        self.save_button.clicked.connect(self._on_save_clicked)
        self.dimension_panel.dimensions_changed.connect(self._update_action_availability)

    # -- drag and drop ------------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if self._event_has_supported_image(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        mime_data = event.mimeData()
        path = self._first_supported_image_path(mime_data)
        if path is None:
            event.ignore()
            return
        event.acceptProposedAction()
        self._load_image_from_path(path)

    @staticmethod
    def _event_has_supported_image(mime_data) -> bool:
        return MainWindow._first_supported_image_path(mime_data) is not None

    @staticmethod
    def _first_supported_image_path(mime_data) -> Path | None:
        if not mime_data.hasUrls():
            return None
        for url in mime_data.urls():
            if not url.isLocalFile():
                continue
            candidate = Path(url.toLocalFile())
            extension = candidate.suffix.lower().lstrip(".")
            if extension in SUPPORTED_INPUT_EXTENSIONS:
                return candidate
        return None

    # -- actions --------------------------------------------------------

    def _on_open_clicked(self) -> None:
        file_name, _ = QFileDialog.getOpenFileName(
            self, "Open Image", "", _OPEN_DIALOG_FILTER
        )
        if file_name:
            self._load_image_from_path(Path(file_name))

    def _load_image_from_path(self, path: Path) -> None:
        try:
            loaded = load_image(path)
        except ImageLoadError as exc:
            self._show_error("Could Not Open Image", str(exc))
            return
        except Exception as exc:  # unexpected failure: still don't crash
            self._show_error(
                "Could Not Open Image", f"An unexpected error occurred: {exc}"
            )
            return

        self._loaded = loaded
        self._scaled_image = None

        self.original_preview.set_image(loaded.image)
        self.original_dimension_label.set_dimensions(loaded.width, loaded.height)

        self.scaled_preview.clear()
        self.scaled_dimension_label.set_dimensions(None, None)

        self.dimension_panel.set_enabled_state(True)
        self.dimension_panel.set_original_dimensions(loaded.width, loaded.height)

        self._update_action_availability()
        self.statusBar().showMessage(STATUS_IMAGE_LOADED)

    def _on_reset_clicked(self) -> None:
        self._loaded = None
        self._scaled_image = None

        self.original_preview.clear()
        self.original_dimension_label.set_dimensions(None, None)
        self.scaled_preview.clear()
        self.scaled_dimension_label.set_dimensions(None, None)

        self.dimension_panel.reset()
        self._update_action_availability()
        self.statusBar().showMessage(STATUS_READY)

    def _on_scale_clicked(self) -> None:
        if self._loaded is None:
            self._show_error("No Image", "Please open an image before scaling.")
            return

        width, height = self.dimension_panel.get_target_dimensions()
        if width is None or height is None:
            self._show_error(
                "Invalid Dimensions",
                "Please enter a valid width and height (whole numbers greater than zero).",
            )
            return

        try:
            scaled = scale_image(self._loaded.image, width, height)
        except InvalidDimensionsError as exc:
            self._show_error("Invalid Dimensions", str(exc))
            return
        except Exception as exc:
            self._show_error("Scaling Failed", f"Could not scale the image: {exc}")
            return

        self._scaled_image = scaled
        self.scaled_preview.set_image(scaled)
        self.scaled_dimension_label.set_dimensions(scaled.width, scaled.height)

        self._update_action_availability()
        self.statusBar().showMessage(STATUS_IMAGE_SCALED)

    def _on_copy_clicked(self) -> None:
        if self._scaled_image is None:
            self._show_error("Nothing to Copy", "Please scale an image first.")
            return

        try:
            copy_image_to_clipboard(self._scaled_image)
        except ClipboardError as exc:
            self._show_error("Clipboard Error", str(exc))
            return
        except Exception as exc:
            self._show_error("Clipboard Error", f"Could not copy to clipboard: {exc}")
            return

        self.statusBar().showMessage(STATUS_IMAGE_COPIED)

    def _on_save_clicked(self) -> None:
        if self._scaled_image is None:
            self._show_error("Nothing to Save", "Please scale an image first.")
            return

        default_name = "scaled_image.png"
        if self._loaded is not None:
            default_name = f"{self._loaded.source_path.stem}_scaled.png"

        file_name, _ = QFileDialog.getSaveFileName(
            self, "Save Scaled Image", default_name, _SAVE_DIALOG_FILTER
        )
        if not file_name:
            return

        target_path = Path(file_name)
        if target_path.suffix.lower().lstrip(".") not in SUPPORTED_SAVE_FORMATS:
            # Some platforms' native dialogs let a user type an extension
            # that doesn't match any selected filter; default to PNG rather
            # than failing outright.
            target_path = target_path.with_suffix(".png")

        try:
            save_image(self._scaled_image, target_path)
        except ImageSaveError as exc:
            self._show_error("Save Failed", str(exc))
            return
        except Exception as exc:
            self._show_error("Save Failed", f"Could not save the image: {exc}")
            return

        self.statusBar().showMessage(STATUS_IMAGE_SAVED)

    # -- helpers --------------------------------------------------------

    def _update_action_availability(self) -> None:
        has_image = self._loaded is not None
        has_scaled = self._scaled_image is not None
        width, height = self.dimension_panel.get_target_dimensions()
        has_valid_dimensions = width is not None and height is not None

        self.scale_button.setEnabled(has_image and has_valid_dimensions)
        self.copy_button.setEnabled(has_scaled)
        self.save_button.setEnabled(has_scaled)

    def _show_error(self, title: str, message: str) -> None:
        QMessageBox.warning(self, title, message)
        self.statusBar().showMessage(f"Error: {title}")
