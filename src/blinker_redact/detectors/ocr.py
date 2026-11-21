"""OCR backends.

Priority is RapidOCR v3 with PP-OCRv6 tiny models (fast and accurate enough for
screenshots, cross-platform). On Windows, the built-in Windows.Media.Ocr engine
is available as an explicitly selected fast mode. The legacy
rapidocr-onnxruntime package is supported as a fallback.

Select with BLINKER_REDACT_OCR_BACKEND (`auto`, `rapidocr`, `windows`).

The engine is process-wide so a long-running MCP server pays load cost once.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import threading

import cv2
import numpy as np
from PIL import Image

from ..errors import DetectorUnavailable
from ..types import Box, TextSpan

_RAPID_ENGINE = None
_RAPID_FLAVOR: str | None = None
_RAPID_ERROR: str | None = None
_WINDOWS_LOCK = threading.Lock()
_RAPID_LOCK = threading.Lock()
_MIN_SCORE = 0.30


def _windows_available() -> bool:
    return sys.platform == "win32" and importlib.util.find_spec("winocr") is not None


def _rapid_available() -> bool:
    return importlib.util.find_spec("rapidocr") is not None or importlib.util.find_spec(
        "rapidocr_onnxruntime"
    ) is not None


def backend_name() -> str:
    requested = os.environ.get("BLINKER_REDACT_OCR_BACKEND", "auto").lower()
    if requested == "windows":
        if not _windows_available():
            raise DetectorUnavailable(
                "OCR backend 'windows' requested but winocr is not installed."
            )
        return "windows"
    if requested == "rapidocr":
        if not _rapid_available():
            raise DetectorUnavailable(
                "OCR backend 'rapidocr' requested but RapidOCR is not installed. "
                "Install it with: uv sync --extra ocr"
            )
        return "rapidocr"
    if requested not in {"auto", ""}:
        raise DetectorUnavailable(
            f"Unknown OCR backend '{requested}'. Use auto, windows, or rapidocr."
        )
    if _rapid_available():
        return "rapidocr"
    if _windows_available():
        return "windows"
    raise DetectorUnavailable(
        "No OCR backend available. Install RapidOCR with: uv sync --extra ocr "
        "(Windows also has the lower-recall built-in winocr backend)."
    )


def is_available() -> bool:
    try:
        backend_name()
        return True
    except DetectorUnavailable:
        return False


# --------------------------------------------------------------------- Windows OCR
def _windows_spans(bgr: np.ndarray, width: int, height: int) -> list[TextSpan]:
    from winocr import recognize_pil_sync  # type: ignore[import-not-found]

    language = os.environ.get("BLINKER_REDACT_OCR_LANG", "en")
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    image = Image.fromarray(rgb)
    with _WINDOWS_LOCK:
        result = recognize_pil_sync(image, lang=language)

    spans: list[TextSpan] = []
    for line in result.get("lines", []):
        words = line.get("words") or []
        text = (line.get("text") or "").strip()
        if not text or not words:
            continue
        rects = [word.get("bounding_rect") for word in words if word.get("bounding_rect")]
        if not rects:
            continue
        x1 = min(float(rect["x"]) for rect in rects)
        y1 = min(float(rect["y"]) for rect in rects)
        x2 = max(float(rect["x"]) + float(rect["width"]) for rect in rects)
        y2 = max(float(rect["y"]) + float(rect["height"]) for rect in rects)
        try:
            box = Box.from_pixels(x1, y1, x2, y2, width, height)
        except ValueError:
            continue
        spans.append(TextSpan(text=text, box=box, confidence=0.95))
    return spans


# ---------------------------------------------------------------------- RapidOCR
def _load_rapid_engine():
    global _RAPID_ENGINE, _RAPID_FLAVOR, _RAPID_ERROR
    if _RAPID_ENGINE is not None:
        return _RAPID_ENGINE
    if _RAPID_ERROR is not None:
        raise DetectorUnavailable(_RAPID_ERROR)
    with _RAPID_LOCK:
        if _RAPID_ENGINE is not None:
            return _RAPID_ENGINE
        try:
            try:
                from rapidocr import ModelType, RapidOCR  # type: ignore[import-not-found]

                _RAPID_ENGINE = RapidOCR(
                    params={
                        "Det.model_type": ModelType.TINY,
                        "Rec.model_type": ModelType.TINY,
                        "Global.use_cls": False,
                        "Global.max_side_len": 1920,
                        "Global.text_score": 0.30,
                        "Global.min_height": 10,
                        "Global.log_level": "error",
                    }
                )
                _RAPID_FLAVOR = "v3"
            except ImportError:
                from rapidocr_onnxruntime import (  # type: ignore[import-not-found]
                    RapidOCR,
                )

                _RAPID_ENGINE = RapidOCR(
                    text_score=0.30,
                    min_height=10,
                    max_side_len=1920,
                    use_cls=False,
                )
                _RAPID_FLAVOR = "v4"
        except Exception as exc:  # noqa: BLE001 - surface any load failure as unavailable
            _RAPID_ERROR = (
                "RapidOCR could not be loaded. Install the extra: uv sync --extra ocr. "
                f"Underlying error: {exc}"
            )
            raise DetectorUnavailable(_RAPID_ERROR) from exc
    return _RAPID_ENGINE


def _normalize_rapid_result(result) -> list[tuple[list[list[float]], str, float]]:
    rows: list[tuple[list[list[float]], str, float]] = []
    if result is None:
        return rows
    if isinstance(result, tuple):
        result = result[0]
    if result is None:
        return rows

    if hasattr(result, "boxes") and hasattr(result, "txts"):
        boxes = result.boxes if result.boxes is not None else []
        texts = result.txts if result.txts is not None else []
        scores = result.scores if getattr(result, "scores", None) is not None else []
        for box, text, score in zip(boxes, texts, scores, strict=False):
            rows.append((_as_points(box), str(text), float(score)))
        return rows

    for item in result:
        if not item or len(item) < 3:
            continue
        rows.append((_as_points(item[0]), str(item[1]), float(item[2])))
    return rows


def _as_points(box) -> list[list[float]]:
    return [[float(point[0]), float(point[1])] for point in box]


def _rapid_spans(bgr: np.ndarray, width: int, height: int) -> list[TextSpan]:
    engine = _load_rapid_engine()
    with _RAPID_LOCK:
        raw = engine(np.ascontiguousarray(bgr))

    spans: list[TextSpan] = []
    for points, text, score in _normalize_rapid_result(raw):
        if not text.strip() or score < _MIN_SCORE or len(points) < 3:
            continue
        try:
            box = Box.from_points([(p[0], p[1]) for p in points], width, height)
        except ValueError:
            continue
        spans.append(TextSpan(text=text.strip(), box=box, confidence=score))
    return spans


# --------------------------------------------------------------------------- API
def get_text_spans(bgr: np.ndarray, width: int, height: int) -> list[TextSpan]:
    backend = backend_name()
    if backend == "windows":
        return _windows_spans(bgr, width, height)
    return _rapid_spans(bgr, width, height)


def warmup() -> None:
    """Load/initialize the selected OCR backend once."""
    backend = backend_name()
    if backend == "rapidocr":
        _load_rapid_engine()
    else:
        blank = np.full((64, 64, 3), 255, dtype=np.uint8)
        _windows_spans(blank, 64, 64)

