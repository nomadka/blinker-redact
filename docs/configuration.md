# Configuration

All configuration lives in YAML profile files. This page is the complete field
reference, including defaults and validation ranges, followed by environment
variables and precedence rules.

## Where profiles live

| Location | Purpose |
|---|---|
| `src/blinker_redact/configs/profiles/` | built-in profiles shipped with the package |
| `~/.blinker-redact/profiles/` | user profiles (`BLINKER_REDACT_PROFILE_DIR` overrides) |
| current working directory | ad-hoc profiles by filename |
| any explicit path | `--profile .\path\to\profile.yaml` |

Profiles can extend any profile that is resolvable from the child's directory,
the user directory, the package, or the current directory.

## Complete example

```yaml
version: 1
name: support-console
extends: screenshot-default
description: Support console screenshots with company IDs in blue

verification:
  enabled: true
  mode: regions
  reocr: true
  qr_recheck: true
  face_recheck: true

output:
  jpeg_quality: 95
  webp_quality: 95
  strip_metadata: true
  manifest: true

redaction:
  action: fill
  margin_px: 3
  color: [0, 0, 0]
  blur_radius: 18
  pixelate_blocks: 12

entities:
  employee_id:
    enabled: true
    detector: ocr_regex
    pattern: "ACME-\\d{6}"
    threshold: 0.5
    action: fill
    description: ACME employee IDs
  face:
    enabled: true
    action: blur
```

## Top-level fields

| Field | Type | Default | Notes |
|---|---|---|---|
| `version` | integer | `1` | Informational; keep at `1`. |
| `name` | string | file stem | Printed in results and manifests. |
| `extends` | string | none | Parent profile name or resolvable path. |
| `description` | string | `""` | Shown by `bkr profiles`. |
| `entities` | map | `{}` | See entity fields below. |
| `verification` | map | see below | Output verification behavior. |
| `output` | map | see below | Encoding and manifest behavior. |
| `redaction` | map | see below | Default action and geometry. |

Unknown top-level keys are rejected.

## `verification`

| Field | Type | Default | Meaning |
|---|---|---|---|
| `enabled` | bool | `true` | Run verification after writing. `--verify/--no-verify` overrides per task. |
| `mode` | `full` or `regions` | `full` | `full` re-reads the whole image; `regions` re-reads redacted boxes. |
| `reocr` | bool | `true` | Re-OCR text regions (regions mode) or the whole image (full mode). |
| `qr_recheck` | bool | `true` | Re-scan redacted QR regions (regions) or the whole image (full). |
| `face_recheck` | bool | `true` | Re-run face detection on redacted face regions (regions) or the whole image (full). |

Mode guidance:

- Use `full` for documents, IDs, financial records, and anything where a
  detector miss is unacceptable. It doubles OCR cost.
- Use `regions` for screenshots and photos where speed matters. It verifies that
  known boxes were actually covered; it cannot catch PII the detector never
  found.
- Setting `enabled: false` or using `--no-verify` makes verification `skipped`.
  The task status is then `completed`, never `verified`.

Details and leak handling: [Output and verification](output-and-verification.md).

## `output`

| Field | Type | Default | Range | Meaning |
|---|---|---|---|---|
| `jpeg_quality` | int | `95` | 1–100 | JPEG quality for `.jpg` output and PDF page images. |
| `webp_quality` | int | `95` | 1–100 | WebP quality for `.webp` output. |
| `strip_metadata` | bool | `true` | — | Metadata stripping flag. In 0.1.0 every image is re-encoded as a fresh image, so metadata is always stripped; the flag is retained for forward compatibility. |
| `manifest` | bool | `true` | — | Write `<output>.manifest.json`. `--manifest/--no-manifest` overrides per task. |

`jpeg_quality` is also used when rebuilding PDF pages, regardless of the input
PDF's original compression.

## `redaction`

| Field | Type | Default | Range | Meaning |
|---|---|---|---|---|
| `action` | `fill`, `blur`, `pixelate` | `fill` | — | Default action for entities that do not set their own. |
| `margin_px` | int | `3` | 0–64 | Pixels added on every side of each detection box. |
| `color` | `[R, G, B]` | `[0, 0, 0]` | 0–255 each | Fill color. |
| `blur_radius` | int | `18` | 1–200 | Gaussian blur radius. |
| `pixelate_blocks` | int | `12` | 2–200 | Approximate number of blocks across the region. |

There is one global color and margin per profile. A per-entity `action` can
select fill/blur/pixelate, but not a per-entity color or margin.

### Redaction actions

- **`fill`** (default) draws an opaque rectangle. It is the only action that
  reliably removes text pixels. Verification re-reads the region or page and
  flags surviving matches.
- **`blur`** applies a Gaussian blur. Blur can leave legible structure,
  especially on large text; it is not guaranteed irreversible. Verification may
  still flag it as a leak, which is correct behavior.
- **`pixelate`** downsamples and upsamples the region. Like blur, it is not a
  security boundary for large text or known fonts.

