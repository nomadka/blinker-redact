# Integration

Blinker is designed to be a sub-agent service: another agent takes a
screenshot or receives a document, asks Blinker to redact it, then passes only
the redacted artifact downstream. This page covers the Python API, subprocess
integration, lifecycle guidance, and the MCP surface.

## Python API

The pipeline is importable without the CLI. The modules used here are stable
enough for integration in 0.1.x; the data contracts are Pydantic models.

### Minimal example

```python
from pathlib import Path

from blinker_redact.config import finalize_profile, load_profile
from blinker_redact.engine import RedactionEngine

profile = finalize_profile(load_profile("screenshot-default"))
engine = RedactionEngine(profile)

result = engine.redact("shot.png", "shot.redacted.png")
print(result.status.value)                  # verified | completed | leak_detected
print(result.verification.status)           # verified | partial | skipped | leak_detected
print(len(result.detections), "detections")
print(result.manifest_path)
```

`load_profile` accepts a name or a path. `finalize_profile` resolves entity
actions that inherit the profile-level action. `RedactionEngine.__init__` also
finalizes, so calling it twice is harmless.

### Per-task overrides

```python
from blinker_redact.config import apply_overrides, finalize_profile, load_profile

profile = finalize_profile(
    apply_overrides(
        load_profile("documents-strict"),
        enable=["iban", "mac_address"],
        disable=["vin"],
        thresholds={"face": 0.85},
    )
)
engine = RedactionEngine(profile)
```

`apply_overrides` validates names and values and raises `ConfigError` on
mistakes. It does not persist anything.

### Warm up once

```python
engine = RedactionEngine(profile)
engine.warmup()
```

`warmup()` initializes the OCR engine (if any text entity is enabled) and runs a
blank image through enabled face/QR/MRZ detectors. In a long-running process,
call it at startup so the first user task does not pay model initialization.

Model initialization costs roughly 1–2 seconds. Importing the package costs
roughly 1 second. A warm image task is roughly 1 second at 1080p.

### Preview

```python
result = engine.preview("shot.png", capture_text=False)
for detection in result.detections:
    print(detection.entity, detection.box, detection.source)
```

`preview` does not write output, manifest, or ledger rows. It sets
`verification.status = "skipped"`. With `capture_text=True`, `detection.text`
contains the matched string; treat the process memory and any logs as
sensitive.

### Redact with explicit switches

```python
result = engine.redact(
    "shot.png",
    "clean.png",
    capture_text=False,
    verify=True,       # None = profile setting
    manifest=True,     # None = profile setting
)
```

`verify` and `manifest` are tri-state: `None` uses the profile, `True` or
`False` overrides it for this call.

### PDFs

```python
result = engine.redact_pdf(
    "scan.pdf",
    "scan.clean.pdf",
    dpi=300,
    verify=True,
    manifest=True,
)
print(result.pages, "pages")
```

The `[pdf]` extra must be installed. PDF processing is sequential in 0.1.0.

### Results

`TaskResult` fields:

| Field | Type | Meaning |
|---|---|---|
| `task_id` | str | unique id |
| `status` | enum | `verified`, `completed`, `leak_detected`, `failed` |
| `profile` | str | profile name |
| `input_path`, `output_path`, `manifest_path` | str or null | artifact paths |
| `width`, `height`, `pages` | int | dimensions and page count |
| `detections` | list | redaction boxes |
| `verification` | object | enabled/status/checked_entities/leaks |
| `usage` | object | token and compute accounting |
| `timings_ms` | dict | per-stage timings |
| `warnings` | list[str] | skipped detectors, fallbacks, ledger failures |

`Detection` fields:

| Field | Meaning |
|---|---|
| `entity` | catalog or custom entity name |
| `box` | normalized `Box(x, y, w, h)`, all 0–1 |
| `confidence` | detector confidence (OCR score for regex) |
| `source` | detector identifier |
| `action` | fill/blur/pixelate used for this box |
| `text` | matched text only when capture is enabled |
| `meta` | detector metadata; `page` for PDFs, `mrz_format` for MRZ |

`Box` helpers include `x2`, `y2`, `to_pixels(width, height, margin_px)`,
`iou`, `contains`, and `union`.

### Error handling

```python
from blinker_redact.errors import BlinkerError, ConfigError, DetectorUnavailable, InputError

try:
    result = engine.redact("shot.png", "clean.png")
except InputError as exc:
    ...  # unreadable input, unsupported format, output == input
except DetectorUnavailable as exc:
    ...  # missing extra or model
except ConfigError as exc:
    ...  # bad profile or override
except BlinkerError as exc:
    ...  # other Blinker failures
```

A detector failure during a task is caught by the engine and recorded in
`warnings`; it does not abort the whole task unless it prevented output. Missing
OCR is also a warning, which means no text entities run. Always inspect warnings.

## Lifecycle and concurrency

