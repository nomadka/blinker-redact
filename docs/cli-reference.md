# CLI reference

The package installs two equivalent entry points:

```text
blinker-redact
bkr
```

All examples below use `bkr`. Run inside the project with `uv run bkr ...`, or
use the installed console script directly.

Global behavior:

- `bkr` with no arguments prints help.
- `bkr --help` lists commands.
- Command help is available with `bkr <command> --help`.
- Errors are printed to **stderr** and exit with code **1**.
- A completed task exits **0**, even when `status` is `leak_detected`. Check the
  status field or manifest in automated pipelines.
- `--json` commands print a single JSON document to stdout and suppress progress
  messages. Diagnostics and errors still go to stderr.
- Input arguments must be existing files. Directories are rejected; expand them
  in your shell instead.

## Commands at a glance

| Command | Purpose |
|---|---|
| `redact` | detect and write redacted images or PDFs |
| `preview` | detect without writing files or ledger rows |
| `entities` | list the entity catalog |
| `profiles` | list profiles or print one profile definition |
| `usage` | show token and compute totals from the local ledger |
| `models download` | download the YuNet face model |
| `models list` | list local model files |
| `benchmark` | measure per-stage CPU latency |
| `version` | print the package version |

---

## `bkr redact`

```text
bkr redact [OPTIONS] INPUTS...
```

Redacts one or more images or PDFs. Input type is chosen by file extension per
file, so you can mix images and PDFs in one invocation.

### Arguments

| Argument | Meaning |
|---|---|
| `INPUTS...` | One or more existing files. Images: `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tif`, `.tiff`. PDFs: `.pdf`. |

### Options

| Option | Default | Meaning |
|---|---|---|
| `-o, --output PATH` | none | Output file, or output directory. See naming rules below. |
| `-p, --profile NAME_OR_PATH` | `screenshot-default` | Built-in profile name, user profile name, or path to a YAML profile. |
| `--enable LIST` | none | Comma-separated entity names to enable in this task. |
| `--disable LIST` | none | Comma-separated entity names to disable in this task. |
| `-t, --threshold NAME=VALUE` | none | Per-entity threshold; repeat the option for several entities. |
| `--verify / --no-verify` | verify | Override the profile's verification switch. |
| `--manifest / --no-manifest` | manifest | Override the profile's manifest switch. |
| `--capture-text` | off | Store matched text in the manifest and leak records. Sensitive. |
| `--dpi INTEGER` | `200` | Rasterization DPI for PDF inputs; range 36–600. Ignored for images. |
| `--json` | off | Print an array of task results as JSON. |
| `--help` | — | Show command help. |

Overrides are applied after profile loading. The resulting profile is validated;
unknown entity names or out-of-range thresholds are errors.

`--threshold` only affects detectors that use a confidence threshold. Today that
is face detection (and the planned GLiNER/plate/signature detectors). QR and MRZ
detections ignore it; regex detections carry OCR confidence but are not filtered
by the threshold.

### Output naming rules

Given an input file:

| Situation | Output |
|---|---|
| No `--output` | `<stem>.redacted<suffix>` next to each input. |
| One input, `-o file.ext` | exactly `file.ext`. |
| One input, `-o existing-dir` | `existing-dir/<stem>.redacted<suffix>`. |
| One input, `-o path-without-suffix` | treated as a directory, created if needed. |
| Several inputs, `-o dir` | each input becomes `dir/<stem>.redacted<suffix>`. |
| Several inputs, no `--output` | each output is written next to its input. |

Examples:

```powershell
uv run bkr redact shot.png
# shot.redacted.png

uv run bkr redact shot.png -o clean.png
# clean.png

uv run bkr redact shot.png -o redacted\
# redacted\shot.redacted.png

uv run bkr redact a.png b.pdf -o output\
# output\a.redacted.png, output\b.redacted.pdf
```

Output image format is selected by the output suffix. If `-o` has no suffix, the
input suffix is reused. Supported output suffixes are the same as input image
suffixes; `.jpeg` is normalized to `.jpg`. PDF output must end in `.pdf`.

Output cannot be the same path as the input; use `--no-manifest` if you do not
want the sidecar file, but do not overwrite the original.

### Examples

