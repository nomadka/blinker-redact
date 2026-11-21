from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from blinker_redact.config import load_profile
from blinker_redact.engine import RedactionEngine

pdfium = pytest.importorskip("pypdfium2")

pytestmark = pytest.mark.slow


def _page(text_lines: list[str], size: tuple[int, int] = (900, 500)) -> Image.Image:
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 34)
    except OSError:
        font = ImageFont.load_default()
    y = 120
    for line in text_lines:
        draw.text((60, y), line, font=font, fill="black")
        y += 80
    return image


def _write_pdf(path: Path, pages: list[Image.Image], dpi: int = 150) -> Path:
    first, *rest = pages
    first.save(
        path,
        format="PDF",
        resolution=dpi,
        save_all=True,
        append_images=rest,
        title="",
        author="",
        producer="",
    )
    return path


def test_pdf_is_rebuilt_image_only(tmp_path) -> None:
    source = _write_pdf(
        tmp_path / "scan.pdf",
        [
            _page(["Email: alice@example.com", "Phone: +1 415 555 0134"]),
            _page(["Card: 4111 1111 1111 1111"]),
        ],
    )
    output = tmp_path / "scan.redacted.pdf"
    engine = RedactionEngine(load_profile("screenshot-default"))

    result = engine.redact_pdf(source, output, dpi=150)

    assert output.is_file()
    assert result.pages == 2
    assert result.status.value == "verified"
    assert result.manifest_path is not None

    found = {detection.entity for detection in result.detections}
    assert {"email", "phone", "credit_card"} <= found
    assert {detection.meta.get("page") for detection in result.detections} == {1, 2}

    document = pdfium.PdfDocument(str(output))
    try:
        assert len(document) == 2
        for index in range(len(document)):
            assert document[index].get_textpage().get_text_range().strip() == ""
    finally:
        document.close()

    manifest = json.loads(Path(result.manifest_path).read_text(encoding="utf-8"))
    assert manifest["input"]["pages"] == 2
    assert "alice@example.com" not in json.dumps(manifest)


def test_pdf_verification_detects_leak(tmp_path, monkeypatch) -> None:
    """If redaction is a no-op, PDF verification must flag the leak."""
    source = _write_pdf(
        tmp_path / "leak.pdf",
        [_page(["Email: alice@example.com"])],
    )
    import blinker_redact.engine as engine_module

    monkeypatch.setattr(
        engine_module,
        "apply_redactions",
        lambda image, detections, profile: image.copy(),
    )
    engine = RedactionEngine(load_profile("screenshot-default"))
    result = engine.redact_pdf(
        source,
        tmp_path / "leak.redacted.pdf",
        dpi=150,
        verify=True,
    )
    assert result.status.value == "leak_detected"
    assert any(leak["entity"] == "email" for leak in result.verification.leaks)
