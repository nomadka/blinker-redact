"""1D/2D Barcode detection with zxing-cpp.

Requires the `barcodes` extra: uv sync --extra barcodes
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

import cv2

from ..types import Box, Detection
from .base import ImageContext

if TYPE_CHECKING:
    pass

_INSTALL_HINT = (
    "Install it with: uv sync --extra barcodes"
)

_LOCK = threading.Lock()
_ZXING_AVAILABLE: bool | None = None
_ZXING_ERROR: str | None = None


def _check_zxing() -> tuple[bool, str | None]:
    global _ZXING_AVAILABLE, _ZXING_ERROR
    if _ZXING_AVAILABLE is not None:
        return _ZXING_AVAILABLE, _ZXING_ERROR
    with _LOCK:
        if _ZXING_AVAILABLE is not None:
            return _ZXING_AVAILABLE, _ZXING_ERROR
        try:
            import zxingcpp  # noqa: F401
            _ZXING_AVAILABLE = True
            _ZXING_ERROR = None
        except ImportError:
            _ZXING_AVAILABLE = False
            _ZXING_ERROR = f"zxing-cpp not installed. {_INSTALL_HINT}"
    return _ZXING_AVAILABLE, _ZXING_ERROR


def is_available() -> bool:
    available, _ = _check_zxing()
    return available


def unavailability_reason() -> str | None:
    _, error = _check_zxing()
    return error


class BarcodeDetector:
    """Barcode detector using zxing-cpp.

    Supports: EAN-13, EAN-8, UPC-A, UPC-E, Code 128, Code 39, ITF, Codabar,
    QR Code, Data Matrix, Aztec, PDF417.
    """

    name = "barcode"

    def __init__(self, threshold: float = 0.0) -> None:
        # threshold not used for barcode detection (binary result)
        self.threshold = threshold

    def available(self) -> bool:
        return is_available()

    def detect(self, ctx: ImageContext) -> list[Detection]:
        available, error = _check_zxing()
        if not available:
            ctx.warnings.append(error or "zxing-cpp not available")
            return []

        import zxingcpp

        # Convert BGR to RGB for zxingcpp
        rgb = cv2.cvtColor(ctx.bgr, cv2.COLOR_BGR2RGB)

        try:
            results = zxingcpp.read_barcodes(rgb)
        except Exception as exc:  # noqa: BLE001
            ctx.warnings.append(f"Barcode detection failed: {exc}")
            return []

        detections: list[Detection] = []
        for result in results:
            # zxingcpp returns position as 4 points (top-left, top-right, bottom-right, bottom-left)
            if result.position is None or len(result.position) < 4:
                continue

            # Convert to pixel coordinates
            pts = [(float(p.x), float(p.y)) for p in result.position]
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            x1, x2 = min(xs), max(xs)
            y1, y2 = min(ys), max(ys)

            try:
                box = Box.from_pixels(x1, y1, x2, y2, ctx.width, ctx.height)
            except ValueError:
                continue

            detections.append(
                Detection(
                    entity="barcode",
                    box=box,
                    confidence=0.95,
                    source="zxingcpp",
                    meta={
                        "detector": "zxingcpp",
                        "format": str(result.format),
                        "text": result.text,
                    },
                )
            )
        return detections