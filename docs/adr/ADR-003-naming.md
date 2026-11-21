# ADR-003: Distribution name `blinker-redact`

Status: accepted (2026-11-19)

## Context

The product is Blinker, but `blinker` is already an established PyPI distribution (a Flask dependency). Publishing or installing under that name would collide and confuse dependency resolution.

## Decision

- PyPI distribution: `blinker-redact`
- Python import package: `blinker_redact`
- CLI commands: `blinker-redact`, alias `bkr`
- MCP server ID: `blinker-redact`
- OpenCode sub-agent: `blinker-redactor`
- npm helper: `blinker-redact-playwright` (scope `@blinker-redact` only if available)
- Docker images: `blinker-redact:cpu`, optional `blinker-redact:gpu`
- Repo directory name remains `blinker`; no folder rename required.

## Consequences

- Users must not `import blinker` for this project; docs and examples always use `blinker_redact`.
- Naming is recorded in README, pyproject, MCP config, and agent prompts.
