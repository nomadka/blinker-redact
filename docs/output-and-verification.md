# Output and verification

Every redaction produces up to three artifacts:

1. The **redacted image or PDF**.
2. A **JSON manifest** describing the task, detections, verification, hashes,
   timings, and usage (unless disabled).
3. A **usage-ledger row** in the local SQLite database (for `redact`, not
   `preview`).

This page explains all three and how to interpret verification results.

## Output files

### Image output

- The output is a freshly encoded image. EXIF, GPS, XMP, ICC profiles, comments,
  and other metadata are not carried over. EXIF orientation is applied to the
  pixels before writing.
- The output format follows the output suffix: `.jpg`, `.png`, `.webp`, `.bmp`,
  `.tif`/`.tiff`. If no output suffix is given, the input suffix is reused.
- JPEG uses `output.jpeg_quality` (default 95), WebP uses
  `output.webp_quality` (default 95), PNG uses compression level 6, TIFF uses
  LZW, BMP is uncompressed.
- The original file is never modified. Output equal to input is rejected.
- Transparency is flattened during RGB conversion; transparent areas may become
  black. If you need a particular background, composite the image before
  redaction.

### PDF output

PDFs are rebuilt from redacted page images, not patched. The result has no text
layer, annotations, forms, attachments, or searchable content, and blank
Title/Author/Subject/Creator/Producer/Keywords metadata. Page size and DPI are
preserved by the image resolution. See [PDF](pdf.md).

### File naming

