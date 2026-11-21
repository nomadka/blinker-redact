# Profiles

A **profile** is a YAML file that decides three things:

1. **Which entities are enabled** and how each is detected.
2. **How redaction is applied** (fill, blur, or pixelate; color; margin).
3. **How verification and output behave** (mode, manifest, image quality).

Profiles can extend other profiles. CLI flags can override entity enablement and
thresholds per task, but structural changes (new entities, actions, colors,
verification modes) belong in a profile file.

## Resolution order

When you pass `--profile NAME_OR_PATH`, Blinker resolves it in this order:

1. A path that exists as given (absolute or relative to the current directory).
2. `<BLINKER_REDACT_PROFILE_DIR>/NAME.yaml` then `.yml`
   (default `~/.blinker-redact/profiles`).
3. Built-in profiles shipped inside the package.
4. `NAME.yaml` / `NAME.yml` in the current working directory.

If `NAME` already ends in `.yaml` or `.yml`, that exact filename is tried in the
same directories. A missing profile lists the available names.

An `extends: NAME` reference is resolved next to the extending file first, then
in the user, package, and current directories. Extends cycles are rejected with
an explicit error.

## Merge rules

- `extends` loads the parent recursively and deep-merges the child on top.
- Maps are merged key by key; scalars and lists are replaced.
- `entities` merge per entity name, so a child can change one field of one
  entity without repeating it.
- `extends` itself is dropped from the merged document.
- Unknown fields are rejected (`extra="forbid"`) at every level. A typo such as
  `verifcation:` fails loudly instead of being ignored.
- Entity `action` defaults to the profile-level `redaction.action` after merge.
- `version` is currently informational and must be `1` if present.

## Built-in profiles

There are seven YAML files in the package. `base` holds shared defaults and is
not intended as a task profile; the other six are ready to use.

| Profile | Purpose | Verification | Implemented coverage |
|---|---|---|---|
| `screenshot-default` | Browser/app screenshots | regions | faces, QR, contact, payment, tokens, network IDs |
| `browser-agent` | Screenshots for browser agents | regions | same as screenshot-default without card numbers |
| `documents-strict` | IDs, passports, scans, forms | full | all text entities, MRZ, faces, QR; names/addresses/signature pending |
| `photo-standard` | Camera photos | regions | faces, QR, contact; plates pending |
| `financial` | Statements, invoices, payment screens | full | contact, cards, bank, crypto, QR; names/addresses pending |
| `faces-only` | Maximum speed, no OCR | regions, face only | faces |
| `base` | Shared defaults for custom profiles | full | eight common entities |

### `screenshot-default`

```yaml
verification:
  mode: regions
entities:
  face, qr_code, email, phone, credit_card,
  jwt, api_key, url_secret, ip_address, mac_address
```

The everyday browser-screenshot profile. Fast region verification re-reads only
the redacted boxes, so it verifies fills but cannot catch entities the first
pass never detected. Card numbers are enabled here. Use `browser-agent` if card
numbers create too many false positives on e-commerce pages.

```powershell
uv run bkr redact shot.png --profile screenshot-default
```

### `browser-agent`

```yaml
extends: screenshot-default
verification:
  mode: regions
entities:
  face, qr_code, email, phone,
  jwt, api_key, url_secret, ip_address, mac_address
  credit_card: disabled
```

Tuned for an agent taking a screenshot of a page it just acted on. It keeps
credentials, PII contact data, faces, and QR codes, but drops card-number
detection because product pages and prices produce noisy numeric matches.

```powershell
uv run bkr redact page.png --profile browser-agent --json
```

### `documents-strict`

```yaml
verification:
  mode: full
entities enabled:
  face, qr_code, email, phone, credit_card, ssn, iban,
  ip_address, jwt, api_key, crypto_wallet, url_secret,
  person_name, address, date_of_birth, passport (MRZ),
  driver_license, national_id, vin, signature
entities disabled:
  bank_account, mac_address, license_plate, barcode, username,
  employee_id, medical_record
```

The strongest built-in profile: whole-output verification, MRZ parsing for
passports and ID cards, and all government/financial text formats. Use it for
scanned IDs, passports, insurance forms, and document photos.

