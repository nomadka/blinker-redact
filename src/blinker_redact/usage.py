"""SQLite usage ledger.

Local detectors record zero tokens but keep compute time. LLM calls (Phase 4)
write actual input/output/cached tokens and cost per call.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from .paths import db_path
from .types import TaskResult

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    profile TEXT NOT NULL,
    status TEXT NOT NULL,
    input_sha256 TEXT,
    output_sha256 TEXT,
    width INTEGER,
    height INTEGER,
    detections INTEGER,
    input_tokens INTEGER DEFAULT 0,
    output_tokens INTEGER DEFAULT 0,
    cached_tokens INTEGER DEFAULT 0,
    cost_usd REAL DEFAULT 0,
    llm_calls INTEGER DEFAULT 0,
    compute_ms REAL DEFAULT 0,
    baseline_vlm_estimate_usd REAL DEFAULT 0,
    manifest_path TEXT
);

CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    stage TEXT,
    model TEXT,
    input_tokens INTEGER DEFAULT 0,
    output_tokens INTEGER DEFAULT 0,
    cached_tokens INTEGER DEFAULT 0,
    cost_usd REAL DEFAULT 0,
    latency_ms REAL DEFAULT 0,
    cache_hit INTEGER DEFAULT 0,
    FOREIGN KEY (task_id) REFERENCES tasks(task_id)
);

CREATE INDEX IF NOT EXISTS idx_tasks_created_at ON tasks(created_at);
CREATE INDEX IF NOT EXISTS idx_llm_calls_task_id ON llm_calls(task_id);
"""


def _connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.executescript(_SCHEMA)
    return connection


def record_task(
    result: TaskResult,
    *,
    input_sha256: str,
    output_sha256: str | None,
    manifest_path: Path | None,
) -> None:
    with _connect() as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO tasks (
                task_id, created_at, profile, status, input_sha256, output_sha256,
                width, height, detections, input_tokens, output_tokens, cached_tokens,
                cost_usd, llm_calls, compute_ms, baseline_vlm_estimate_usd, manifest_path
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                result.task_id,
                datetime.now(UTC).isoformat(timespec="seconds"),
                result.profile,
                result.status.value,
                input_sha256,
                output_sha256,
                result.width,
                result.height,
                len(result.detections),
                result.usage.input_tokens,
                result.usage.output_tokens,
                result.usage.cached_tokens,
                result.usage.cost_usd,
                result.usage.llm_calls,
                result.usage.compute_ms,
                result.usage.baseline_vlm_estimate_usd,
                str(manifest_path) if manifest_path else None,
            ),
        )


def summary(limit: int = 20) -> dict:
    with _connect() as connection:
        totals = connection.execute(
            """
            SELECT COUNT(*) AS tasks,
                   COALESCE(SUM(input_tokens), 0) AS input_tokens,
                   COALESCE(SUM(output_tokens), 0) AS output_tokens,
                   COALESCE(SUM(cached_tokens), 0) AS cached_tokens,
                   COALESCE(SUM(cost_usd), 0) AS cost_usd,
                   COALESCE(SUM(llm_calls), 0) AS llm_calls,
                   COALESCE(SUM(compute_ms), 0) AS compute_ms
            FROM tasks
            """
        ).fetchone()
        recent = connection.execute(
            """
            SELECT task_id, created_at, profile, status, detections, input_tokens,
                   output_tokens, cost_usd, llm_calls, compute_ms
            FROM tasks ORDER BY created_at DESC LIMIT ?
            """,
            (max(1, limit),),
        ).fetchall()

    return {
        "totals": dict(totals) if totals else {},
        "recent": [dict(row) for row in recent],
    }
