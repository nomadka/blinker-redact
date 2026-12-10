# Blinker

**Local-first PII redaction for images, screenshots, documents, photos, and
PDFs.** Runs on CPU, works offline, and is built to be called by other agents.

Blinker finds sensitive content, covers it with an opaque fill by default, then
re-reads the written output to check for survivors. It ships profiles for browser
screenshots, ID cards and passports, camera photos, and financial documents, and
it records a manifest and compute ledger entry for every task.

> Distribution: `blinker-redact`. Import: `blinker_redact`. CLI: `blinker-redact`
> or `bkr`. The PyPI name `blinker` belongs to an unrelated package.

## Features

- **Images and PDFs** — screenshots, scanned IDs, photos, and multi-page PDFs.
- **Local by default** — no network calls at redaction time; no telemetry.
- **OCR + exact boxes** — one OCR pass feeds regex PII detection; boxes map back
  to the original image.
- **Visual detectors** — faces (YuNet), QR codes (OpenCV Aruco), and ICAO 9303
  MRZ for passports and ID cards with checksum validation.
- **Profiles** — six task profiles plus `base`, all YAML and extendable.
- **Per-task overrides** — enable/disable entities and set thresholds from the
  CLI without editing files.
- **Safe outputs** — opaque fill by default, new image encodes with metadata
  stripped, image-only PDF rebuilds with no text layer.
- **Verification** — full-page or fast region re-reads; leaks are reported, not
  hidden.
- **Audit trail** — JSON manifest with hashes, boxes, profile snapshot, timings,
  and optional captured text; SQLite usage ledger with compute time.
- **Agent-ready** — one warm Python engine handles a stream of tasks in about a
  second per 1080p screenshot.

## Status

`0.1.0` alpha. Phase 1 (core + screenshot MVP) is complete; Phase 2 is in
progress.

Implemented today: text PII via regex/OCR, faces, QR codes, MRZ, **person names,
addresses, medical records (GLiNER)**, **handwritten signatures (YOLOS-tiny)**,
**license plates (YOLOv8)**, **1D/2D barcodes (zxing-cpp)**, image and PDF
redaction, verification, manifests, usage ledger, profiles, **batch redaction**,
a **local web GUI**, and a **stdio MCP server**.

Still pending: MCP HTTP transport, ID card classifier, plugin API, and the
fully configurable browser sub-agent.

**`documents-strict` now covers printed names, addresses, and signatures.**
See [Entities](docs/entities.md) for current limitations.

```powershell
# Download all models (face, GLiNER, signature)
uv run bkr models download --semantic --signature
```

## Install

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```powershell
git clone https://github.com/nomadka/blinker-redact.git
cd blinker-redact
uv sync --extra dev --extra ocr --extra pdf --extra gui
uv run bkr models download
```

`[ocr]` adds RapidOCR + ONNX Runtime. `[pdf]` adds `pypdfium2`. `[gui]` adds
FastAPI + Uvicorn for the local web interface. Faces and QR codes use the base
OpenCV install; the YuNet face model is a one-time ~232 KB download.

## Quick start

```powershell
# See what would be detected (writes nothing)
uv run bkr preview screenshot.png --profile screenshot-default

# Redact; output is screenshot.redacted.png
uv run bkr redact screenshot.png

# Choose a profile and an explicit output
uv run bkr redact scan.pdf --profile documents-strict --dpi 300 -o scan.clean.pdf

# Machine-readable result for an agent
uv run bkr redact shot.png -o clean.png --profile browser-agent --json

# Camera photo with license plates (place model at ~/.blinker-redact/models/license_plate_yolov8n.onnx)
uv run bkr redact photo.jpg --profile photo-standard -o photo.clean.jpg

# Document with signatures (downloads ~26 MB model)
uv run bkr models download --signature
uv run bkr redact contract.pdf --profile documents-strict -o contract.clean.pdf

# Package scan with barcodes (install barcodes extra)
uv sync --extra barcodes
uv run bkr redact package.jpg --enable barcode
```

Every CLI command has help:

```text
bkr redact      detect and write redacted images or PDFs
bkr preview     detect without writing files
bkr entities    list the 27-entity catalog
bkr profiles    list or inspect profiles
bkr usage       show compute and token totals
bkr models      download or list model weights
bkr benchmark   measure per-stage CPU latency
bkr version     print the version
```

## Web GUI

For non-coders, launch the local web interface:

```powershell
uv sync --extra gui
uv run blinker-gui
```

Startup prints the address, default `http://localhost:8080`. The server binds to
`127.0.0.1` only and makes no network calls. If the browser tab is closed,
reopen the same address while the command keeps running.

- **Profiles** — browse built-in profiles, or copy one into a custom profile.
  Toggle each entity, set its confidence threshold (recommended value shown),
  choose fill/blur/pixelate, and read the plain-language explanation and
  synthetic example. Custom profiles can be edited or deleted later. They are
  saved to `~/.blinker-redact/profiles/`.
- **Single file** — drag and drop an image or PDF, pick a profile, redact it,
  inspect detections and verification status, then download the result.
- **Batch** — point at input/output folders and choose only the filters you
  need. File-name globs, regex, modification dates, and a file-count limit are
  optional addable filters, each with its own explanation and example.
  **Recursive subfolder processing is an opt-in toggle (off by default)**;
  enabling it reveals a maximum-depth field and preserves the folder structure
  in the output.
- **Documentation** — search and read the same Markdown reference that lives in
  `docs/`, with in-app links and a per-page table of contents.
- **Theme** — light and dark modes, remembered by the browser.