**Important limitation in 0.1.0:** `person_name`, `address`, and `signature` are
enabled, but their detectors are not implemented yet. The engine emits a warning
and downgrades successful verification from `verified` to `partial`, which maps
to task status `completed`. Do not treat a `documents-strict` output as covering
printed names or handwritten signatures yet. See [Entities](entities.md#identity-entities).

```powershell
uv run bkr redact passport.jpg --profile documents-strict --capture-text
uv run bkr redact scan.pdf --profile documents-strict --dpi 300 -o scan.clean.pdf
```

### `photo-standard`

```yaml
verification:
  mode: regions
entities enabled:
  face, qr_code, license_plate, email, phone
entities disabled:
  credit_card, jwt, api_key, url_secret, ip_address, mac_address
```

For camera photos rather than screenshots. It avoids credential and payment
patterns that rarely appear in photos. **License plates are enabled but not yet
implemented**, so this profile also reports `partial`/`completed` rather than
`verified`.

```powershell
uv run bkr redact photo.jpg --profile photo-standard -o photo.clean.jpg
```

### `financial`

```yaml
verification:
  mode: full
entities enabled:
  qr_code, email, phone, credit_card, ssn, iban, bank_account,
  crypto_wallet, url_secret, person_name, address
entities disabled:
  face, api_key, jwt
```

For statements, invoices, receipts, and payment screenshots. It keeps the
high-risk financial identifiers and whole-page verification. `bank_account` is
intentionally broad and has a high false-positive rate; pair it with
`--disable bank_account` if account-like numbers are common in the document.
**`person_name` and `address` use the unimplemented GLiNER detector**, so this
profile is `partial`/`completed` in 0.1.0.

```powershell
uv run bkr redact statement.pdf --profile financial --dpi 300
```

### `faces-only`

```yaml
verification:
  mode: regions
  reocr: false
  qr_recheck: false
  face_recheck: true
entities:
  face
```

The fastest profile: no OCR and no text detection. Verification re-scans only
the redacted face crops. Useful when an agent only needs to hide people in a
screenshot or photo and latency matters.

```powershell
uv run bkr redact shot.png --profile faces-only
```

### `base`

Shared defaults used by all other profiles. It enables eight entities:

```text
face, qr_code, email, phone, credit_card, jwt, api_key, url_secret
```

It defines every known entity, disabled unless a child enables it, plus the
default redaction, output, and verification settings. Extend `base` for a
from-scratch custom profile:

```yaml
version: 1
name: my-profile
extends: base
description: Internal support screenshots
entities:
  phone:
    enabled: true
  ssn:
    enabled: true
  employee_id:
    enabled: true
    pattern: "ACME-\\d{6}"
```

## Entity coverage matrix

`on` means the profile enables the entity. `pending` means enabled but its
detector is not implemented in 0.1.0.

| Entity | base | screenshot | browser-agent | documents | photo | financial | faces-only |
|---|---|---|---|---|---|---|---|
| face | on | on | on | on | on | off | on |
| qr_code | on | on | on | on | on | on | off |
| barcode | off | off | off | off | off | off | off |
| email | on | on | on | on | on | on | off |
| phone | on | on | on | on | on | on | off |
| credit_card | on | on | on | on | off | on | off |
| ssn | off | off | off | on | off | on | off |
| iban | off | off | off | on | off | on | off |
| bank_account | off | off | off | off | off | on | off |
| ip_address | off | on | on | on | off | off | off |
| mac_address | off | on | on | off | off | off | off |
| jwt | on | on | on | on | off | off | off |
| api_key | on | on | on | on | off | off | off |
| crypto_wallet | off | off | off | on | off | on | off |
| url_secret | on | on | on | on | off | on | off |
| username | off | off | off | off | off | off | off |
| person_name | off | off | off | pending | off | pending | off |
| address | off | off | off | pending | off | pending | off |
| date_of_birth | off | off | off | on | off | off | off |
| passport | off | off | off | on (MRZ) | off | off | off |
| driver_license | off | off | off | on | off | off | off |
| national_id | off | off | off | on | off | off | off |
| employee_id | off | off | off | off | off | off | off |
| license_plate | off | off | off | off | pending | off | off |
| signature | off | off | off | pending | off | off | off |
| vin | off | off | off | on | off | off | off |
| medical_record | off | off | off | off | off | off | off |

## Per-task overrides

CLI overrides are applied to the merged profile and validated.

```powershell
# Enable entities that exist in the profile catalog
uv run bkr redact shot.png --enable ssn,iban

# Disable noisy entities
uv run bkr redact shot.png --disable phone,email

# Combination
uv run bkr redact scan.png --profile documents-strict --disable vin --enable mac_address

# Threshold overrides (repeatable)
uv run bkr redact photo.jpg --threshold face=0.85 --threshold license_plate=0.6
```

Rules and limits:

- Names must already exist in the merged profile, including disabled ones from
  `base`. You cannot invent a new entity on the command line.
- `--enable` and `--disable` operate on comma-separated lists, whitespace is
  trimmed, empty items are ignored.
- `--threshold` takes `NAME=FLOAT`, 0.0–1.0. Unknown names and invalid numbers
  are errors.
- Thresholds only matter for threshold-based detectors (face today; GLiNER,
  plate, and signature when implemented). Regex, QR, and MRZ ignore them.
- CLI overrides do not persist; repeat them or put them in a profile.

To add a **new** entity, create a custom profile. To change redaction style,
color, margin, verification, or output quality, create a custom profile.

## Writing a custom profile

### Location

Save files under the user profile directory to make them available by name:

```text
%USERPROFILE%\.blinker-redact\profiles\support-desk.yaml
~/.blinker-redact/profiles/support-desk.yaml
```

Then:

```powershell
uv run bkr profiles
uv run bkr redact shot.png --profile support-desk
```

You can also pass an explicit path anywhere:

```powershell
uv run bkr redact shot.png --profile .\profiles\support-desk.yaml
```

### Example: add a company ID and use blue fill

```yaml
version: 1
name: support-desk
extends: screenshot-default
description: Support console screenshots with company IDs

redaction:
  action: fill
  color: [20, 40, 120]
  margin_px: 4

entities:
  employee_id:
    enabled: true
    detector: ocr_regex
    pattern: "ACME-\\d{6}"
    description: ACME employee IDs
  ip_address:
    enabled: false
```

### Example: blur faces, pixelate QR codes, fill everything else

```yaml
version: 1
name: soft-photo
extends: photo-standard

redaction:
  action: fill
  margin_px: 3

entities:
  face:
    enabled: true
    action: blur
  qr_code:
    enabled: true
    action: pixelate
```

Blur and pixelate are opt-in because they are not reliably irreversible. See
[Security](security.md#redaction-actions).

### Example: add several regexes to one entity

```yaml
version: 1
name: internal-docs
extends: documents-strict

entities:
  employee_id:
    enabled: true
    detector: ocr_regex
    patterns:
      - "ACME-\\d{6}"
      - "EMP/[A-Z]{2}/\\d{4}"
```

A `pattern` can be the name of a built-in regex (`email`, `credit_card`, ...)
or a raw Python regular expression. `patterns` is a list of the same. Raw
regexes compile with `IGNORECASE`; built-in names also bring their validators.

### Example: switch verification for a trusted pipeline

```yaml
version: 1
name: trusted-agent
extends: browser-agent

verification:
  enabled: false
```

Or keep verification but skip text re-OCR:

```yaml
verification:
  enabled: true
  mode: regions
  reocr: false
  face_recheck: true
  qr_recheck: true
```

Turning verification off is a deliberate risk tradeoff. It makes `status`
`completed`, not `verified`.

## Profile field reference

The complete schema, defaults, ranges, and action semantics are in
[Configuration](configuration.md). The short version:

```yaml
version: 1
name: string
extends: optional-profile-name
description: string

verification:
  enabled: true
  mode: full | regions
  reocr: true
  qr_recheck: true
  face_recheck: true

output:
  jpeg_quality: 95
  webp_quality: 95
  strip_metadata: true
  manifest: true

redaction:
  action: fill | blur | pixelate
  margin_px: 3
  color: [0, 0, 0]
  blur_radius: 18
  pixelate_blocks: 12

entities:
  entity_name:
    enabled: bool
    detector: face | qr | mrz | ocr_regex | gliner | plate | signature | barcode
    action: fill | blur | pixelate   # optional; defaults to redaction.action
    threshold: 0.0-1.0
    pattern: string | null
    patterns: [string]
    labels: [string]                  # semantic detectors
    description: string
    options: {}                       # reserved; accepted but unused
```

## Publishing profiles

Profiles are plain YAML and can be committed to a team repository. Keep these
points in mind:

- Profiles contain **no detected text and no personal data**. They are safe to
  share unless you put custom regexes that reveal internal formats.
- Pin behavior by copying the relevant settings; a future release may change
  built-in defaults, but it will not silently rewrite files in your user profile
  directory.
- Name profiles after the task, not the team member (`support-console`, not
  `alice`).
- Document any custom entity in the profile's `description` and in your own
  runbook.
