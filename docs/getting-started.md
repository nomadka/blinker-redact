# Getting started

## Requirements

- Python 3.12 (managed by [uv](https://docs.astral.sh/uv/); do not install
  packages into a global Python).
- Windows, Linux, or macOS on x86-64/ARM64. CPU only; no GPU is required.
- Disk space for the Python environment and OCR models (roughly 300–600 MB
  depending on extras).
- No network access is needed after installation and model download.

Optional components are installed as extras:

| Extra | Adds | Needed for |
|---|---|---|
| `ocr` | `rapidocr`, `onnxruntime` | all text entities (email, phone, cards, ...) |
| `pdf` | `pypdfium2` | PDF input and output |
| `dev` | pytest, ruff, mypy, qrcode | tests and lint |
| `barcodes` | `zxing-cpp` | planned 1D barcode detector |
| `semantic` | `gliner` | planned name/address/semantic detector |
| `llm` | `litellm`, `tiktoken` | planned opt-in LLM span classification |
| `web` | FastAPI, uvicorn | direct HTTP integrations |
| `gui` | FastAPI, uvicorn, markdown-it-py | the local [web interface](web-gui.md) |

Faces and QR codes need no extra: they use OpenCV, which is a base dependency.
Faces additionally need the YuNet model file (see below).

## Install from this checkout

```powershell
git clone https://github.com/nomadka/blinker-redact.git
cd blinker-redact
uv sync --extra dev --extra ocr --extra pdf
uv run bkr --help
```

`uv run` executes inside the project virtual environment, so every command in
this documentation assumes you are in the repository root or have installed the
package into your own environment.

If you use a shell other than PowerShell, the commands are identical apart from
environment-variable syntax:

```bash
export BLINKER_REDACT_OCR_BACKEND=rapidocr
```

## Download the face model

```powershell
uv run bkr models download
uv run bkr models list
```

The command downloads YuNet (about 232 KB) to
`%USERPROFILE%\.blinker-redact\models\` (or `~/.blinker-redact/models/`) and
prints its SHA-256. The recorded hash for
`face_detection_yunet_2023mar.onnx` is:

```text
8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4
```

If the model is missing, face detection falls back to OpenCV's Haar cascade and
emits a warning. Redaction still runs, but face recall is lower. In restricted
environments, copy the file into `BLINKER_REDACT_MODEL_DIR` manually.

`bkr models download` is the only command that accesses the network. OCR models
are installed with the Python packages.

## First redaction

Use a screenshot or any test image. Synthetic or non-personal data is best for
experimentation.

```powershell
# 1. See what would be detected. Writes nothing.
uv run bkr preview screenshot.png --profile screenshot-default

# 2. Redact. Without -o the output is screenshot.redacted.png next to the input.
uv run bkr redact screenshot.png

# 3. Inspect the result and its manifest.
uv run bkr redact screenshot.png -o clean.png --json
```

The default profile is `screenshot-default`. It detects faces, QR codes, email
addresses, phone numbers, payment cards, JWTs, API keys, URL secrets, IPv4/IPv6
addresses, and MAC addresses.

The output is a newly encoded image. EXIF, GPS, XMP, ICC, and other metadata
are not carried over. A manifest named `clean.png.manifest.json` is written next
to the output unless `--no-manifest` is passed.

## What happens inside a task

1. **Load and normalize.** EXIF orientation is applied, the image is converted
   to RGB, and a BGR working copy is prepared for OpenCV.
2. **OCR once.** If any enabled entity uses text, OCR produces text spans with
   pixel boxes. The spans are reused by every text detector.
3. **Detect.** Enabled detectors run: regex PII over OCR spans, faces (YuNet),
   QR codes (OpenCV Aruco), and MRZ for documents. Detectors that are enabled
   but not implemented emit a warning and are skipped.
4. **Redact.** Opaque black fill by default, with a small margin. Blur and
   pixelate are opt-in per entity or profile.
5. **Verify.** The written output is re-read, either fully or region by region
   depending on the profile, and surviving PII marks the task `leak_detected`.
6. **Record.** A manifest is written and a row is appended to the local SQLite
   usage ledger.

## Choose a profile

| Profile | Use for | Verification | Speed |
|---|---|---|---|
| `screenshot-default` | browser and app screenshots | regions | fast |
| `browser-agent` | screenshots from browser agents; no card numbers | regions | fast |
| `documents-strict` | IDs, passports, scans, forms | full | slowest |
| `photo-standard` | camera photos | regions | fast |
| `financial` | statements, invoices, payment screens | full | slower |
| `faces-only` | faces only, no OCR | regions (faces only) | fastest |

See [Profiles](profiles.md) for the exact entity list of each profile.

## Where Blinker stores data

| Data | Default location | Override |
|---|---|---|
| Models | `~/.blinker-redact/models` | `BLINKER_REDACT_MODEL_DIR` |
| User profiles | `~/.blinker-redact/profiles` | `BLINKER_REDACT_PROFILE_DIR` |
| Usage ledger | `~/.blinker-redact/usage.sqlite3` | `BLINKER_REDACT_DB` |
| App home | `~/.blinker-redact` | `BLINKER_REDACT_HOME` |
| Manifests | next to each output | `--no-manifest` |

`BLINKER_REDACT_HOME` changes the base for all three default paths.

## Next steps

- Learn every command in the [CLI reference](cli-reference.md).
- Understand the entity coverage, including current identity limitations, in
  [Entities](entities.md).
- Copy a recipe from [Workflows](workflows.md).
- Read the [Security model](security.md) before processing real personal data.
