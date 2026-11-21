# Architecture decision records

These records capture decisions that affect safety, output format,
dependencies, or public behavior. They are historical: later ADRs may supersede
earlier ones. When a decision changes, add a new record and link both rather than
rewriting the old one.

| ADR | Decision | Status |
|---|---|---|
| [ADR-001](ADR-001-python-core.md) | Python core with thin adapters | accepted |
| [ADR-002](ADR-002-redaction-strategy.md) | Opaque fill by default, verification mandatory | accepted |
| [ADR-003](ADR-003-naming.md) | Distribution name `blinker-redact` | accepted |
| [ADR-004](ADR-004-ocr-backends.md) | RapidOCR v3 PP-OCRv6 tiny by default | accepted |
| [ADR-005](ADR-005-verification-modes.md) | Full vs region verification | accepted |
| [ADR-006](ADR-006-pdf-rebuild.md) | PDFs are rasterized and rebuilt | accepted |
| [ADR-007](ADR-007-mrz-parser.md) | MRZ parser for passports and ID cards | accepted |

## Planned decisions

The following areas will need ADRs before implementation:

- semantic person-name/address detection and its model/licensing footprint;
- signature and license-plate detectors;
- MCP transport, authentication, and lifecycle;
- optional cloud LLM span classification and token budgets;
- web UI upload/storage model and bulk job isolation.
