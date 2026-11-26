"""Identity document detector using YOLOv8 ONNX.

This detector classifies identity documents and locates key regions.
It does NOT detect PII directly — instead it guides existing detectors
(MRZ, signature, face) to specific crops for faster, more accurate results.

Supported document types (configurable):
- passport: MRZ zone, photo, signature panel, chip
- driver_license: MRZ/barcode zone, photo, signature
- national_id: MRZ zone, photo, signature
- visa: MRZ zone, photo
- id_card_generic: MRZ zone, photo

Model: User-provided YOLOv8 ONNX (train on MIDV-2020/MIDV-500 or custom data).
Expected classes: passport, driver_license, national_id, visa, id_card
Expected keypoints: 4 corners (top-left, top-right, bottom-right, bottom-left)

Fallback: Basic contour-based document detection when model unavailable.
"""

from __future__ import annotations

import importlib.util
import threading
from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import numpy as np

from ..errors import DetectorUnavailable
from ..paths import model_dir, repo_model_dir
from ..types import Box
from .document_types import DocumentRegion, DocumentResult

if TYPE_CHECKING:
    from .base import ImageContext

DOC_MODEL_FILENAME = "document_yolov8n.onnx"
DOC_INPUT_SIZE = 640
DOC_CONF_THRESHOLD = 0.25
DOC_IOU_THRESHOLD = 0.45

# Standard document types and their expected regions
DOCUMENT_TYPES = {
    "passport": {
        "regions": ["mrz_zone", "photo", "signature_panel", "chip"],
        "mrz_format": "TD3",
    },
    "driver_license": {
        "regions": ["mrz_zone", "barcode_zone", "photo", "signature_panel"],
        "mrz_format": "TD1/TD2",
    },
    "national_id": {
        "regions": ["mrz_zone", "photo", "signature_panel"],
        "mrz_format": "TD1/TD2",
    },
    "visa": {
        "regions": ["mrz_zone", "photo"],
        "mrz_format": "TD3",
    },
    "id_card_generic": {
        "regions": ["mrz_zone", "photo", "signature_panel"],
        "mrz_format": "TD1/TD2",
    },
}

INSTALL_HINT = (
    "Place a YOLOv8 document detection ONNX model at "
    f"{model_dir() / DOC_MODEL_FILENAME} or train one on MIDV-2020/MIDV-500. "
    "Export with: yolo export model=best.pt format=onnx imgsz=640"
)

_LOCK = threading.Lock()
_SESSION = None
_LOAD_ERROR: str | None = None
_MODEL_CLASSES: list[str] | None = None
_MODEL_HAS_KEYPOINTS = False


def candidate_model_paths() -> list[Path]:
    return [
        model_dir() / DOC_MODEL_FILENAME,
        repo_model_dir() / DOC_MODEL_FILENAME,
    ]


def resolve_model_path() -> Path | None:
    for path in candidate_model_paths():
        if path.is_file():
            return path
    return None


def unavailability_reason() -> str | None:
    if importlib.util.find_spec("onnxruntime") is None:
        return f"onnxruntime not installed. {INSTALL_HINT}"
    if resolve_model_path() is None:
        return (
            f"Document model not found. Expected: {DOC_MODEL_FILENAME} in "
            f"{model_dir()}. {INSTALL_HINT}"
        )
    return None


def is_available() -> bool:
    return unavailability_reason() is None


def get_session():
    """Load the ONNX Runtime session once per process."""
    global _SESSION, _LOAD_ERROR, _MODEL_CLASSES, _MODEL_HAS_KEYPOINTS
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
            raise DetectorUnavailable("Document model not found.")
        try:
            import onnxruntime as ort

            _SESSION = ort.InferenceSession(
                str(model_path),
                providers=["CPUExecutionProvider"],
            )
            # Inspect model metadata
            meta = _SESSION.get_modelmeta().custom_metadata_map
            if "names" in meta:
                import json
                _MODEL_CLASSES = json.loads(meta["names"])
            # Check for keypoints output
            outputs = [o.name for o in _SESSION.get_outputs()]
            _MODEL_HAS_KEYPOINTS = any("kpt" in o.lower() or "keypoint" in o.lower() for o in outputs)
        except Exception as exc:  # noqa: BLE001
            _LOAD_ERROR = f"Document model could not be loaded: {exc}. {INSTALL_HINT}"
            raise DetectorUnavailable(_LOAD_ERROR) from exc
    return _SESSION