```powershell
# Browser screenshot with the default profile
uv run bkr redact shot.png --profile screenshot-default

# Token-aware browser-agent profile
uv run bkr redact shot.png --profile browser-agent --json

# ID card or passport scan
uv run bkr redact id-front.jpg --profile documents-strict --capture-text

# Multi-page PDF at higher DPI
uv run bkr redact scan.pdf --profile documents-strict --dpi 300 -o scan.clean.pdf

# One-off entity overrides
uv run bkr redact statement.png --profile financial --enable bank_account
uv run bkr redact photo.jpg --profile photo-standard --disable phone
uv run bkr redact shot.png --profile faces-only --threshold face=0.85

# Fast path when the output is trusted and no verification is needed
uv run bkr redact shot.png --no-verify --no-manifest
```

### JSON result

`--json` prints one array, even for a single input. Each item is a `TaskResult`:

```json
[
  {
    "task_id": "tsk_20261121T205052_60bf64a3",
    "status": "verified",
    "profile": "screenshot-default",
    "input_path": "C:\\shots\\shot.png",
    "output_path": "C:\\shots\\shot.redacted.png",
    "manifest_path": "C:\\shots\\shot.redacted.png.manifest.json",
    "width": 1920,
    "height": 1080,
    "pages": 1,
    "detections": [
      {
        "entity": "email",
        "box": { "x": 0.17, "y": 0.10, "w": 0.31, "h": 0.09 },
        "confidence": 0.998,
        "source": "ocr_regex:email",
        "action": "fill",
        "text": null,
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
]
```

Field notes:

- `box` is normalized to 0–1 relative to the page/image. `x + w <= 1`,
  `y + h <= 1`.
- `text` is `null` unless `--capture-text` is set.
- `source` names the detector and, for regex, the pattern:
  `ocr_regex:<pattern>`, `yunet`, `haar`, `opencv_qr_aruco`, `opencv_qr`, `mrz`.
- PDF detections carry `meta.page` (1-based). MRZ detections carry
  `meta.mrz_format`, `meta.mrz_fields`, `meta.document_number`,
  `meta.birth_date`, `meta.expiry_date`, `meta.nationality`, and `meta.sex`.
- `verification.status` can be `verified`, `leak_detected`, `skipped`, or
  `partial`. `partial` means verification passed for what could be checked, but
  at least one enabled detector is not implemented.
- `usage` is zero-token today because all detection is local. Compute time is
  always recorded.
- Stage keys are omitted when a stage does not run. `total_ms` includes load,
  detect, redact, save, verify, and manifest writing.

### Status values

| `status` | Meaning |
|---|---|
| `verified` | verification ran, checked at least one entity, and found no leaks |
| `completed` | processed successfully, but verification was partial or skipped |
| `leak_detected` | verification found surviving PII; inspect immediately |
| `failed` | reserved for a future in-process failure result; CLI errors exit 1 |

A task with `leak_detected` is still written: the artifact is useful for
diagnosis, but it must not be treated as safe. See
[Output and verification](output-and-verification.md).

### Manifest

Unless disabled, a manifest is written to `<output>.manifest.json`. It includes
the input/output SHA-256 hashes, the full resolved profile, normalized
detections, verification details, usage, and timings. Raw matched text is
omitted unless `--capture-text` is used. See
[Output and verification](output-and-verification.md) for the full schema.

---

## `bkr preview`

```text
bkr preview [OPTIONS] INPUTS...
```

Runs detection on images (not PDFs) and returns the detections without writing
an output, manifest, or usage-ledger row. Use it to tune profiles safely.

### Options

| Option | Default | Meaning |
|---|---|---|
| `-p, --profile NAME_OR_PATH` | `screenshot-default` | Profile to use. |
| `--enable LIST` | none | Entities to enable. |
| `--disable LIST` | none | Entities to disable. |
| `-t, --threshold NAME=VALUE` | none | Per-entity threshold override. |
| `--show-text` | off | Include matched text in the JSON/table. Sensitive. |
| `--json / --table` | `--json` | Output format. |
| `--help` | — | Show help. |

`preview` does not run verification: the result reports
`verification.enabled: false` and `verification.status: "skipped"`. This is a
detection-only view.

### Examples

