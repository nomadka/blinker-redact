# ADR-001: Python core with thin adapters

Status: accepted (2026-11-19)

## Context

Blinker must detect PII in pixels (OCR, faces, QR, plates) and integrate with agents written in other languages. The strongest CPU CV/OCR tooling is Python. Agent orchestrators (OpenCode, Claude, custom) can consume MCP regardless of language.

## Decision

- Core engine and CLI in Python 3.12.
- MCP server in Python exposes the same Pydantic schemas.
- TypeScript used only for the Playwright helper, generated SDK, and web UI.
- CLI, HTTP, MCP, and SDK all call one pipeline; no duplicated detection logic.

## Consequences

- Best model availability and simplest ONNX deployment.
- Requires Python tooling in agent environments; mitigated by Docker image and `uvx`-style invocation.
- Heavy models remain optional extras so the base install stays small.
