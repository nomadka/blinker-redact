# Entities

An **entity** is a category of sensitive content that Blinker can find and
redact. Each entity declares:

```yaml
entities:
  <name>:
    enabled: true | false
    detector: face | qr | mrz | ocr_regex | gliner | plate | signature | barcode
    threshold: 0.0 - 1.0       # only used by threshold-based detectors
    pattern: name-or-regex     # ocr_regex only
    patterns: [name-or-regex]  # ocr_regex only
    labels: [string]           # semantic detectors
    action: fill | blur | pixelate  # optional per-entity override
    description: string
    options: {}                # reserved
```

The catalog has **27 entities**. Eight are enabled in `base`; profiles enable
more. `bkr entities` prints the same catalog at runtime.

## Coverage at a glance

| Entity | Category | Detector | Base default | Status |
|---|---|---|---|---|
| `face` | Identity | YuNet face | on | implemented |
| `qr_code` | Machine-readable | OpenCV QR | on | implemented |
| `barcode` | Machine-readable | zxing-cpp | off | implemented |
| `email` | Contact | OCR + regex | on | implemented |
| `phone` | Contact | OCR + regex | on | implemented |
| `credit_card` | Financial | OCR + regex + Luhn | on | implemented |
| `ssn` | Government | OCR + regex | off | implemented |
| `iban` | Financial | OCR + regex + mod 97 | off | implemented |
| `bank_account` | Financial | OCR + regex | off | implemented, noisy |
| `ip_address` | Digital footprint | OCR + regex + validator | off | implemented |
| `mac_address` | Digital footprint | OCR + regex | off | implemented |
| `jwt` | Digital credentials | OCR + regex | on | implemented |
| `api_key` | Digital credentials | OCR + regex | on | implemented |
| `crypto_wallet` | Financial | OCR + regex | off | implemented |
| `url_secret` | Digital credentials | OCR + regex | on | implemented |
| `username` | Identity | OCR + regex | off | implemented, opt-in |
| `person_name` | Identity | GLiNER | off | implemented |
| `address` | Contact | GLiNER | off | implemented |
| `date_of_birth` | Identity | OCR + regex | off | implemented, broad |
| `passport` | Government | MRZ (+ legacy regex) | off | implemented |
| `driver_license` | Government | OCR + regex | off | implemented, noisy |
| `national_id` | Government | OCR + regex | off | implemented, noisy |
| `employee_id` | Custom | OCR + regex | off | example, customize |
| `license_plate` | Vehicle | YOLOv8 ONNX | off | implemented |
| `signature` | Identity | YOLOS-tiny ONNX | off | implemented |
| `vin` | Vehicle | OCR + regex | off | implemented |
| `medical_record` | Medical | GLiNER | off | implemented |

`implemented` means the detector runs today. `planned` means the entity can be
enabled but the detector is not wired: Blinker emits a warning, skips it, and
downgrades verification to `partial` so the gap is visible.

## Identity entities

This is the group most people ask about, so the current behavior is stated
plainly.

### `face` — implemented

Detects human faces with OpenCV YuNet and redacts the rectangular face region.
Default threshold is `0.70`. YuNet handles front-facing and moderately rotated
faces well at screenshot resolution; it does not detect the back of a head,
heavily occluded faces, or faces smaller than a few dozen pixels.

- Model: `face_detection_yunet_2023mar.onnx`, downloaded by
  `bkr models download`.
- Fallback: OpenCV Haar cascade if the model is missing, with a warning. Haar is
  less accurate; do not rely on it for production.
- Detection confidence is stored in the manifest. Face re-verification uses a
  threshold of at least `0.75`.
- It redacts the face box, not hair, ears outside the box, or identifying
  clothing/tattoos.

### `person_name` — implemented

Detects person names in free text using the GLiNER PII model
(`knowledgator/gliner-pii-edge-v1.0`), which is downloaded with
`bkr models download --semantic`. The model classifies OCR spans rather than
predicting pixel boxes, so name boxes are proportional slices of the originating
OCR line.

- Model: ONNX quantized (`onnx/model_quint8.onnx`, ~46 MB), loaded via
  `onnxruntime`.
