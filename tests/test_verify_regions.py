from __future__ import annotations

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from blinker_redact.config import load_profile
from blinker_redact.imaging import load_image
from blinker_redact.redaction import apply_redactions
from blinker_redact.types import Box, Detection
from blinker_redact.verify import verify_redaction

pytestmark = pytest.mark.slow


def _email_image(tmp_path):
    image = Image.new("RGB", (900, 200), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 40)
    except OSError:
        font = ImageFont.load_default()
    draw.text((40, 70), "Email: alice@example.com", font=font, fill="black")
    path = tmp_path / "email.png"
    image.save(path)
    return path


def _bgr(image: Image.Image) -> np.ndarray:
    return np.ascontiguousarray(cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR))


def test_region_verify_detects_failed_fill(tmp_path) -> None:
    """If the output pixels were never overwritten, the region re-read leaks."""
    source = _email_image(tmp_path)
    loaded = load_image(source)
    profile = load_profile("screenshot-default")
    assert profile.verification.mode == "regions"

    covering = Detection(
        entity="email",
        box=Box(x=0.0, y=0.25, w=1.0, h=0.35),
        confidence=0.99,
    )
    # Simulate a failed fill by verifying the untouched image.
    verification, _ = verify_redaction(
        loaded.bgr,
        loaded.width,
        loaded.height,
        profile,
        detections=[covering],
    )

    assert verification.status == "leak_detected"
    assert any(leak["entity"] == "email" for leak in verification.leaks)
    assert all(leak["source"].startswith("verify:regions:") for leak in verification.leaks)


def test_region_verify_passes_when_text_is_covered(tmp_path) -> None:
    source = _email_image(tmp_path)
    loaded = load_image(source)
    profile = load_profile("screenshot-default")

    covered = Detection(
        entity="email",
        box=Box(x=0.0, y=0.25, w=1.0, h=0.35),
        confidence=0.99,
    )
    redacted = apply_redactions(loaded.image, [covered], profile)
    verification, _ = verify_redaction(
        _bgr(redacted),
        redacted.width,
        redacted.height,
        profile,
        detections=[covered],
    )

    assert verification.status == "verified"
    assert not verification.leaks


def test_full_verify_is_default_without_detections(tmp_path) -> None:
    """Callers without detections still get a whole-image re-read."""
    source = _email_image(tmp_path)
    loaded = load_image(source)
    profile = load_profile("screenshot-default")

    # Blank out most of the image; the untouched email should still leak.
    verification, _ = verify_redaction(
        loaded.bgr,
        loaded.width,
        loaded.height,
        profile,
    )
    assert verification.status == "leak_detected"
    assert all(leak["source"].startswith("verify:full:") for leak in verification.leaks)


def test_documents_profile_uses_full_verification() -> None:
    profile = load_profile("documents-strict")
    assert profile.verification.mode == "full"
