# ADR-004: OCR backends — RapidOCR v3 PP-OCRv6 tiny by default

Status: accepted (2026-11-19)

## Context

OCR dominates CPU latency and accuracy. Measured on the target machine
(Ryzen 5 5600H, 6C/12T, CPU-only, 1920x1080 synthetic screenshot):

| Backend | Warm OCR latency | Recall on fixture |
|---|---|---|
| rapidocr-onnxruntime 1.4.4 (PP-OCRv4 mobile) | ~1.55 s | all lines |
| rapidocr 3.10 PP-OCRv6 small | ~1.5 s | all lines |
| rapidocr 3.10 PP-OCRv6 tiny | ~0.5 s | all lines |
| Windows.Media.Ocr via winocr | ~0.10–0.20 s | drops card numbers, MAC bytes, IP prefix |

Window OCR looked attractive but failed on exactly the strings Blinker must
catch (16-digit cards, colon-separated MACs). Raising the input scale to 2x
recovered the API key but doubled latency and still mangled MAC/IP data.

## Decision

- Default backend: `rapidocr>=3.10` with `ModelType.TINY` for detector and
  recognizer, PP-OCRv6, classifier disabled, `max_side_len=1920`,
  `text_score=0.30`, `min_height=10`.
- `onnxruntime` is an explicit dependency of the `[ocr]` extra so the engine is
  not silently missing on a fresh install.
- `rapidocr-onnxruntime` remains a fallback for older environments.
- Windows OCR (`winocr`, base install on Windows) is opt-in only:
  `BLINKER_REDACT_OCR_BACKEND=windows`. It is documented as fast but
  lower-recall and is not used for documents.
- The engine is a process-wide singleton; server modes warm it at startup.

## Consequences

- 1080p OCR ~0.5 s p50 instead of ~1.5 s, with no recall loss on the fixture.
- RapidOCR pulls `opencv-python-headless`; installing it can uninstall a
  user-installed `opencv-python` and break `cv2`. Fix with
  `uv pip install --reinstall opencv-python-headless` if that happens.
- Text below ~12 px may still degrade; `max_side_len=1280` was tested and
  rejected (13 px text began losing characters), so 1920 stays.
- Cold-process model init is ~2 s; agents should use the MCP server so this is
  paid once, not per screenshot.
