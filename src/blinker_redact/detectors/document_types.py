"""Document detector data types - shared to avoid circular imports."""

from __future__ import annotations

from dataclasses import dataclass

from ..types import Box


@dataclass(frozen=True, slots=True)
class DocumentRegion:
    """A proposed region within a detected document."""
    name: str
    box: Box
    confidence: float


@dataclass(frozen=True, slots=True)
class DocumentResult:
    """Result of document detection — guides other detectors, no PII."""
    document_type: str  # passport, driver_license, national_id, visa, id_card_generic, unknown
    confidence: float
    bbox: Box | None  # Document bounding box
    corners: list[Box] | None = None  # 4 corners for perspective warp
    regions: list[DocumentRegion] | None = None  # Proposed regions (MRZ, photo, etc.)
    corners_pixel: list[tuple[float, float]] | None = None  # Raw pixel coordinates for warp
    guide_mrz: bool = True
    guide_signature: bool = True
    guide_face: bool = True