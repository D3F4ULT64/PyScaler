"""Core image-scaling logic for PyScaler.

This module contains no GUI dependencies. It works purely with Pillow
``Image`` objects and plain Python data, so it can be imported and tested
without ever creating a Qt application.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Formats PyScaler knows how to open, keyed by the lowercase file extension
#: (without the leading dot) that Pillow associates with them.
SUPPORTED_INPUT_EXTENSIONS: frozenset[str] = frozenset(
    {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tiff", "tif"}
)

#: Formats PyScaler offers in the "Save As" dialog, mapped to the Pillow
#: format name used when writing them.
SUPPORTED_SAVE_FORMATS: dict[str, str] = {
    "png": "PNG",
    "jpg": "JPEG",
    "jpeg": "JPEG",
    "webp": "WEBP",
    "bmp": "BMP",
    "gif": "GIF",
    "tiff": "TIFF",
    "tif": "TIFF",
}

#: Formats that cannot store an alpha channel. Saving an image with
#: transparency into one of these requires flattening onto a background.
FORMATS_WITHOUT_ALPHA: frozenset[str] = frozenset({"JPEG", "BMP"})

#: Hard ceiling on a single output dimension. This is a sanity limit, not a
#: quality setting -- it exists to stop obviously-wrong input (e.g. a stray
#: extra zero) from trying to allocate a multi-gigabyte bitmap.
MAX_DIMENSION_PX = 20_000

#: Pillow resampling filter used for all scaling. LANCZOS gives the best
#: quality for both upscaling and downscaling of photographic content.
RESAMPLE_FILTER = Image.Resampling.LANCZOS


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class PyScalerError(Exception):
    """Base class for all PyScaler-specific errors.

    Every error raised by this module is one of these, so callers (the GUI
    layer, in particular) can catch a single type and know it's a
    recoverable, user-facing problem rather than a genuine bug.
    """


class ImageLoadError(PyScalerError):
    """Raised when an image file cannot be opened or decoded."""


class InvalidDimensionsError(PyScalerError):
    """Raised when requested target dimensions are not usable."""


class ImageSaveError(PyScalerError):
    """Raised when a scaled image cannot be written to disk."""


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LoadedImage:
    """An image that has been opened from disk, plus its provenance.

    ``image`` is fully loaded into memory (not a lazy/deferred Pillow
    handle) so the source file can be closed or replaced without affecting
    anything already read.
    """

    image: Image.Image
    source_path: Path

    @property
    def width(self) -> int:
        return self.image.width

    @property
    def height(self) -> int:
        return self.image.height

    @property
    def has_transparency(self) -> bool:
        return image_has_transparency(self.image)


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def load_image(path: str | Path) -> LoadedImage:
    """Open an image file from disk and return it fully decoded.

    Raises:
        ImageLoadError: if the path does not exist, is not a file, has an
            unsupported extension, or Pillow cannot decode it (corrupted or
            unrecognised data).
    """
    file_path = Path(path)

    if not file_path.exists():
        raise ImageLoadError(f"File not found: {file_path}")
    if not file_path.is_file():
        raise ImageLoadError(f"Not a file: {file_path}")

    extension = file_path.suffix.lower().lstrip(".")
    if extension not in SUPPORTED_INPUT_EXTENSIONS:
        supported = ", ".join(sorted(SUPPORTED_INPUT_EXTENSIONS))
        raise ImageLoadError(
            f"Unsupported file type '.{extension}'. Supported types: {supported}"
        )

    try:
        with Image.open(file_path) as handle:
            # Apply EXIF orientation (common on phone-camera JPEGs) so the
            # image is loaded the way the user actually sees it elsewhere.
            oriented = ImageOps.exif_transpose(handle)
            if oriented is None:
                oriented = handle
            # .load() forces full decode now, so a truncated/corrupt file
            # fails here with a clear error rather than later, mid-scale.
            oriented.load()
            image = oriented.copy()
    except ImageLoadError:
        raise
    except Exception as exc:  # Pillow raises many different exception types
        raise ImageLoadError(
            f"Could not read image '{file_path.name}'. The file may be "
            f"corrupted or in an unsupported format."
        ) from exc

    return LoadedImage(image=image, source_path=file_path)


# ---------------------------------------------------------------------------
# Dimension validation and aspect-ratio math
# ---------------------------------------------------------------------------


def validate_dimensions(width: int, height: int) -> None:
    """Validate a pair of target dimensions.

    Raises:
        InvalidDimensionsError: if either dimension is not a positive
            integer, or exceeds :data:`MAX_DIMENSION_PX`.
    """
    for name, value in (("Width", width), ("Height", height)):
        if not isinstance(value, int) or isinstance(value, bool):
            raise InvalidDimensionsError(f"{name} must be a whole number.")
        if value <= 0:
            raise InvalidDimensionsError(f"{name} must be greater than zero.")
        if value > MAX_DIMENSION_PX:
            raise InvalidDimensionsError(
                f"{name} is too large (max {MAX_DIMENSION_PX:,}px)."
            )


def calculate_locked_height(original_width: int, original_height: int, target_width: int) -> int:
    """Compute the height that preserves aspect ratio for a given target width.

    Result is clamped to a minimum of 1px so a very wide/short source image
    can never round down to zero.
    """
    if original_width <= 0 or original_height <= 0:
        raise InvalidDimensionsError("Original image has invalid dimensions.")
    if target_width <= 0:
        raise InvalidDimensionsError("Width must be greater than zero.")

    ratio = original_height / original_width
    computed = round(target_width * ratio)
    return max(1, computed)


def calculate_locked_width(original_width: int, original_height: int, target_height: int) -> int:
    """Compute the width that preserves aspect ratio for a given target height.

    Result is clamped to a minimum of 1px, mirroring
    :func:`calculate_locked_height`.
    """
    if original_width <= 0 or original_height <= 0:
        raise InvalidDimensionsError("Original image has invalid dimensions.")
    if target_height <= 0:
        raise InvalidDimensionsError("Height must be greater than zero.")

    ratio = original_width / original_height
    computed = round(target_height * ratio)
    return max(1, computed)


# ---------------------------------------------------------------------------
# Scaling
# ---------------------------------------------------------------------------


def image_has_transparency(image: Image.Image) -> bool:
    """Return True if the image mode/metadata indicates it may be non-opaque."""
    if image.mode in ("RGBA", "LA", "PA"):
        return True
    if image.mode == "P" and "transparency" in image.info:
        return True
    return False


def scale_image(image: Image.Image, target_width: int, target_height: int) -> Image.Image:
    """Return a new image scaled to exactly ``target_width`` x ``target_height``.

    The source ``image`` is never modified -- a new :class:`~PIL.Image.Image`
    is always returned. Palette ("P") images are converted to RGB or RGBA
    first so that LANCZOS resampling (which requires interpolation between
    channel values) produces smooth results instead of an indexed-color
    reinterpretation.

    Raises:
        InvalidDimensionsError: if the target dimensions fail validation.
    """
    validate_dimensions(target_width, target_height)

    working_image = image
    if working_image.mode == "P":
        working_image = working_image.convert(
            "RGBA" if image_has_transparency(working_image) else "RGB"
        )
    elif working_image.mode not in ("RGB", "RGBA", "L", "LA", "1", "CMYK"):
        # Cover any other exotic mode (e.g. "I", "F") by normalising to RGB
        # so downstream save/clipboard code has a small, known set of modes
        # to handle.
        working_image = working_image.convert("RGB")

    return working_image.resize((target_width, target_height), resample=RESAMPLE_FILTER)


# ---------------------------------------------------------------------------
# Saving
# ---------------------------------------------------------------------------


def _flatten_on_white(image: Image.Image) -> Image.Image:
    """Composite a transparent image onto an opaque white background."""
    if image.mode in ("RGBA", "LA"):
        background = Image.new("RGB", image.size, (255, 255, 255))
        background.paste(image, mask=image.split()[-1])
        return background
    if image.mode == "P" and "transparency" in image.info:
        rgba = image.convert("RGBA")
        return _flatten_on_white(rgba)
    return image.convert("RGB")


def save_image(image: Image.Image, path: str | Path, *, quality: int = 95) -> Path:
    """Save ``image`` to ``path``, inferring format from the file extension.

    If the target format cannot store transparency (JPEG, BMP) and the
    image has an alpha channel, the image is flattened onto a white
    background first rather than failing or silently producing a corrupt
    file with an unsupported alpha byte layout.

    Raises:
        ImageSaveError: on an unsupported extension, an unwritable path
            (bad permissions, missing parent directory that cannot be
            created, disk full, etc.), or any other Pillow write failure.
    """
    file_path = Path(path)
    extension = file_path.suffix.lower().lstrip(".")

    if extension not in SUPPORTED_SAVE_FORMATS:
        supported = ", ".join(sorted(SUPPORTED_SAVE_FORMATS))
        raise ImageSaveError(
            f"Unsupported save format '.{extension}'. Supported types: {supported}"
        )

    pillow_format = SUPPORTED_SAVE_FORMATS[extension]
    to_write = image

    if pillow_format in FORMATS_WITHOUT_ALPHA and image_has_transparency(image):
        to_write = _flatten_on_white(image)

    try:
        file_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ImageSaveError(f"Could not create folder for '{file_path}': {exc}") from exc

    save_kwargs: dict[str, object] = {}
    if pillow_format == "JPEG":
        save_kwargs["quality"] = quality
        save_kwargs["optimize"] = True
    elif pillow_format == "PNG":
        save_kwargs["optimize"] = True
    elif pillow_format == "WEBP":
        save_kwargs["quality"] = quality

    try:
        to_write.save(file_path, format=pillow_format, **save_kwargs)
    except PermissionError as exc:
        raise ImageSaveError(f"Permission denied writing to '{file_path}'.") from exc
    except OSError as exc:
        raise ImageSaveError(f"Could not save image to '{file_path}': {exc}") from exc
    except Exception as exc:
        raise ImageSaveError(f"Could not save image to '{file_path}': {exc}") from exc

    return file_path
