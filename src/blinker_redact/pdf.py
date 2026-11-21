"""PDF ingest and image-only rebuild (optional `[pdf]` extra).

Security model: source pages are rasterized and the output PDF is rebuilt from
images only. No text layer, annotations, forms, attachments, or metadata are
carried over.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .errors import DetectorUnavailable, InputError
from .imaging import LoadedImage

DEFAULT_DPI = 200


def pdf_available() -> bool:
    return importlib.util.find_spec("pypdfium2") is not None


def _require_pdfium():
    if not pdf_available():
        raise DetectorUnavailable(
            "PDF support requires the [pdf] extra: uv sync --extra pdf"
        )
    import pypdfium2 as pdfium  # type: ignore[import-not-found]

    return pdfium


def render_pdf(path: Path | str, dpi: int = DEFAULT_DPI) -> list[LoadedImage]:
    """Rasterize every page into an RGB image plus its BGR working copy."""
    path = Path(path)
    if not path.is_file():
        raise InputError(f"Input not found: {path}")
    if dpi < 36 or dpi > 600:
        raise InputError(f"DPI must be between 36 and 600, got {dpi}")

    pdfium = _require_pdfium()
    try:
        document = pdfium.PdfDocument(str(path))
    except Exception as exc:  # noqa: BLE001 - pdfium raises several types
        raise InputError(f"Could not open PDF {path}: {exc}") from exc

    pages: list[LoadedImage] = []
    try:
        page_count = len(document)
        if page_count == 0:
            raise InputError(f"PDF has no pages: {path}")
        scale = dpi / 72
        for index in range(page_count):
            try:
                pil = document[index].render(scale=scale).to_pil().convert("RGB")
            except Exception as exc:  # noqa: BLE001
                raise InputError(
                    f"Could not render page {index + 1} of {path}: {exc}"
                ) from exc
            bgr = cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR)
            pages.append(
                LoadedImage(
                    image=pil,
                    bgr=np.ascontiguousarray(bgr),
                    width=pil.width,
                    height=pil.height,
                    source_suffix=".pdf",
                    path=path,
                )
            )
    finally:
        document.close()
    return pages


def save_pdf(
    pages: list[LoadedImage | Image.Image],
    path: Path | str,
    *,
    dpi: int = DEFAULT_DPI,
    jpeg_quality: int = 92,
) -> Path:
    """Write an image-only PDF with blank document metadata."""
    if not pages:
        raise InputError("No pages to write")

    images = [
        page.image.convert("RGB") if isinstance(page, LoadedImage) else page.convert("RGB")
        for page in pages
    ]
    path = Path(path)
    if path.suffix.lower() != ".pdf":
        raise InputError(f"PDF output must end in .pdf, got '{path.suffix}'")
    path.parent.mkdir(parents=True, exist_ok=True)

    first, *rest = images
    try:
        first.save(
            path,
            format="PDF",
            resolution=dpi,
            save_all=True,
            append_images=rest,
            quality=jpeg_quality,
            title="",
            author="",
            subject="",
            creator="",
            producer="",
            keywords="",
        )
    except OSError as exc:
        raise InputError(f"Could not write PDF {path}: {exc}") from exc
    return path
