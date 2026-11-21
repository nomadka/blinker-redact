from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from blinker_redact.benchmark import make_synthetic_screenshot
from blinker_redact.config import load_profile
from blinker_redact.engine import RedactionEngine


@pytest.mark.slow
def test_unimplemented_detectors_mark_partial(tmp_path) -> None:
    """Profiles with enabled but unimplemented detectors must not claim verified."""
    source = tmp_path / "blank.png"
    Image.new("RGB", (320, 200), "white").save(source)
    output = tmp_path / "blank.redacted.png"
    engine = RedactionEngine(load_profile("documents-strict"))

    result = engine.redact(source, output, verify=True)

    assert result.verification.status == "partial"
    assert result.status.value == "completed"


@pytest.mark.slow
def test_end_to_end_redaction(tmp_path) -> None:
    source = make_synthetic_screenshot(tmp_path / "screenshot.png", 1280, 720)
    output = tmp_path / "screenshot.redacted.png"
    engine = RedactionEngine(load_profile("screenshot-default"))

    result = engine.redact(source, output, verify=True)

    assert output.is_file()
    assert result.manifest_path is not None
    assert result.status.value in {"verified", "leak_detected"}
    found = {detection.entity for detection in result.detections}
    assert "email" in found
    assert "credit_card" in found
    assert "jwt" in found
    assert "api_key" in found
    assert "qr_code" in found

    manifest = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
    assert manifest["schema_version"] == 1
    assert manifest["detections"]
    assert "alice.johnson@example.com" not in json.dumps(manifest)
    assert manifest["usage"]["llm_calls"] == 0


@pytest.mark.slow
def test_capture_text_is_opt_in(tmp_path) -> None:
    source = make_synthetic_screenshot(tmp_path / "screenshot.png", 1280, 720)
    output = tmp_path / "captured.png"
    engine = RedactionEngine(load_profile("screenshot-default"))

    result = engine.redact(source, output, verify=False, capture_text=True)
    manifest = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))

    assert any(
        detection.get("text") == "alice.johnson@example.com"
        for detection in manifest["detections"]
    )
