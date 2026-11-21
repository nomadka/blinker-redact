from __future__ import annotations

from PIL import Image

from blinker_redact.config import load_profile
from blinker_redact.imaging import file_sha256, load_image, save_image
from blinker_redact.redaction import apply_redactions
from blinker_redact.types import Box, Detection


def test_metadata_is_stripped(tmp_path) -> None:
    source = tmp_path / "with_exif.jpg"
    image = Image.new("RGB", (200, 120), "white")
    exif = Image.Exif()
    exif[0x010E] = "private description"
    exif[0x8825] = {1: "N", 2: (40.0, 0.0, 0.0)}
    image.save(source, format="JPEG", exif=exif.tobytes())

    loaded = load_image(source)
    output = tmp_path / "clean.jpg"
    save_image(loaded.image, output, load_profile("base").output, ".jpg")

    with Image.open(output) as saved:
        saved_exif = saved.getexif()

    assert dict(saved_exif) == {}
    assert file_sha256(output) != file_sha256(source)


def test_fill_redaction_changes_pixels(tmp_path) -> None:
    image = Image.new("RGB", (100, 100), "white")
    detection = Detection(
        entity="email",
        box=Box(x=0.2, y=0.2, w=0.4, h=0.2),
        confidence=1.0,
    )
    profile = load_profile("screenshot-default")
    redacted = apply_redactions(image, [detection], profile)
    assert redacted.getpixel((30, 30)) == (0, 0, 0)
    assert redacted.getpixel((5, 5)) == (255, 255, 255)


def test_box_pixel_conversion() -> None:
    box = Box(x=0.1, y=0.2, w=0.3, h=0.4)
    assert box.to_pixels(1000, 500, margin_px=0) == (100, 100, 400, 300)
    assert box.to_pixels(1000, 500, margin_px=5) == (95, 95, 405, 305)
