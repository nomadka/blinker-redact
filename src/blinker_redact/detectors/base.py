"""Detector protocol and shared image context."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
from PIL import Image

from ..config import ProfileConfig
from ..types import Detection, DOMTree, TextSpan
from .document_types import DocumentResult


@dataclass(slots=True)
class ImageContext:
    image: Image.Image
    bgr: np.ndarray
    width: int
    height: int
    profile: ProfileConfig
    capture_text: bool = False
    ocr_spans: list[TextSpan] | None = None
    warnings: list[str] = field(default_factory=list)
    # Detectors that could not run or were incomplete. Any entry prevents the
    # task from claiming a fully verified result.
    degraded: set[str] = field(default_factory=set)
    # Document detection result for guiding other detectors
    document_result: DocumentResult | None = None
    # DOM tree for DOM-only/hybrid redaction (browser agents)
    dom_tree: DOMTree | None = None


class Detector(Protocol):
    name: str

    def available(self) -> bool: ...

    def detect(self, ctx: ImageContext) -> list[Detection]: ...
