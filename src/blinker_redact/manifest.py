"""Manifest generation. Raw text is only persisted when explicitly requested."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from .config import ProfileConfig
from .imaging import file_sha256
from .types import TaskResult

SCHEMA_VERSION = 1


def manifest_path_for(output_path: Path) -> Path:
    return output_path.with_suffix(output_path.suffix + ".manifest.json")


def build_manifest(
    result: TaskResult,
    *,
    input_path: Path,
    output_path: Path,
    profile: ProfileConfig,
    input_sha256: str,
    output_sha256: str | None,
    capture_text: bool,
) -> dict:
    detections = []
    for detection in result.detections:
        item = detection.model_dump(mode="json")
        if not capture_text:
            item.pop("text", None)
        detections.append(item)

    verification = result.verification.model_dump(mode="json")
    if not capture_text:
        for leak in verification.get("leaks", []):
            leak.pop("text", None)

    return {
        "schema_version": SCHEMA_VERSION,
        "task_id": result.task_id,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "status": result.status.value,
        "profile": profile.model_dump(mode="json"),
        "input": {
            "path": str(input_path),
            "sha256": input_sha256,
            "width": result.width,
            "height": result.height,
            "pages": result.pages,
        },
        "output": {
            "path": str(output_path),
            "sha256": output_sha256,
        },
        "detections": detections,
        "verification": verification,
        "usage": result.usage.model_dump(mode="json"),
        "timings_ms": result.timings_ms,
        "warnings": result.warnings,
    }


def write_manifest(output_path: Path, manifest: dict) -> Path:
    path = manifest_path_for(output_path)
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return path


def manifest_hashes(output_path: Path) -> tuple[str, str]:
    return file_sha256(output_path), file_sha256(manifest_path_for(output_path))