For real personal data, keep `fill`. Use blur/pixelate only for aesthetics when
the content is not highly sensitive.

## `entities`

Entity names are free-form but built-in profiles rely on the catalog names. To
add a new entity, add a map entry with at least `detector` and `pattern`.

| Field | Type | Default | Notes |
|---|---|---|---|
| `enabled` | bool | `false` | Whether the entity participates in this task. |
| `detector` | string | required | `face`, `qr`, `mrz`, `ocr_regex`, `gliner`, `plate`, `signature`, or `barcode`. |
| `action` | `fill`/`blur`/`pixelate` | profile action | Optional per-entity override. |
| `threshold` | float | `0.5` | 0.0–1.0. Used by face, GLiNER, plate, and signature detectors; regex/QR/MRZ ignore it. |
| `pattern` | string | none | A built-in pattern name or a raw regex, for `ocr_regex`. |
| `patterns` | list of strings | `[]` | Several patterns for one entity. Replaces an inherited list, does not append. |
| `labels` | list of strings | `[]` | Semantic labels for GLiNER entities. |
| `description` | string | `""` | Human documentation; shown in the catalog for base entities. |
| `options` | map | `{}` | Detector-specific options. Currently: `batch_size`, `min_chars` for `gliner`; `deny_labels` for `gliner`. |

Built-in regex names usable in `pattern`:

```text
email, phone, credit_card, ssn, iban, bank_account, ip_address,
mac_address, jwt, api_key, crypto_wallet, url_secret, date_of_birth,
passport_mrz, driver_license, national_id, employee_id, vin, username
```

If a configured entity has no `pattern`/`patterns` and its name matches a
built-in regex name, that pattern is used automatically.

Validators are attached to built-in names only. A raw regex has no checksum or
range validation beyond the expression itself.

## Merge and precedence

From highest priority to lowest:

1. CLI flags: `--enable`, `--disable`, `--threshold`, `--verify`,
   `--manifest`.
2. Child profile fields.
3. Parent profile fields (via `extends`).
4. Pydantic defaults.

Rules:

- Child maps deep-merge with parent maps.
- Child scalars and lists replace parent values.
- Entity maps merge per entity name.
- Entity `action` defaults to the profile `redaction.action` after merging.
- `--enable`/`--disable` only toggle existing entities; they do not add new
  ones.
- `--threshold` only changes the value; it does not enable the entity.

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `BLINKER_REDACT_HOME` | `~/.blinker-redact` | Base for models, profiles, and ledger. |
| `BLINKER_REDACT_MODEL_DIR` | `<home>/models` | Model files. |
| `BLINKER_REDACT_PROFILE_DIR` | `<home>/profiles` | User profiles. |
| `BLINKER_REDACT_DB` | `<home>/usage.sqlite3` | SQLite usage ledger. |
| `BLINKER_REDACT_OCR_BACKEND` | `auto` | `auto`, `rapidocr`, or `windows`. |
| `BLINKER_REDACT_OCR_LANG` | `en` | Windows OCR language tag. |

`auto` selects RapidOCR when installed, otherwise Windows OCR on Windows.
`windows` is fast but lower recall and is rejected for documents by policy.
See [ADR-004](adr/ADR-004-ocr-backends.md).

Environment variables are read when the corresponding component first loads.
Set them at process start. In a long-running process, changing them after the
OCR engine has been created has no effect.

## Validation errors

Profiles are validated strictly. Common errors:

| Error | Cause |
|---|---|
| `Invalid profile ...: ... extra_forbidden` | Unknown field, usually a typo. |
| `Unknown profile 'x'` | Name/path not found; the error lists known profiles. |
| `Profile extends cycle` | Two profiles extend each other. |
| `Cannot enable unknown entity 'x'` | CLI override named an entity absent from the profile. |
| `Threshold must be NAME=VALUE` | Malformed `--threshold`. |
| `Threshold for 'x' must be between 0 and 1` | Out-of-range value. |
| `DPI must be between 36 and 600` | Invalid PDF DPI. |

## Recommended configurations

### Maximum safety for documents

```yaml
verification:
  mode: full
  reocr: true
  qr_recheck: true
  face_recheck: true
redaction:
  action: fill
  margin_px: 4
output:
  manifest: true
entities:
  person_name:
    options:
      deny_labels: ["science", "engineering", "technology", "computer", "university",
        "college", "institute", "academy", "school", "bachelor", "master", "doctor",
        "phd", "degree", "diploma", "grade", "gpa", "cgpa", "percentage", "marks",
        "score", "cumulative", "faculty", "department", "dean", "registrar", "professor",
        "prof", "dr", "mr", "ms", "mrs", "lecturer", "faculty"]
```

### Fast agent screenshots

```yaml
verification:
  mode: regions
  reocr: true
redaction:
  action: fill
  margin_px: 3
output:
  jpeg_quality: 85
  manifest: false
```

### Debugging detections

```yaml
verification:
  enabled: false
output:
  manifest: true
```

Then use `bkr preview --show-text` and inspect the manifest boxes. Do not ship
debug outputs that contain text fields in their manifests.