def warmup() -> None:
    """Load model and run one dummy inference."""
    session = get_session()
    dummy = np.zeros((1, 3, DOC_INPUT_SIZE, DOC_INPUT_SIZE), dtype=np.float32)
    session.run(None, {"pixel_values": dummy})


def _preprocess(image_bgr: np.ndarray) -> tuple[np.ndarray, float, tuple[int, int]]:
    """Letterbox resize to 640x640, normalize, return (input_tensor, scale, (pad_top, pad_left))."""
    h, w = image_bgr.shape[:2]
    scale = min(DOC_INPUT_SIZE / w, DOC_INPUT_SIZE / h)
    new_w, new_h = int(w * scale), int(h * scale)
    resized = cv2.resize(image_bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)

    canvas = np.full((DOC_INPUT_SIZE, DOC_INPUT_SIZE, 3), 114, dtype=np.uint8)
    top = (DOC_INPUT_SIZE - new_h) // 2
    left = (DOC_INPUT_SIZE - new_w) // 2
    canvas[top:top + new_h, left:left + new_w] = resized

    img = canvas[:, :, ::-1].astype(np.float32) / 255.0
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    img = (img - mean) / std
    img = np.transpose(img, (2, 0, 1))
    img = np.expand_dims(img, 0)
    return img, scale, (top, left)


def _postprocess(
    outputs: list[np.ndarray],
    orig_w: int,
    orig_h: int,
    threshold: float,
    scale: float,
    padding: tuple[int, int],
    classes: list[str] | None = None,
    guide_mrz: bool = True,
    guide_signature: bool = True,
    guide_face: bool = True,
) -> DocumentResult:
    """Convert YOLOv8 outputs to DocumentResult.

    Expected outputs (YOLOv8 ONNX):
    - output0: [1, num_boxes, 4+num_classes] or [1, 84, 8400] (transposed)
    - output1 (optional): [1, num_boxes, 4, 2] for keypoints (4 corners)
    """
    if not outputs:
        return DocumentResult(
            document_type="unknown",
            confidence=0.0,
            bbox=Box(x=0, y=0, w=0, h=0),
        )

    preds = outputs[0]

    # Handle different output formats
    if preds.ndim == 3:
        if preds.shape[1] >= 6:
            # [1, num_boxes, 4+num_classes] or [1, num_boxes, 4+num_classes+keypoints]
            preds = preds[0]  # [num_boxes, ...]
            boxes_xywh = preds[:, :4]  # cx, cy, w, h normalized
            scores = preds[:, 4]
            class_scores = preds[:, 5:]
            if class_scores.ndim == 1:
                class_scores = class_scores.reshape(-1, 1)
            class_ids = class_scores.argmax(axis=1)
            class_conf = class_scores.max(axis=1)
            final_scores = scores * class_conf
        else:
            return DocumentResult(
                document_type="unknown",
                confidence=0.0,
                bbox=None,
            )
    else:
        return DocumentResult(
            document_type="unknown",
            confidence=0.0,
            bbox=None,
        )

    # Filter by confidence
    mask = final_scores >= threshold
    if not np.any(mask):
        return DocumentResult(
            document_type="unknown",
            confidence=0.0,
            bbox=None,
        )

    final_scores = final_scores[mask]
    boxes_xywh = boxes_xywh[mask]
    class_ids = class_ids[mask]

    # Get best detection
    best_idx = final_scores.argmax()
    best_score = float(final_scores[best_idx])
    best_box = boxes_xywh[best_idx]
    best_class_id = int(class_ids[best_idx])

    # Map class ID to name
    if classes and best_class_id < len(classes):
        doc_type = classes[best_class_id]
    else:
        doc_type = f"class_{best_class_id}"

    # Normalize doc_type to our standard types
    doc_type = _normalize_doc_type(doc_type)

    # Convert normalized cx,cy,w,h to original image coordinates
    cx, cy, w, h = best_box
    cx_640 = cx * DOC_INPUT_SIZE
    cy_640 = cy * DOC_INPUT_SIZE
    w_640 = w * DOC_INPUT_SIZE
    h_640 = h * DOC_INPUT_SIZE

    # Remove letterbox padding
    pad_top, pad_left = padding
    cx_orig = (cx_640 - pad_left) / scale
    cy_orig = (cy_640 - pad_top) / scale
    w_orig = w_640 / scale
    h_orig = h_640 / scale

    # Convert to x1,y1,x2,y2
    x1 = cx_orig - w_orig / 2
    y1 = cy_orig - h_orig / 2
    x2 = cx_orig + w_orig / 2
    y2 = cy_orig + h_orig / 2

    # Clamp to image bounds
    x1 = max(0, min(orig_w, x1))
    y1 = max(0, min(orig_h, y1))
    x2 = max(0, min(orig_w, x2))
    y2 = max(0, min(orig_h, y2))

    try:
        bbox = Box.from_pixels(x1, y1, x2, y2, orig_w, orig_h)
    except ValueError:
        bbox = None

    # Propose standard regions for this document type
    regions = _propose_regions(doc_type, bbox, orig_w, orig_h) if bbox else []

    return DocumentResult(
        document_type=doc_type,
        confidence=best_score,
        bbox=bbox,
        regions=regions,
        guide_mrz=guide_mrz,
        guide_signature=guide_signature,
        guide_face=guide_face,
    )


