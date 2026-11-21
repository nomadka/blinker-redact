# Workflows

Copy-paste recipes for common jobs. All commands assume the repository root and
`uv run`; if the package is installed in your own environment, omit `uv run`.

Before processing real personal data, read the [Security model](security.md) and
choose a verification mode that matches the cost of a miss.

## Inspect before redacting

`preview` writes nothing and is the safest way to tune a profile.

```powershell
# What would the default profile catch?
uv run bkr preview screenshot.png

# Table view with matched text (sensitive output)
uv run bkr preview screenshot.png --table --show-text

# Try a different entity set without editing YAML
uv run bkr preview screenshot.png --enable ssn,iban --disable phone
```

If the preview misses known sensitive content, fix the profile before running
`redact`. Verification cannot reliably rescue a detector miss, especially in
region mode.

## Browser screenshots

```powershell
# Everyday screenshots
uv run bkr redact shot.png --profile screenshot-default -o clean.png --json

# Agent output with no checkout/card data
uv run bkr redact shot.png --profile browser-agent -o clean.png

# Batch of screenshots into one directory
Get-ChildItem .\shots -Filter *.png | ForEach-Object {
    uv run bkr redact $_.FullName -o .\redacted --profile browser-agent --json
}
```

For high-volume agent use, do not spawn a process per screenshot: cold start is
about 5 seconds. Use a long-running Python worker (see
[Integration](integration.md)) or the planned MCP server.

## Passport, ID card, or document photo

```powershell
uv run bkr preview passport.jpg --profile documents-strict --table
uv run bkr redact passport.jpg --profile documents-strict --capture-text -o passport.clean.jpg
```

What to expect:

- MRZ blocks on passports and ID cards are parsed and filled as one region when
  OCR produces clean lines and the checksums validate.
- Faces, QR codes, cards, IBANs, SSNs, and the other enabled text entities are
  filled.
- Printed **names**, **addresses**, and **signatures** are not yet detected. The
  task reports `completed` with verification `partial` for this reason. Review
  those areas manually.
- `--capture-text` stores the MRZ fields and matched strings in the manifest.
  Remove it for production runs, or protect the manifest.

If the MRZ is missed, try a higher-resolution image, straighten the scan, and
crop tightly around the document. OCR quality drives MRZ parsing.

## Scanned or digital PDF

```powershell
# General documents
uv run bkr redact scan.pdf --profile documents-strict --dpi 200 -o scan.clean.pdf

# Small print, IDs, dense forms
uv run bkr redact scan.pdf --profile documents-strict --dpi 300 -o scan.clean.pdf

# Financial records
uv run bkr redact statement.pdf --profile financial --dpi 300 -o statement.clean.pdf
```

The output is image-only and not searchable. That is intentional. See
[PDF](pdf.md) for DPI guidance and limitations.

## Photos

```powershell
uv run bkr redact photo.jpg --profile photo-standard -o photo.clean.jpg
```

`photo-standard` covers faces, QR codes, email, phone, and (when implemented)
license plates. It does not look for credentials or cards. If the photo contains
a document, use `documents-strict` instead.

## Maximum speed, faces only

```powershell
uv run bkr redact shot.png --profile faces-only --no-verify
```

No OCR is loaded, so this is the fastest path. `--no-verify` makes it faster
still but leaves the status `completed`. Use it only when you can visually trust
the output or the faces are the only sensitive content.

## Statements and invoices

```powershell
# Default financial set
uv run bkr redact statement.png --profile financial -o statement.clean.png

# Bank-account matching is noisy; turn it off if invoice numbers dominate
uv run bkr redact statement.png --profile financial --disable bank_account

# Add a one-off entity that exists in the catalog but is off
uv run bkr redact statement.png --profile financial --enable crypto_wallet
```

`financial` enables `person_name` and `address`, which are not implemented yet,
so verification reports `partial`. Do not assume names are hidden.

## Add a company-specific identifier

Create `~/.blinker-redact/profiles/my-org.yaml`:

```yaml
version: 1
name: my-org
extends: browser-agent
description: Internal console screenshots with badge numbers

entities:
  employee_id:
    enabled: true
    detector: ocr_regex
    pattern: "ACME-\\d{6}"
```

Then:

```powershell
uv run bkr profiles
uv run bkr preview shot.png --profile my-org --show-text
uv run bkr redact shot.png --profile my-org -o clean.png
```

## Tune a noisy detector

Use preview to see what fires, then adjust the profile or the task:

```powershell
# Faces are being missed: lower the threshold
uv run bkr redact group.jpg --threshold face=0.55 -o group.clean.jpg

# False positives on faces: raise it
uv run bkr redact group.jpg --threshold face=0.85 -o group.clean.jpg

# A broad entity is too noisy: disable it for this task
uv run bkr redact invoice.png --profile financial --disable bank_account
```

Thresholds only affect threshold-based detectors. Changing `email=0.9` has no
effect because regex detections do not use a threshold.

## Handle a leak report

```powershell
$result = uv run bkr redact shot.png -o clean.png --json | ConvertFrom-Json
$result[0].status
$result[0].verification.status
$result[0].verification.leaks
```

If `status` is `leak_detected`:

1. Do not share `clean.png`.
2. Read the manifest leak boxes.
3. Retry with a larger margin via a custom profile:

```yaml
version: 1
name: safety-margin
extends: screenshot-default
redaction:
  margin_px: 6
```

4. If the leak is outside all boxes, the detector missed the content. Switch to
   a profile with `full` verification, improve the input, or add a custom regex.
5. If the content is a name, address, or signature, the current release cannot
   detect it; mask it manually.

## Batch redaction without process overhead

CLI batch loops pay cold start per file. For more than a handful of files, use
the Python API:

```python
from pathlib import Path

from blinker_redact.config import apply_overrides, finalize_profile, load_profile
from blinker_redact.engine import RedactionEngine

profile = finalize_profile(apply_overrides(load_profile("browser-agent")))
engine = RedactionEngine(profile)
engine.warmup()

for source in Path("shots").glob("*.png"):
    result = engine.redact(source, Path("redacted") / source.name)
    print(source.name, result.status.value, len(result.detections))
```

The engine reuses OCR and detector models across files. This is the intended
batch and agent path. See [Integration](integration.md) for details.

## Audit an existing output

There is no standalone `verify` command in 0.1.0. To check an arbitrary file,
run a redaction into a temporary output and inspect its verification, or call
the Python verification function directly:

```python
import cv2

from blinker_redact.config import load_profile
from blinker_redact.verify import verify_redaction

image = cv2.imread("suspect.png")
verification, warnings = verify_redaction(
    image, image.shape[1], image.shape[0], load_profile("documents-strict")
)
print(verification.status, verification.leaks)
print(warnings)
```

With no detections argument, verification uses full mode regardless of the
profile, which is the strongest check.

## Hand-off checklist for agents

- [ ] Profile matches the content type.
- [ ] Preview or manifest review done for a new kind of page.
- [ ] `status` is `verified` (not `completed` or `partial`) before calling the
      artifact clean.
- [ ] `verification.leaks` is empty.
- [ ] No enabled-but-unsupported detector relevant to the content.
- [ ] Manifest is not being shared unless it was intentionally sanitized.
- [ ] Only the redacted artifact is passed to the next agent or user.
