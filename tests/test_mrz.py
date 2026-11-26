"""Tests for the MRZ (Machine Readable Zone) detector."""

from __future__ import annotations

from blinker_redact.detectors.mrz import (
    MtzDetector,
    _parse_td1,
    _parse_td2,
    _parse_td3,
    parse_mrz_lines,
)

# Valid TD3 passport MRZ (2 lines × 44 chars) with correct check digits
# P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<
# L898902C<3UTO6908061F9406236ZE184226B<<<<<14
_TD3_LINE1 = "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<"
_TD3_LINE2 = "L898902C<3UTO6908061F9406236ZE184226B<<<<<14"

# Valid TD2 ID card MRZ (2 lines × 36 chars) with correct check digits
# I<DNKJOHNSON<<MICHAEL<<<<<<<<<<<<<<<
# 12345678<8DNK7001017M7501012<<<<<<06
_TD2_LINE1 = "I<DNKJOHNSON<<MICHAEL<<<<<<<<<<<<<<<"
_TD2_LINE2 = "12345678<8DNK7001017M7501012<<<<<<06"

# Valid TD1 ID card MRZ (3 lines × 30 chars) with correct check digits
# I<DEUMUSTERMANN<<ERIKA<<<<<<<<
# 12345678<8DEU7001017F7501012<<
# <<<<<<<<<<<<<<<<<<<<<<<<<<<<<<
_TD1_LINE1 = "I<DEUMUSTERMANN<<ERIKA<<<<<<<<"
_TD1_LINE2 = "12345678<8DEU7001017F7501012<<"
_TD1_LINE3 = "<" * 30


def test_td3_passport_parse() -> None:
    """Valid TD3 passport MRZ (2 lines × 44 chars)."""
    result = _parse_td3([_TD3_LINE1, _TD3_LINE2])
    assert result is not None
    assert result.format == "TD3"
    assert result.document_number == "L898902C"
    assert result.nationality == "UTO"
    assert result.birth_date == "69.08.06"
    assert result.expiry_date == "94.06.23"
    assert result.sex == "F"
    # Check fields exist
    field_names = {f.name for f in result.fields}
    assert "surname" in field_names
    assert "given_names" in field_names
    assert "document_number" in field_names


def test_td2_id_card_parse() -> None:
    """Valid TD2 ID card MRZ (2 lines × 36 chars)."""
    result = _parse_td2([_TD2_LINE1, _TD2_LINE2])
    assert result is not None
    assert result.format == "TD2"
    assert result.document_number == "12345678"
    assert result.nationality == "DNK"
    assert result.birth_date == "70.01.01"
    assert result.expiry_date == "75.01.01"
    assert result.sex == "M"


def test_td1_id_card_parse() -> None:
    """Valid TD1 ID card MRZ (3 lines × 30 chars)."""
    result = _parse_td1([_TD1_LINE1, _TD1_LINE2, _TD1_LINE3])
    assert result is not None
    assert result.format == "TD1"
    assert result.document_number == "12345678"
    assert result.nationality == "DEU"
    assert result.birth_date == "70.01.01"
    assert result.expiry_date == "75.01.01"
    assert result.sex == "F"


def test_invalid_check_digit_rejected() -> None:
    """Invalid check digits must reject the MRZ."""
    # Bad check digit on document number (position 9 should be 3, not 9)
    lines = [
        _TD3_LINE1,
        "L898902C93UTO6908061F9406236ZE184226B<<<<<14",
    ]
    result = _parse_td3(lines)
    assert result is None


def test_parse_mrz_lines_auto_detect() -> None:
    """parse_mrz_lines should try all formats."""
    assert parse_mrz_lines([_TD3_LINE1, _TD3_LINE2]).format == "TD3"
    assert parse_mrz_lines([_TD2_LINE1, _TD2_LINE2]).format == "TD2"
    assert parse_mrz_lines([_TD1_LINE1, _TD1_LINE2, _TD1_LINE3]).format == "TD1"
    # Too short
    assert parse_mrz_lines(["P<ABC"]) is None


def test_mrz_detector_on_spans() -> None:
    """Integration: detector should find MRZ from OCR spans."""
    from blinker_redact.detectors.mrz import MtzDetector
    from blinker_redact.types import Box, TextSpan

    detector = MtzDetector()

    # Simulate OCR spans for two TD3 lines
    spans = [
        TextSpan(
            text=_TD3_LINE1,
            box=Box(x=0.1, y=0.8, w=0.8, h=0.04),
            confidence=0.9,
        ),
        TextSpan(
            text=_TD3_LINE2,
            box=Box(x=0.1, y=0.85, w=0.8, h=0.04),
            confidence=0.9,
        ),
    ]

    class MockCtx:
        width = 1920
        height = 1080
        ocr_spans = spans
        warnings = []
        document_result = None
        capture_text = True
        document_result = None

    ctx = MockCtx()
    detections = detector.detect(ctx)

    assert len(detections) == 1
    det = detections[0]
    assert det.entity == "passport"
    assert det.confidence == 0.95
    assert det.source == "mrz"
    meta = det.meta
    assert meta["mrz_format"] == "TD3"
    assert meta["document_number"] == "L898902C"
    assert meta["birth_date"] == "69.08.06"
    assert meta["expiry_date"] == "94.06.23"
    assert meta["nationality"] == "UTO"
    assert meta["sex"] == "F"
    assert "mrz_fields" in meta


def test_mrz_metadata_is_private_without_capture_text() -> None:
    """Without --capture-text, MRZ metadata must not contain raw PII."""
    from blinker_redact.types import Box, TextSpan

    detector = MtzDetector()
    spans = [
        TextSpan(text=_TD3_LINE1, box=Box(x=0.1, y=0.8, w=0.8, h=0.04), confidence=0.9),
        TextSpan(text=_TD3_LINE2, box=Box(x=0.1, y=0.85, w=0.8, h=0.04), confidence=0.9),
    ]

    class MockCtx:
        width = 1920
        height = 1080
        ocr_spans = spans
        warnings = []
        document_result = None
        capture_text = False
        document_result = None

    detections = detector.detect(MockCtx())
    assert len(detections) == 1
    meta = detections[0].meta
    assert meta == {"mrz_format": "TD3"}
    assert "mrz_raw" not in meta
    assert "document_number" not in meta


def test_mrz_detector_ignores_short_lines() -> None:
    """Lines shorter than 28 chars should be ignored."""
    from blinker_redact.types import Box, TextSpan

    detector = MtzDetector()
    spans = [
        TextSpan(text="Short", box=Box(x=0.1, y=0.8, w=0.2, h=0.04), confidence=0.9),
        TextSpan(text="Also short", box=Box(x=0.1, y=0.85, w=0.3, h=0.04), confidence=0.9),
    ]

    class MockCtx:
        width = 1920
        height = 1080
        ocr_spans = spans
        warnings = []
        document_result = None

    ctx = MockCtx()
    detections = detector.detect(ctx)
    assert detections == []


def test_mrz_field_positions() -> None:
    """MrzField start/end should be correct character positions in raw MRZ."""
    result = _parse_td3([_TD3_LINE1, _TD3_LINE2])
    assert result is not None
    # document_number at raw pos 44-53 (line1 is 44 chars, doc num is 9 chars at start of line2)
    doc_field = next(f for f in result.fields if f.name == "document_number")
    assert doc_field.start == 44
    assert doc_field.end == 53
    assert doc_field.value == "L898902C"