def _normalize_doc_type(raw_type: str) -> str:
    """Map model class names to our standard document types."""
    raw_lower = raw_type.lower()
    if "passport" in raw_lower:
        return "passport"
    if "driver" in raw_lower or "licence" in raw_lower or "license" in raw_lower:
        return "driver_license"
    if "national" in raw_lower or "id_card" in raw_lower or "idcard" in raw_lower:
        return "national_id"
    if "visa" in raw_lower:
        return "visa"
    if "id" in raw_lower:
        return "id_card_generic"
    return "unknown"


def _propose_regions(doc_type: str, doc_bbox: Box | None, orig_w: int, orig_h: int) -> list:
    """Propose standard regions based on document type."""
    if doc_type not in DOCUMENT_TYPES or doc_bbox is None:
        return []

    config = DOCUMENT_TYPES[doc_type]
    regions = []

    # Document bbox in pixels
    x1, y1, x2, y2 = doc_bbox.to_pixels(orig_w, orig_h)
    doc_w = x2 - x1
    doc_h = y2 - y1

    for region_name in config["regions"]:
        # Heuristic region positions (relative to document bbox)
        rx1, ry1, rw, rh = _estimate_region(region_name, doc_w, doc_h)
        rx1 += x1
        ry1 += y1
        rx2 = rx1 + rw
        ry2 = ry1 + rh

        try:
            region_box = Box.from_pixels(rx1, ry1, rx2, ry2, orig_w, orig_h)
            regions.append(DocumentRegion(
                name=region_name,
                box=region_box,
                confidence=0.8,  # Heuristic confidence
            ))
        except ValueError:
            continue

    return regions


