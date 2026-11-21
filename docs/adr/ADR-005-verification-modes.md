# ADR-005: Full vs region verification

Status: accepted (2026-11-19)

## Context

Verification re-reads the output to prove PII is gone. Re-OCRing the whole
image doubles OCR cost: measured total p50 was 1.63 s for a 1080p screenshot,
with 0.74 s spent on verification alone.

Two failure classes matter:

1. **Fill failure** — the box was known, but output pixels were not actually
   overwritten (encoding bug, transparency, wrong layer). Re-reading only the
   redacted regions catches this.
2. **Detector miss** — the PII was never detected, so no box exists. Only a
   full re-read of the whole output has a chance to catch it (and only if the
   verification OCR sees what the first pass missed).

## Decision

- `verification.mode: full` (default) — re-OCR the entire output, re-scan QR,
  re-run face detection. Used by `documents-strict`, `financial`, and any
  profile that does not opt out.
- `verification.mode: regions` — build a vertical montage of the text
  detections' boxes (enlarged for tiny text), OCR it once, map matches back to
  the original boxes, then re-scan each redacted face/QR crop. Used by
  `screenshot-default`, `browser-agent`, `photo-standard`, `faces-only`.
- `verify_redaction(..., detections=None)` always falls back to full mode, so
  standalone callers get the strongest check by default.
- Region mode is explicitly documented as fill verification, not detector
  recall verification. It cannot catch a box that was too small.

## Consequences

- 1080p screenshot with verification: p50 1.19 s (was 1.63 s), p95 1.73 s.
  Verification drops from ~0.74 s to ~0.29 s. A later QR detector change
  (Aruco) brought the full pipeline to 0.98 s p50 / 1.56 s p95.
- Documents and financial profiles keep the stronger whole-image check.
- A future "both" mode can run regions always and full on a sampling schedule
  for high-volume screenshot batches.
