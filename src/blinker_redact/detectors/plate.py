"""License plate detection with YOLOv8 ONNX.

Uses a generic YOLOv8 ONNX model for license plate detection.
Model must be downloaded separately and placed in the models directory.

Expected model: YOLOv8n or YOLOv8s trained on license plate dataset.
Input: 640x640, ONNX Runtime.
Output: [batch, num_boxes, 6] - x1, y1, x2, y2, conf, class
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

PLATE_MODEL_FILENAME = "license_plate_yolov8n.onnx"
PLATE_MODEL_DIRS = [
    model_dir(),
    repo_model_dir(),
]
PLATE_INPUT_SIZE = 640
PLATE_CONF_THRESHOLD = 0.25
PLATE_IOU_THRESHOLD = 0.45
INSTALL_HINT = (
    "Place a YOLOv8 license plate ONNX model in the models directory. "
    "See: https://github.com/ultralytics/ultralytics for training/export."
)

_LOCK = threading.Lock()
_SESSION = None
_LOAD_ERROR: str | None = None


def resolve_model_path() -> Path | None:
    """Return the first existing model path."""
    for directory in PLATE_MODEL_DIRS:
        candidate = directory / PLATE_MODEL_FILENAME
        if candidate.is_file():
            return candidate
    return None


def unavailability_reason() -> str | None:
    if importlib.util.find_spec("onnxruntime") is None:
        return f"onnxruntime is not installed. {INSTALL_HINT}"
    if resolve_model_path() is None:
        return (
            f"License plate model not found. Expected: {PLATE_MODEL_FILENAME} in "
            f"{PLATE_MODEL_DIRS[0]} or {PLATE_MODEL_DIRS[1]}. "
            f"Train/export a YOLOv8 license plate model and place it there."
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
        model_path = resolve_model_path()
        if model_path is None:
            raise DetectorUnavailable("License plate model not found.")
        try:
            import onnxruntime as ort

            _SESSION = ort.InferenceSession(
                str(model_path),
                providers=["CPUExecutionProvider"],
            )
        except Exception as exc:  # noqa: BLE001
            _LOAD_ERROR = f"License plate model could not be loaded: {exc}. {INSTALL_HINT}"
            raise DetectorUnavailable(_LOAD_ERROR) from exc
    return _SESSION


def warmup() -> None:
    """Load model and run one dummy inference."""
    session = get_session()
    dummy = np.zeros((1, 3, 640, 640), dtype=np.float32)
    session.run(None, {"images": dummy})


def _preprocess(image_bgr: np.ndarray) -> np.ndarray:
    """Letterbox resize to 640x640, normalize, return input_tensor (NCHW)."""
    h, w = image_bgr.shape[:2]
    scale = min(640 / w, 640 / h)
    new_w, new_h = int(w * scale), int(h * scale)
    resized = cv2.resize(image_bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)

    canvas = np.full((640, 640, 3), 114, dtype=np.uint8)
    top = (640 - new_h) // 2
    left = (640 - new_w) // 2
    canvas[top:top + new_h, left:left + new_w] = resized

    img = canvas[:, :, ::-1].astype(np.float32) / 255.0
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    img = (img - mean) / std
    img = np.transpose(img, (2, 0, 1))
    img = np.expand_dims(img, 0)
    return img


def _postprocess(
    outputs: list[np.ndarray],
    orig_w: int,
    orig_h: int,
    threshold: float,
) -> list[Detection]:
    """Convert YOLOv8 outputs to Detection list.

    Expected output: [1, num_boxes, 6] - x1, y1, x2, y2, conf, class
    or [1, 84, 8400] for YOLOv8 format (transposed)
    """
    detections: list[Detection] = []

    if not outputs:
        return detections

    preds = outputs[0]

    # Handle different output formats
    # YOLOv8 ONNX export typically: [1, 84, 8400] -> [batch, 4+num_classes, num_boxes]
    # or [1, num_boxes, 6] for end2end export
    if preds.ndim == 3:
        if preds.shape[1] == 6:
            # [1, num_boxes, 6] - x1, y1, x2, y2, conf, class
            preds = preds[0]
            boxes = preds[:, :4]
            scores = preds[:, 4]
            classes = preds[:, 5].astype(int)
        elif preds.shape[1] > 6:
            # [1, 4+num_classes, num_boxes] - YOLOv8 native format
            preds = preds[0].T  # [num_boxes, 4+num_classes]
            boxes = preds[:, :4]
            scores = preds[:, 4:].max(axis=1)
            classes = preds[:, 4:].argmax(axis=1)
        else:
            return detections
    else:
        return detections

    # Filter by confidence
    mask = scores >= threshold
    if not np.any(mask):
        return detections

    scores = scores[mask]
    boxes = boxes[mask]
    classes = classes[mask]

    # Convert boxes from letterbox coordinates to original image coordinates
    # boxes are in xyxy format relative to 640x640 input
    # Need to account for letterbox padding
    scale = min(640 / orig_w, 640 / orig_h)
    pad_w = (640 - orig_w * scale) / 2
    pad_h = (640 - orig_h * scale) / 2

    # boxes: [x1, y1, x2, y2] in 640x640 space
    x1 = (boxes[:, 0] - pad_w) / scale
    y1 = (boxes[:, 1] - pad_h) / scale
    x2 = (boxes[:, 2] - pad_w) / scale
    y2 = (boxes[:, 3] - pad_h) / scale

    # Clip to image bounds
    x1 = np.clip(x1, 0, orig_w)
    y1 = np.clip(y1, 0, orig_h)
    x2 = np.clip(x2, 0, orig_w)
    y2 = np.clip(y2, 0, orig_h)

    # Filter valid boxes
    valid = (x2 > x1) & (y2 > y1)
    if not np.any(valid):
        return detections

    x1, y1, x2, y2 = x1[valid], y1[valid], x2[valid], y2[valid]
    scores = scores[valid]
    classes = classes[valid]

    # NMS per class
    final_detections: list[Detection] = []
    for cls in np.unique(classes):
        cls_mask = classes == cls
        cls_scores = scores[cls_mask]
        cls_x1, cls_y1 = x1[cls_mask], y1[cls_mask]
        cls_x2, cls_y2 = x2[cls_mask], y2[cls_mask]

        indices = _nms(cls_x1, cls_y1, cls_x2, cls_y2, cls_scores, iou_threshold=0.45)

        for i in indices:
            try:
                box = Box.from_pixels(
                    max(0, cls_x1[i]), max(0, cls_y1[i]),
                    min(orig_w, cls_x2[i]), min(orig_h, cls_y2[i]),
                    orig_w, orig_h
                )
            except ValueError:
                continue
            final_detections.append(
                Detection(
                    entity="license_plate",
                    box=box,
                    confidence=float(cls_scores[i]),
                    source="yolov8",
                    meta={"detector": "yolov8", "class": int(cls)},
                )
            )
    return final_detections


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


class PlateDetector:
    """License plate detector using YOLOv8 ONNX model."""

    name = "plate"

    def __init__(self, threshold: float = 0.45) -> None:
        self.threshold = threshold

    def available(self) -> bool:
        return is_available()

    def detect(self, ctx: ImageContext) -> list[Detection]:
        session = get_session()
        input_tensor = _preprocess(ctx.bgr)
        outputs = session.run(None, {"images": input_tensor})
        return _postprocess(outputs, ctx.width, ctx.height, self.threshold)