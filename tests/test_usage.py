from __future__ import annotations

from blinker_redact.types import TaskResult, TaskStatus, UsageSummary
from blinker_redact.usage import record_task, summary


def test_usage_ledger() -> None:
    result = TaskResult(
        task_id="tsk_test_0001",
        status=TaskStatus.VERIFIED,
        profile="screenshot-default",
        input_path="in.png",
        output_path="out.png",
        width=100,
        height=100,
        usage=UsageSummary(compute_ms=123.4),
    )
    record_task(
        result,
        input_sha256="a" * 64,
        output_sha256="b" * 64,
        manifest_path=None,
    )
    data = summary(limit=5)
    assert data["totals"]["tasks"] == 1
    assert data["totals"]["llm_calls"] == 0
    assert data["recent"][0]["task_id"] == "tsk_test_0001"


def test_usage_llm_tokens() -> None:
    result = TaskResult(
        task_id="tsk_test_0002",
        status=TaskStatus.VERIFIED,
        profile="documents-strict",
        input_path="in.png",
        output_path="out.png",
        usage=UsageSummary(
            input_tokens=120,
            output_tokens=30,
            cached_tokens=10,
            cost_usd=0.0012,
            llm_calls=1,
        ),
    )
    record_task(result, input_sha256="c" * 64, output_sha256=None, manifest_path=None)
    data = summary(limit=5)
    assert data["totals"]["input_tokens"] == 120
    assert data["totals"]["output_tokens"] == 30
    assert data["totals"]["cost_usd"] == 0.0012
