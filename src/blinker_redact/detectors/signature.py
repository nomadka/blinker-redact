"""Signature detection with YOLOS-tiny (Apache-2.0).

Model: mdefrance/yolos-tiny-signature-detection (fine-tuned on signature detection dataset)
ONNX export: ~26 MB, single-class (signature), input 640x640.
"""

from __future__ import annotations

import importlib.util
import threading
from pathlib import Path

import cv2
import numpy as np

from ..errors import DetectorUnavailable
from ..paths import model_dir, repo_model_dir
from ..types import Box, Detection
from .base import ImageContext

SIGNATURE_MODEL_DIR = "yolos-tiny-signature-detection-onnx"
SIGNATURE_HF_REPO = "nuetzliches/yolos-tiny-signature-detection-onnx"
SIGNATURE_ONNX_FILE = "model.onnx"
SIGNATURE_INPUT_SIZE = 640
SIGNATURE_CONF_THRESHOLD = 0.25
SIGNATURE_IOU_THRESHOLD = 0.45
INSTALL_HINT = (
    "Install it with: uv sync --extra signature, then download the model with: "
    "bkr models download --signature"
)

_LOCK = threading.Lock()
_SESSION = None
_LOAD_ERROR: str | None = None


def candidate_model_dirs() -> list[Path]:
    return [
        model_dir() / SIGNATURE_MODEL_DIR,
        repo_model_dir() / SIGNATURE_MODEL_DIR,
    ]


def resolve_model_dir() -> Path | None:
    """Return the first local model directory containing the ONNX file."""
    for directory in candidate_model_dirs():
        if (directory / SIGNATURE_ONNX_FILE).is_file():
            return directory
    return None


def unavailability_reason() -> str | None:
    if importlib.util.find_spec("onnxruntime") is None:
        return f"onnxruntime is not installed. {INSTALL_HINT}"
    if resolve_model_dir() is None:
        return (
            "Signature model is not present locally. "
            f"Run: bkr models download --signature (expected in {candidate_model_dirs()[0]})"
        )
    return None


def is_available() -> bool:
    return unavailability_reason() is None


def get_session():
    """Load the ONNX Runtime session once per process."""
    global _SESSION, _LOAD_ERROR
    if _SESSION is not None:
        return _SESSION
    if _LOAD_ERROR is not None:
        raise DetectorUnavailable(_LOAD_ERROR)

    reason = unavailability_reason()
    if reason is not None:
        raise DetectorUnavailable(reason)

    with _LOCK:
        if _SESSION is not None:
            return _SESSION
        if _LOAD_ERROR is not None:
            raise DetectorUnavailable(_LOAD_ERROR)
        directory = resolve_model_dir()
        if directory is None:
            raise DetectorUnavailable("Signature model is not present locally.")
        try:
            import onnxruntime as ort

            model_path = directory / SIGNATURE_ONNX_FILE
            _SESSION = ort.InferenceSession(
                str(model_path),
                providers=["CPUExecutionProvider"],
            )
        except Exception as exc:  # noqa: BLE001
            _LOAD_ERROR = f"Signature model could not be loaded: {exc}. {INSTALL_HINT}"
            raise DetectorUnavailable(_LOAD_ERROR) from exc
    return _SESSION


def warmup() -> None:
    """Load model and run one dummy inference."""
    session = get_session()
    dummy = np.zeros((1, 3, SIGNATURE_INPUT_SIZE, SIGNATURE_INPUT_SIZE), dtype=np.float32)
    session.run(None, {"pixel_values": dummy})


def _preprocess(image_bgr: np.ndarray) -> np.ndarray:
    """Letterbox resize to 640x640, normalize, return input_tensor (NCHW)."""
    h, w = image_bgr.shape[:2]
    scale = min(SIGNATURE_INPUT_SIZE / w, SIGNATURE_INPUT_SIZE / h)
    new_w, new_h = int(w * scale), int(h * scale)
    resized = cv2.resize(image_bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)

    # Letterbox pad
    canvas = np.full((SIGNATURE_INPUT_SIZE, SIGNATURE_INPUT_SIZE, 3), 114, dtype=np.uint8)
    top = (SIGNATURE_INPUT_SIZE - new_h) // 2
    left = (SIGNATURE_INPUT_SIZE - new_w) // 2
    canvas[top:top + new_h, left:left + new_w] = resized

    # Normalize: ImageNet mean/std, BGR->RGB, HWC->NCHW
    img = canvas[:, :, ::-1].astype(np.float32) / 255.0  # BGR->RGB, [0,1]
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    img = (img - mean) / std
    img = np.transpose(img, (2, 0, 1))  # HWC->CHW
    img = np.expand_dims(img, 0)  # NCHW
    return img


def _preprocess(image_bgr: np.ndarray) -> tuple[np.ndarray, tuple[float, float], tuple[int, int]]:
    """Letterbox resize to 640x640, normalize, return (input_tensor, scale, (pad_top, pad_left))."""
    h, w = image_bgr.shape[:2]
    scale = min(SIGNATURE_INPUT_SIZE / w, SIGNATURE_INPUT_SIZE / h)
    new_w, new_h = int(w * scale), int(h * scale)
    resized = cv2.resize(image_bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)

    # Letterbox pad
    canvas = np.full((SIGNATURE_INPUT_SIZE, SIGNATURE_INPUT_SIZE, 3), 114, dtype=np.uint8)
    top = (SIGNATURE_INPUT_SIZE - new_h) // 2
    left = (SIGNATURE_INPUT_SIZE - new_w) // 2
    canvas[top:top + new_h, left:left + new_w] = resized

    # Normalize: ImageNet mean/std, BGR->RGB, HWC->NCHW
    img = canvas[:, :, ::-1].astype(np.float32) / 255.0  # BGR->RGB, [0,1]
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    img = (img - mean) / std
    img = np.transpose(img, (2, 0, 1))  # HWC->CHW
    img = np.expand_dims(img, 0)  # NCHW
    return img, scale, (top, left)


