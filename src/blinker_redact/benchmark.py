"""CPU latency benchmark on a synthetic screenshot."""

from __future__ import annotations

import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .config import load_profile
from .engine import RedactionEngine

STAGES = [
    "load_ms",
    "ocr_ms",
    "regex_ms",
    "detector_ms",
    "redact_ms",
    "save_ms",
    "verify_ms",
    "manifest_ms",
    "detect_total_ms",
    "total_ms",
]


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in (
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def make_synthetic_screenshot(path: Path, width: int = 1920, height: int = 1080) -> Path:
    image = Image.new("RGB", (width, height), (248, 249, 251))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, width, 72), fill=(28, 42, 68))
    draw.text((32, 20), "Blinker synthetic benchmark", font=_font(30), fill=(255, 255, 255))
    draw.rectangle((0, 72, 280, height), fill=(236, 239, 244))
    card = (300, 110, max(760, width - 160), min(height - 60, 960))
    draw.rectangle(card, fill=(255, 255, 255), outline=(210, 214, 220))

    title_font = _font(34)
    body_font = _font(27)
    draw.text((340, 150), "Customer profile", font=title_font, fill=(20, 24, 32))
    lines = [
        "Name: Alice Johnson",
        "Email: alice.johnson@example.com",
        "Phone: +1 415 555 0134",
        "Card: 4111 1111 1111 1111",
        "IP: 192.168.1.42",
        "MAC: 00:1A:2B:3C:4D:5E",
        "API key: sk-proj-abcdefghijklmnopqrstuvwxyz123456",
        "Token: eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghij",
    ]
    y = 225
    for line in lines:
        draw.text((340, y), line, font=body_font, fill=(30, 34, 42))
        y += 50

    draw.ellipse(
        (width - 560, 130, width - 440, 250),
        fill=(120, 160, 210),
    )

    try:
        import qrcode

        qr = qrcode.make("https://example.com/account?token=secret-demo-token")
        qr = qr.convert("RGB").resize((150, 150))
        image.paste(qr, (width - 330, 130))
    except Exception:  # noqa: BLE001 - QR fixture is optional
        pass

    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG")
    return path


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * pct
    lower = int(rank)
    upper = min(lower + 1, len(ordered) - 1)
    weight = rank - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def run_benchmark(
    *,
    iterations: int = 3,
    profile_name: str = "screenshot-default",
    image: Path | None = None,
    width: int = 1920,
    height: int = 1080,
) -> dict:
    profile = load_profile(profile_name)
    engine = RedactionEngine(profile)
    engine.warmup()

    with tempfile.TemporaryDirectory(prefix="blinker-bench-") as tmp:
        tmp_path = Path(tmp)
        source = image or make_synthetic_screenshot(tmp_path / "screenshot.png", width, height)
        samples: dict[str, list[float]] = {stage: [] for stage in STAGES}
        status = ""
        detections = 0
        warnings: list[str] = []
        tokens = 0

        for _ in range(iterations):
            output = tmp_path / "out" / f"bench-{len(samples['total_ms'])}.png"
            result = engine.redact(source, output)
            status = result.status.value
            detections = len(result.detections)
            tokens = result.usage.total_tokens
            warnings = result.warnings
            for stage in STAGES:
                if stage in result.timings_ms:
                    samples[stage].append(result.timings_ms[stage])

        return {
            "image": f"{source.name} {width}x{height}",
            "profile": profile.name,
            "iterations": iterations,
            "status": status,
            "detections": detections,
            "tokens": tokens,
            "stages": {
                stage: {
                    "p50": round(_percentile(values, 0.50), 2),
                    "p95": round(_percentile(values, 0.95), 2),
                }
                for stage, values in samples.items()
                if values
            },
            "warnings": warnings,
        }
