# Web GUI

Blinker ships a local web interface for people who would rather not type
commands. It exposes the same profiles, detectors, verification, and batch
engine as the CLI, runs on `127.0.0.1`, and makes no network calls.

## Launch

```powershell
uv sync --extra gui
uv run blinker-gui
```

The command prints the address, normally `http://localhost:8080`. Keep the
terminal running; if you close the browser tab, reopen the same address.

| Option | Meaning |
|---|---|
| `--host` | Interface to bind, default `127.0.0.1` |
| `--port`, `-p` | Port to listen on, default `8080` |
| `--browser` / `--no-browser` | Open a browser automatically (default on) |
| `--reload` | Restart on source changes while developing |

Only one person should use an instance at a time. Do not expose the port to a
network: the API has no authentication and is intended for the local machine.

## Screenshots

| Profiles | Single file |
|:---:|:---:|
| ![Profiles page](images/gui-profiles.png) | ![Single file page](images/gui-single-file.png) |

| Batch filters | Filter explanations |
|:---:|:---:|
| ![Batch filters](images/gui-batch-filters.png) | ![Filter example popup](images/gui-filter-example.png) |

![Documentation in dark mode](images/gui-documentation-dark.png)

## Profiles

The **Profiles** page lists every shipped profile and every custom profile in
`~/.blinker-redact/profiles/`.

- **Copy & customize** starts from a built-in profile. The copy is fully
  editable; the built-in original never changes.
- **New profile** starts from `base` or another profile you choose.
- Each entity card shows a plain-language description, an example, the
  recommended confidence threshold, and a fill/blur/pixelate choice.
- Custom profiles can be edited or deleted later. Built-in names are reserved.
- A broken YAML file is shown with an error so it can be deleted instead of
  silently disappearing.

Saving a custom profile writes the full merged configuration, not just the
differences. That keeps the file valid even if a base profile changes later.
See [Profiles](profiles.md) for the YAML reference.

## Single file

Drop an image or PDF onto the upload area, choose a profile, and select
**Redact file**. Blinker processes the file in memory and returns:

- the redacted image or PDF as a download;
- the entities that were found, with confidence scores;
- the task status and verification result.

**Capture detected text** is off by default. When enabled, the manifest stores
the raw detected strings. Leave it off unless you specifically need that audit
detail.

If verification reports a possible leak, inspect the output before sharing it.
See [Output and verification](output-and-verification.md).

## Batch redaction

Point the page at an input folder and an output folder. Blinker discovers
supported files, redacts them in a deterministic path order, and mirrors the
folder structure under the output folder.

### Recursion and depth

**Include subfolders** is off by default. Turning it on reveals **Maximum folder
depth**:

- empty means walk every level;
- `0` reads only the files directly in the chosen folder;
- `1` reads the chosen folder and its immediate subfolders.

**Skip files that already exist in the output** is on by default so a long run
can be resumed safely.

### Optional filters

Filters are opt-in. With no filters, every supported file in scope is
processed. Add only the filters you need; each one explains itself and includes
an example.

| Filter | What it does | Example |
|---|---|---|
| Include file names | Only files matching one of these glob patterns | `invoice_*.png, scan-2026-*.pdf` |
| Exclude file names | Skip files matching any of these glob patterns | `*_draft.png, *backup*` |
| Include regex | Only files whose whole name matches a regular expression | `^scan-\d{4}\.pdf$` |
| Exclude regex | Skip files whose name matches a regular expression | `(?i)backup` |
| Modified after | Only files changed after a moment | `2026-01-01 09:00` |
| Modified before | Only files changed before a moment | `2025-12-31 18:00` |
| Limit file count | Stop after this many matched files | `100` |

Filters change *which files are attempted*. They never change how detected
content is covered or verified. The CLI exposes the same options; see
[CLI reference](cli-reference.md).

## Documentation

The **Documentation** page mirrors this directory. Use the search box to find a
topic, the list to open a page, and **On this page** to jump within long
documents. Links between documents stay inside the app; external links open in
a new tab.

## Appearance

The theme button switches between light and dark mode. The choice is stored in
the browser and survives reloads. The layout also adapts to narrow screens,
including a slide-out navigation panel.

## Privacy

- Files are read by the local Python process, not uploaded to a service.
- The server binds to `127.0.0.1` by default.
- Manifests and outputs are written where you ask them to be written.
- No telemetry or network calls happen during redaction.

See [Security model](security.md) for the full guarantee and its limits.

## Limitations

- The browser cannot open a native folder picker for the server's filesystem;
  type the input and output paths.
- Verification is best-effort detection, not a formal anonymization proof.
- The GUI is a convenience layer over the CLI. Long or scripted runs should use
  `bkr batch` or the Python API instead.

## See also

- [Getting started](getting-started.md)
- [Profiles](profiles.md)
- [Entities](entities.md)
- [CLI reference](cli-reference.md)
