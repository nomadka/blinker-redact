"""Core data contracts shared by CLI, HTTP, MCP, and SDK."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class RedactionAction(StrEnum):
    FILL = "fill"
    BLUR = "blur"
    PIXELATE = "pixelate"


class TaskStatus(StrEnum):
    VERIFIED = "verified"
    COMPLETED = "completed"
    LEAK_DETECTED = "leak_detected"
    FAILED = "failed"


class Box(BaseModel):
    """Axis-aligned box normalized to 0..1 relative to the image."""

    model_config = ConfigDict(frozen=True)

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    w: float = Field(gt=0.0, le=1.0)
    h: float = Field(gt=0.0, le=1.0)

    @property
    def x2(self) -> float:
        return min(1.0, self.x + self.w)

    @property
    def y2(self) -> float:
        return min(1.0, self.y + self.h)

    def to_pixels(
        self, width: int, height: int, margin_px: int = 0
    ) -> tuple[int, int, int, int]:
        x1 = int(round(self.x * width)) - margin_px
        y1 = int(round(self.y * height)) - margin_px
        x2 = int(round((self.x + self.w) * width)) + margin_px
        y2 = int(round((self.y + self.h) * height)) + margin_px
        x1 = max(0, min(width - 1, x1))
        y1 = max(0, min(height - 1, y1))
        x2 = max(x1 + 1, min(width, x2))
        y2 = max(y1 + 1, min(height, y2))
        return x1, y1, x2, y2

    @classmethod
    def from_pixels(
        cls, x1: float, y1: float, x2: float, y2: float, width: int, height: int
    ) -> Box:
        if width <= 0 or height <= 0:
            raise ValueError("image dimensions must be positive")
        x1 = max(0.0, min(float(width), x1))
        y1 = max(0.0, min(float(height), y1))
        x2 = max(0.0, min(float(width), x2))
        y2 = max(0.0, min(float(height), y2))
        if x2 <= x1 or y2 <= y1:
            raise ValueError("box has zero area")
        return cls(
            x=x1 / width,
            y=y1 / height,
            w=(x2 - x1) / width,
            h=(y2 - y1) / height,
        )

    @classmethod
    def from_points(
        cls, points: list[tuple[float, float]], width: int, height: int
    ) -> Box:
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        return cls.from_pixels(min(xs), min(ys), max(xs), max(ys), width, height)

    def union(self, other: Box) -> Box:
        x1 = min(self.x, other.x)
        y1 = min(self.y, other.y)
        x2 = max(self.x2, other.x2)
        y2 = max(self.y2, other.y2)
        return Box(x=x1, y=y1, w=x2 - x1, h=y2 - y1)

    def iou(self, other: Box) -> float:
        ix1 = max(self.x, other.x)
        iy1 = max(self.y, other.y)
        ix2 = min(self.x2, other.x2)
        iy2 = min(self.y2, other.y2)
        if ix2 <= ix1 or iy2 <= iy1:
            return 0.0
        intersection = (ix2 - ix1) * (iy2 - iy1)
        union = self.w * self.h + other.w * other.h - intersection
        return intersection / union if union > 0 else 0.0

    def contains(self, other: Box) -> bool:
        return (
            self.x <= other.x
            and self.y <= other.y
            and self.x2 >= other.x2
            and self.y2 >= other.y2
        )


class Detection(BaseModel):
    """A single region to redact."""

    entity: str
    box: Box
    confidence: float = 1.0
    source: str = ""
    action: RedactionAction | None = None
    text: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


@dataclass(slots=True)
class TextSpan:
    """OCR output reused by every text-based detector."""

    text: str
    box: Box
    confidence: float = 1.0

    def sub_box(self, start: int, end: int) -> Box:
        """Estimate a horizontal sub-box for a character range within the span."""
        text_len = max(1, len(self.text))
        start = max(0, min(text_len, start))
        end = max(start + 1, min(text_len, end))
        x_offset = self.box.w * (start / text_len)
        width = max(self.box.w * ((end - start) / text_len), 1e-4)
        return Box(x=self.box.x + x_offset, y=self.box.y, w=width, h=self.box.h)


class VerificationResult(BaseModel):
    enabled: bool = False
    status: str = "skipped"
    checked_entities: list[str] = Field(default_factory=list)
    leaks: list[dict[str, Any]] = Field(default_factory=list)


class UsageSummary(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    cost_usd: float = 0.0
    llm_calls: int = 0
    compute_ms: float = 0.0
    baseline_vlm_estimate_usd: float = 0.0

    def add_llm_call(
        self,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cached_tokens: int = 0,
        cost_usd: float = 0.0,
    ) -> None:
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.cached_tokens += cached_tokens
        self.cost_usd += cost_usd
        self.llm_calls += 1

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens + self.cached_tokens


class TaskResult(BaseModel):
    task_id: str
    status: TaskStatus
    profile: str
    input_path: str
    output_path: str | None = None
    manifest_path: str | None = None
    width: int = 0
    height: int = 0
    pages: int = 1
    detections: list[Detection] = Field(default_factory=list)
    verification: VerificationResult = Field(default_factory=VerificationResult)
    usage: UsageSummary = Field(default_factory=UsageSummary)
    timings_ms: dict[str, float] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


@dataclass(slots=True)
class DOMElement:
    """A single DOM element with text and bounding box."""
    text: str
    box: Box
    tag: str
    attributes: dict[str, str] = Field(default_factory=dict)
    element_type: str | None = None  # "text", "image", "canvas", "iframe", "video", "input"


@dataclass(slots=True)
class DOMTree:
    """Complete DOM tree extracted from a page."""
    text_nodes: list[DOMElement] = None
    form_elements: list[DOMElement] = None
    image_elements: list[DOMElement] = None
    canvas_elements: list[DOMElement] = None
    iframe_elements: list[DOMElement] = None
    video_elements: list[DOMElement] = None
    viewport_width: int = 0
    viewport_height: int = 0
    device_pixel_ratio: float = 1.0
    
    def __post_init__(self):
        if self.text_nodes is None:
            self.text_nodes = []
        if self.form_elements is None:
            self.form_elements = []
        if self.image_elements is None:
            self.image_elements = []
        if self.canvas_elements is None:
            self.canvas_elements = []
        if self.iframe_elements is None:
            self.iframe_elements = []
        if self.video_elements is None:
            self.video_elements = []
