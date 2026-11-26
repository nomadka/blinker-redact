"""MRZ (Machine Readable Zone) detector for passports and ID cards.

Parses ICAO 9303 TD3 (passport, 2 lines × 44 chars) and TD1/TD2 (ID card, 3 lines × 30 chars
or 2 lines × 36 chars) formats. Returns structured fields + the full raw MRZ box.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..types import Box, Detection, TextSpan
from .base import ImageContext


@dataclass(frozen=True, slots=True)
class MrzField:
    """A single parsed MRZ field with its character position in the raw MRZ."""
    name: str
    value: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class MtzResult:
    """Parsed MRZ with all fields and the spanning box."""
    format: str  # "TD3" | "TD2" | "TD1"
    raw_lines: list[str]
    fields: list[MrzField]
    document_number: str | None = None
    birth_date: str | None = None
    expiry_date: str | None = None
    nationality: str | None = None
    sex: str | None = None
    box: Box | None = None


# ---------------------------------------------------------------------- parsing
# ICAO 9303 check digit: weighted sum (7,3,1) mod 10
def _mrz_check(weighted: str) -> int:
    weights = [7, 3, 1]
    total = 0
    for i, ch in enumerate(weighted):
        if ch == "<":
            val = 0
        elif ch.isdigit():
            val = int(ch)
        else:
            val = ord(ch) - 55  # A=10 ... Z=35
        total += val * weights[i % 3]
    return total % 10


def _parse_td3(lines: list[str]) -> MtzResult | None:
    """Parse TD3 passport (2 lines × 44 chars)."""
    if len(lines) != 2 or any(len(line) != 44 for line in lines):
        return None
    if not lines[0].startswith(("P<", "P ")):  # TD3 starts with P
        return None

    line1, line2 = lines[0], lines[1]

    # Line 1: P<CUT<<SURNAME<<GIVEN<NAMES<<<<<<<<<<<<<<
    # Positions: 0-1: P<, 2-4: country, 5-43: name (surname<<given names)
    # Line 2: DOCUMENTNO<C<NAT<<<YYMMDD<SEX<YYMMDD<PERS<<<<<<<<<<<C
    # Positions: 0-8: doc number, 9: check, 10-12: nationality, 13-19: DOB, 20: sex, 21-27: expiry, 28: check, 29-41: personal number, 42: check, 43: composite check

    # Validate check digits
    if _mrz_check(line2[0:9]) != int(line2[9]) if line2[9].isdigit() else -1:
        return None
    if _mrz_check(line2[13:19]) != int(line2[19]) if line2[19].isdigit() else -1:
        return None
    if _mrz_check(line2[21:27]) != int(line2[27]) if line2[27].isdigit() else -1:
        return None
    # Personal number check
    if _mrz_check(line2[28:42]) != int(line2[42]) if line2[42].isdigit() else -1:
        return None
    # Composite check (all of line2 except last char)
    if _mrz_check(line2[0:43]) != int(line2[43]) if line2[43].isdigit() else -1:
        return None

    # Parse name (remove fillers)
    name_part = line1[5:].replace("<<", "\n").replace("<", " ")
    surname, *given = name_part.split("\n")
    given_names = " ".join(given).strip()

    doc_number = line2[0:9].replace("<", "")
    nationality = line2[10:13].replace("<", "")
    birth_raw = line2[13:19]
    sex = line2[20]
    expiry_raw = line2[21:27]
    personal = line2[28:42].replace("<", "")

    def _fmt_date(raw: str) -> str | None:
        if not raw.isdigit():
            return None
        return f"{raw[0:2]}.{raw[2:4]}.{raw[4:6]}"

    fields = [
        MrzField("document_type", line1[0:2], 0, 2),
        MrzField("issuing_country", line1[2:5], 2, 5),
        MrzField("surname", surname.strip(), 5, 5 + len(surname)),
        MrzField("given_names", given_names, 5 + len(surname) + 2, 44),
        MrzField("document_number", doc_number, 44, 53),
        MrzField("document_number_check", line2[9], 53, 54),
        MrzField("nationality", nationality, 54, 57),
        MrzField("birth_date", _fmt_date(birth_raw) or birth_raw, 57, 63),
        MrzField("sex", sex, 63, 64),
        MrzField("expiry_date", _fmt_date(expiry_raw) or expiry_raw, 64, 70),
        MrzField("personal_number", personal, 70, 70 + len(personal)),
        MrzField("composite_check", line2[43], 87, 88),
    ]

    return MtzResult(
        format="TD3",
        raw_lines=lines,
        fields=fields,
        document_number=doc_number,
        birth_date=_fmt_date(birth_raw),
        expiry_date=_fmt_date(expiry_raw),
        nationality=nationality,
        sex=sex,
    )


def _parse_td2(lines: list[str]) -> MtzResult | None:
    """Parse TD2 ID card (2 lines × 36 chars)."""
    if len(lines) != 2 or any(len(line) != 36 for line in lines):
        return None
    if not lines[0].startswith(("I<", "I ")):
        return None

    line1, line2 = lines[0], lines[1]
    # Line 1: I<CUT<<SURNAME<<GIVEN<NAMES<<<<<<<<
    # Line 2: DOCUMENTNO<C<NAT<<<YYMMDD<SEX<YYMMDD<PERS<<<<C

    # Simplified check - validate a few key check digits
    if _mrz_check(line2[0:9]) != int(line2[9]) if line2[9].isdigit() else -1:
        return None

    name_part = line1[5:].replace("<<", "\n").replace("<", " ")
    surname, *given = name_part.split("\n")
    given_names = " ".join(given).strip()

    doc_number = line2[0:9].replace("<", "")
    nationality = line2[10:13].replace("<", "")
    birth_raw = line2[13:19]
    sex = line2[20]
    expiry_raw = line2[21:27]

    def _fmt_date(raw: str) -> str | None:
        if not raw.isdigit():
            return None
        return f"{raw[0:2]}.{raw[2:4]}.{raw[4:6]}"

    fields = [
        MrzField("document_type", line1[0:2], 0, 2),
        MrzField("issuing_country", line1[2:5], 2, 5),
        MrzField("surname", surname.strip(), 5, 5 + len(surname)),
        MrzField("given_names", given_names, 5 + len(surname) + 2, 36),
        MrzField("document_number", doc_number, 36, 45),
        MrzField("nationality", nationality, 46, 49),
        MrzField("birth_date", _fmt_date(birth_raw) or birth_raw, 49, 55),
        MrzField("sex", sex, 55, 56),
        MrzField("expiry_date", _fmt_date(expiry_raw) or expiry_raw, 56, 62),
    ]

    return MtzResult(
        format="TD2",
        raw_lines=lines,
        fields=fields,
        document_number=doc_number,
        birth_date=_fmt_date(birth_raw),
        expiry_date=_fmt_date(expiry_raw),
        nationality=nationality,
        sex=sex,
    )


def _parse_td1(lines: list[str]) -> MtzResult | None:
    """Parse TD1 ID card (3 lines × 30 chars)."""
    if len(lines) != 3 or any(len(line) != 30 for line in lines):
        return None
    if not lines[0].startswith(("I<", "I ")):
        return None

    line1, line2, _line3 = lines[0], lines[1], lines[2]

    if _mrz_check(line2[0:9]) != int(line2[9]) if line2[9].isdigit() else -1:
        return None

    name_part = line1[5:].replace("<<", "\n").replace("<", " ")
    surname, *given = name_part.split("\n")
    given_names = " ".join(given).strip()

    doc_number = line2[0:9].replace("<", "")
    nationality = line2[10:13].replace("<", "")
    birth_raw = line2[13:19]
    sex = line2[20]
    expiry_raw = line2[21:27]

    def _fmt_date(raw: str) -> str | None:
        if not raw.isdigit():
            return None
        return f"{raw[0:2]}.{raw[2:4]}.{raw[4:6]}"

    fields = [
        MrzField("document_type", line1[0:2], 0, 2),
        MrzField("issuing_country", line1[2:5], 2, 5),
        MrzField("surname", surname.strip(), 5, 5 + len(surname)),
        MrzField("given_names", given_names, 5 + len(surname) + 2, 30),
        MrzField("document_number", doc_number, 30, 39),
        MrzField("nationality", nationality, 40, 43),
        MrzField("birth_date", _fmt_date(birth_raw) or birth_raw, 43, 49),
        MrzField("sex", sex, 49, 50),
        MrzField("expiry_date", _fmt_date(expiry_raw) or expiry_raw, 50, 56),
    ]

    return MtzResult(
        format="TD1",
        raw_lines=lines,
        fields=fields,
        document_number=doc_number,
        birth_date=_fmt_date(birth_raw),
        expiry_date=_fmt_date(expiry_raw),
        nationality=nationality,
        sex=sex,
    )


# ---------------------------------------------------------------------- detector
class MtzDetector:
    name = "mrz"

    def __init__(self) -> None:
        pass

    def available(self) -> bool:
        return True

    def detect(self, ctx: ImageContext) -> list[Detection]:
        # If document detector found an MRZ zone, use that region
        if ctx.document_result and ctx.document_result.regions:
            mrz_region = next((r for r in ctx.document_result.regions if r.name == "mrz_zone"), None)
            if mrz_region and ctx.document_result.guide_mrz:
                # Crop OCR spans to MRZ region
                spans = self._filter_spans_to_region(ctx.ocr_spans or [], mrz_region.box)
                if spans:
                    return self._detect_mrz_in_spans(spans, ctx)
        
        # Fallback: run on all spans
        spans = ctx.ocr_spans or []
        if not spans:
            return []
        return self._detect_mrz_in_spans(spans, ctx)

    def _filter_spans_to_region(self, spans: list[TextSpan], region_box: Box) -> list[TextSpan]:
        """Filter OCR spans to those intersecting the given region."""
        region_x1, region_y1, region_x2, region_y2 = region_box.to_pixels(1, 1)  # Will be scaled by caller
        # We need to check intersection - but spans are normalized, region_box is normalized
        filtered = []
        for span in spans:
            if (span.box.x < region_box.x2 and span.box.x2 > region_box.x and
                span.box.y < region_box.y2 and span.box.y2 > region_box.y):
                filtered.append(span)
        return filtered

    def _detect_mrz_in_spans(self, spans: list[TextSpan], ctx: ImageContext) -> list[Detection]:
        # Group spans by line (same y, overlapping x)
        lines: dict[float, list[TextSpan]] = {}
        for span in spans:
            y_key = round(span.box.y * 1000) / 1000  # quantize to ~0.001
            lines.setdefault(y_key, []).append(span)

        # Merge spans on same line into text lines
        merged_lines: list[tuple[float, str, Box]] = []
        for y_key, line_spans in sorted(lines.items()):
            line_spans.sort(key=lambda s: s.box.x)
            text = "".join(s.text for s in line_spans)
            if len(text) >= 28:  # minimum MRZ line length
                x1 = min(s.box.x for s in line_spans)
                x2 = max(s.box.x2 for s in line_spans)
                y1 = min(s.box.y for s in line_spans)
                y2 = max(s.box.y2 for s in line_spans)
                merged_lines.append((y_key, text, Box(x=x1, y=y1, w=x2 - x1, h=y2 - y1)))

        if len(merged_lines) < 2:
            return []

        # Try to find consecutive lines that form an MRZ
        detections: list[Detection] = []
        for i in range(len(merged_lines) - 1):
            # Try 2-line groups (TD3, TD2)
            group2 = [merged_lines[i], merged_lines[i + 1]]
            clean2 = [re.sub(r"[^A-Z0-9<]", "", g[1].upper()) for g in group2]
            result = _parse_td3(clean2) or _parse_td2(clean2)
            matched_group = group2

            if result is None and i < len(merged_lines) - 2:
                # Try 3-line group (TD1)
                group3 = [merged_lines[i], merged_lines[i + 1], merged_lines[i + 2]]
                clean3 = [re.sub(r"[^A-Z0-9<]", "", g[1].upper()) for g in group3]
                result = _parse_td1(clean3)
                matched_group = group3

            if result is not None:
                # Build a box spanning every line that was parsed.
                x1 = min(g[2].x for g in matched_group)
                y1 = min(g[2].y for g in matched_group)
                x2 = max(g[2].x2 for g in matched_group)
                y2 = max(g[2].y2 for g in matched_group)
                box = Box(x=x1, y=y1, w=x2 - x1, h=y2 - y1)

                # Raw MRZ text is PII. Keep only the format unless the caller
                # explicitly opted into capturing text.
                meta: dict[str, Any] = {"mrz_format": result.format}
                if ctx.capture_text:
                    meta.update(
                        {
                            "mrz_raw": "\n".join(result.raw_lines),
                            "mrz_fields": {
                                field.name: field.value for field in result.fields
                            },
                            "document_number": result.document_number,
                            "birth_date": result.birth_date,
                            "expiry_date": result.expiry_date,
                            "nationality": result.nationality,
                            "sex": result.sex,
                        }
                    )

                detections.append(
                    Detection(
                        entity="passport",
                        box=box,
                        confidence=0.95,
                        source="mrz",
                        meta=meta,
                    )
                )

        return detections


def parse_mrz_lines(lines: list[str]) -> MtzResult | None:
    """Public helper: try TD3, TD2, TD1 parsers on pre-cleaned lines."""
    clean = [re.sub(r"[^A-Z0-9<]", "", line.upper()) for line in lines]
    return _parse_td3(clean) or _parse_td2(clean) or _parse_td1(clean)