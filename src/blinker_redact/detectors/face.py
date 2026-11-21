"""Face detection with OpenCV YuNet, falling back to a bundled Haar cascade."""

from __future__ import annotations

import cv2

from ..paths import find_model
from ..types import Box, Detection
from .base import ImageContext

YUNET_FILENAME = "face_detection_yunet_2023mar.onnx"
YUNET_URL = (
    "https://github.com/opencv/opencv_zoo/raw/main/models/"
    "face_detection_yunet/face_detection_yunet_2023mar.onnx"
)


class FaceDetector:
    name = "face"

    def __init__(self, threshold: float = 0.7) -> None:
        self.threshold = threshold
        self._yunet = None
        self._yunet_size: tuple[int, int] | None = None
        self._cascade = None
        self._warned_fallback = False

    def available(self) -> bool:
        return True

    def _get_yunet(self, width: int, height: int):
        model_path = find_model(YUNET_FILENAME)
        if model_path is None:
            return None
        if self._yunet is None:
            self._yunet = cv2.FaceDetectorYN.create(
                str(model_path),
                "",
                (width, height),
                score_threshold=self.threshold,
                nms_threshold=0.3,
                top_k=5000,
            )
            self._yunet_size = (width, height)
        elif self._yunet_size != (width, height):
            self._yunet.setInputSize((width, height))
            self._yunet_size = (width, height)
        return self._yunet

    def _get_cascade(self):
        if not hasattr(cv2, "CascadeClassifier"):
            return None
        if self._cascade is None:
            path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
            self._cascade = cv2.CascadeClassifier(path)
        return self._cascade

    def detect(self, ctx: ImageContext) -> list[Detection]:
        detector = self._get_yunet(ctx.width, ctx.height)
        if detector is not None:
            _, faces = detector.detect(ctx.bgr)
            if faces is None:
                return []
            results: list[Detection] = []
            for face in faces:
                x, y, w, h = (float(v) for v in face[:4])
                score = float(face[-1])
                if score < self.threshold or w <= 1 or h <= 1:
                    continue
                try:
                    box = Box.from_pixels(x, y, x + w, y + h, ctx.width, ctx.height)
                except ValueError:
                    continue
                results.append(
                    Detection(
                        entity="face",
                        box=box,
                        confidence=score,
                        source="yunet",
                        meta={"detector": "yunet"},
                    )
                )
            return results

        cascade = self._get_cascade()
        if cascade is None:
            if not self._warned_fallback:
                ctx.warnings.append(
                    "YuNet model not found and Haar cascades are unavailable in this "
                    "OpenCV build; faces were not detected. Run `bkr models download`."
                )
                self._warned_fallback = True
            return []

        if not self._warned_fallback:
            ctx.warnings.append(
                "YuNet model not found; using Haar cascade fallback. "
                "Run `bkr models download` for better face recall."
            )
            self._warned_fallback = True

        gray = cv2.cvtColor(ctx.bgr, cv2.COLOR_BGR2GRAY)
        faces = cascade.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=5, minSize=(24, 24)
        )
        results = []
        for x, y, w, h in faces:
            try:
                box = Box.from_pixels(
                    float(x), float(y), float(x + w), float(y + h), ctx.width, ctx.height
                )
            except ValueError:
                continue
            results.append(
                Detection(
                    entity="face",
                    box=box,
                    confidence=0.80,
                    source="haar",
                    meta={"detector": "haar"},
                )
            )
        return results
