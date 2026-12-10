# Blinker documentation

Blinker (`blinker-redact`) is a local-first PII redaction engine for images,
browser screenshots, scanned documents and ID cards, photos, and PDFs. It runs
on CPU, needs no network at redaction time, and can be driven from a shell, a
Python process, or an agent.

This directory is the complete reference. Every capability that exists in
version 0.1.0 is documented here; planned work is always marked **planned** so
it cannot be mistaken for shipped behavior.

## Start here

| Document | Read it when you want to... |
|---|---|
| [Getting started](getting-started.md) | install, download models, run a first redaction |
| [Web GUI](web-gui.md) | use the local browser interface for profiles, single files, and batch runs |
| [CLI reference](cli-reference.md) | look up every command, option, default, and JSON field |
| [Profiles](profiles.md) | choose or write a profile and override entities per task |
| [Entities](entities.md) | see all 27 entities, how each is detected, and current limitations |
| [Configuration](configuration.md) | write or edit YAML, set environment variables, change actions |
| [Output and verification](output-and-verification.md) | understand manifests, task statuses, leaks, and the usage ledger |
| [PDF](pdf.md) | redact scanned or digital PDFs safely |
| [Workflows](workflows.md) | copy end-to-end recipes for common jobs |
| [Integration](integration.md) | call Blinker from Python or another agent |
| [Performance](performance.md) | interpret latency numbers and choose speed/accuracy tradeoffs |
| [Security model](security.md) | understand what is guaranteed, what is stripped, and what is not |
| [Troubleshooting](troubleshooting.md) | fix an error or an unexpected status |
| [Development](development.md) | add an entity, detector, or profile; run tests |
| [Architecture decisions](adr/README.md) | see why the pipeline is built this way |

## For agents

If you are an automated agent, the shortest reliable contract is:

1. Use a long-running Python process, the stdio MCP server, or the web GUI,
   not a fresh `bkr` process per screenshot. Cold start is roughly 5 seconds; a
   warm redaction is roughly 1 second for 1080p.
2. Pick a profile: `screenshot-default` or `browser-agent` for screenshots,
   `documents-strict` for IDs and scans, `photo-standard` for camera photos,
   `financial` for statements, `faces-only` for maximum speed.
3. Call `preview` first when you need to know what would be redacted; it writes
   nothing and stores no task row.
4. Redact and then inspect `status`, `verification.status`, and `warnings` in
   the returned object or JSON. A successful CLI exit code does **not** mean
   the output is leak-free; `status: "leak_detected"` still exits 0 so callers
   can inspect the artifact.
5. Only pass the redacted artifact downstream. Never pass the original.
6. Treat `partial`, `skipped`, and `completed` as weaker than `verified`.

See [Integration](integration.md) for runnable Python and subprocess examples.

## Version

Documentation corresponds to `blinker-redact 0.1.0` (Phase 1 complete, Phase 2
in progress). Behavior marked **planned** does not exist yet.
