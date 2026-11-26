"""Command-line interface for blinker-redact."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from . import __version__
from .catalog import catalog
from .config import (
    apply_overrides,
    finalize_profile,
    list_profiles,
    load_profile,
    parse_name_list,
    parse_thresholds,
)
from .engine import RedactionEngine
from .errors import BlinkerError
from .paths import model_dir
from .types import TaskResult

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    rich_markup_mode="rich",
    help="Local-first PII redaction for images and screenshots.",
)
models_app = typer.Typer(no_args_is_help=True, help="Manage local model weights.")
app.add_typer(models_app, name="models")

console = Console()
err_console = Console(stderr=True)

YUNET_FILENAME = "face_detection_yunet_2023mar.onnx"
YUNET_URL = (
    "https://github.com/opencv/opencv_zoo/raw/main/models/"
    "face_detection_yunet/face_detection_yunet_2023mar.onnx"
)


# --------------------------------------------------------------------------- helpers
def _load_profile(
    name: str,
    enable: str | None = None,
    disable: str | None = None,
    thresholds: list[str] | None = None,
):
    profile = load_profile(name)
    return finalize_profile(
        apply_overrides(
            profile,
            enable=parse_name_list(enable),
            disable=parse_name_list(disable),
            thresholds=parse_thresholds(thresholds),
        )
    )


def _resolve_outputs(inputs: list[Path], output: Path | None) -> list[tuple[Path, Path]]:
    if output is None:
        return [
            (item, item.with_name(f"{item.stem}.redacted{item.suffix}")) for item in inputs
        ]

    as_directory = output.is_dir() or (len(inputs) > 1) or (not output.suffix)
    if as_directory:
        output.mkdir(parents=True, exist_ok=True)
        return [
            (item, output / f"{item.stem}.redacted{item.suffix}") for item in inputs
        ]

    if len(inputs) > 1:
        raise BlinkerError("With multiple inputs, --output must be a directory")
    return [(inputs[0], output)]


def _print_json(data) -> None:
    typer.echo(json.dumps(data, indent=2, default=str))


def _print_result_table(results: list[TaskResult]) -> None:
    table = Table(title="Redaction results", show_lines=False)
    table.add_column("Input", overflow="fold")
    table.add_column("Status", no_wrap=True)
    table.add_column("Entities", justify="right")
    table.add_column("Time", justify="right")
    table.add_column("Tokens", justify="right")
    table.add_column("Output", overflow="fold")
    colour = {
        "verified": "green",
        "completed": "yellow",
        "leak_detected": "red",
        "failed": "red",
    }
    for result in results:
        status = result.status.value
        entities = ", ".join(sorted({d.entity for d in result.detections})) or "-"
        table.add_row(
            Path(result.input_path).name,
            f"[{colour.get(status, 'white')}]{status}[/]",
            entities,
            f"{result.timings_ms.get('total_ms', 0):.0f} ms",
            str(result.usage.total_tokens),
            result.output_path or "-",
        )
    console.print(table)


def _handle_error(exc: Exception) -> None:
    err_console.print(f"[red]Error:[/] {exc}")
    raise typer.Exit(code=1)


# --------------------------------------------------------------------------- commands
@app.command()
def redact(
    inputs: list[Path] = typer.Argument(..., exists=True, dir_okay=False, help="Images to redact."),
    output: Path | None = typer.Option(
        None, "--output", "-o", help="Output file, or directory for multiple inputs."
    ),
    profile_name: str = typer.Option(
        "screenshot-default", "--profile", "-p", help="Profile name or path to a YAML file."
    ),
    enable: str | None = typer.Option(
        None, "--enable", help="Comma-separated entity names to enable."
    ),
    disable: str | None = typer.Option(
        None, "--disable", help="Comma-separated entity names to disable."
    ),
    threshold: list[str] = typer.Option(
        None, "--threshold", "-t", help="Per-entity threshold, e.g. face=0.8 (repeatable)."
    ),
    verify: bool = typer.Option(
        True, "--verify/--no-verify", help="Re-read the output and check for leaks."
    ),
    manifest: bool = typer.Option(
        True, "--manifest/--no-manifest", help="Write a JSON manifest next to each output."
    ),
    capture_text: bool = typer.Option(
        False, "--capture-text", help="Store matched text in the manifest (off by default)."
    ),
    dpi: int = typer.Option(
        200, "--dpi", min=36, max=600, help="Rasterization DPI for PDF inputs."
    ),
    json_output: bool = typer.Option(False, "--json", help="Machine-readable output."),
) -> None:
    """Redact one or more images or PDFs."""
    try:
        resolved_profile = _load_profile(profile_name, enable, disable, threshold)
        engine = RedactionEngine(resolved_profile)
        pairs = _resolve_outputs(inputs, output)
        results: list[TaskResult] = []
        for source, destination in pairs:
            if not json_output:
                console.print(f"Redacting [cyan]{source}[/] -> [cyan]{destination}[/]")
            if source.suffix.lower() == ".pdf":
                results.append(
                    engine.redact_pdf(
                        source,
                        destination,
                        dpi=dpi,
                        capture_text=capture_text,
                        verify=verify,
                        manifest=manifest,
                    )
                )
            else:
                results.append(
                    engine.redact(
                        source,
                        destination,
                        capture_text=capture_text,
                        verify=verify,
                        manifest=manifest,
                    )
                )
    except BlinkerError as exc:
        _handle_error(exc)
        return

    if json_output:
        _print_json([result.model_dump(mode="json") for result in results])
        return

    _print_result_table(results)
    for result in results:
        if result.warnings:
            console.print(Panel("\n".join(result.warnings), title="Warnings", style="yellow"))
        if result.status.value == "leak_detected":
            console.print(
                Panel(
                    "Verification found surviving PII. Inspect the manifest and increase "
                    "the redaction margin or thresholds.",
                    title="Leak detected",
                    style="red",
                )
            )
        console.print(f"Manifest: [dim]{result.manifest_path or 'disabled'}[/]")


@app.command()
def preview(
    inputs: list[Path] = typer.Argument(..., exists=True, dir_okay=False),
    profile_name: str = typer.Option("screenshot-default", "--profile", "-p"),
    enable: str | None = typer.Option(None, "--enable"),
    disable: str | None = typer.Option(None, "--disable"),
    threshold: list[str] = typer.Option(None, "--threshold", "-t"),
    show_text: bool = typer.Option(False, "--show-text", help="Include matched text."),
    json_output: bool = typer.Option(True, "--json/--table", help="Output format."),
) -> None:
    """Detect PII without writing files."""
    try:
        resolved_profile = _load_profile(profile_name, enable, disable, threshold)
        engine = RedactionEngine(resolved_profile)
        results = [
            engine.preview(source, capture_text=show_text) for source in inputs
        ]
    except BlinkerError as exc:
        _handle_error(exc)
        return

    if json_output:
        payload = [result.model_dump(mode="json") for result in results]
        _print_json(payload)
        return

    for result in results:
        table = Table(title=f"{result.input_path} — {len(result.detections)} detections")
        table.add_column("Entity")
        table.add_column("Confidence", justify="right")
        table.add_column("Box (x, y, w, h)")
        if show_text:
            table.add_column("Text")
        for detection in result.detections:
            row = [
                detection.entity,
                f"{detection.confidence:.2f}",
                f"{detection.box.x:.3f}, {detection.box.y:.3f}, "
                f"{detection.box.w:.3f}, {detection.box.h:.3f}",
            ]
            if show_text:
                row.append(detection.text or "")
            table.add_row(*row)
        console.print(table)
        if result.warnings:
            console.print(Panel("\n".join(result.warnings), title="Warnings", style="yellow"))


@app.command("entities")
def entities_command() -> None:
    """List supported PII entities."""
    table = Table(title="Blinker entity catalog")
    table.add_column("Entity", style="cyan")
    table.add_column("Category")
    table.add_column("Detector")
    table.add_column("Default")
    table.add_column("Description", overflow="fold")
    for item in catalog():
        table.add_row(
            item.name,
            item.category,
            item.detector,
            "on" if item.default_enabled else "off",
            item.description,
        )
    console.print(table)


@app.command("profiles")
def profiles_command(
    show: str | None = typer.Option(None, "--show", help="Print a profile definition."),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """List or inspect profiles."""
    try:
        if show:
            profile = load_profile(show)
            if json_output:
                _print_json(profile.model_dump(mode="json"))
            else:
                console.print_json(profile.model_dump_json(indent=2))
            return

        table = Table(title="Blinker profiles")
        table.add_column("Name", style="cyan")
        table.add_column("Description", overflow="fold")
        for name in list_profiles():
            table.add_row(name, load_profile(name).description)
        if json_output:
            _print_json(list_profiles())
            return
        console.print(table)
    except BlinkerError as exc:
        _handle_error(exc)


@app.command("usage")
def usage_command(
    limit: int = typer.Option(20, "--limit", "-n", min=1, max=500),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Show token and compute usage from the local ledger."""
    from .usage import summary

    data = summary(limit=limit)
    if json_output:
        _print_json(data)
        return

    totals = data["totals"]
    console.print(
        Panel(
            f"Tasks: {totals.get('tasks', 0)}\n"
            f"Tokens: {totals.get('input_tokens', 0) + totals.get('output_tokens', 0) + totals.get('cached_tokens', 0)}\n"
            f"LLM calls: {totals.get('llm_calls', 0)}\n"
            f"Cost: ${totals.get('cost_usd', 0):.4f}\n"
            f"Compute: {totals.get('compute_ms', 0) / 1000:.1f} s",
            title="Usage totals",
        )
    )
    table = Table(title=f"Recent tasks (last {limit})")
    for column in ("Task", "When", "Profile", "Status", "Entities", "Tokens", "Compute"):
        table.add_column(column)
    for row in data["recent"]:
        table.add_row(
            row["task_id"],
            row["created_at"],
            row["profile"],
            row["status"],
            str(row["detections"]),
            str(row["input_tokens"] + row["output_tokens"]),
            f"{row['compute_ms']:.0f} ms",
        )
    console.print(table)