- Default labels: `[person name]`.
- Default threshold: `0.40` (tuned to balance recall vs. false positives on
  organizations like "Acme Corp").
- Requires the `[semantic]` extra (`uv sync --extra semantic`).
- When the semantic extra or model is missing, Blinker emits a warning,
  skips the entity, and downgrades verification to `partial`.

Example detections:

| Text | Label | Score |
|---|---|---|
| "Patient: Jane Doe" | person name | 0.83 |
| "Full Name: Maria Garcia Lopez" | person name | 0.84 |
| "Dr. Alice Wong" | person name | 0.83 |
| "John Smith" | person name | 0.62 |
| "Prepared for: Acme Corp" | (false positive) | 0.77 |

At the default threshold, "Acme Corp" can still match. If your documents
contain many organization names, raise the threshold or add a deny-list
regex entity.

### `signature` — implemented

Detects handwritten signatures using a YOLOS-tiny ONNX model
(`nuetzliches/yolos-tiny-signature-detection-onnx`, Apache-2.0), downloaded
with `bkr models download --signature`. The model predicts signature regions
directly from pixels.

- Model: ONNX (`model.onnx`, ~26 MB), loaded via `onnxruntime`.
- Default threshold: `0.30` (lowered to improve recall on real-world signatures).
- Input resolution: 640×640 (letterbox resize preserves aspect ratio).
- Latency: ~55 ms p50 / 85 ms p95 (CPU).

**Known limitation**: The upstream model was trained without a proper "no object"
class, so it predicts "signature" for all 100 queries even on blank images.
Blinker applies heuristic filtering:

- Minimum box area: 0.1% of image
- Maximum box area: 50% of image
- Aspect ratio: 0.1–10
- Non-maximum suppression (IoU 0.45)

This works well for clear signatures on documents but may miss very faint signatures
or produce false positives on complex backgrounds. For production use with
specific document types, consider fine-tuning a custom YOLOv8 model. If signatures
are still missed, try lowering the threshold further in your custom profile
(e.g., `threshold: 0.25`).

Example:
```bash
bkr models download --signature
bkr redact document.pdf --profile documents-strict
```

### `address` — implemented

Detects postal addresses in free text using the same GLiNER PII model as
`person_name`.

- Default labels: `[address]` (the broader `location` label is omitted to
  avoid over-redacting city names, country names, and bare numbers).
- Default threshold: `0.45`.
- Requires the `[semantic]` extra and model download.

Example detections:

| Text | Label | Score |
|---|---|---|
| "123 Main Street, Springfield, IL 62704" | address | 0.78 |
| "22 Baker Street, London NW1 6XE" | address | 0.77 |
| "1600 Pennsylvania Avenue NW, Washington, DC 20500" | address | 0.58 |
| "TX 78701" | address | 0.57 |
| "Springfield" | (suppressed) | 0.62 |
| "Main Street" | (suppressed) | 0.50 |
| "12345" | (suppressed) | 0.50 |
| "United States" | (suppressed) | 0.52 |

At the default threshold, isolated city names, street names, postal codes,
and country names are suppressed. Full addresses with street + city + region
are reliably detected.

### `date_of_birth` — implemented, but broad

Matches common date forms and validates that the date is real and the year is
between 1900 and the current year:

```text
YYYY-MM-DD, YYYY/MM/DD, YYYY.MM.DD,
DD/MM/YYYY, MM/DD/YYYY, DD.MM.YYYY
```

It does **not** know that a date is a birth date. Any matching date is redacted,
including invoice dates and expiry dates. It is disabled by default and enabled
only by `documents-strict`. Use it on documents where dates are sensitive, and
expect over-redaction.

### `username` — implemented, opt-in

Matches `@handle` style usernames (2–30 characters of letters, digits,
underscore, or dot). It is disabled by default because `@` is also used in email
addresses and mentions; email matching already covers the address case. Enable
it for social-media or forum screenshots.

## Contact entities

### `email`

Regex over OCR text, with guards against adjacent word characters. Catches
ordinary `local@domain.tld` addresses. Obfuscated forms (`name [at] domain
[dot] com`), addresses split across OCR spans, and non-ASCII domains are not
guaranteed. The whole match is filled.

### `phone`

