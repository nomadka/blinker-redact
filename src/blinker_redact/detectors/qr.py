"""QR code detection with OpenCV.

`cv2.QRCodeDetectorAruco` (OpenCV >= 4.7) is used when available: it finds
small QR codes in full screenshots that the classic detector misses. The
classic `cv2.QRCodeDetector` remains a fallback.

If neither full-frame pass finds anything on a large image, overlapping
640x480 tiles are scanned as a last resort and boxes are mapped back to image
coordinates.
"""

from __future__ import annotations

import cv2
import numpy as np

from ..types import Box, Detection
from .base import ImageContext

TILE_WIDTH = 640
TILE_HEIGHT = 480


class QrDetector:
    name = "qr"

    def __init__(self) -> None:
        if hasattr(cv2, "QRCodeDetectorAruco"):
            self._detector = cv2.QRCodeDetectorAruco()
            self._source = "opencv_qr_aruco"
        else:
            self._detector = cv2.QRCodeDetector()
            self._source = "opencv_qr"
        self._width = 0
        self._height = 0

    def available(self) -> bool:
        return True

    # ------------------------------------------------------------------ parsing
    @staticmethod
    def _split(raw) -> tuple[bool, np.ndarray | None]:
        """Normalize OpenCV 4/5 return shapes to (found, points)."""
        if not isinstance(raw, tuple):
            return bool(raw), None
        retval = raw[0] if raw else False
        points = raw[1] if len(raw) > 1 else None
        return bool(retval), points

    def _multi_points(self, gray: np.ndarray) -> list[np.ndarray]:
        try:
            found, points = self._split(self._detector.detectMulti(gray))
        except cv2.error:
            return []
        if not found or points is None:
            return []
        return [np.asarray(point, dtype=np.float32) for point in points]

    def _single_points(self, gray: np.ndarray) -> list[np.ndarray]:
        try:
            found, points = self._split(self._detector.detect(gray))
        except cv2.error:
            return []
        if not found or points is None:
            return []
        points = np.asarray(points, dtype=np.float32)
        if points.ndim == 2:
            return [points]
        return [np.asarray(point, dtype=np.float32) for point in points]

    # ------------------------------------------------------------------- boxes
    def _to_boxes(
        self, quads: list[np.ndarray], offset_x: int = 0, offset_y: int = 0
    ) -> list[Box]:
        boxes: list[Box] = []
        shift = np.array([offset_x, offset_y], dtype=np.float32)
        for quad in quads:
            shifted = quad + shift
            try:
                boxes.append(
                    Box.from_points(
                        [(float(p[0]), float(p[1])) for p in shifted],
                        self._width,
                        self._height,
                    )
                )
            except (ValueError, IndexError):
                continue
        return boxes

    def _detect_full_frame(self, gray: np.ndarray) -> list[Box]:
        boxes = self._to_boxes(self._multi_points(gray))
        if boxes:
            return boxes
        return self._to_boxes(self._single_points(gray))

    def _detect_tiles(self, gray: np.ndarray) -> list[Box]:
        width, height = self._width, self._height
        tile_w = min(TILE_WIDTH, width)
        tile_h = min(TILE_HEIGHT, height)
        stride_x = max(1, tile_w // 2)
        stride_y = max(1, tile_h // 2)
        xs = list(range(0, width - tile_w + 1, stride_x))
        ys = list(range(0, height - tile_h + 1, stride_y))
        if xs[-1] != width - tile_w:
            xs.append(width - tile_w)
        if ys[-1] != height - tile_h:
            ys.append(height - tile_h)

        boxes: list[Box] = []
        for y in ys:
            for x in xs:
                crop = gray[y : y + tile_h, x : x + tile_w]
                if crop.size == 0:
                    continue
                quads = self._multi_points(crop) or self._single_points(crop)
                boxes.extend(self._to_boxes(quads, x, y))
        return boxes

    # --------------------------------------------------------------------- API
    def detect(self, ctx: ImageContext) -> list[Detection]:
        self._width = ctx.width
        self._height = ctx.height
        gray = cv2.cvtColor(ctx.bgr, cv2.COLOR_BGR2GRAY)

        boxes = self._detect_full_frame(gray)
        if not boxes and (ctx.width > TILE_WIDTH or ctx.height > TILE_HEIGHT):
            boxes = self._detect_tiles(gray)

        deduped: list[Box] = []
        for box in sorted(boxes, key=lambda item: item.w * item.h, reverse=True):
            if any(existing.iou(box) >= 0.5 for existing in deduped):
                continue
            deduped.append(box)

        return [
            Detection(
                entity="qr_code",
                box=box,
                confidence=0.95,
                source=self._source,
            )
            for box in deduped
        ]
