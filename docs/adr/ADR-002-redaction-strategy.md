# ADR-002: Opaque fill by default, verification mandatory

Status: accepted (2026-11-19)

## Context

Blur and pixelation can be partially reversed and often leave text legible at edges. PDF text layers and EXIF metadata can leak PII even when the visible image looks redacted.

## Decision

- Default redaction action is opaque fill, with a small configurable margin.
- Blur and pixelate are available but opt-in per entity/profile.
- Redacted images are re-encoded as new files; EXIF/XMP/GPS and other metadata are stripped.
- PDFs are rasterized and rebuilt as image-only PDFs (Phase 2), never patched in place.
- Every task runs a verification pass by default: re-OCR the output and re-scan QR/barcodes. A surviving disallowed text match or QR payload marks the task `leak_detected`.
- Manifests store boxes, labels, confidence, and hashes; raw text is stored only with explicit `--capture-text`.

## Consequences

- Slightly larger outputs than in-place edits; acceptable for safety.
- Verification roughly doubles OCR cost; profiles can disable it for trusted DOM-assisted flows.
- Verification failures are visible and actionable instead of silent.