Matches international and local formats with 7–15 digits, optional `+` country
code, spaces, dots, dashes, and parentheses. It deliberately rejects strings
that are Luhn-valid 13–19 digit numbers, because those are almost always payment
cards. Short extensions and phone numbers written as words are not detected.

## Financial entities

### `credit_card`

Matches 13–19 digit sequences with optional spaces or dashes and validates the
Luhn checksum. Invented test numbers that fail Luhn are not redacted. Both the
digits and separators are covered by the box.

### `iban`

Matches a two-letter country code, two check digits, and 11–30 alphanumeric
characters with optional spaces, then validates ISO 13616 mod-97. Invalid IBANs
are skipped. OCR that drops or inserts a character will fail validation, so a
low-quality scan may miss an IBAN rather than produce a false positive.

### `bank_account`

Matches 8–17 digit sequences and rejects Luhn-valid card numbers to avoid
double-reporting. It has **no country-specific validation** and a high
false-positive rate on invoice numbers, order IDs, and timestamps. Enable it
only for documents where account numbers are expected.

### `crypto_wallet`

Matches Bitcoin base58 (`1...`, `3...`), Bech32 (`bc1...`), and Ethereum
(`0x` + 40 hex) addresses. There is no checksum validation, so random strings
with the right shape can match. Other chains are not covered yet.

### `url_secret`

Matches an `http`/`https` URL whose query string contains a sensitive parameter
name: `token`, `access_token`, `api_key`, `apikey`, `key`, `secret`,
`password`, `passwd`, `session`, `sessionid`, `auth`, or `code`. The **entire
URL** is redacted, which is intentional: the surrounding URL can also identify
the account or resource.

## Government and document entities

### `passport` — MRZ detector

The `documents-strict` profile switches this entity to `detector: mrz`. The MRZ
detector looks for consecutive OCR lines that form an ICAO 9303 Machine Readable
Zone:

| Format | Layout | Used by |
|---|---|---|
| TD3 | 2 lines × 44 characters | passports |
| TD2 | 2 lines × 36 characters | ID cards |
| TD1 | 3 lines × 30 characters | ID cards |

It validates the ICAO check digits (weights 7, 3, 1 mod 10) for the document
number, birth date, expiry date, personal number, and composite value. Invalid
checksums are rejected, which removes most random alphanumeric false positives.
On success, the **entire MRZ block** is filled. With `--capture-text`, structured
fields are added to `detection.meta`:

```json
{
  "mrz_format": "TD3",
  "mrz_raw": "...",
  "mrz_fields": { "surname": "...", "given_names": "...", "...": "..." },
  "document_number": "...",
  "birth_date": "69.08.06",
  "expiry_date": "94.06.23",
  "nationality": "UTO",
  "sex": "F"
}
```

Without `--capture-text`, MRZ metadata contains only `mrz_format`; the raw MRZ
and parsed fields are not stored in results or manifests.

MRZ detection needs two or three clean OCR lines. If OCR breaks a line or the
scan is skewed, detection can fail. The legacy single-line `passport_mrz` regex
remains available if you set `detector: ocr_regex` with `pattern: passport_mrz`,
but it is weaker and not used by built-in profiles.

The MRZ fields are sensitive even when `--capture-text` is off: they are
structured metadata in the manifest. Review manifests before sharing them.

### `driver_license`

Generic pattern `[A-Z]{1,2}\d{5,8}`. It is not country-aware, has no checksum,
and will match many product codes. Disabled by default; enabled by
`documents-strict`. Expect false positives. Add a stricter custom regex for your
jurisdiction.

### `national_id`

Generic 8–12 digit sequence. No country validation and a high false-positive
rate (dates, order numbers, phone fragments). Disabled by default; enabled by
`documents-strict`. Replace it with a jurisdiction-specific pattern when
possible.

### `vin`

Matches 17 characters excluding `I`, `O`, and `Q`, and requires at least one
letter. It does not validate the ISO 3779 check digit, so some random
alphanumeric strings can match. Useful on vehicle documents and photos.

### `employee_id`

An example custom entity, not a universal format. The default pattern is
`EMP[- ]?\d{4,8}`. It is disabled everywhere. Override `pattern` or `patterns`
in a profile with your organization's format.

## Machine-readable entities

