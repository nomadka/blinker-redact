# Development

## Repository layout

```text
blinker/
├─ AGENTS.md                 # contributor and agent instructions
├─ pyproject.toml            # package, extras, tooling
├─ uv.lock                   # pinned environment
├─ README.md                 # project entry point
├─ docs/                     # this documentation
│  └─ adr/                   # architecture decision records
├─ src/blinker_redact/
│  ├─ cli.py                 # Typer CLI
│  ├─ engine.py              # pipeline shared by all front ends
│  ├─ config.py              # profile schema, merging, overrides
│  ├─ catalog.py             # entity metadata for discovery
│  ├─ types.py               # Box, Detection, TaskResult, ...
│  ├─ imaging.py             # load/normalize/save, metadata stripping
│  ├─ redaction.py           # fill/blur/pixelate
│  ├─ verify.py              # full and region verification
│  ├─ manifest.py            # JSON manifest
│  ├─ usage.py               # SQLite ledger
│  ├─ pdf.py                 # rasterize + image-only rebuild
│  ├─ benchmark.py           # synthetic latency harness
│  ├─ paths.py               # home/model/profile/db resolution
│  ├─ detectors/
│  │  ├─ ocr.py              # RapidOCR / Windows OCR
│  │  ├─ regex.py            # text patterns and validators
│  │  ├─ face.py             # YuNet + Haar fallback
│  │  ├─ qr.py               # Aruco + tiled fallback
│  │  ├─ mrz.py              # ICAO 9303 parser
│  │  └─ base.py             # ImageContext and detector protocol
│  └─ configs/profiles/      # built-in YAML profiles
└─ tests/                    # unit and synthetic end-to-end tests
```

## Commands

```powershell
# Environment
uv sync --extra dev --extra ocr --extra pdf

# Tests
uv run pytest
uv run pytest -q
uv run pytest tests/test_mrz.py -v

# Lint
uv run ruff check src tests
uv run ruff check --fix src tests

# Type checking (mypy is configured but not enforced by default)
uv run mypy src

# CLI smoke tests
uv run bkr --help
uv run bkr entities
uv run bkr profiles
uv run bkr benchmark -n 3

# Model
uv run bkr models download
```

The test suite is designed to run without network access. Tests that need OCR
or model weights may skip when the optional packages are absent. The goal is
that `uv run pytest` passes on a machine with `--extra dev --extra ocr`; PDF
tests need `--extra pdf`.

## Testing rules

- **Synthetic PII only.** Never commit a real ID, passport, card number, phone
  number, address, or screenshot of a person. Use generated text and obvious
  test values (`alice@example.com`, `4111 1111 1111 1111`).
- Fixtures live in `tests/`; generated images go to `tmp_path`.
- Tests must not write to the real user home or ledger. The autouse fixture in
  `tests/conftest.py` redirects `BLINKER_REDACT_HOME`, the model directory, and
  the database to a temporary directory.
- Add a regression test for every pipeline change. Detector changes need a
  positive case and a negative/false-positive case where relevant.
- Verification tests should confirm that the test can actually detect a leak;
  a test that only asserts “no exception” is not enough.
- Slow model-loading tests are marked `slow` where applicable.

## Adding a text entity

1. Add a regex and optional validator in `detectors/regex.py`:

```python
"my_id": (r"\bMY-\d{6}\b", None),
```

2. Add the entity to `configs/profiles/base.yaml` with `enabled: false`,
   `detector: ocr_regex`, `pattern: my_id`, and a description.
3. Add a category mapping in `catalog.py` if it is a new category.
4. Add tests in `tests/test_regex.py` with positive, invalid, and near-miss
   strings.
5. If a built-in profile should enable it, add it there and document it in
   `docs/profiles.md` and `docs/entities.md`.
6. Run `uv run pytest` and `uv run ruff check src tests`.

For one-off formats, users can add a custom profile entity without code. A
built-in entity is warranted when it is broadly useful and testable.

## Adding a detector

A detector implements the protocol in `detectors/base.py`:

```python
class MyDetector:
    name = "my_detector"

    def available(self) -> bool: ...

    def detect(self, ctx: ImageContext) -> list[Detection]: ...
```

Guidelines:

- Read `ctx.bgr` (BGR NumPy array), `ctx.width`, `ctx.height`. Use `ctx.image`
  (PIL RGB) for PIL-based work.
- Reuse `ctx.ocr_spans` instead of running OCR again.
- Return normalized `Box` objects via `Box.from_pixels` or `Box.from_points`.
- Set `source` to a stable identifier and put useful, non-PII metadata in
  `meta`. Raw text belongs only in `detection.text` when
  `ctx.capture_text` is true.
- Do not raise for a normal miss. Raise `DetectorUnavailable` for missing
  optional dependencies or models, and let the engine convert per-detector
  failures into warnings.
- Lazy-import heavy dependencies inside the class or constructor so the base
  import stays light.
- Add a model download path and checksum to `docs/artifacts` or
  `bkr models download` if needed.
- Wire it in `engine._detector_for` and add the detector name to the
  `_UNIMPLEMENTED` map removal (and profile docs).
- Update verification if the detector needs an independent recheck.
- Add tests with synthetic fixtures and a benchmark note if it is on the hot
  path.
- Record the design decision in `docs/adr/` if it changes safety or output
  semantics.

## Adding a profile

1. Create `src/blinker_redact/configs/profiles/NAME.yaml` (or a user profile).
2. Start with `extends: base` or an existing profile.
3. Enable only the entities the task needs.
4. Choose `verification.mode` deliberately: `full` for documents, `regions` for
   screenshots/photos.
5. Add the profile to the table in `docs/profiles.md`, the coverage matrix, and
   (if behavior is notable) the getting-started guidance.
6. Add a configuration test if the profile has non-obvious invariants (for
   example, documents must use full verification).
7. Run `uv run bkr profiles --show NAME` to confirm the merged result.

## Documentation expectations

- Every user-visible option needs a reference entry and an example.
- Planned features are marked **planned** and never described as working.
- Privacy caveats are repeated where users will encounter them: capture-text,
  manifests, partial verification, best-effort detection.
- Keep commands copy-pasteable and platform-neutral; call out PowerShell vs
  POSIX differences.
- Update `docs/entities.md`, `docs/profiles.md`, and `docs/cli-reference.md`
  together when behavior changes.

## Architecture decisions

Design decisions that affect safety, output format, or dependencies are recorded
in `docs/adr/`. Each ADR states context, decision, and consequences. Add a new
one rather than rewriting history when a decision changes; supersede the old
ADR and link both.

Current ADRs:

- [ADR-001: Python core with thin adapters](adr/ADR-001-python-core.md)
- [ADR-002: Opaque fill by default, verification mandatory](adr/ADR-002-redaction-strategy.md)
- [ADR-003: Distribution name](adr/ADR-003-naming.md)
- [ADR-004: OCR backends](adr/ADR-004-ocr-backends.md)
- [ADR-005: Full vs region verification](adr/ADR-005-verification-modes.md)
- [ADR-006: PDFs are rasterized and rebuilt](adr/ADR-006-pdf-rebuild.md)
- [ADR-007: MRZ parser](adr/ADR-007-mrz-parser.md)

## Release checklist

- [ ] `uv run pytest` passes.
- [ ] `uv run ruff check src tests` passes.
- [ ] `uv run bkr --help`, `entities`, `profiles`, and a smoke redaction work.
- [ ] Documentation reflects new flags, entities, profiles, and limitations.
- [ ] No real personal data or manifests in the tree (`git status`, `git diff`).
- [ ] `manual_test/`, `out/`, `.venv/`, models, and caches are ignored.
- [ ] Version bumped in `pyproject.toml` and `__init__.py`.
- [ ] `CHANGELOG.md` updated.
- [ ] Build the wheel and install it into a clean environment:

```powershell
uv build
uv venv .venv-smoke
uv pip install --python .venv-smoke\Scripts\python.exe dist\blinker_redact-*.whl
.venv-smoke\Scripts\bkr.exe --help
```

## Local artifacts

The repository `.gitignore` excludes:

- `.venv/`, caches, and build outputs;
- `out/` and generated `*.redacted.*` files;
- `*.manifest.json`;
- downloaded `models/*.onnx`;
- `manual_test/` (a user-maintained manual testing directory).

Keep it that way. Never commit a real document or a manifest that contains
personal data, even in a branch you intend to delete.
