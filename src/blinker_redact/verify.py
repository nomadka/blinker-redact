"""Verification: re-read the redacted output and look for surviving PII.

Two modes:

- full: re-OCR the whole output (strongest; used for documents/financial).
- regions: re-OCR a vertical montage of the redacted boxes and re-scan each
  redacted face/QR box (fast; used for screenshots and photos).

Both catch failed fills. Full mode additionally catches detector false negatives.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from .config import ProfileConfig
from .detectors.face import FaceDetector
from .detectors.ocr import get_text_spans
from .detectors.ocr import is_available as ocr_available
from .detectors.qr import QrDetector
from .detectors.regex import find_text_detections
from .detectors.semantic import SemanticDetector
from .errors import DetectorUnavailable
from .types import Detection, TextSpan, VerificationResult


@dataclass(slots=True)
class _DetectContext:
    bgr: np.ndarray
    width: int
    height: int
    warnings: list[str] = field(default_factory=list)


def _text_entities(profile: ProfileConfig) -> set[str]:
    return {
        name
        for name, cfg in profile.entities.items()
        if cfg.enabled and cfg.detector == "ocr_regex"
    }


def _semantic_entities(profile: ProfileConfig) -> set[str]:
    return {
        name
        for name, cfg in profile.entities.items()
        if cfg.enabled and cfg.detector == "gliner"
    }


def _text_leaks(
    spans: list[TextSpan],
    profile: ProfileConfig,
    *,
    capture_text: bool,
) -> list[Detection]:
    entities = _text_entities(profile)
    if not entities:
        return []
    return find_text_detections(
        spans,
        profile,
        capture_text=capture_text,
        entity_names=entities,
    )


def _semantic_leaks(
    spans: list[TextSpan],
    profile: ProfileConfig,
    *,
    capture_text: bool,
) -> list[Detection]:
    entities = _semantic_entities(profile)
    if not entities:
        return []
    try:
        detector = SemanticDetector(
            labels=[label for name, cfg in profile.entities.items() if name in entities for label in cfg.labels],
            threshold=min(cfg.threshold for name, cfg in profile.entities.items() if name in entities),
        )
        return detector.detect_spans(spans, capture_text=capture_text)
    except DetectorUnavailable:
        return []


def _leak_dict(
    detection: Detection, *, capture_text: bool, source_prefix: str = ""
) -> dict:
    return {
        "entity": detection.entity,
        "box": detection.box.model_dump(),
        "confidence": detection.confidence,
        "source": f"{source_prefix}{detection.source}",
        "text": detection.text if capture_text else "[redacted]",
    }


# ------------------------------------------------------------------------- regions
@dataclass(slots=True)
class _Montage:
    image: np.ndarray
    rows: list[tuple[int, int, Detection]]  # y1, y2, original detection


def _build_text_montage(
    image_bgr: np.ndarray, detections: list[Detection]
) -> _Montage | None:
    height, width = image_bgr.shape[:2]
    crops: list[tuple[np.ndarray, Detection]] = []
    for detection in detections:
        x1, y1, x2, y2 = detection.box.to_pixels(width, height, margin_px=2)
        crop = image_bgr[y1:y2, x1:x2]
        if crop.size == 0:
            continue
        crop_h, crop_w = crop.shape[:2]
        if crop_h < 32:
            scale = min(3.0, 32 / max(1, crop_h))
            crop = cv2.resize(
                crop,
                (max(1, int(crop_w * scale)), max(1, int(crop_h * scale))),
                interpolation=cv2.INTER_CUBIC,
            )
        if crop.shape[1] > 1600:
            scale = 1600 / crop.shape[1]
            crop = cv2.resize(
                crop,
                (1600, max(1, int(crop.shape[0] * scale))),
                interpolation=cv2.INTER_AREA,
            )
        crops.append((crop, detection))

    if not crops:
        return None

    pad = 8
    montage_width = min(1600, max(crop.shape[1] for crop, _ in crops))
    total_height = sum(crop.shape[0] for crop, _ in crops) + pad * (len(crops) + 1)
    montage = np.full((total_height, montage_width, 3), 255, dtype=np.uint8)
    rows: list[tuple[int, int, Detection]] = []
    y = pad
    for crop, detection in crops:
        crop_h, crop_w = crop.shape[:2]
        x = 0
        montage[y : y + crop_h, x : x + crop_w] = crop
        rows.append((y, y + crop_h, detection))
        y += crop_h + pad
    return _Montage(image=montage, rows=rows)


def _row_for_box(box, montage_height: int, rows: list[tuple[int, int, Detection]]):
    center = int(round((box.y + box.h / 2) * montage_height))
    for y1, y2, detection in rows:
        if y1 <= center <= y2:
            return detection
    return None


def _verify_regions(
    image_bgr: np.ndarray,
    width: int,
    height: int,
    detections: list[Detection],
    profile: ProfileConfig,
    *,
    captured_text: bool,
) -> tuple[list[dict], list[str], list[str]]:
    leaks: list[dict] = []
    checked: list[str] = []
    warnings: list[str] = []
    text_names = _text_entities(profile)
    semantic_names = _semantic_entities(profile)

    text_detections = [d for d in detections if d.entity in text_names]
    if profile.verification.reocr and text_detections:
        checked.extend(sorted({d.entity for d in text_detections}))
        if not ocr_available():
            warnings.append(
                "Verification skipped OCR: no OCR backend is installed. "
                "Redacted text regions were not re-read."
            )
        else:
            montage = _build_text_montage(image_bgr, text_detections)
            if montage is not None:
                try:
                    spans = get_text_spans(
                        montage.image, montage.image.shape[1], montage.image.shape[0]
                    )
                    for detection in _text_leaks(
                        spans, profile, capture_text=captured_text
                    ):
                        original = _row_for_box(
                            detection.box, montage.image.shape[0], montage.rows
                        )
                        if original is not None:
                            detection.box = original.box
                        leaks.append(
                            _leak_dict(
                                detection,
                                capture_text=captured_text,
                                source_prefix="verify:regions:",
                            )
                        )
                    # Semantic re-check on the same montage
                    if semantic_names:
                        for detection in _semantic_leaks(
                            spans, profile, capture_text=captured_text
                        ):
                            original = _row_for_box(
                                detection.box, montage.image.shape[0], montage.rows
                            )
                            if original is not None:
                                detection.box = original.box
                            leaks.append(
                                _leak_dict(
                                    detection,
                                    capture_text=captured_text,
                                    source_prefix="verify:regions:",
                                )
                            )
                except DetectorUnavailable as exc:
                    warnings.append(f"Verification OCR failed: {exc}")

    qr_cfg = profile.entities.get("qr_code")
    qr_detections = [d for d in detections if d.entity == "qr_code"]
    if profile.verification.qr_recheck and qr_cfg is not None and qr_cfg.enabled:
        if qr_detections:
            checked.append("qr_code")
        for detection in qr_detections:
            x1, y1, x2, y2 = detection.box.to_pixels(width, height, margin_px=0)
            crop = image_bgr[y1:y2, x1:x2]
            if crop.size == 0:
                continue
            ctx = _DetectContext(bgr=crop, width=crop.shape[1], height=crop.shape[0])
            if QrDetector().detect(ctx):
                leaks.append(
                    {
                        "entity": "qr_code",
                        "box": detection.box.model_dump(),
                        "confidence": 0.95,
                        "source": "verify:regions:opencv_qr",
                        "text": None,
                    }
                )

    face_cfg = profile.entities.get("face")
    face_detections = [d for d in detections if d.entity == "face"]
    if profile.verification.face_recheck and face_cfg is not None and face_cfg.enabled:
        if face_detections:
            checked.append("face")
        for detection in face_detections:
            x1, y1, x2, y2 = detection.box.to_pixels(width, height, margin_px=0)
            crop = image_bgr[y1:y2, x1:x2]
            if crop.size == 0:
                continue
            ctx = _DetectContext(bgr=crop, width=crop.shape[1], height=crop.shape[0])
            detector = FaceDetector(threshold=max(face_cfg.threshold, 0.75))
            if detector.detect(ctx):
                leaks.append(
                    {
                        "entity": "face",
                        "box": detection.box.model_dump(),
                        "confidence": 0.9,
                        "source": "verify:regions:yunet",
                        "text": None,
                    }
                )
    return leaks, sorted(set(checked)), warnings


# ---------------------------------------------------------------------------- full
def _verify_full(
    image_bgr: np.ndarray,
    width: int,
    height: int,
    profile: ProfileConfig,
    *,
    captured_text: bool,
) -> tuple[list[dict], list[str], list[str]]:
    leaks: list[dict] = []
    checked: list[str] = []
    warnings: list[str] = []
    ctx = _DetectContext(bgr=image_bgr, width=width, height=height)

    text_names = _text_entities(profile)
    semantic_names = _semantic_entities(profile)
    if profile.verification.reocr and (text_names or semantic_names):
        if not ocr_available():
            warnings.append(
                "Verification skipped OCR: no OCR backend is installed. "
                "Output was not checked for surviving text PII."
            )
        else:
            checked.extend(sorted(text_names))
            if semantic_names:
                checked.extend(sorted(semantic_names))
            try:
                spans = get_text_spans(image_bgr, width, height)
                for detection in _text_leaks(
                    spans, profile, capture_text=captured_text
                ):
                    leaks.append(
                        _leak_dict(
                            detection,
                            capture_text=captured_text,
                            source_prefix="verify:full:",
                        )
                    )
                for detection in _semantic_leaks(
                    spans, profile, capture_text=captured_text
                ):
                    leaks.append(
                        _leak_dict(
                            detection,
                            capture_text=captured_text,
                            source_prefix="verify:full:",
                        )
                    )
            except DetectorUnavailable as exc:
                warnings.append(f"Verification OCR failed: {exc}")

    qr_cfg = profile.entities.get("qr_code")
    if profile.verification.qr_recheck and qr_cfg is not None and qr_cfg.enabled:
        checked.append("qr_code")
        for detection in QrDetector().detect(ctx):
            leaks.append(
                {
                    "entity": "qr_code",
                    "box": detection.box.model_dump(),
                    "confidence": detection.confidence,
                    "source": "verify:full:opencv_qr",
                    "text": None,
                }
            )

    face_cfg = profile.entities.get("face")
    if profile.verification.face_recheck and face_cfg is not None and face_cfg.enabled:
        checked.append("face")
        detector = FaceDetector(threshold=max(face_cfg.threshold, 0.75))
        for detection in detector.detect(ctx):
            leaks.append(
                {
                    "entity": "face",
                    "box": detection.box.model_dump(),
                    "confidence": detection.confidence,
                    "source": f"verify:full:{detection.source}",
                    "text": None,
                }
            )
    warnings.extend(ctx.warnings)
    return leaks, sorted(set(checked)), warnings


# ---------------------------------------------------------------------------- API
def verify_redaction(
    image_bgr: np.ndarray,
    width: int,
    height: int,
    profile: ProfileConfig,
    *,
    captured_text: bool = False,
    detections: list[Detection] | None = None,
) -> tuple[VerificationResult, list[str]]:
    if not profile.verification.enabled:
        return VerificationResult(enabled=False, status="skipped"), []

    if profile.verification.mode == "regions" and detections is not None:
        leaks, checked, warnings = _verify_regions(
            image_bgr,
            width,
            height,
            detections,
            profile,
            captured_text=captured_text,
        )
    else:
        leaks, checked, warnings = _verify_full(
            image_bgr,
            width,
            height,
            profile,
            captured_text=captured_text,
        )

    if leaks:
        status = "leak_detected"
    elif not checked:
        status = "skipped"
    else:
        status = "verified"

    result = VerificationResult(
        enabled=True,
        status=status,
        checked_entities=checked,
        leaks=leaks,
    )
    return result, warnings
