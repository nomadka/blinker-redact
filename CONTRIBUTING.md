# Contributing

Thanks for helping improve Blinker. The project is local-first and safety-first:
a wrong redaction is worse than a slow one.

## Setup

```powershell
uv sync --extra dev --extra ocr --extra pdf
uv run bkr models download
uv run pytest
uv run ruff check src tests
```

## Rules

- **Synthetic PII only.** Never use or commit a real ID, passport, card number,
  address, private screenshot, or manifest containing personal data.
- Use Python 3.12 and `uv run ...` for all commands.
- Keep heavy dependencies (OCR, PDF, semantic, LLM) behind optional extras and
  lazy imports so the base install stays light.
- Every pipeline change needs a regression test. Verification changes must
  prove they can detect a leak, not only that they do not crash.
- Default redaction stays opaque fill. Blur and pixelate remain opt-in.
- Manifests must not contain raw detected text unless `--capture-text` is set.
  The same applies to detector `meta` fields.
- Update the docs when behavior, flags, profiles, entities, or limitations
  change. Planned features must be marked planned.
- Read `AGENTS.md` for the maintainer workflow before starting.

## Pull requests

Include:

- what changed and why;
- the exact commands used to test;
- sample output or a manifest with synthetic data if behavior changed;
- any new safety tradeoff, documented in `docs/` and possibly an ADR.

## Architecture decisions

Decisions affecting safety, output format, dependencies, or public contracts
need an ADR in `docs/adr/`. Add a new record; do not rewrite accepted history.

## Documentation

The documentation set is the product contract for users and agents. Keep the
README short, put details in `docs/`, and cross-link related pages. Run a smoke
test of every command you document.