def _estimate_region(region_name: str, doc_w: int, doc_h: int) -> tuple[float, float, float, float]:
    """Estimate region position/size relative to document (0-1 normalized)."""
    # These are rough heuristics — replace with keypoint-based regions when model supports it
    estimates = {
        "mrz_zone": (0.0, 0.75, 1.0, 0.25),      # Bottom 25%
        "photo": (0.7, 0.05, 0.25, 0.35),        # Top-right
        "signature_panel": (0.05, 0.65, 0.5, 0.2), # Lower-left
        "chip": (0.85, 0.4, 0.1, 0.1),           # Right side
        "barcode_zone": (0.0, 0.5, 0.5, 0.2),    # Lower half
    }
    rel = estimates.get(region_name, (0.0, 0.0, 0.5, 0.5))
    return (rel[0] * doc_w, rel[1] * doc_h, rel[2] * doc_w, rel[3] * doc_h)


def _fallback_detect(ctx: ImageContext, guide_mrz: bool = True, guide_signature: bool = True, guide_face: bool = True) -> DocumentResult:
    """Basic contour-based document detection when model unavailable."""
    gray = cv2.cvtColor(ctx.bgr, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, 50, 150)

    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return DocumentResult(
            document_type="unknown",
            confidence=0.0,
            bbox=None,
            guide_mrz=guide_mrz,
            guide_signature=guide_signature,
            guide_face=guide_face,
        )

    # Find largest rectangular contour
    best_contour = None
    best_area = 0
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < 1000:
            continue
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.02 * peri, True)
        if len(approx) == 4 and area > best_area:
            best_area = area
            best_contour = approx

    if best_contour is None:
        return DocumentResult(
            document_type="unknown",
            confidence=0.0,
            bbox=None,
            guide_mrz=guide_mrz,
            guide_signature=guide_signature,
            guide_face=guide_face,
        )

    # Get bounding box
    pts = best_contour.reshape(4, 2).astype(np.float32)
    xs, ys = pts[:, 0], pts[:, 1]
    x1, x2 = xs.min(), xs.max()
    y1, y2 = ys.min(), ys.max()

    try:
        bbox = Box.from_pixels(x1, y1, x2, y2, ctx.width, ctx.height)
    except ValueError:
        return DocumentResult(
            document_type="unknown",
            confidence=0.0,
            bbox=None,
            guide_mrz=guide_mrz,
            guide_signature=guide_signature,
            guide_face=guide_face,
        )

    return DocumentResult(
        document_type="id_card_generic",
        confidence=0.5,
        bbox=bbox,
        corners=[Box.from_pixels(p[0] - 2, p[1] - 2, p[0] + 2, p[1] + 2, ctx.width, ctx.height) for p in pts],
        regions=_propose_regions("id_card_generic", bbox, ctx.width, ctx.height),
        guide_mrz=guide_mrz,
        guide_signature=guide_signature,
        guide_face=guide_face,
    )


class DocumentDetector:
    """Identity document detector — guides other detectors, no PII output."""

    name = "document"

    def __init__(
        self,
        threshold: float = 0.5,
        use_warp: bool = True,
        guide_mrz: bool = True,
        guide_signature: bool = True,
        guide_face: bool = True,
    ) -> None:
        self.threshold = threshold
        self.use_warp = use_warp
        self.guide_mrz = guide_mrz
        self.guide_signature = guide_signature
        self.guide_face = guide_face

    def available(self) -> bool:
        return is_available() or True  # Fallback always available

    def detect(self, ctx: ImageContext) -> DocumentResult:
        if not is_available():
            return _fallback_detect(ctx)

        session = get_session()
        classes = _MODEL_CLASSES
        input_tensor, scale, padding = _preprocess(ctx.bgr)

        try:
            outputs = session.run(None, {"pixel_values": input_tensor})
            return _postprocess(
                outputs,
                ctx.width,
                ctx.height,
                self.threshold,
                scale,
                padding,
                classes=classes,
                guide_mrz=self.guide_mrz,
                guide_signature=self.guide_signature,
                guide_face=self.guide_face,
            )
        except Exception:  # noqa: BLE001
            return _fallback_detect(ctx, self.guide_mrz, self.guide_signature, self.guide_face)