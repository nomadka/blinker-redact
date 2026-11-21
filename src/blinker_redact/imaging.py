"""Image loading/saving with EXIF normalization and metadata stripping."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from .config import OutputConfig
from .errors import InputError

SUPPORTED_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


@dataclass(slots=True)
class LoadedImage:
    image: Image.Image
    bgr: np.ndarray
    width: int
    height: int
    source_suffix: str
    path: Path


def load_image(path: Path | str) -> LoadedImage:
    path = Path(path)
    if not path.is_file():
        raise InputError(f"Input not found: {path}")
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise InputError(
            f"Unsupported image type '{suffix}'. Supported: {', '.join(sorted(SUPPORTED_SUFFIXES))}"
        )

    try:
        with Image.open(path) as opened:
            opened.load()
            oriented = ImageOps.exif_transpose(opened)
            image = oriented.convert("RGB")
    except Exception as exc:  # noqa: BLE001 - PIL raises several concrete types
        raise InputError(f"Could not read image {path}: {exc}") from exc

    bgr = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
    return LoadedImage(
        image=image,
        bgr=np.ascontiguousarray(bgr),
        width=image.width,
        height=image.height,
        source_suffix=suffix,
        path=path,
    )


def _normalized_suffix(path: Path, source_suffix: str) -> str:
    suffix = path.suffix.lower()
    if not suffix:
        suffix = source_suffix
    if suffix == ".jpeg":
        suffix = ".jpg"
    if suffix not in SUPPORTED_SUFFIXES:
        raise InputError(
            f"Unsupported output type '{suffix}'. Supported: {', '.join(sorted(SUPPORTED_SUFFIXES))}"
        )
    return suffix


def save_image(image: Image.Image, path: Path | str, config: OutputConfig, source_suffix: str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    suffix = _normalized_suffix(path, source_suffix)

    # A fresh image guarantees EXIF/XMP/ICC payloads are not carried over.
    clean = Image.new("RGB", image.size)
    clean.paste(image.convert("RGB"), (0, 0))

    try:
        if suffix in {".jpg"}:
            clean.save(path, format="JPEG", quality=config.jpeg_quality, optimize=True)
        elif suffix == ".png":
            clean.save(path, format="PNG", compress_level=6)
        elif suffix == ".webp":
            clean.save(path, format="WEBP", quality=config.webp_quality, method=4)
        elif suffix == ".bmp":
            clean.save(path, format="BMP")
        elif suffix in {".tif", ".tiff"}:
            clean.save(path, format="TIFF", compression="tiff_lzw")
    except OSError as exc:
        raise InputError(f"Could not write {path}: {exc}") from exc
    return path


def file_sha256(path: Path | str, chunk_size: int = 1 << 20) -> str:
    import hashlib

    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()
