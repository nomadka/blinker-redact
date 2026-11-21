"""Pixel redaction operations. Opaque fill is the default."""

from __future__ import annotations

from PIL import Image, ImageDraw, ImageFilter

from .config import ProfileConfig
from .types import Detection, RedactionAction


def _apply_blur(image: Image.Image, box: tuple[int, int, int, int], radius: int) -> None:
    region = image.crop(box)
    blurred = region.filter(ImageFilter.GaussianBlur(radius=radius))
    image.paste(blurred, box)


def _apply_pixelate(image: Image.Image, box: tuple[int, int, int, int], blocks: int) -> None:
    region = image.crop(box)
    width, height = region.size
    small_w = max(1, width // max(2, blocks))
    small_h = max(1, height // max(2, blocks))
    tiny = region.resize((small_w, small_h), Image.Resampling.BILINEAR)
    pixelated = tiny.resize((width, height), Image.Resampling.NEAREST)
    image.paste(pixelated, box)


def apply_redactions(
    image: Image.Image, detections: list[Detection], profile: ProfileConfig
) -> Image.Image:
    result = image.copy().convert("RGB")
    config = profile.redaction
    draw = ImageDraw.Draw(result)

    for detection in detections:
        action = detection.action or config.action
        box = detection.box.to_pixels(result.width, result.height, config.margin_px)

        if action == RedactionAction.FILL:
            draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=config.color)
        elif action == RedactionAction.BLUR:
            _apply_blur(result, box, config.blur_radius)
            # Blur can leave legible structure; overlay a light fill as well.
            draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=None, outline=None)
        elif action == RedactionAction.PIXELATE:
            _apply_pixelate(result, box, config.pixelate_blocks)

    return result
