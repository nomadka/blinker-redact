# PDF

PDF support is an optional extra because rasterization brings a native
dependency (`pypdfium2`). Install it with:

```powershell
uv sync --extra pdf
```

## How PDFs are processed

Blinker does not edit the original PDF's content streams. It:

1. Opens the PDF with `pypdfium2`.
2. Rasterizes **every page** to an RGB image at the requested DPI.
3. Runs the normal image pipeline on each page: OCR once, detectors, redaction.
4. Rebuilds a new PDF from the redacted page images with Pillow.

The output therefore has:

- no text layer, so nothing is selectable or searchable;
- no annotations, form fields, attachments, bookmarks, or embedded files;
- no original document metadata (Title, Author, Subject, Creator, Producer,
  Keywords are written blank);
- page images compressed as JPEG at `output.jpeg_quality` (default 95).

Visible page content is flattened into pixels. Anything not rendered as page
content (for example an OCR text layer or a hidden attachment) is not carried
into the output. This is intentional: patching a PDF in place risks leaving the
original text underneath a black box. See
[ADR-006](adr/ADR-006-pdf-rebuild.md).

## Basic usage

```powershell
uv run bkr redact scan.pdf --profile documents-strict -o scan.clean.pdf
uv run bkr redact scan.pdf --dpi 300 -o scan.300.pdf
uv run bkr redact invoice.pdf --profile financial --dpi 300 -o invoice.clean.pdf
```

Rules:

- Input must have a `.pdf` suffix and exist.
- Output must have a `.pdf` suffix.
- Output cannot be the same file as the input.
- All pages are processed; there is no page-range option in 0.1.0.
- Mixed invocations work: `bkr redact shot.png scan.pdf -o output\`.
- `--dpi` applies to every PDF in that invocation; images ignore it.

`bkr preview` does not accept PDFs. To inspect PDF detections without sharing
the output, run `redact --json` to a temporary file and inspect the result, or
read the manifest. The output still contains redacted pages.

## Choosing a DPI

DPI controls the raster resolution. Higher DPI means more pixels, better small
text recall, slower OCR, and larger output.

| DPI | Typical use | Tradeoff |
|---|---|---|
| 150 | clean digital PDFs, quick screening | small print may be missed |
| 200 (default) | general scans and documents | balanced |
| 300 | IDs, passports, dense forms, small print | ~2.25× pixels vs 200, slower |
| 400–600 | extreme small print or archival scans | large memory/time cost; test first |

The allowed range is 36–600. For an A4 page:

- 150 DPI ≈ 1240 × 1754 px
- 200 DPI ≈ 1654 × 2339 px
- 300 DPI ≈ 2480 × 3508 px

OCR cost grows with pixel count, and PDF rendering plus JPEG encoding add
overhead. Measure with your actual documents.

## Verification

PDF verification happens **after the output file is written**:

1. Re-open the written PDF with `pypdfium2`.
2. Re-render every page at the same DPI.
3. Run the profile's verification mode against the re-rendered pages.

This catches encoder regressions and failed fills in the actual artifact, not
just the in-memory image. Page numbers are attached to detections as
`meta.page` (1-based), and leaks carry the same page association through their
boxes.

`documents-strict` and `financial` use `full` verification, so every page is
re-OCR'd. For a 10-page PDF this is roughly ten times the single-page cost.
`--no-verify` removes that cost but leaves the task `completed`, not `verified`.

If verification itself throws (for example, a malformed written PDF), the error
is recorded as a warning and verification is reported as skipped. The output is
still kept.

## Output characteristics and limitations

- **No text layer.** Downstream tools cannot search, copy, or parse text. This is
  deliberate.
- **Larger files.** Page images at 200–300 DPI usually produce larger PDFs than
  vector originals.
- **No page ranges.** Split the PDF first if you need a subset.
- **No password support.** Encrypted or password-protected PDFs are rejected with
  an input error. Decrypt them outside Blinker first.
- **No digital signatures.** Signatures on the source are invalidated because the
  document is rebuilt.
- **No vector preservation.** Line art and text are rasterized, so zooming shows
  pixels.
- **First-page cost in a fresh process** includes OCR model initialization. Use a
  long-running process for batches.
- **Memory** holds all rendered pages plus their redacted copies for the rebuild.
  Very large PDFs at high DPI can require substantial RAM. Process in chunks by
  splitting the file if needed.

## Performance

Recorded on the target CPU (Ryzen 5 5600H, Windows 11, CPU-only), A4 at 200 DPI
with `documents-strict` and full verification:

| Situation | Time |
|---|---|
| Warm process, per page | ~2.0–2.2 s |
| First page in a fresh CLI process | ~4 s (includes ~2 s model init + render + verify) |

Stages for a one-page warm run are roughly: render ~0.3 s, OCR ~0.5–2.2 s
depending on state, detection ~0.1 s, save ~0.16 s, verification ~1 s. A
10-page document is sequential in 0.1.0; expect roughly 20 s warm at 200 DPI
with full verification, more at 300 DPI.

For batch PDF work, use the Python API with one engine instance and
`engine.warmup()` once. See [Integration](integration.md).

## Security notes

- Rasterizing at 200 DPI discards content that only exists in the PDF object
  model. That is good for redaction, but it also means the output is a different
  document, not a minimally edited one.
- The manifest records page numbers and boxes. MRZ structured fields are only
  included with `--capture-text`.
- JPEG compression at quality 95 preserves enough detail for most verification.
  Very low quality settings can blur text and cause verification to miss a
  survivor; do not lower `jpeg_quality` for documents.
- Verify the output before sharing, and keep the original in a controlled
  location. Redaction is best-effort; see [Security](security.md).