def _postprocess(
    logits: np.ndarray,
    pred_boxes: np.ndarray,
    orig_w: int,
    orig_h: int,
    threshold: float,
    scale: float,
    padding: tuple[int, int],
) -> list[Detection]:
    """Convert YOLOS outputs to Detection list.

    logits: [1, 100, 2] - class scores (signature, background)
    pred_boxes: [1, 100, 4] - cx, cy, w, h normalized 0-1 (relative to 640x640 input)

    Note: This model has a known issue where it predicts "signature" for all
    100 queries even on blank images. We apply heuristic filtering:
    - Minimum box area (0.1% of image)
    - Maximum box area (50% of image)
    - Reasonable aspect ratio (0.1 to 10)
    - NMS to remove overlapping predictions
    """
    detections: list[Detection] = []

    # logits: [1, 100, 2] -> class 0 is signature
    scores = logits[0, :, 0]  # [100]
    boxes = pred_boxes[0]  # [100, 4] cx, cy, w, h normalized 0-1 (relative to 640x640)

    # Apply sigmoid
    scores = 1 / (1 + np.exp(-scores))

    # Filter by confidence
    mask = scores >= threshold
    if not np.any(mask):
        return detections

    scores = scores[mask]
    boxes = boxes[mask]

    # Boxes are normalized 0-1 relative to 640x640 input
    # Convert to 640x640 pixel coordinates first
    cx_640 = boxes[:, 0] * SIGNATURE_INPUT_SIZE
    cy_640 = boxes[:, 1] * SIGNATURE_INPUT_SIZE
    w_640 = boxes[:, 2] * SIGNATURE_INPUT_SIZE
    h_640 = boxes[:, 3] * SIGNATURE_INPUT_SIZE

    # Remove letterbox padding
    pad_top, pad_left = padding
    cx_orig = (cx_640 - pad_left) / scale
    cy_orig = (cy_640 - pad_top) / scale
    w_orig = w_640 / scale
    h_orig = h_640 / scale

    # Convert to x1, y1, x2, y2 in original image coordinates
    x1 = cx_orig - w_orig / 2
    y1 = cy_orig - h_orig / 2
    x2 = cx_orig + w_orig / 2
    y2 = cy_orig + h_orig / 2

    # Heuristic filters for model's overconfidence issue
    areas = (x2 - x1) * (y2 - y1)
    img_area = orig_w * orig_h
    aspect_ratios = (x2 - x1) / np.maximum(y2 - y1, 1e-6)

    # Filter: reasonable area (0.1% to 50% of image), reasonable aspect ratio
    area_mask = (areas >= 0.001 * img_area) & (areas <= 0.5 * img_area)
    aspect_mask = (aspect_ratios >= 0.1) & (aspect_ratios <= 10.0)
    valid_mask = area_mask & aspect_mask

    if not np.any(valid_mask):
        return detections

    scores = scores[valid_mask]
    x1, y1, x2, y2 = x1[valid_mask], y1[valid_mask], x2[valid_mask], y2[valid_mask]

    # NMS
    indices = _nms(x1, y1, x2, y2, scores, iou_threshold=0.45)

    for i in indices:
        try:
            box = Box.from_pixels(
                max(0, x1[i]), max(0, y1[i]),
                min(orig_w, x2[i]), min(orig_h, y2[i]),
                orig_w, orig_h
            )
        except ValueError:
            continue
        detections.append(
            Detection(
                entity="signature",
                box=box,
                confidence=float(scores[i]),
                source="yolos-tiny",
                meta={"detector": "yolos-tiny"},
            )
        )
    return detections


def _nms(x1: np.ndarray, y1: np.ndarray, x2: np.ndarray, y2: np.ndarray,
         scores: np.ndarray, iou_threshold: float = 0.45) -> list[int]:
    """Non-maximum suppression."""
    areas = (x2 - x1) * (y2 - y1)
    order = scores.argsort()[::-1]
    keep = []
    while order.size > 0:
        i = order[0]
        keep.append(i)
        if order.size == 1:
            break
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        w = np.maximum(0.0, xx2 - xx1)
        h = np.maximum(0.0, yy2 - yy1)
        inter = w * h
        iou = inter / (areas[i] + areas[order[1:]] - inter + 1e-6)
        order = order[1:][iou <= iou_threshold]
    return keep


class SignatureDetector:
    """Signature detector using YOLOS-tiny ONNX model."""

    name = "signature"

    def __init__(self, threshold: float = 0.40) -> None:
        self.threshold = threshold

    def available(self) -> bool:
        return is_available()

    def detect(self, ctx: ImageContext) -> list[Detection]:
        session = get_session()
        input_tensor, scale, padding = _preprocess(ctx.bgr)
        logits, pred_boxes = session.run(None, {"pixel_values": input_tensor})
        return _postprocess(logits, pred_boxes, ctx.width, ctx.height, self.threshold, scale, padding)