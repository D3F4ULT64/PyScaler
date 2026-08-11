"""Tests for PyScaler.core.scaler.

These tests exercise only the pure image-processing logic and never import
or start a Qt application, so they run quickly and headlessly (no display
server required).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image

from PyScaler.core.scaler import (
    ImageLoadError,
    ImageSaveError,
    InvalidDimensionsError,
    LoadedImage,
    calculate_locked_height,
    calculate_locked_width,
    image_has_transparency,
    load_image,
    save_image,
    scale_image,
    validate_dimensions,
)


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


def make_image(mode: str, size: tuple[int, int], color) -> Image.Image:
    return Image.new(mode, size, color)


@pytest.fixture
def rgb_image() -> Image.Image:
    return make_image("RGB", (200, 100), (255, 0, 0))


@pytest.fixture
def rgba_image() -> Image.Image:
    img = make_image("RGBA", (200, 100), (255, 0, 0, 128))
    return img


@pytest.fixture
def grayscale_image() -> Image.Image:
    return make_image("L", (150, 150), 128)


@pytest.fixture
def palette_image() -> Image.Image:
    img = make_image("RGB", (64, 64), (10, 200, 30))
    return img.convert("P")


# ---------------------------------------------------------------------------
# validate_dimensions
# ---------------------------------------------------------------------------


class TestValidateDimensions:
    def test_accepts_positive_integers(self) -> None:
        validate_dimensions(100, 200)  # should not raise

    def test_rejects_zero_width(self) -> None:
        with pytest.raises(InvalidDimensionsError):
            validate_dimensions(0, 100)

    def test_rejects_zero_height(self) -> None:
        with pytest.raises(InvalidDimensionsError):
            validate_dimensions(100, 0)

    def test_rejects_negative_width(self) -> None:
        with pytest.raises(InvalidDimensionsError):
            validate_dimensions(-50, 100)

    def test_rejects_negative_height(self) -> None:
        with pytest.raises(InvalidDimensionsError):
            validate_dimensions(100, -50)

    def test_rejects_excessively_large_dimension(self) -> None:
        with pytest.raises(InvalidDimensionsError):
            validate_dimensions(999_999, 100)

    def test_rejects_non_integer(self) -> None:
        with pytest.raises(InvalidDimensionsError):
            validate_dimensions(100.5, 100)  # type: ignore[arg-type]

    def test_rejects_bool_as_dimension(self) -> None:
        # bool is technically an int subclass in Python; make sure it's
        # explicitly rejected rather than silently treated as 0/1.
        with pytest.raises(InvalidDimensionsError):
            validate_dimensions(True, 100)  # type: ignore[arg-type]

    def test_accepts_max_boundary(self) -> None:
        validate_dimensions(20_000, 20_000)

    def test_rejects_just_over_max_boundary(self) -> None:
        with pytest.raises(InvalidDimensionsError):
            validate_dimensions(20_001, 100)


# ---------------------------------------------------------------------------
# aspect ratio calculations
# ---------------------------------------------------------------------------


class TestAspectRatioCalculations:
    def test_locked_height_matches_ratio(self) -> None:
        # 200x100 original -> ratio 0.5; target width 400 -> height 200
        assert calculate_locked_height(200, 100, 400) == 200

    def test_locked_width_matches_ratio(self) -> None:
        assert calculate_locked_width(200, 100, 200) == 400

    def test_locked_height_rounds_sensibly(self) -> None:
        # 300x100 original -> ratio 1/3; target width 100 -> height 33.33 -> 33
        assert calculate_locked_height(300, 100, 100) == 33

    def test_locked_dimension_never_below_one(self) -> None:
        # Extremely wide/short source, tiny target should still clamp to >=1
        assert calculate_locked_height(10_000, 1, 1) >= 1
        assert calculate_locked_width(1, 10_000, 1) >= 1

    def test_locked_height_square_image(self) -> None:
        assert calculate_locked_height(500, 500, 250) == 250

    def test_locked_height_raises_on_invalid_original(self) -> None:
        with pytest.raises(InvalidDimensionsError):
            calculate_locked_height(0, 100, 50)

    def test_locked_width_raises_on_zero_target(self) -> None:
        with pytest.raises(InvalidDimensionsError):
            calculate_locked_width(200, 100, 0)

    def test_round_trip_consistency(self) -> None:
        # Locking width->height then height->width from that result should
        # land back on (approximately) the original target width.
        original_w, original_h = 1920, 1080
        target_w = 800
        locked_h = calculate_locked_height(original_w, original_h, target_w)
        recovered_w = calculate_locked_width(original_w, original_h, locked_h)
        assert abs(recovered_w - target_w) <= 1


# ---------------------------------------------------------------------------
# scale_image: output dimensions
# ---------------------------------------------------------------------------


class TestScaleImageDimensions:
    def test_produces_exact_requested_dimensions_upscale(self, rgb_image: Image.Image) -> None:
        result = scale_image(rgb_image, 400, 300)
        assert result.size == (400, 300)

    def test_produces_exact_requested_dimensions_downscale(self, rgb_image: Image.Image) -> None:
        result = scale_image(rgb_image, 50, 25)
        assert result.size == (50, 25)

    def test_non_square_target(self, rgb_image: Image.Image) -> None:
        result = scale_image(rgb_image, 37, 213)
        assert result.size == (37, 213)

    def test_same_size_is_a_noop_dimension_wise(self, rgb_image: Image.Image) -> None:
        result = scale_image(rgb_image, rgb_image.width, rgb_image.height)
        assert result.size == rgb_image.size

    def test_scale_to_1x1(self, rgb_image: Image.Image) -> None:
        result = scale_image(rgb_image, 1, 1)
        assert result.size == (1, 1)

    def test_does_not_mutate_original(self, rgb_image: Image.Image) -> None:
        original_size = rgb_image.size
        scale_image(rgb_image, 10, 10)
        assert rgb_image.size == original_size

    def test_returns_new_object_not_same_reference(self, rgb_image: Image.Image) -> None:
        result = scale_image(rgb_image, rgb_image.width, rgb_image.height)
        assert result is not rgb_image

    def test_invalid_target_dimensions_raise(self, rgb_image: Image.Image) -> None:
        with pytest.raises(InvalidDimensionsError):
            scale_image(rgb_image, 0, 100)
        with pytest.raises(InvalidDimensionsError):
            scale_image(rgb_image, 100, -5)


# ---------------------------------------------------------------------------
# scale_image: mode / transparency preservation
# ---------------------------------------------------------------------------


class TestScaleImageModes:
    def test_rgb_stays_rgb(self, rgb_image: Image.Image) -> None:
        result = scale_image(rgb_image, 50, 50)
        assert result.mode == "RGB"

    def test_rgba_stays_rgba(self, rgba_image: Image.Image) -> None:
        result = scale_image(rgba_image, 50, 50)
        assert result.mode == "RGBA"

    def test_rgba_preserves_transparency_flag(self, rgba_image: Image.Image) -> None:
        result = scale_image(rgba_image, 50, 50)
        assert image_has_transparency(result)

    def test_grayscale_stays_grayscale(self, grayscale_image: Image.Image) -> None:
        result = scale_image(grayscale_image, 75, 75)
        assert result.mode == "L"

    def test_palette_image_converted_for_quality(self, palette_image: Image.Image) -> None:
        # Palette images should be converted away from "P" before LANCZOS
        # resampling, since indexed color can't be smoothly interpolated.
        result = scale_image(palette_image, 32, 32)
        assert result.mode in ("RGB", "RGBA")

    def test_palette_with_transparency_becomes_rgba(self) -> None:
        base = Image.new("RGBA", (40, 40), (0, 255, 0, 0))
        palette_img = base.convert("P", palette=Image.Palette.ADAPTIVE)
        # Simulate a paletted image that declares a transparency index, as
        # real-world GIFs commonly do.
        palette_img.info["transparency"] = 0
        result = scale_image(palette_img, 20, 20)
        assert result.mode == "RGBA"

    def test_alpha_pixel_values_are_reasonable_after_scale(self, rgba_image: Image.Image) -> None:
        result = scale_image(rgba_image, 10, 10)
        alpha_channel = result.split()[-1]
        # Original was uniformly 128 alpha; scaling a flat-color image
        # should keep alpha close to the source value everywhere.
        extrema = alpha_channel.getextrema()
        assert 120 <= extrema[0] <= 128
        assert 120 <= extrema[1] <= 136


# ---------------------------------------------------------------------------
# image_has_transparency
# ---------------------------------------------------------------------------


class TestImageHasTransparency:
    def test_rgb_has_no_transparency(self, rgb_image: Image.Image) -> None:
        assert image_has_transparency(rgb_image) is False

    def test_rgba_has_transparency(self, rgba_image: Image.Image) -> None:
        assert image_has_transparency(rgba_image) is True

    def test_grayscale_has_no_transparency(self, grayscale_image: Image.Image) -> None:
        assert image_has_transparency(grayscale_image) is False

    def test_la_mode_has_transparency(self) -> None:
        img = Image.new("LA", (10, 10), (100, 200))
        assert image_has_transparency(img) is True

    def test_palette_without_transparency_info(self, palette_image: Image.Image) -> None:
        assert image_has_transparency(palette_image) is False


# ---------------------------------------------------------------------------
# load_image
# ---------------------------------------------------------------------------


class TestLoadImage:
    def test_loads_png_successfully(self, tmp_path: Path, rgb_image: Image.Image) -> None:
        file_path = tmp_path / "test.png"
        rgb_image.save(file_path, format="PNG")

        loaded = load_image(file_path)
        assert isinstance(loaded, LoadedImage)
        assert loaded.width == rgb_image.width
        assert loaded.height == rgb_image.height

    def test_loads_jpeg_successfully(self, tmp_path: Path, rgb_image: Image.Image) -> None:
        file_path = tmp_path / "test.jpg"
        rgb_image.save(file_path, format="JPEG")

        loaded = load_image(file_path)
        assert loaded.width == rgb_image.width
        assert loaded.height == rgb_image.height

    def test_loads_bmp_successfully(self, tmp_path: Path, rgb_image: Image.Image) -> None:
        file_path = tmp_path / "test.bmp"
        rgb_image.save(file_path, format="BMP")

        loaded = load_image(file_path)
        assert loaded.width == rgb_image.width

    def test_loads_gif_successfully(self, tmp_path: Path, rgb_image: Image.Image) -> None:
        file_path = tmp_path / "test.gif"
        rgb_image.save(file_path, format="GIF")

        loaded = load_image(file_path)
        assert loaded.width == rgb_image.width

    def test_loads_tiff_successfully(self, tmp_path: Path, rgb_image: Image.Image) -> None:
        file_path = tmp_path / "test.tiff"
        rgb_image.save(file_path, format="TIFF")

        loaded = load_image(file_path)
        assert loaded.width == rgb_image.width

    def test_loads_webp_successfully(self, tmp_path: Path, rgb_image: Image.Image) -> None:
        file_path = tmp_path / "test.webp"
        rgb_image.save(file_path, format="WEBP")

        loaded = load_image(file_path)
        assert loaded.width == rgb_image.width

    def test_raises_on_missing_file(self, tmp_path: Path) -> None:
        with pytest.raises(ImageLoadError):
            load_image(tmp_path / "does_not_exist.png")

    def test_raises_on_directory_path(self, tmp_path: Path) -> None:
        with pytest.raises(ImageLoadError):
            load_image(tmp_path)

    def test_raises_on_unsupported_extension(self, tmp_path: Path) -> None:
        file_path = tmp_path / "test.txt"
        file_path.write_text("not an image")
        with pytest.raises(ImageLoadError):
            load_image(file_path)

    def test_raises_on_corrupted_image_data(self, tmp_path: Path) -> None:
        file_path = tmp_path / "corrupt.png"
        file_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"garbage" * 20)
        with pytest.raises(ImageLoadError):
            load_image(file_path)

    def test_loaded_image_is_independent_of_source_file(
        self, tmp_path: Path, rgb_image: Image.Image
    ) -> None:
        file_path = tmp_path / "test.png"
        rgb_image.save(file_path, format="PNG")

        loaded = load_image(file_path)
        file_path.unlink()  # delete source file after loading

        # Should still be able to use the in-memory image without error.
        result = scale_image(loaded.image, 10, 10)
        assert result.size == (10, 10)

    def test_has_transparency_property(self, tmp_path: Path, rgba_image: Image.Image) -> None:
        file_path = tmp_path / "test.png"
        rgba_image.save(file_path, format="PNG")

        loaded = load_image(file_path)
        assert loaded.has_transparency is True


# ---------------------------------------------------------------------------
# save_image
# ---------------------------------------------------------------------------


class TestSaveImage:
    def test_saves_png(self, tmp_path: Path, rgba_image: Image.Image) -> None:
        out_path = tmp_path / "out.png"
        result_path = save_image(rgba_image, out_path)

        assert result_path.exists()
        with Image.open(result_path) as saved:
            assert saved.mode == "RGBA"
            assert saved.size == rgba_image.size

    def test_saves_jpeg(self, tmp_path: Path, rgb_image: Image.Image) -> None:
        out_path = tmp_path / "out.jpg"
        result_path = save_image(rgb_image, out_path)

        assert result_path.exists()
        with Image.open(result_path) as saved:
            assert saved.format == "JPEG"

    def test_saving_rgba_as_jpeg_flattens_instead_of_crashing(
        self, tmp_path: Path, rgba_image: Image.Image
    ) -> None:
        out_path = tmp_path / "out.jpg"
        result_path = save_image(rgba_image, out_path)

        assert result_path.exists()
        with Image.open(result_path) as saved:
            # JPEG has no alpha channel; must have been flattened to RGB.
            assert saved.mode == "RGB"

    def test_saving_rgba_as_bmp_flattens(self, tmp_path: Path, rgba_image: Image.Image) -> None:
        out_path = tmp_path / "out.bmp"
        result_path = save_image(rgba_image, out_path)
        assert result_path.exists()

    def test_saves_webp_preserving_alpha(self, tmp_path: Path, rgba_image: Image.Image) -> None:
        out_path = tmp_path / "out.webp"
        result_path = save_image(rgba_image, out_path)
        with Image.open(result_path) as saved:
            assert saved.mode == "RGBA"

    def test_raises_on_unsupported_extension(self, tmp_path: Path, rgb_image: Image.Image) -> None:
        out_path = tmp_path / "out.xyz"
        with pytest.raises(ImageSaveError):
            save_image(rgb_image, out_path)

    def test_creates_missing_parent_directories(
        self, tmp_path: Path, rgb_image: Image.Image
    ) -> None:
        out_path = tmp_path / "nested" / "dirs" / "out.png"
        result_path = save_image(rgb_image, out_path)
        assert result_path.exists()

    def test_raises_on_unwritable_directory(self, tmp_path: Path, rgb_image: Image.Image) -> None:
        readonly_dir = tmp_path / "readonly"
        readonly_dir.mkdir()
        readonly_dir.chmod(0o400)  # read-only, no write/execute for owner
        out_path = readonly_dir / "sub" / "out.png"

        try:
            if os.geteuid() == 0:
                pytest.skip(
                    "Running as root: permission bits don't restrict root, "
                    "so this check can't be exercised in this environment."
                )
            with pytest.raises(ImageSaveError):
                save_image(rgb_image, out_path)
        finally:
            readonly_dir.chmod(0o700)  # restore so tmp_path cleanup works

    def test_does_not_mutate_original_when_flattening(
        self, tmp_path: Path, rgba_image: Image.Image
    ) -> None:
        original_mode = rgba_image.mode
        save_image(rgba_image, tmp_path / "out.jpg")
        assert rgba_image.mode == original_mode


# ---------------------------------------------------------------------------
# End-to-end: load -> scale -> save
# ---------------------------------------------------------------------------


class TestEndToEndPipeline:
    def test_full_pipeline_rgb(self, tmp_path: Path, rgb_image: Image.Image) -> None:
        src_path = tmp_path / "src.png"
        rgb_image.save(src_path, format="PNG")

        loaded = load_image(src_path)
        scaled = scale_image(loaded.image, 64, 48)
        out_path = save_image(scaled, tmp_path / "result.png")

        with Image.open(out_path) as final:
            assert final.size == (64, 48)

    def test_full_pipeline_rgba_to_jpeg(self, tmp_path: Path, rgba_image: Image.Image) -> None:
        src_path = tmp_path / "src.png"
        rgba_image.save(src_path, format="PNG")

        loaded = load_image(src_path)
        scaled = scale_image(loaded.image, 80, 80)
        out_path = save_image(scaled, tmp_path / "result.jpg")

        with Image.open(out_path) as final:
            assert final.size == (80, 80)
            assert final.mode == "RGB"

    def test_full_pipeline_aspect_locked(self, tmp_path: Path, rgb_image: Image.Image) -> None:
        src_path = tmp_path / "src.png"
        rgb_image.save(src_path, format="PNG")

        loaded = load_image(src_path)
        target_width = 500
        target_height = calculate_locked_height(loaded.width, loaded.height, target_width)
        scaled = scale_image(loaded.image, target_width, target_height)

        assert scaled.size == (target_width, target_height)
