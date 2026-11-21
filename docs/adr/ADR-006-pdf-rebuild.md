# ADR-006: PDFs are rasterized and rebuilt, never patched

Status: accepted (2026-11-19)

## Context

PII in PDFs hides in more than visible pixels: the text layer, annotations,
form fields, attachments, bookmarks, and document metadata. Redacting a rendered
image and saving it back into the original PDF risks leaving the original text
object underneath the black box.

## Decision

- Ingest with `pypdfium2` (`[pdf]` extra), rendering each page at a configurable
  DPI (default 200, allowed 36–600).
- Run the normal image pipeline per page: OCR once, detectors, opaque fill.
- Rebuild the output PDF from the redacted page images with Pillow. The result
  has no text layer, no annotations, no forms, and blank Title/Author/Subject/
  Creator/Producer/Keywords metadata.
- Verification happens **after writing**: the output PDF is re-opened and every
  page is re-rendered, then checked with the profile's verification mode. Page
  numbers are attached to detections via `meta.page`.
- PDF page processing is sequential in v1. The MCP server can parallelize pages
  later without changing the contract.
- Encrypted/unreadable PDFs are rejected with `InputError`; no attempt is made
  to decrypt.

## Consequences

- Output PDFs are larger (JPEG-compressed page images) and no longer searchable
  or selectable. That is the intended safety tradeoff, consistent with ADR-002.
- A4 at 200 DPI with `documents-strict` (full verification) measures ~2.0–2.2 s
  per page warm on the target CPU, within the 2.5 s target.
- Fonts/images embedded in the source are flattened; future text-preserving
  redaction would require a separate, explicitly unsafe mode.
- Verification reads the actual written file, so encoder regressions are caught.
