# Blinker — contributing & agent instructions

Before working in this repository, read:

1. `..\project_status\STATUS.md`
2. `..\project_status\MEMORY.md`
3. `..\project_status\TASKS.md` (the task you are picking up)

Before ending a session, update `STATUS.md`, `TASKS.md`, and append an entry to
`..\project_status\SESSION_LOG.md`. Record durable decisions in
`..\project_status\MEMORY.md` or a new ADR.

## Rules

- This project is **local-first**. Do not add network calls to the redaction
  path unless they are opt-in and covered by the token ledger.
- Core stack is Python 3.12, managed with `uv`. Use `uv run ...` for all commands.
- Distribution name is `blinker-redact`; import name is `blinker_redact`.
  Never import `blinker` (unrelated PyPI package).
- Every pipeline change needs a test with **synthetic** PII fixtures only. Never
  commit real personal data.
- Default redaction is opaque fill. Verification must re-read the output.
- Heavy dependencies (OCR, PDF, semantic, LLM) are optional extras and must be
  lazy-imported so the base install stays light.
- Manifests must not contain raw detected text unless `capture_text` is enabled.

## Quick commands

```powershell
uv sync --extra dev --extra ocr
uv run bkr models download
uv run bkr redact shot.png --profile screenshot-default
uv run pytest
uv run bkr benchmark
```