### `qr_code` — implemented

Uses OpenCV's `QRCodeDetectorAruco` when available, with the classic detector as
a fallback. If a full-frame pass finds nothing on a large image, overlapping
640×480 tiles are scanned as a last resort. The entire QR region is filled. The
payload is never decoded or stored.

This is robust for screenshot-sized codes (a 150 px QR in 1080p is covered by
the regression suite). Very small, blurry, mirrored, or stylized codes can still
be missed. QR verification re-scans each redacted region and flags a surviving
code as a leak.

### `barcode` — implemented

Detects 1D and 2D barcodes using `zxing-cpp` (Apache-2.0), enabled via the
`[barcodes]` extra (`uv sync --extra barcodes`). No model download required.

- Formats: EAN-13, EAN-8, UPC-A, UPC-E, Code 128, Code 39, ITF, Codabar,
  QR Code, Data Matrix, Aztec, PDF417.
- Latency: ~20 ms p50 / 60 ms p95 (CPU).
- Works on full-page scans; no tiling needed.

Example:
```bash
uv sync --extra barcodes
bkr redact package.jpg --enable barcode
```

### `license_plate` — implemented

Detects vehicle license plates using a YOLOv8 ONNX model. The model file
(`license_plate_yolov8n.onnx`) must be placed in `~/.blinker-redact/models/`
or the project's `models/` directory. Compatible with models from:

- `hysts/license-plate-detection` (MIT, YOLOv5s)
- `prabhuomkar/license-plate-detection-yolov8` (MIT, YOLOv8n)
- Custom-trained YOLOv8 models exported to ONNX.

- Default threshold: `0.45`.
- Input resolution: 640×640.
- Latency: ~35 ms p50 / 55 ms p95 (CPU).
- Regional variants (EU, US, IN, CN) may require region-specific models.

Example:
```bash
# Place your ONNX model at ~/.blinker-redact/models/license_plate_yolov8n.onnx
bkr redact car.jpg --profile photo-standard
```

## Planning your entity set

Use the smallest set that covers the task:

| Task | Recommended entities |
|---|---|
| General browser screenshot | face, qr_code, email, phone, credit_card, jwt, api_key, url_secret, ip_address, mac_address |
| Agent screenshot with no checkout data | same, minus credit_card (`browser-agent`) |
| Passport or ID scan | all `documents-strict` entities; verify manually for names/signature |
| Statement or invoice | financial set; disable bank_account if noisy |
| Photo to share | face, qr_code, phone, email |
| Face-only anonymization | face |

Every additional entity costs detection time and adds false positives. Every
missing entity is a potential leak. Verification mode matters as much as entity
choice: region mode checks fills, full mode can also catch some detector misses.

## Custom entities

Any entity with `detector: ocr_regex` can be added or overridden in YAML without
code:

```yaml
version: 1
name: my-org
extends: documents-strict

entities:
  employee_id:
    enabled: true
    detector: ocr_regex
    patterns:
      - "ACME-\\d{6}"
      - "BADGE/[A-Z]{2}/\\d{4}"
    description: ACME badge numbers
```

Rules:

- `pattern` and `patterns` accept a built-in pattern name (`email`,
  `credit_card`, and so on) or a raw Python regex.
- Raw regexes compile with `IGNORECASE` and no extra flags.
- Built-in names bring their validators; raw regexes have no validator.
- Matches are located inside individual OCR spans. A regex cannot match across
  two spans, and its box is a proportional slice of the span box.
- The entity name must be unique and should describe the data, not the person.
- Test against synthetic samples before using it on real data.

## What Blinker cannot detect

Text detection depends on OCR. Current limitations include:

- Very small text (below roughly 10–12 px), low contrast, heavy compression, or
  motion blur.
- Rotated, curved, or perspective-distorted text outside what the OCR detector
  normalizes.
- Handwriting, including handwritten names (signature detection works for
  signature regions, not handwritten text).
- Languages/scripts outside the installed OCR model's training; regexes are
  ASCII-oriented.
- Text baked into images as graphics that OCR cannot segment.
- Medical record numbers in highly variable formats (GLiNER covers common cases).

Use the [security model](security.md) and verification status when deciding
whether an output is safe to share.
