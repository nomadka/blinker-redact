# ADR-007: MRZ parser for passports and ID cards

Status: accepted (2026-11-19)

## Context

The `documents-strict` profile enables the `passport` entity to redact Machine
Readable Zones (MRZ) on passports and identity cards. The previous regex-based
approach (`passport_mrz` pattern) only matched a single line of 28–44
characters, missing the structured multi-line format and unable to validate
check digits.

## Decision

- Added a dedicated `mrz` detector (`blinker_redact.detectors.mrz.MtzDetector`)
  that operates on OCR spans, groups them by line, and attempts to parse
  consecutive lines as MRZ.
- Supports all three ICAO 9303 formats:
  - TD3: passport, 2 lines × 44 chars
  - TD2: ID card, 2 lines × 36 chars
  - TD1: ID card, 3 lines × 30 chars
- Full check-digit validation per ICAO 9303 (weights 7,3,1 mod 10) for document
  number, birth date, expiry date, personal number, and composite check.
- Returns structured fields in `detection.meta.mrz_fields` plus convenient
  top-level keys: `document_number`, `birth_date`, `expiry_date`,
  `nationality`, `sex`, `mrz_format`, `mrz_raw`.
- The `documents-strict` profile now uses `detector: mrz` for the `passport`
  entity instead of `ocr_regex` with `passport_mrz` pattern.

## Consequences

- False positives on random alphanumeric strings are eliminated by check-digit
  validation.
- Structured fields enable downstream use (e.g., verification, logging,
  compliance reports) without re-parsing.
- MRZ detection requires two or three consecutive OCR lines, so very low OCR
  confidence or broken lines will skip MRZ detection gracefully (falls back to
  no detection rather than false positive).
- The old `passport_mrz` regex pattern remains in the catalog for backward
  compatibility but is no longer used by default profiles.