from __future__ import annotations

import pytest

pytest.importorskip("rapidocr_onnxruntime")

from blinker_redact.config import load_profile
from blinker_redact.verify import verify_redaction


@pytest.mark.slow
def test_verify_detects_unredacted_text(tmp_path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (900, 220), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 40)
    except OSError:
        font = ImageFont.load_default()
    draw.text((30, 70), "Email: alice@example.com", font=font, fill="black")
    source = tmp_path / "unredacted.png"
    image.save(source)

    import cv2
    import numpy as np

    bgr = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
    verification, warnings = verify_redaction(
        bgr, image.width, image.height, load_profile("screenshot-default")
    )
    assert verification.status == "leak_detected"
    assert any(leak["entity"] == "email" for leak in verification.leaks)
