# Performance

Blinker is CPU-only and intended to be fast enough that an agent does not wait
noticeably for a screenshot. This page records measured numbers, explains the
stages, and lists the tradeoffs that matter.

## Measured baseline

Hardware: Ryzen 5 5600H (6C/12T), Windows 11, CPU-only, no GPU. Warm process
(models loaded), 1920×1080 synthetic screenshot, `screenshot-default` profile
(region verification). Last recorded run:

| Stage | p50 | p95 |
|---|---|---|
| load | 29.8 ms | 35.4 ms |
| OCR | 567.1 ms | 969.0 ms |
| regex | 0.7 ms | 7.5 ms |
| non-text detectors (face, QR) | 130.1 ms | 146.7 ms |
| redact | 5.1 ms | 5.2 ms |
| save | 56.6 ms | 58.2 ms |
| verification | 301.3 ms | 430.8 ms |
| manifest | 2.9 ms | 12.5 ms |
| **total** | **1,089.8 ms** | **1,645.9 ms** |

An earlier run on the same machine measured 984 ms p50 / 1,561 ms p95. Treat
roughly **1.0–1.1 s p50 and 1.6 s p95** as the expected range for this workload.
Variance comes from OCR model warm state, CPU frequency, and antivirus/disk
activity.

Detection count for the synthetic image is 8 (email, phone, card, IP, MAC, API
key, JWT, QR). The image's colored ellipse is not a real face.

## Other workloads

| Workload | Measurement |
|---|---|
| 1080p screenshot, region verification | ~1.0 s p50 / ~1.6 s p95 warm |
| 1080p screenshot, full verification | ~1.6 s p50 / ~2.0 s p95 (older measurement) |
| A4 PDF at 200 DPI, `documents-strict`, full verification | ~2.0–2.2 s per page warm |
| First PDF page in a fresh CLI process | ~4 s (includes ~2 s model init) |
| Cold CLI, one 1080p image, including imports and model init | ~4.6–5.0 s |
| 4K screenshot | roughly 2.5–5 s, depending on text density and profile |
| `faces-only` | fastest path; no OCR, dominated by load/save and face detection |

PDF timing scales with page count and DPI. A 10-page A4 document at 200 DPI with
full verification is roughly 20 seconds warm, not 2. Raise DPI only when small
text requires it.

## Why cold start matters

A fresh `bkr` process pays:

- Python import and package initialization: ~1.2–1.4 s;
- OCR model/session initialization: ~2.1–2.7 s on first use;
- the actual task: ~1 s.

That is why an agent must not shell out per screenshot. Use:

- a long-running Python worker with one `RedactionEngine` and `engine.warmup()`;
- the planned MCP server, which will keep the same warm engine;
- a batch loop in one process (see [Integration](integration.md)).

The first task in any process is also slower because ONNX sessions are created
lazily. Warmup moves that cost to startup.

## Reading a benchmark

```powershell
uv run bkr benchmark -n 5
uv run bkr benchmark -n 5 --json
uv run bkr benchmark -n 5 --profile documents-strict --image .\sample.png
```

The benchmark warms the engine, then runs the full pipeline N times on the
synthetic image (or `--image`) and reports p50/p95 per stage. Stage meanings:

| Stage | Includes |
|---|---|
| `load_ms` | image read, EXIF orientation, RGB/BGR conversion |
| `ocr_ms` | OCR span extraction (once per page/task) |
| `regex_ms` | regex matching over spans |
| `detector_ms` | face, QR, MRZ, and other non-regex detectors |
| `redact_ms` | drawing fills/blur/pixelate |
| `save_ms` | encoding and writing the output |
| `verify_ms` | re-reading and checking the output |
| `manifest_ms` | building and writing the JSON manifest |
| `detect_total_ms` | OCR + regex + detectors |
| `total_ms` | end-to-end task time |

Only stages that ran appear. For `faces-only`, `ocr_ms` and `regex_ms` are
absent. For `--no-verify`, `verify_ms` is absent.

Benchmarks are not a security test. They use a synthetic fixture and a fixed
profile; your documents may have denser text and slower OCR.

## Choosing speed versus safety

| Change | Effect | Risk |
|---|---|---|
| `--no-verify` | removes verification (~0.3 s regions, ~0.7–1 s full) | no independent leak check |
| region mode instead of full | much cheaper verification | cannot catch detector misses |
| `faces-only` | skips OCR entirely | no text PII detection |
| disable unused entities | avoids unnecessary OCR/detectors | missed PII if disabled wrongly |
| lower threshold | more detections, potentially more false positives, little speed change | over-redaction |
| higher threshold | fewer false positives | more misses |
| lower PDF DPI | faster OCR/render | small text missed |
| smaller input resolution | faster OCR | text below ~12 px degrades |
| Windows OCR backend | OCR ~0.1–0.2 s | drops 16-digit cards, MACs, IP prefixes; not for documents |
| keep models warm | removes ~2–3 s startup | none |

The biggest single win is keeping the process warm. The second is choosing
`regions` verification where a detector miss is acceptable. The third is
disabling OCR when only faces matter.

## OCR characteristics

- Default: RapidOCR v3 with PP-OCRv6 `tiny` detector and recognizer, classifier
  off, `max_side_len=1920`, `text_score=0.30`, `min_height=10`.
- Warm 1080p OCR: ~0.5–0.6 s p50.
- A 1280 px maximum side was tested and rejected: 13 px text began losing
  characters.
- Windows OCR is opt-in and much faster (~0.1–0.2 s for 1080p) but has lower
  recall on exactly the strings Blinker needs: it dropped 16-digit card
  numbers, colon-separated MACs, and the IP prefix in testing. Do not use it for
  documents or security-sensitive screenshots.
- OCR is the dominant cost. Every text entity shares one OCR pass; adding more
  regex patterns is nearly free compared with enabling OCR at all.

See [ADR-004](adr/ADR-004-ocr-backends.md) for the measurements behind these
choices.

## Face and QR cost

- YuNet face detection is fast (tens of milliseconds at 1080p) and runs once per
  image. Haar fallback is slower and less accurate.
- QR detection uses Aruco first. A full-frame miss triggers overlapping 640×480
  tiles, which costs more; this is why a 150 px QR test case exists.
- Region verification re-scans each redacted face and QR crop; cost grows with
  the number of such detections, not image area.

## Memory and large inputs

A task holds the source image, a BGR copy, the redacted output, and detector
intermediates. 1080p screenshots are small. 4K screenshots and 300 DPI A4 pages
are larger but still fit in a normal workstation. PDFs hold all rendered pages
for the rebuild, so very large multi-page PDFs can be memory-heavy; split them
if needed.

## Reproducing the numbers

```powershell
uv sync --extra dev --extra ocr --extra pdf
uv run bkr models download
uv run bkr benchmark -n 5 --json
```

Record the hardware, OS, profile, image dimensions, and whether the process was
warm when comparing results. Absolute numbers on a laptop will differ from the
baseline above; trends and stage proportions are what matter.