- **Reuse one engine** per profile in a long-running process. It caches detector
  instances and their models.
- **The OCR engine is process-wide.** RapidOCR and Windows OCR calls are
  serialized with locks. Parallel tasks in threads will contend on OCR; process
  parallelism scales better if you need throughput.
- **Profiles are immutable after construction.** Build a new engine for a
  different profile or different overrides. Do not mutate `engine.profile`.
- **Warm up at startup**, not per request.
- **Memory:** each task holds the input image, a BGR copy, and the output image.
  4K screenshots and 300 DPI A4 pages are the practical upper bound for a small
  worker.
- The usage ledger opens a short-lived SQLite connection per task; concurrent
  writers are serialized by SQLite. Ledger failures become warnings.

A simple worker pattern:

```python
import json
import sys

from blinker_redact.config import finalize_profile, load_profile
from blinker_redact.engine import RedactionEngine

profile = finalize_profile(load_profile("browser-agent"))
engine = RedactionEngine(profile)
engine.warmup()

for line in sys.stdin:
    job = json.loads(line)
    result = engine.redact(job["input"], job["output"])
    print(
        json.dumps(
            {
                "task_id": result.task_id,
                "status": result.status.value,
                "verification": result.verification.status,
                "output": result.output_path,
                "warnings": result.warnings,
            }
        ),
        flush=True,
    )
```

This pattern keeps models warm and is suitable for an agent supervisor that
pipes jobs over stdin/stdout.

## Calling the CLI from another process

Use `--json` and parse stdout. Do not parse the human-readable table.

```powershell
uv run bkr redact shot.png -o clean.png --profile browser-agent --json
```

```python
import json
import subprocess

completed = subprocess.run(
    [
        "uv", "run", "bkr", "redact",
        "shot.png", "-o", "clean.png",
        "--profile", "browser-agent",
        "--json",
    ],
    capture_output=True,
    text=True,
    check=False,
)
if completed.returncode != 0:
    raise RuntimeError(completed.stderr)

result = json.loads(completed.stdout)[0]
if result["status"] == "leak_detected":
    raise RuntimeError("Redaction leak detected; do not share the output")
```

Important CLI semantics:

- stdout is one JSON array, even for one input.
- errors go to stderr and exit code 1.
- `leak_detected` exits 0; inspect `status` and `verification.status`.
- A fresh process pays ~5 seconds of startup. Batch files through the Python API
  or a worker process instead.

## Agent contract

A reliable agent should follow this contract:

1. **Capture or receive** the artifact and write it to a private temp path.
2. **Choose a profile** appropriate to the content, or use the user's explicit
   profile.
3. **Redact** using a warm engine. Never send the original onward.
4. **Check the result**:
   - `status == "verified"` is the target.
   - `status == "completed"` with verification `partial` means an enabled
     detector is missing; inspect the warnings and decide whether that gap
     matters.
   - `status == "completed"` with verification `skipped` means nothing was
     checked; treat as unverified.
   - `status == "leak_detected"` means stop and do not share.
5. **Pass only the output path** to the next step, not the manifest, unless the
   consumer needs an audit record.
6. **Delete the original** according to your retention policy if it is no longer
   needed. Blinker does not delete inputs.

The manifest is an audit record, not a sharing format. It contains paths and
boxes; with `--capture-text` it contains raw PII.

## MCP server and browser helper

The stdio MCP server ships as `blinker-mcp` with the `[mcp]` extra. It keeps a
warm engine and exposes ten tools: `redact_url`, `redact_image`,
`extract_dom_tree`, `preview_detections`, `list_profiles`, `get_profile`,
`save_profile`, `verify_redaction`, `usage_report`, and `redact_batch`. Tools
return the same `TaskResult` schema as the Python API.

The local browser interface ships as `blinker-gui` with the `[gui]` extra; see
[Web GUI](web-gui.md). The Playwright DOM helper and the interactive manual
harness are included as well.

Still planned:

- a packaged OpenCode `blinker-redactor` sub-agent definition;
- an HTTP MCP transport (the current server is stdio only);
- multi-user hosting and job isolation for a shared web deployment.

The Python API, CLI, stdio MCP server, and local GUI are the supported
integration surfaces today.

## Token accounting

All local detectors report zero tokens. `TaskResult.usage.compute_ms` is
populated, and the ledger records per-task compute time. When optional LLM
detectors are added, they will write input/output/cached tokens, cost, and
latency into the same ledger via the `llm_calls` table. Integrators can already
read the fields; they will remain zero for local-only tasks.

## Versioning and API stability

- The CLI flags and JSON field names are the public contract for agents.
- `TaskResult`, `Detection`, `Box`, and `VerificationResult` are Pydantic models
  and serialize with stable field names.
- Internal modules such as `engine.py` and detector classes may change between
  minor versions, but the documented call signatures will be preserved or
  called out in the changelog.
- Manifests carry `schema_version: 1`; consumers should check it before parsing.