```powershell
uv run bkr preview shot.png
uv run bkr preview shot.png --profile documents-strict --table
uv run bkr preview shot.png --enable ssn,iban --show-text
```

JSON is an array of `TaskResult` objects with `output_path: null`,
`manifest_path: null`, and no verification. Table output has one table per
input with entity, confidence, and normalized box.

PDFs are rejected by `preview`; use `redact --json` with an output path to inspect
PDF detections, or inspect the manifest.

---

## `bkr entities`

```text
bkr entities
```

Prints the 27-entry entity catalog with category, detector, whether it is on in
the `base` profile, and a description. See [Entities](entities.md) for the same
information plus detection details and limitations.

---

## `bkr profiles`

```text
bkr profiles [--show NAME] [--json]
```

| Option | Meaning |
|---|---|
| `--show NAME` | Print the fully merged profile model as JSON. |
| `--json` | With no `--show`: print the list of profile names as JSON. With `--show`: print the profile as JSON. |

Examples:

```powershell
uv run bkr profiles
uv run bkr profiles --show documents-strict
uv run bkr profiles --show documents-strict --json
uv run bkr profiles --json
```

`--show` prints the merged result, including inherited base entities. It does
not print comments or the original YAML layout.

---

## `bkr usage`

```text
bkr usage [--limit N] [--json]
```

Shows totals and recent task rows from the local SQLite ledger.

| Option | Default | Meaning |
|---|---|---|
| `-n, --limit INTEGER` | `20` | Number of recent tasks to show; 1–500. |
| `--json` | off | Machine-readable totals and rows. |

The ledger currently records zero tokens and zero cost for local detection.
`compute_ms` is the measured pipeline time. See
[Output and verification](output-and-verification.md#usage-ledger) for the
schema.

---

## `bkr models`

### `bkr models download`

```text
bkr models download [--force]
```

Downloads the YuNet face detector to the model directory and prints its SHA-256.
`--force` re-downloads even when the file exists. Only face detection needs a
separate model today; OCR models come from the `[ocr]` Python extra.

### `bkr models list`

```text
bkr models list
```

Lists files in the resolved model directory with sizes. If the directory does
not exist, prints its expected location. It does not validate file contents.

---

## `bkr benchmark`

```text
bkr benchmark [OPTIONS]
```

Runs the full pipeline repeatedly on a synthetic 1920x1080 screenshot (or a
supplied image) after warming models, then reports p50 and p95 per stage.

| Option | Default | Meaning |
|---|---|---|
| `-n, --iterations INTEGER` | `3` | Iterations; 1–50. |
| `-p, --profile NAME` | `screenshot-default` | Profile to benchmark. |
| `--image PATH` | synthetic | Use a real image instead of the generated one. |
| `--json` | off | Print the raw result. |

The synthetic image contains a face, a QR code, email, phone, card, IP, MAC,
JWT, and API key, so the profile's enabled entities have something to find.
Benchmark outputs are written to a temporary directory and removed.

```powershell
uv run bkr benchmark -n 5
uv run bkr benchmark -n 5 --profile documents-strict --json
uv run bkr benchmark -n 10 --image .\manual_test\shot.png
```

See [Performance](performance.md) for recorded results and interpretation.

---

## `bkr version`

```text
bkr version
```

Prints `blinker-redact <version>`.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Command completed; inspect task status for leaks |
| 1 | Configuration, input, detector, or I/O error |

Typer also returns 2 for malformed command-line usage (for example, a missing
required argument).

## Environment variables

| Variable | Effect |
|---|---|
| `BLINKER_REDACT_HOME` | Base directory for models, profiles, and the ledger. |
| `BLINKER_REDACT_MODEL_DIR` | Model directory; overrides the home-derived path. |
| `BLINKER_REDACT_PROFILE_DIR` | User profile directory; overrides the home-derived path. |
| `BLINKER_REDACT_DB` | SQLite ledger path. |
| `BLINKER_REDACT_OCR_BACKEND` | `auto` (default), `rapidocr`, or `windows`. |
| `BLINKER_REDACT_OCR_LANG` | Language tag for the Windows OCR backend; default `en`. |

Environment variables are resolved at call time; a long-running process can
change them only before models and paths are first used. Prefer setting them
once at process start.
