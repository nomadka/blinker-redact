# Troubleshooting

## Installation and environment

### `bkr: command not found`

Use the project environment:

```powershell
uv sync --extra dev --extra ocr --extra pdf
uv run bkr --help
```

If the package is installed globally or in another environment, make sure its
scripts directory is on `PATH`. The two entry points are `blinker-redact` and
`bkr`.

### `No OCR backend available`

The `[ocr]` extra is not installed:

```powershell
uv sync --extra ocr
```

Or, on Windows, opt into the built-in OCR backend:

```powershell
$env:BLINKER_REDACT_OCR_BACKEND = "windows"
```

Windows OCR is faster but drops some long numbers and colon-separated MACs. Do
not use it for documents.

### `RapidOCR could not be loaded`

Usually a broken `onnxruntime` or OpenCV installation. Reinstall the extras:

```powershell
uv sync --extra ocr --reinstall
```

If `cv2` fails to import after installing RapidOCR, `opencv-python-headless` may
have replaced a user-installed `opencv-python` and left a broken binary set:

```powershell
uv pip install --reinstall opencv-python-headless
```

### `PDF support requires the [pdf] extra`

```powershell
uv sync --extra pdf
```

### `Unknown OCR backend 'x'`

`BLINKER_REDACT_OCR_BACKEND` must be `auto`, `rapidocr`, or `windows`.

### `OCR backend 'windows' requested but winocr is not installed`

`winocr` is a Windows-only base dependency. Install it with the project
dependencies on Windows, or switch back to `auto`/`rapidocr`.

### Importing `blinker` fails or imports the wrong package

This project's import name is `blinker_redact`. The PyPI distribution `blinker`
is an unrelated Flask dependency. Always:

```python
from blinker_redact.engine import RedactionEngine
```

## Input and output errors

### `Input not found`

The path does not exist relative to the current working directory. Use absolute
paths in agents and scheduled jobs.

### `Unsupported image type '.gif'`

Supported image suffixes are `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tif`,
and `.tiff`. Convert GIF, HEIC, AVIF, SVG, or RAW files first. Animated formats
are not supported.

### `Could not read image ...`

The file exists but Pillow cannot decode it. It may be truncated, corrupt, or
mislabeled. Re-export it from an image editor.

### `Output path must differ from the input path`

Blinker never overwrites the source. Use a different `-o` path.

### `With multiple inputs, --output must be a directory`

When passing several inputs, `-o` is treated as a directory. It may be an
existing directory or a path without a suffix; Blinker creates it. Do not pass a
filename.

### Directory input is rejected

`redact` and `preview` accept files, not directories. Expand the directory in
your shell:

```powershell
Get-ChildItem .\shots -Filter *.png | ForEach-Object {
    uv run bkr redact $_.FullName -o .\redacted
}
```

For many files, use one Python process instead (see
[Integration](integration.md)); process startup dominates otherwise.

### `PDF output must end in .pdf` / `Not a PDF input`

PDF and image handling are chosen by suffix. Keep `.pdf` on both input and
output.

### `Could not open PDF` or `PDF has no pages`

The file may be corrupt, encrypted, or not a real PDF. Password-protected PDFs
are not supported. Decrypt or repair outside Blinker first.

### `DPI must be between 36 and 600`

Use a lower/higher value within that range. 200 is the default; 300 is a common
choice for dense documents.

### Output image is black or transparency looks wrong

Input alpha channels are flattened to RGB. Transparent areas can become black.
Composite the image onto a background you control before redacting, or use an
input with an opaque background.

## Profile errors

### `Unknown profile 'x'`

The error lists available names. Check:

- spelling;
- the user profile directory (`~/.blinker-redact/profiles`);
- whether you need a `.yaml`/`.yml` suffix;
- whether you passed a path relative to the current directory.

### `Invalid profile ... extra_forbidden`

An unknown YAML field. Common typos: `verifcation`, `verification_mode` (should
be `verification.mode`), `jpeg_quality` at the top level (should be under
`output`). Profiles are strict by design.

### `Cannot enable unknown entity 'x'`

`--enable`/`--disable` can only toggle entities that already exist in the merged
profile. Add a new entity in YAML, for example with `detector: ocr_regex` and a
`pattern`.

### `Threshold must be NAME=VALUE` or `Invalid threshold value`

Pass thresholds as separate, repeatable arguments:

```powershell
uv run bkr redact shot.png --threshold face=0.8 --threshold qr_code=0.6
```

Values must be numbers between 0 and 1.

### `Profile extends cycle`

Two profiles reference each other. Break the cycle or remove the redundant
`extends`.

### My custom `patterns` list replaced the parent list

Lists are replaced during merge, not appended. Repeat the parent patterns in the
child if you need both.

## Verification and status

### Status is `completed` instead of `verified`

Check `verification.status`:

| Verification | Cause | Action |
|---|---|---|
| `partial` | an enabled detector is unimplemented (`barcode`, `plate`, `signature`, `gliner`) | disable the entity or accept that it is not covered; manual review |
| `skipped` | verification disabled or nothing checkable | enable verification, add text/QR/face entities, or accept unverified status |
| `verified` but task `completed` | should not happen; report it with the manifest | file a synthetic reproduction |

Common profiles report `partial` because they enable planned entities:
`documents-strict` (person_name, address, signature), `financial`
(person_name, address), `photo-standard` (license_plate).

### Status is `leak_detected`

