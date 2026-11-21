from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from blinker_redact.config import load_profile
from blinker_redact.detectors.base import ImageContext
from blinker_redact.detectors.qr import QrDetector
from blinker_redact.imaging import load_image


def test_qr_detected(tmp_path) -> None:
    qrcode = pytest.importorskip("qrcode")
    image = Image.new("RGB", (400, 400), "white")
    qr = qrcode.make("https://example.com/?token=secret-demo").convert("RGB")
    qr = qr.resize((240, 240))
    image.paste(qr, (80, 80))
    source = tmp_path / "qr.png"
    image.save(source)

    loaded = load_image(source)
    ctx = ImageContext(
        image=loaded.image,
        bgr=loaded.bgr,
        width=loaded.width,
        height=loaded.height,
        profile=load_profile("screenshot-default"),
    )
    detections = QrDetector().detect(ctx)
    assert detections
    assert np.asarray(loaded.image).shape[0] == 400


def test_small_qr_in_1080p_screenshot(tmp_path) -> None:
    """Regression: a 150 px QR in a 1080p frame must not be missed."""
    qrcode = pytest.importorskip("qrcode")
    image = Image.new("RGB", (1920, 1080), (250, 250, 250))
    qr = qrcode.make("https://example.com/account?token=secret-demo").convert("RGB")
    qr = qr.resize((150, 150))
    image.paste(qr, (1590, 130))
    source = tmp_path / "small-qr.png"
    image.save(source)

    loaded = load_image(source)
    ctx = ImageContext(
        image=loaded.image,
        bgr=loaded.bgr,
        width=loaded.width,
        height=loaded.height,
        profile=load_profile("screenshot-default"),
    )
    detections = QrDetector().detect(ctx)
    assert len(detections) == 1
    box = detections[0].box
    assert 0.75 < box.x < 0.90
    assert 0.05 < box.y < 0.20