See [CLI reference: output naming](cli-reference.md#output-naming-rules).
The default is `<stem>.redacted<suffix>` next to the input.

## Manifests

The manifest path is `<output>.manifest.json`, for example
`shot.redacted.png.manifest.json`. The format is stable within schema version 1.
The `profile` object below is abridged.

```json
{
  "schema_version": 1,
  "task_id": "tsk_20261121T205052_60bf64a3",
  "generated_at": "2026-11-21T20:50:52+00:00",
  "status": "verified",
  "profile": {
    "version": 1,
    "name": "screenshot-default",
    "extends": null,
    "description": "Browser screenshots. Faces, QR codes, emails, phones, cards, tokens.",
    "entities": {
      "email": {
        "enabled": true,
        "detector": "ocr_regex",
        "action": "fill",
        "threshold": 0.5,
        "pattern": "email",
        "patterns": [],
        "labels": [],
        "description": "Email addresses.",
        "options": {}
      }
    },
    "verification": {
      "enabled": true,
      "mode": "regions",
      "reocr": true,
      "qr_recheck": true,
      "face_recheck": true
    },
    "output": {
      "jpeg_quality": 95,
      "webp_quality": 95,
      "strip_metadata": true,
      "manifest": true
    },
    "redaction": {
      "action": "fill",
      "margin_px": 3,
      "color": [0, 0, 0],
      "blur_radius": 18,
      "pixelate_blocks": 12
    }
  },
  "input": {
    "path": "C:\\shots\\shot.png",
    "sha256": "…",
    "width": 1920,
    "height": 1080,
    "pages": 1
  },
  "output": {
    "path": "C:\\shots\\shot.redacted.png",
    "sha256": "…"
  },
  "detections": [
    {
      "entity": "email",
      "box": { "x": 0.17, "y": 0.1, "w": 0.31, "h": 0.09 },
      "confidence": 0.998,
      "source": "ocr_regex:email",
      "action": "fill",
      "meta": {}
    }
  ],
  "verification": {
    "enabled": true,
    "status": "verified",
    "checked_entities": ["email", "face", "qr_code"],
    "leaks": []
  },
  "usage": {
    "input_tokens": 0,
    "output_tokens": 0,
    "cached_tokens": 0,
    "cost_usd": 0.0,
    "llm_calls": 0,
    "compute_ms": 1089.76,
    "baseline_vlm_estimate_usd": 0.0
  },
  "timings_ms": {
    "load_ms": 29.75,
    "ocr_ms": 567.07,
    "regex_ms": 0.68,
    "detector_ms": 130.13,
    "redact_ms": 5.12,
    "save_ms": 56.6,
    "verify_ms": 301.33,
    "manifest_ms": 2.87,
    "detect_total_ms": 693.77,
    "total_ms": 1089.76
  },
  "warnings": []
}
```

Manifest contents:

| Section | What it contains |
|---|---|
| identity | schema version, task id, UTC timestamp, task status |
| `profile` | the fully merged, resolved profile (a reproducible snapshot) |
| `input` | original path, SHA-256, dimensions, page count |
| `output` | output path and SHA-256 |
| `detections` | every redaction box, entity, confidence, source, action, optional text, detector metadata |
| `verification` | mode outcome, checked entities, leak records |
| `usage` | token and compute accounting |
| `timings_ms` | per-stage timings |
| `warnings` | detector fallbacks and skipped features |

### Privacy of manifests

By default, manifests contain **no raw matched text**:

- regex detections have `text: null`;
- MRZ detections expose only `meta.mrz_format`;
- leak records omit the `text` key.

With `--capture-text`:

- regex detections include the matched string;
- MRZ detections include `mrz_raw`, `mrz_fields`, `document_number`,
  `birth_date`, `expiry_date`, `nationality`, and `sex`;
- leaks include the surviving text.

A manifest with captured text is as sensitive as the original document. Never
commit it, upload it to an issue, or attach it to a log without review.

Even without captured text, manifests contain file paths, dimensions, detection
boxes, and hashes. Those can still be sensitive in aggregate.

`--no-manifest` skips the sidecar entirely. The task still appears in the usage
ledger.

## Verification

Verification answers two different questions, and the profile chooses which one
is answered:

| Mode | Question | Cost | Used by |
|---|---|---|---|
| `full` | Does the whole output still contain PII? | one OCR pass + full face/QR scans | `base`, `documents-strict`, `financial` |
| `regions` | Were the known boxes actually covered? | one OCR pass over a small montage + per-box rechecks | `screenshot-default`, `browser-agent`, `photo-standard`, `faces-only` |

Full mode can catch a **detector miss** (PII never boxed) if verification OCR
sees it. Region mode cannot catch a detector miss; it only proves that the boxes
Blinker did find were overwritten.

Both modes re-scan redacted QR regions and re-run face detection on redacted
face regions when those entities are enabled and their recheck flags are true.

### What gets checked

- **Text entities** (`ocr_regex`) are re-detected with the same patterns and
  validators. Regions mode OCRs a vertical montage of the redacted text boxes;
  full mode OCRs the whole image.
- **QR codes** are re-scanned in each redacted QR box (regions) or across the
  whole output (full).
- **Faces** are re-detected in each redacted face box (regions) or across the
  whole output (full), using a threshold of at least 0.75.
- **MRZ/passport** detections are **not re-parsed by verification in 0.1.0**.
  The MRZ box is filled like any other detection, but no independent MRZ check
  is performed. Review passport/ID outputs manually.

Verification status:

| Status | Meaning |
|---|---|
| `verified` | checks ran, at least one entity was checked, no leaks |
| `leak_detected` | at least one surviving PII detection was found |
| `skipped` | verification disabled, or nothing was checkable (for example no text detections in regions mode and no QR/face checks) |
| `partial` | checks passed, but at least one enabled detector is not implemented |

`partial` is set after verification when any enabled entity uses an
unimplemented detector: `barcode`, `plate`, `signature`, or `gliner`. This makes
the gap impossible to miss. Profiles affected in 0.1.0: `documents-strict`
(`person_name`, `address`, `signature`), `financial` (`person_name`, `address`),
and `photo-standard` (`license_plate`). Custom profiles enabling those detectors
are also affected.

### Leak records

A leak has the same shape as a detection:

```json
{
  "entity": "email",
  "box": { "x": 0.2, "y": 0.3, "w": 0.4, "h": 0.1 },
  "confidence": 0.98,
  "source": "verify:regions:ocr_regex:email",
  "text": "[redacted]"
}
```

- `source` is prefixed with `verify:full:` or `verify:regions:` and names the
  detector that found the survivor.
- Boxes are mapped back to original image coordinates in regions mode.
- Without `--capture-text`, the manifest removes the `text` key entirely.

### Interpreting task status

| Task `status` | Verification | Meaning |
|---|---|---|
| `verified` | `verified` | Best available assurance. |
| `completed` | `partial` | Processed, but an enabled detector is missing. |
| `completed` | `skipped` | Processed without verification (disabled or nothing checkable). |
| `leak_detected` | `leak_detected` | Surviving PII. Do not share the output. |

`failed` exists in the schema for future in-process failure results. In 0.1.0,
configuration and I/O failures raise errors and the CLI exits 1 before writing a
task result.

### When verification reports a leak

1. Do not share the output.
2. Open the manifest and inspect `verification.leaks` boxes and entity names.
3. If the leak is inside a box Blinker tried to redact, the fill did not cover
   the glyphs. Increase `redaction.margin_px` in a custom profile (for example
   from 3 to 6) and retry.
4. If the leak is outside any detection box, the detector missed it. Lower the
   relevant threshold (face), improve image resolution/contrast, or add a custom
   regex. Region mode cannot find detector misses, so switch to `full` for that
   task.
5. If a QR code survives, increase the QR margin or use a full fill instead of
   blur/pixelate.
6. If an enabled detector is not implemented (`partial`), the output is not
   complete regardless of verification. Handle the missing entity manually or
   wait for the detector.

Region verification's blind spot is why documents and financial records default
to full mode. Choose the mode based on the cost of a miss, not just latency.

## Usage ledger

Every successful `redact` call writes one row to the SQLite database at
`~/.blinker-redact/usage.sqlite3` (override with `BLINKER_REDACT_DB`).
`preview`, `benchmark`, and failures do not write task rows.

Inspect it with:

```powershell
uv run bkr usage
uv run bkr usage -n 50
uv run bkr usage --json
```

### `tasks` table

| Column | Meaning |
|---|---|
| `task_id` | unique task id |
| `created_at` | UTC ISO-8601 timestamp |
| `profile` | profile name |
| `status` | `verified`, `completed`, or `leak_detected` |
| `input_sha256`, `output_sha256` | content hashes |
| `width`, `height`, `detections` | dimensions and detection count |
| `input_tokens`, `output_tokens`, `cached_tokens` | LLM token counts; zero today |
| `cost_usd` | LLM cost; zero today |
| `llm_calls` | LLM call count; zero today |
| `compute_ms` | end-to-end compute time |
| `baseline_vlm_estimate_usd` | reserved for cost comparisons |
| `manifest_path` | sidecar path or null |

### `llm_calls` table

Reserved for Phase 4 opt-in LLM span classification. Columns cover stage,
model, tokens, cost, latency, and cache hits. It is created but not written in
0.1.0.

### Why tokens are zero

All shipped detectors are local: OCR, regex, faces, QR, MRZ. No LLM is called.
The token fields and ledger exist so future optional LLM/semantic backends are
accounted for per task instead of being invisible. Compute time is the useful
metric today.

If the ledger cannot be written (permissions, locked database), the task still
succeeds and a warning is added. The output and manifest are never discarded
because of a ledger failure.

## Hashes

Input and output SHA-256 hashes are recorded in the manifest and ledger. They
let a downstream system confirm that the artifact it received is the one Blinker
produced. They do not prove that the artifact is leak-free; the verification
status is the signal for that.