Do not share the output. Inspect the manifest:

- A leak inside a known box means the fill did not fully cover the glyphs.
  Increase `redaction.margin_px` in a custom profile (try 5–8) and retry.
- A leak outside known boxes means a detector missed content. Switch to `full`
  verification, improve image quality, or add a custom regex.
- A QR leak means the code survived. Ensure the action is `fill`, not blur or
  pixelate, and add margin.
- A face leak means the face is still detectable. Increase margin or lower the
  face threshold so the initial box is larger.

### Verification is `skipped`

- `--no-verify` was passed, or the profile sets `verification.enabled: false`.
- Region mode had nothing to check: no text detections and QR/face rechecks
  disabled or absent.
- No OCR backend is installed, so text verification was skipped with a warning.
- In PDF mode, verification threw and was recorded as a warning.

### Warning: `Detector '...' is not implemented yet`

The entity is enabled but its detector does not exist in 0.1.0. Disable it or
treat the output as incomplete. This is expected for names, addresses,
signatures, plates, barcodes, and medical record labels.

### Warning: `No entities are enabled for this profile`

The profile has no enabled entities. Enable at least one or the task will produce
an output with no redactions.

### Warning: YuNet model not found / using Haar fallback

```powershell
uv run bkr models download
uv run bkr models list
```

If downloading is blocked, copy `face_detection_yunet_2023mar.onnx` into
`BLINKER_REDACT_MODEL_DIR`. Haar fallback works but has lower recall.

## Detection quality

### Emails or phones are not detected

- The text may be too small or low contrast. Try a higher-resolution source.
- The text may be split across OCR spans; regexes operate within one span.
- Obfuscated formats (`name [at] domain`) are not matched.
- The entity may be disabled in the profile. Check `bkr profiles --show NAME`.

### A card number is not detected

- It must have 13–19 digits and pass the Luhn checksum.
- Separators can be spaces or dashes.
- OCR may misread a digit; the checksum then fails. Try a sharper image.
- `browser-agent` and `photo-standard` disable cards by default.

### Faces are missed

- Lower the threshold: `--threshold face=0.55` or `0.5`.
- Very small faces, profile views, and occlusions are hard for YuNet.
- Ensure the YuNet model is installed, not the Haar fallback.
- In photos, faces may be outside the frame or heavily shadowed.

### Too many false positives

- Raise face threshold: `--threshold face=0.85`.
- Disable broad entities: `bank_account`, `national_id`, `driver_license`,
  `date_of_birth`.
- Use a profile with a narrower entity set.
- Replace generic patterns with jurisdiction-specific custom regexes.

### A QR code is missed

- The code may be very small, blurry, mirrored, or damaged.
- Aruco handles most screenshot cases; a 640×480 tiled fallback runs on large
  images when the full-frame pass fails.
- Increase the source resolution if possible.
- QR detection finds and fills the code; it does not decode the payload.

### MRZ is not detected

- The scan must produce two or three clean OCR lines of the exact TD3/TD2/TD1
  length after removing non-MRZ characters.
- Check digits must validate. A single OCR error rejects the MRZ.
- Straighten and crop the document, increase DPI/resolution, and avoid glare.
- The `passport` entity must use `detector: mrz` (as in `documents-strict`).

### Handwritten names or signatures are not redacted

They are not implemented in 0.1.0. Manual review or pre-masking is required.
This is why `documents-strict` reports `partial`.

## Output and manifests

### Manifest has no `text` fields

That is the privacy default. Add `--capture-text` only when you need the matched
strings, and protect the resulting file.

### Manifest is missing

- `--no-manifest` was used.
- The profile sets `output.manifest: false`.
- The output directory is not writable; check the CLI error.

### `usage` shows zero tokens

Expected. All shipped detectors are local and do not call an LLM. `compute_ms`
is populated. Token fields are reserved for optional future LLM backends.

### Usage ledger write failed warning

The output is still valid. Check permissions and free space for
`~/.blinker-redact/usage.sqlite3`, or set `BLINKER_REDACT_DB` to a writable
location. A locked database can also cause this; retry after the other writer
finishes.

### PDF output is larger or not searchable

Both are expected. PDFs are rebuilt as JPEG page images, not patched. There is
no text layer. See [PDF](pdf.md).

### PDF verification failed warning

Verification could not re-open or re-render the written PDF. The output file is
kept. Check free space and try a lower DPI. Re-run with `--no-verify` only if you
will verify the artifact another way.

## Performance

### First run is slow (~5 seconds)

Imports and OCR model initialization dominate. Use a long-running process or
warmup. See [Performance](performance.md).

### Every CLI invocation is slow

Each process pays startup. Batch in Python or use one worker process. Do not
spawn `bkr` per screenshot in an agent loop.

### A PDF batch is very slow

Full verification re-OCRs every page, and processing is sequential. Lower DPI,
use `--no-verify` only if you accept the risk, or split the PDF. Keep the process
warm.

### Windows OCR gave worse results

Windows OCR is fast but lower recall, especially on long digit strings and
colon-formatted MAC addresses. Use RapidOCR for documents and security-sensitive
screenshots.

## Still stuck

Collect:

- the command and profile name;
- the full error text and exit code;
- the manifest, if it does not contain personal data;
- package versions (`uv run bkr version`, `uv pip list`);
- whether the process was cold or warm.

Use synthetic data in any report. Never attach a real ID, passport, statement,
or unredacted screenshot to a public issue.
