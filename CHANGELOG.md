# Changelog

All notable changes to `blinker-redact` are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
semantic versioning once it reaches 1.0.

## [0.1.0] — 2026-11-21

First public alpha. Core detection, redaction, verification, and PDF support.

### Added

- Python 3.12 package `blinker-redact` with `blinker_redact` import name and
  `blinker-redact` / `bkr` CLIs.
- Image ingest for PNG, JPEG, WebP, BMP, and TIFF with EXIF orientation and
  metadata stripping.
- OCR text pipeline using RapidOCR v3 with PP-OCRv6 tiny models, cached spans,
  and an optional Windows OCR backend.
- Regex PII detection with validators for email, phone, payment cards (Luhn),
  SSN, IBAN (mod 97), bank accounts, IP addresses, MAC addresses, JWT, API keys,
  crypto wallets, URL secrets, dates of birth, driver licenses, national IDs,
  employee IDs, VINs, usernames, and legacy passport MRZ.
- Face detection with OpenCV YuNet (Haar fallback) and a `bkr models download`
  command with SHA-256 output.
- QR detection with `QRCodeDetectorAruco`, classic fallback, and overlapping
  tiled scanning.
- MRZ parser for ICAO 9303 TD3, TD2, and TD1 with check-digit validation and
  structured fields (gated behind `--capture-text`).
- Opaque fill, Gaussian blur, and pixelate actions with configurable margin and
  color.
- Full-image and region verification modes with leak records.
- JSON manifests with schema version, profile snapshot, SHA-256 hashes,
  normalized detections, verification, timings, and privacy-preserving text
  handling.
- SQLite usage ledger with per-task compute time and zero-token local detection.
- PDF rasterization with `pypdfium2` and image-only rebuild with blank metadata.
- Seven profiles: `base`, `screenshot-default`, `browser-agent`,
  `documents-strict`, `photo-standard`, `financial`, `faces-only`.
- Per-task entity and threshold overrides.
- CPU benchmark harness and documented latency baselines.
- 47 unit and synthetic end-to-end tests.

### Known limitations

- Person names, addresses, signatures, license plates, and 1D barcodes are not
  detected yet. Profiles enabling them report `partial` verification.
- Verification does not independently re-parse MRZ.
- PDFs are processed sequentially with no page-range or password support.
- Blur and pixelate are not guaranteed irreversible.
- OCR is ASCII-oriented and can miss small, rotated, or handwritten text.

[0.1.0]: https://github.com/nomadka/blinker-redact/releases/tag/v0.1.0
