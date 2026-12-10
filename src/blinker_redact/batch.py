#!/usr/bin/env python3
"""
Batch redaction functionality for processing multiple files.

Supports filtering by:
- File naming patterns (glob/regex)
- Modification date range
- File extensions/types
- Recursive subfolder processing (opt-in)
"""

import fnmatch
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from blinker_redact.config import load_profile
from blinker_redact.engine import RedactionEngine


@dataclass
class BatchFilterConfig:
    """Configuration for batch file filtering."""
    # Naming patterns
    include_patterns: list[str] = field(default_factory=list)  # glob patterns
    exclude_patterns: list[str] = field(default_factory=list)  # glob patterns
    include_regex: str | None = None  # regex pattern
    exclude_regex: str | None = None  # regex pattern

    # Date filters
    modified_after: datetime | None = None
    modified_before: datetime | None = None

    # File type filters
    extensions: list[str] = field(default_factory=list)  # e.g. [".png", ".jpg", ".pdf"]
    mime_types: list[str] = field(default_factory=list)  # e.g. ["image/png", "application/pdf"]

    # Recursive processing
    recursive: bool = False
    max_depth: int | None = None  # None = unlimited

    # Processing options
    max_files: int | None = None
    skip_existing: bool = True  # skip if output already exists


@dataclass
class BatchResult:
    """Result of batch redaction operation."""
    total_files: int = 0
    processed: int = 0
    skipped: int = 0
    failed: int = 0
    results: list[dict] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "total_files": self.total_files,
            "processed": self.processed,
            "skipped": self.skipped,
            "failed": self.failed,
            "results": self.results,
            "errors": self.errors,
        }


def match_filters(filepath: Path, config: BatchFilterConfig) -> bool:
    """Check if a file matches all filter criteria."""
    # Extension filter
    if config.extensions and filepath.suffix.lower() not in [e.lower() for e in config.extensions]:
        return False

    # Include glob patterns
    if config.include_patterns and not any(fnmatch.fnmatch(filepath.name, pat) for pat in config.include_patterns):
        return False

    # Exclude glob patterns
    if config.exclude_patterns and any(fnmatch.fnmatch(filepath.name, pat) for pat in config.exclude_patterns):
        return False

    # Include regex
    if config.include_regex and not re.search(config.include_regex, filepath.name):
        return False

    # Exclude regex
    if config.exclude_regex and re.search(config.exclude_regex, filepath.name):
        return False

    # Date filters
    if config.modified_after or config.modified_before:
        stat = filepath.stat()
        mtime = datetime.fromtimestamp(stat.st_mtime, tz=UTC)
        if config.modified_after and mtime < config.modified_after:
            return False
        if config.modified_before and mtime > config.modified_before:
            return False

    return True


def find_files(root: Path, config: BatchFilterConfig) -> list[Path]:
    """Find all files matching the filter configuration."""
    files = []

    if config.recursive:
        # Use rglob for recursive search
        if config.max_depth is not None:
            # Manual depth-limited walk
            for item in root.rglob("*"):
                if item.is_file():
                    rel = item.relative_to(root)
                    depth = len(rel.parts) - 1
                    if depth <= config.max_depth:
                        files.append(item)
        else:
            files = [f for f in root.rglob("*") if f.is_file()]
    else:
        # Non-recursive: only immediate children
        files = [f for f in root.iterdir() if f.is_file()]

    # Apply filters (sorted for deterministic ordering)
    filtered = sorted(f for f in files if match_filters(f, config))

    # Limit results
    if config.max_files:
        filtered = filtered[:config.max_files]

    return filtered


async def redact_batch(
    input_dir: Path,
    output_dir: Path,
    profile_name: str = "screenshot-default",
    filter_config: BatchFilterConfig | None = None,
    engine: RedactionEngine | None = None,
    progress_callback: Callable[[int, int, Path], None] | None = None,
) -> BatchResult:
    """
    Redact all matching files in a directory.

    Args:
        input_dir: Source directory
        output_dir: Destination directory (preserves relative structure)
        profile_name: Redaction profile to use
        filter_config: File filtering configuration
        engine: Pre-initialized RedactionEngine (optional)
        progress_callback: Called with (current, total, filepath) for progress

    Returns:
        BatchResult with details of all processed files
    """
    if filter_config is None:
        filter_config = BatchFilterConfig()

    if engine is None:
        profile = load_profile(profile_name)
        engine = RedactionEngine(profile)

    # Ensure output dir exists
    output_dir.mkdir(parents=True, exist_ok=True)

    # Find matching files
    files = find_files(input_dir, filter_config)
    total = len(files)

    result = BatchResult(total_files=total)

    for i, filepath in enumerate(files):
        if progress_callback:
            progress_callback(i + 1, total, filepath)

        try:
            # Determine output path (preserve relative structure)
            if filter_config.recursive:
                rel_path = filepath.relative_to(input_dir)
                out_path = output_dir / rel_path
            else:
                out_path = output_dir / filepath.name

            # Ensure parent directory exists
            out_path.parent.mkdir(parents=True, exist_ok=True)

            # Skip if output exists and skip_existing is True
            if filter_config.skip_existing and out_path.exists():
                result.skipped += 1
                result.results.append({
                    "input": str(filepath),
                    "output": str(out_path),
                    "status": "skipped",
                    "reason": "output_exists",
                })
                continue

            # Redact (PDFs use the page renderer; everything else is an image)
            if filepath.suffix.lower() == ".pdf":
                task_result = engine.redact_pdf(filepath, out_path, verify=True)
            else:
                task_result = engine.redact(filepath, out_path, verify=True)

            result.processed += 1
            result.results.append({
                "input": str(filepath),
                "output": str(out_path),
                "status": "success",
                "entities_found": len(task_result.detections) if task_result.detections else 0,
                "entities": [
                    {
                        "type": d.entity,
                        "confidence": d.confidence,
                        "bbox": {"x": d.box.x, "y": d.box.y, "w": d.box.w, "h": d.box.h},
                    }
                    for d in (task_result.detections or [])
                ],
                "verification": task_result.verification.status,
                "manifest_path": task_result.manifest_path,
            })

        except Exception as e:
            result.failed += 1
            result.errors.append({
                "input": str(filepath),
                "error": str(e),
            })

    return result


def redact_batch_sync(
    input_dir: Path,
    output_dir: Path,
    profile_name: str = "screenshot-default",
    filter_config: BatchFilterConfig | None = None,
    engine: RedactionEngine | None = None,
    progress_callback: Callable[[int, int, Path], None] | None = None,
) -> BatchResult:
    """Synchronous version of redact_batch."""
    import asyncio
    return asyncio.run(redact_batch(
        input_dir, output_dir, profile_name, filter_config, engine, progress_callback
    ))