Options: `--host`, `--port`/`-p`, `--browser`/`--no-browser`, `--reload`.

### Screenshots

| Profiles | Single file |
|:---:|:---:|
| ![Profiles page](docs/images/gui-profiles.png) | ![Single file page](docs/images/gui-single-file.png) |

| Batch filters | Filter explanations |
|:---:|:---:|
| ![Batch filters](docs/images/gui-batch-filters.png) | ![Filter example popup](docs/images/gui-filter-example.png) |

![Documentation in dark mode](docs/images/gui-documentation-dark.png)

## Profiles

| Profile | Best for | Verification |
|---|---|---|
| `screenshot-default` | browser and app screenshots | regions |
| `browser-agent` | agent screenshots without card numbers | regions |
| `documents-strict` | IDs, passports, scans, forms | full |
| `photo-standard` | camera photos | regions |
| `financial` | statements, invoices, payment screens | full |
| `faces-only` | fastest path, faces only | regions |
| `base` | shared defaults for custom profiles | full |

Override entities per task:

```powershell
uv run bkr redact shot.png --profile screenshot-default --enable ssn,iban --disable phone
uv run bkr redact photo.jpg --threshold face=0.85
```

Profiles are YAML. Add a custom entity without code:

```yaml
version: 1
name: my-org
extends: browser-agent
entities:
  employee_id:
    enabled: true
    detector: ocr_regex
    pattern: "ACME-\\d{6}"
```

Full schema, merge rules, and examples: [Profiles](docs/profiles.md) and
[Configuration](docs/configuration.md).

## How it works

1. Normalize the image (EXIF orientation, RGB) and keep a BGR working copy.
2. Run OCR once when any text entity is enabled; cache spans with boxes.
3. Run enabled detectors: regex PII, faces, QR, MRZ, **person names/addresses
   (GLiNER)**, **signatures (YOLOS-tiny)**, **license plates (YOLOv8)**,
   **barcodes (zxing-cpp)**.
4. Apply opaque fill with a small margin (blur/pixelate are opt-in).
5. Re-read the written output and flag surviving PII as `leak_detected`.
6. Write a manifest with normalized boxes, hashes, timings, and no raw text
   unless `--capture-text` is passed.
7. Record a usage-ledger row with compute time and zero tokens for local work.

PDFs are rasterized per page and rebuilt as image-only PDFs, never patched in
place. That removes the text layer, annotations, forms, attachments, and
metadata. See [PDF](docs/pdf.md).

## Python API

```python
from blinker_redact.config import finalize_profile, load_profile
from blinker_redact.engine import RedactionEngine

profile = finalize_profile(load_profile("screenshot-default"))
engine = RedactionEngine(profile)
engine.warmup()

result = engine.redact("shot.png", "shot.redacted.png")
print(result.status.value)               # verified | completed | leak_detected
print(result.verification.status)        # verified | partial | skipped | ...
print(result.manifest_path)
```

Reuse the engine across tasks. Cold startup is about 5 seconds; a warm 1080p
redaction is about 1 second. For batches and agents, use one long-running
process rather than spawning `bkr` per file. See
[Integration](docs/integration.md).

## Performance

Measured on a Ryzen 5 5600H, Windows 11, CPU-only, warm process, 1920×1080
screenshot with `screenshot-default` and region verification:

| Workload | Result |
|---|---|
| Full pipeline (`screenshot-default`) | **~1.0 s p50 / ~1.6 s p95** |
| OCR alone | ~0.5–0.6 s |
| A4 PDF at 200 DPI, `documents-strict`, full verify | ~2.0–2.2 s per page warm |
| Signature detection (YOLOS-tiny) | ~55 ms p50 / ~85 ms p95 |
| License plate detection (YOLOv8n) | ~35 ms p50 / ~55 ms p95 |
| Barcode detection (zxing-cpp) | ~20 ms p50 / ~60 ms p95 |
| Cold CLI start | ~4.6–5.0 s |

Choose region verification for speed or full verification when a detector miss
matters. See [Performance](docs/performance.md) for stage breakdowns and tuning.

## Safety and limits

- Redaction is **best effort**, not a legal anonymization guarantee.
- Default fill is the only recommended action. Blur and pixelate can be
  partially reversed.
- Region verification proves fills, not detector recall. Documents use full
  verification by default.
- OCR can miss small, rotated, handwritten, or stylized text.
- `verified` means the configured checks passed. On profiles with an
  unimplemented enabled detector, the result is `completed`/`partial`.
- Manifests contain paths and boxes; `--capture-text` makes them as sensitive as
  the source. Do not share them casually.
- Keep originals in a controlled location; Blinker never deletes inputs.

Read the full [Security model](docs/security.md) before processing real personal
data.

## Documentation

Start at the [documentation index](docs/README.md).

- [Getting started](docs/getting-started.md)
- [CLI reference](docs/cli-reference.md)
- [Profiles](docs/profiles.md)
- [Entities and current limitations](docs/entities.md)
- [Configuration](docs/configuration.md)
- [Output, manifests, and verification](docs/output-and-verification.md)
- [PDF](docs/pdf.md)
- [Workflows and recipes](docs/workflows.md)
- [Integration and agents](docs/integration.md)
- [Performance](docs/performance.md)
- [Security model](docs/security.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Development](docs/development.md)
- [Architecture decisions](docs/adr/README.md)

## Contributing

Synthetic PII fixtures only. Use `uv run ...` for every command, keep heavy
dependencies behind optional extras, and add a regression test for every
pipeline change. See [Development](docs/development.md) and
[CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. See [LICENSE](LICENSE).
