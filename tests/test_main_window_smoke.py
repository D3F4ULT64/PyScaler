"""Smoke tests for the wired-together GUI.

These are intentionally light: the goal is to catch wiring mistakes (a
signal connected to the wrong slot, a widget that doesn't exist yet when
another widget tries to use it, etc.) rather than to exhaustively test Qt
itself. The heavy-lifting logic is already covered headlessly in
``test_scaler.py``.

Requires the ``QT_QPA_PLATFORM=offscreen`` environment variable (or an
X server) to run, since QApplication needs *some* platform backend even
when nothing is actually displayed on screen. This is handled by the
`qapp` fixture below, which forces the offscreen backend so these tests
work in any CI environment without a display.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QApplication

from PyScaler.ui.main_window import (
    STATUS_IMAGE_COPIED,
    STATUS_IMAGE_LOADED,
    STATUS_IMAGE_SAVED,
    STATUS_IMAGE_SCALED,
    STATUS_READY,
    MainWindow,
)

# tests/conftest.py sets QT_QPA_PLATFORM=offscreen before this module (or
# any other PySide6-importing module) is collected, so QApplication below
# never needs a real display.

# MainWindow._show_error() opens a modal QMessageBox, which blocks on
# .exec() waiting for a click. That's correct behaviour for a real user,
# but in an automated/headless test there's no one to click it, so it
# would hang forever. Every test that deliberately triggers an error path
# patches QMessageBox.warning to a no-op so the error is still *raised and
# handled* by the window's error-handling code (nothing here bypasses that
# logic) -- it just isn't shown as a real blocking dialog during the test.
NO_OP_MESSAGE_BOX = patch("PyScaler.ui.main_window.QMessageBox.warning", lambda *a, **kw: None)


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def window(qapp):
    win = MainWindow()
    yield win
    win.close()


@pytest.fixture
def sample_png(tmp_path: Path) -> Path:
    path = tmp_path / "sample.png"
    Image.new("RGBA", (300, 150), (10, 100, 200, 200)).save(path, format="PNG")
    return path


def _make_drag_enter_event(path: Path) -> QDragEnterEvent:
    """Build a QDragEnterEvent carrying a local-file URL, for feeding
    directly into MainWindow.dragEnterEvent() in tests.

    PySide6's QDragEnterEvent/QDropEvent constructors do not take a strong
    Python reference to the QMimeData passed in -- only the underlying
    Qt/C++ side sees it. If the QMimeData object here were just a local
    variable, it would be garbage-collected the moment this function
    returns (its Python refcount hits zero), leaving the returned event
    holding a dangling pointer; calling event.mimeData() on it later then
    segfaults the interpreter. Stashing it as an attribute on the event
    keeps a live Python reference for exactly as long as the event itself
    is kept alive by the caller, which is the natural lifetime tests need.
    Confirmed experimentally: omitting this line reproduces a real,
    deterministic segfault (see project history/dev notes).
    """
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path))])
    # QDragEnterEvent specifically requires an integer QPoint (unlike
    # QDropEvent below, which also accepts QPointF) -- PySide6 rejects the
    # float variant here with a TypeError, confirmed experimentally.
    event = QDragEnterEvent(
        QPoint(10, 10),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    event._keepalive_mime = mime  # see docstring -- prevents a use-after-free
    return event


def _make_drop_event(path: Path) -> QDropEvent:
    """Build a QDropEvent carrying a local-file URL. See
    _make_drag_enter_event's docstring for why the mime-data keepalive
    attribute below is required, not optional.
    """
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path))])
    event = QDropEvent(
        QPointF(10, 10),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    event._keepalive_mime = mime
    return event


class TestWindowStartupState:
    def test_window_constructs_without_error(self, window: MainWindow) -> None:
        assert window.windowTitle() == "PyScaler"

    def test_initial_status_is_ready(self, window: MainWindow) -> None:
        assert window.statusBar().currentMessage() == STATUS_READY

    def test_scale_button_disabled_with_no_image(self, window: MainWindow) -> None:
        assert window.scale_button.isEnabled() is False

    def test_copy_button_disabled_with_no_image(self, window: MainWindow) -> None:
        assert window.copy_button.isEnabled() is False

    def test_save_button_disabled_with_no_image(self, window: MainWindow) -> None:
        assert window.save_button.isEnabled() is False

    def test_dimension_inputs_disabled_with_no_image(self, window: MainWindow) -> None:
        assert window.dimension_panel.width_input.isEnabled() is False
        assert window.dimension_panel.height_input.isEnabled() is False


class TestLoadScaleFlow:
    def test_loading_image_updates_state(self, window: MainWindow, sample_png: Path) -> None:
        window._load_image_from_path(sample_png)

        assert window._loaded is not None
        assert window._loaded.width == 300
        assert window._loaded.height == 150
        assert window.statusBar().currentMessage() == STATUS_IMAGE_LOADED

    def test_loading_image_enables_dimension_inputs(
        self, window: MainWindow, sample_png: Path
    ) -> None:
        window._load_image_from_path(sample_png)
        assert window.dimension_panel.width_input.isEnabled() is True
        assert window.dimension_panel.height_input.isEnabled() is True

    def test_loading_image_prefills_dimensions(
        self, window: MainWindow, sample_png: Path
    ) -> None:
        window._load_image_from_path(sample_png)
        width, height = window.dimension_panel.get_target_dimensions()
        assert width == 300
        assert height == 150

    def test_loading_image_enables_scale_button(
        self, window: MainWindow, sample_png: Path
    ) -> None:
        window._load_image_from_path(sample_png)
        assert window.scale_button.isEnabled() is True

    def test_scale_button_click_produces_scaled_image(
        self, window: MainWindow, sample_png: Path
    ) -> None:
        window._load_image_from_path(sample_png)
        window.dimension_panel.width_input.setText("150")
        window.dimension_panel.height_input.setText("75")

        window._on_scale_clicked()

        assert window._scaled_image is not None
        assert window._scaled_image.size == (150, 75)
        assert window.statusBar().currentMessage() == STATUS_IMAGE_SCALED

    def test_scaling_enables_copy_and_save(self, window: MainWindow, sample_png: Path) -> None:
        window._load_image_from_path(sample_png)
        window.dimension_panel.width_input.setText("100")
        window.dimension_panel.height_input.setText("50")
        window._on_scale_clicked()

        assert window.copy_button.isEnabled() is True
        assert window.save_button.isEnabled() is True

    def test_aspect_lock_updates_height_when_width_changes(
        self, window: MainWindow, sample_png: Path
    ) -> None:
        window._load_image_from_path(sample_png)  # 300x150, ratio 0.5
        assert window.dimension_panel.is_aspect_locked() is True

        window.dimension_panel.width_input.setText("600")
        window.dimension_panel._on_width_edited("600")

        _, height = window.dimension_panel.get_target_dimensions()
        assert height == 300

    def test_reset_clears_everything(self, window: MainWindow, sample_png: Path) -> None:
        window._load_image_from_path(sample_png)
        window.dimension_panel.width_input.setText("100")
        window.dimension_panel.height_input.setText("50")
        window._on_scale_clicked()

        window._on_reset_clicked()

        assert window._loaded is None
        assert window._scaled_image is None
        assert window.scale_button.isEnabled() is False
        assert window.copy_button.isEnabled() is False
        assert window.save_button.isEnabled() is False
        assert window.statusBar().currentMessage() == STATUS_READY


class TestErrorHandling:
    """Every test here deliberately drives an error path.

    Each uses NO_OP_MESSAGE_BOX (see module docstring above) so the
    QMessageBox that would normally appear doesn't block waiting for a
    click that can't happen in a headless test run. The window's own
    error-handling code -- catching the exception, updating status,
    calling _show_error -- still runs exactly as it would for a real user;
    only the final "and now block on a real dialog" step is stubbed out.
    """

    def test_loading_nonexistent_file_shows_error_not_crash(
        self, window: MainWindow, tmp_path: Path
    ) -> None:
        with NO_OP_MESSAGE_BOX:
            # Should not raise -- errors must be caught and handled, not crash.
            window._load_image_from_path(tmp_path / "missing.png")
        assert window._loaded is None

    def test_scaling_without_image_does_not_crash(self, window: MainWindow) -> None:
        with NO_OP_MESSAGE_BOX:
            window._on_scale_clicked()
        assert window._scaled_image is None

    def test_copy_without_scaled_image_does_not_crash(self, window: MainWindow) -> None:
        with NO_OP_MESSAGE_BOX:
            window._on_copy_clicked()

    def test_save_without_scaled_image_does_not_crash(self, window: MainWindow) -> None:
        with NO_OP_MESSAGE_BOX:
            window._on_save_clicked()

    def test_window_still_usable_after_error(
        self, window: MainWindow, sample_png: Path
    ) -> None:
        with NO_OP_MESSAGE_BOX:
            window._on_scale_clicked()  # trigger an error (no image loaded)
        # App should still function normally afterwards.
        window._load_image_from_path(sample_png)
        assert window._loaded is not None
        assert window.statusBar().currentMessage() == STATUS_IMAGE_LOADED


class TestSaveIntegration:
    def test_save_writes_file_to_disk(
        self, window: MainWindow, sample_png: Path, tmp_path: Path, monkeypatch
    ) -> None:
        window._load_image_from_path(sample_png)
        window.dimension_panel.width_input.setText("60")
        window.dimension_panel.height_input.setText("30")
        window._on_scale_clicked()

        out_path = tmp_path / "output.png"
        # Bypass the native file dialog (which can't run headlessly) and
        # call the underlying save logic directly, the same way
        # _on_save_clicked does after the dialog returns a path.
        from PyScaler.core.scaler import save_image

        save_image(window._scaled_image, out_path)
        assert out_path.exists()

        with Image.open(out_path) as saved:
            assert saved.size == (60, 30)


class TestDragAndDrop:
    """Exercises the window's dragEnterEvent/dropEvent handlers directly,
    with real QDragEnterEvent/QDropEvent objects carrying file URLs -- the
    same event types Qt would deliver from an actual OS-level drag, just
    constructed here instead of coming from a real mouse drag.
    """

    def test_drag_enter_accepts_supported_image(
        self, window: MainWindow, sample_png: Path
    ) -> None:
        event = _make_drag_enter_event(sample_png)
        window.dragEnterEvent(event)
        assert event.isAccepted() is True

    def test_drag_enter_rejects_unsupported_file(
        self, window: MainWindow, tmp_path: Path
    ) -> None:
        text_file = tmp_path / "notes.txt"
        text_file.write_text("not an image")

        event = _make_drag_enter_event(text_file)
        window.dragEnterEvent(event)
        assert event.isAccepted() is False

    def test_drop_loads_the_image(self, window: MainWindow, sample_png: Path) -> None:
        event = _make_drop_event(sample_png)
        window.dropEvent(event)

        assert event.isAccepted() is True
        assert window._loaded is not None
        assert window._loaded.width == 300
        assert window._loaded.height == 150
        assert window.statusBar().currentMessage() == STATUS_IMAGE_LOADED

    def test_drop_ignores_unsupported_file(self, window: MainWindow, tmp_path: Path) -> None:
        text_file = tmp_path / "notes.txt"
        text_file.write_text("not an image")

        event = _make_drop_event(text_file)
        window.dropEvent(event)

        assert event.isAccepted() is False
        assert window._loaded is None


class TestFileDialogFlows:
    """Drives _on_open_clicked / _on_save_clicked exactly as a button click
    would, with QFileDialog's static methods mocked to return a path
    immediately instead of blocking on a native dialog (which can't be
    driven headlessly). Everything downstream of the dialog call --
    load_image / save_image, status updates, extension normalization --
    runs unmodified.
    """

    def test_open_dialog_loads_selected_file(
        self, window: MainWindow, sample_png: Path
    ) -> None:
        with patch(
            "PyScaler.ui.main_window.QFileDialog.getOpenFileName",
            return_value=(str(sample_png), "Images"),
        ):
            window._on_open_clicked()

        assert window._loaded is not None
        assert window._loaded.width == 300

    def test_open_dialog_cancelled_does_nothing(self, window: MainWindow) -> None:
        with patch(
            "PyScaler.ui.main_window.QFileDialog.getOpenFileName",
            return_value=("", ""),
        ):
            window._on_open_clicked()

        assert window._loaded is None
        assert window.statusBar().currentMessage() == STATUS_READY

    def test_save_dialog_writes_chosen_path(
        self, window: MainWindow, sample_png: Path, tmp_path: Path
    ) -> None:
        window._load_image_from_path(sample_png)
        window.dimension_panel.width_input.setText("120")
        window.dimension_panel.height_input.setText("60")
        window._on_scale_clicked()

        out_path = tmp_path / "chosen_output.png"
        with patch(
            "PyScaler.ui.main_window.QFileDialog.getSaveFileName",
            return_value=(str(out_path), "PNG Image"),
        ):
            window._on_save_clicked()

        assert out_path.exists()
        assert window.statusBar().currentMessage() == STATUS_IMAGE_SAVED
        with Image.open(out_path) as saved:
            assert saved.size == (120, 60)

    def test_save_dialog_normalizes_unsupported_extension_to_png(
        self, window: MainWindow, sample_png: Path, tmp_path: Path
    ) -> None:
        window._load_image_from_path(sample_png)
        window.dimension_panel.width_input.setText("80")
        window.dimension_panel.height_input.setText("40")
        window._on_scale_clicked()

        # Simulates a native dialog returning a path with no/garbage
        # extension (possible on some platforms/filters); the window falls
        # back to .png rather than failing outright.
        out_path_no_ext = tmp_path / "chosen_output_noext"
        with patch(
            "PyScaler.ui.main_window.QFileDialog.getSaveFileName",
            return_value=(str(out_path_no_ext), "All Files"),
        ):
            window._on_save_clicked()

        assert out_path_no_ext.with_suffix(".png").exists()

    def test_save_dialog_cancelled_does_not_write_or_crash(
        self, window: MainWindow, sample_png: Path
    ) -> None:
        window._load_image_from_path(sample_png)
        window.dimension_panel.width_input.setText("80")
        window.dimension_panel.height_input.setText("40")
        window._on_scale_clicked()

        with patch(
            "PyScaler.ui.main_window.QFileDialog.getSaveFileName",
            return_value=("", ""),
        ):
            window._on_save_clicked()  # should return early, not raise

        assert window.statusBar().currentMessage() == STATUS_IMAGE_SCALED


class TestClipboardIntegration:
    def test_copy_button_succeeds_with_scaled_image(
        self, window: MainWindow, sample_png: Path
    ) -> None:
        window._load_image_from_path(sample_png)
        window.dimension_panel.width_input.setText("100")
        window.dimension_panel.height_input.setText("50")
        window._on_scale_clicked()

        window._on_copy_clicked()

        assert window.statusBar().currentMessage() == STATUS_IMAGE_COPIED