# --------------------------------------------------------------------------- models
YUNET_FILENAME = "face_detection_yunet_2023mar.onnx"
YUNET_URL = (
    "https://github.com/opencv/opencv_zoo/raw/main/models/"
    "face_detection_yunet/face_detection_yunet_2023mar.onnx"
)

SEMANTIC_MODEL_DIR = "gliner-pii-edge-v1.0"
SEMANTIC_HF_REPO = "knowledgator/gliner-pii-edge-v1.0"
SEMANTIC_FILES = (
    "gliner_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "onnx/model_quint8.onnx",
)

SIGNATURE_MODEL_DIR = "yolos-tiny-signature-detection-onnx"
SIGNATURE_HF_REPO = "nuetzliches/yolos-tiny-signature-detection-onnx"
SIGNATURE_FILES = ("model.onnx",)


@models_app.command("download")
def models_download(
    force: bool = typer.Option(False, "--force", help="Download again if present."),
    semantic: bool = typer.Option(
        False, "--semantic", help="Also download GLiNER PII model (~51 MB)."
    ),
    signature: bool = typer.Option(
        False, "--signature", help="Also download YOLOS-tiny signature model (~26 MB)."
    ),
) -> None:
    """Download model weights. By default fetches the YuNet face detector (~232 KB)."""
    import urllib.error
    import urllib.request

    target_dir = model_dir()
    target_dir.mkdir(parents=True, exist_ok=True)

    # Face detector
    target = target_dir / YUNET_FILENAME
    if target.is_file() and not force:
        console.print(f"Already present: [cyan]{target}[/]")
    else:
        console.print(f"Downloading face detector -> [cyan]{target}[/]")
        request = urllib.request.Request(
            YUNET_URL, headers={"User-Agent": "blinker-redact/0.1"}
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                data = response.read()
            target.write_bytes(data)
        except (urllib.error.URLError, OSError) as exc:
            _handle_error(f"Could not download {YUNET_URL}: {exc}")
            return

    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    console.print(f"SHA-256: [dim]{digest}[/]")

    # Semantic model
    if semantic:
        _download_semantic_model(target_dir, force)

    # Signature model
    if signature:
        _download_signature_model(target_dir, force)


def _download_semantic_model(target_dir: Path, force: bool) -> None:
    from huggingface_hub import snapshot_download

    target = target_dir / SEMANTIC_MODEL_DIR
    if target.is_dir() and not force:
        console.print(f"Already present: [cyan]{target}[/]")
        return

    console.print(f"Downloading GLiNER PII model -> [cyan]{target}[/]")
    try:
        snapshot_download(
            repo_id=SEMANTIC_HF_REPO,
            local_dir=str(target),
            allow_patterns=list(SEMANTIC_FILES),
            local_dir_use_symlinks=False,
        )
    except Exception as exc:  # noqa: BLE001
        _handle_error(f"Could not download {SEMANTIC_HF_REPO}: {exc}")
        return

    # Verify all files
    missing = [f for f in SEMANTIC_FILES if not (target / f).is_file()]
    if missing:
        console.print(f"[yellow]Warning: missing files: {missing}[/]")
    else:
        console.print("All files downloaded successfully.")


def _download_signature_model(target_dir: Path, force: bool) -> None:
    from huggingface_hub import snapshot_download

    target = target_dir / SIGNATURE_MODEL_DIR
    if target.is_dir() and not force:
        console.print(f"Already present: [cyan]{target}[/]")
        return

    console.print(f"Downloading YOLOS-tiny signature model -> [cyan]{target}[/]")
    try:
        snapshot_download(
            repo_id=SIGNATURE_HF_REPO,
            local_dir=str(target),
            allow_patterns=list(SIGNATURE_FILES),
            local_dir_use_symlinks=False,
        )
    except Exception as exc:  # noqa: BLE001
        _handle_error(f"Could not download {SIGNATURE_HF_REPO}: {exc}")
        return

    # Verify
    missing = [f for f in SIGNATURE_FILES if not (target / f).is_file()]
    if missing:
        console.print(f"[yellow]Warning: missing files: {missing}[/]")
    else:
        console.print("All files downloaded successfully.")


@models_app.command("list")
def models_list() -> None:
    """List local model weights."""
    directory = model_dir()
    if not directory.is_dir():
        console.print(f"No model directory yet: [dim]{directory}[/]")
        return
    table = Table(title=f"Models in {directory}")
    table.add_column("File")
    table.add_column("Size", justify="right")
    for path in sorted(directory.glob("*")):
        if path.is_file():
            table.add_row(path.name, f"{path.stat().st_size / 1024:.1f} KB")
    console.print(table)


# --------------------------------------------------------------------------- benchmark
@app.command()
def benchmark(
    iterations: int = typer.Option(3, "--iterations", "-n", min=1, max=50),
    profile_name: str = typer.Option("screenshot-default", "--profile", "-p"),
    image: Path | None = typer.Option(None, "--image", exists=True, dir_okay=False),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Measure CPU latency per pipeline stage on a synthetic 1080p screenshot."""
    from .benchmark import run_benchmark

    try:
        data = run_benchmark(
            iterations=iterations, profile_name=profile_name, image=image
        )
    except BlinkerError as exc:
        _handle_error(exc)
        return

    if json_output:
        _print_json(data)
        return

    table = Table(title=f"CPU benchmark — {data['image']} ({iterations} iterations)")
    table.add_column("Stage")
    table.add_column("p50 (ms)", justify="right")
    table.add_column("p95 (ms)", justify="right")
    for stage, values in data["stages"].items():
        table.add_row(stage, f"{values['p50']:.1f}", f"{values['p95']:.1f}")
    console.print(table)
    console.print(
        f"Status: {data['status']} · detections: {data['detections']} · "
        f"tokens: {data['tokens']}"
    )
    if data["warnings"]:
        console.print(Panel("\n".join(data["warnings"]), title="Warnings", style="yellow"))


@app.command()
def version() -> None:
    """Print the version."""
    console.print(f"blinker-redact {__version__}")


if __name__ == "__main__":
    app()
