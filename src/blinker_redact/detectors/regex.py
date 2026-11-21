"""Text PII detection over cached OCR spans.

Patterns are resolved from a built-in registry. A profile entity can also
provide a raw regex in `pattern` (or several in `patterns`) to add custom
entities without code changes.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from ..config import ProfileConfig
from ..types import Box, Detection, TextSpan

Validator = Callable[[str], bool]


def luhn_valid(value: str) -> bool:
    digits = [int(ch) for ch in value if ch.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    checksum = 0
    parity = len(digits) % 2
    for index, digit in enumerate(digits):
        if index % 2 == parity:
            digit *= 2
            if digit > 9:
                digit -= 9
        checksum += digit
    return checksum % 10 == 0


def iban_valid(value: str) -> bool:
    compact = re.sub(r"\s+", "", value).upper()
    if not 15 <= len(compact) <= 34 or not compact[:2].isalpha() or not compact[2:4].isdigit():
        return False
    rearranged = compact[4:] + compact[:4]
    numeric = "".join(str(int(ch, 36)) for ch in rearranged)
    return int(numeric) % 97 == 1


def ip_valid(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def phone_valid(value: str) -> bool:
    digits = [ch for ch in value if ch.isdigit()]
    if not 7 <= len(digits) <= 15:
        return False
    # A Luhn-valid 13-19 digit string is far more likely a payment card.
    return not (len(digits) >= 13 and luhn_valid(value))


def date_valid(value: str) -> bool:
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%d/%m/%Y", "%m/%d/%Y", "%d.%m.%Y"):
        try:
            parsed = datetime.strptime(value, fmt)
        except ValueError:
            continue
        if 1900 <= parsed.year <= datetime.now().year:
            return True
    return False


def vin_valid(value: str) -> bool:
    if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", value):
        return False
    # VINs contain at least one letter in practice.
    return any(ch.isalpha() for ch in value)


def mrz_valid(value: str) -> bool:
    compact = re.sub(r"\s+", "", value).upper()
    if not 28 <= len(compact) <= 44:
        return False
    has_mrz_chars = all(ch.isalnum() or ch == "<" for ch in compact)
    return has_mrz_chars and ("<" in compact or compact.startswith(("P", "V", "K", "I", "A")))


def account_valid(value: str) -> bool:
    digits = re.sub(r"\D", "", value)
    if not 8 <= len(digits) <= 17:
        return False
    # Avoid double-reporting Luhn-valid card numbers as bank accounts.
    return not (len(digits) >= 13 and luhn_valid(digits))


@dataclass(frozen=True, slots=True)
class PatternSpec:
    name: str
    regex: re.Pattern[str]
    validator: Validator | None = None


_PATTERN_DEFS: dict[str, tuple[str, Validator | None]] = {
    "email": (
        r"(?<![\w.+-])[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}(?![\w.-])",
        None,
    ),
    "phone": (
        r"(?<![\d+])(?:(?:\+\d{1,3}[\s.\-]?)?(?:\(\d{1,4}\)[\s.\-]?|\d{2,4}[\s.\-]?)"
        r"\d{3,4}[\s.\-]?\d{3,4}(?:[\s.\-]?\d{2,4})?)(?![\d])",
        phone_valid,
    ),
    "credit_card": (r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)", luhn_valid),
    "ssn": (r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b", None),
    "iban": (
        r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,4})?\b",
        iban_valid,
    ),
    "bank_account": (r"(?<!\d)\d{8,17}(?!\d)", account_valid),
    "ip_address": (
        r"\b(?:\d{1,3}\.){3}\d{1,3}\b"
        r"|\b(?:[0-9A-Fa-f]{1,4}:){2,7}[0-9A-Fa-f]{0,4}\b",
        ip_valid,
    ),
    "mac_address": (r"\b[0-9A-Fa-f]{2}([:-])(?:[0-9A-Fa-f]{2}\1){4}[0-9A-Fa-f]{2}\b", None),
    "jwt": (r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b", None),
    "api_key": (
        r"\b(?:sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}"
        r"|gh[pousr]_[A-Za-z0-9]{30,}|xox[baprs]-[A-Za-z0-9-]{10,}"
        r"|AIza[0-9A-Za-z_-]{35}|sk_live_[0-9A-Za-z]{24,}|hf_[A-Za-z0-9]{30,})\b",
        None,
    ),
    "crypto_wallet": (
        r"\b(?:bc1[a-zA-HJ-NP-Z0-9]{25,62}|[13][a-km-zA-HJ-NP-Z1-9]{25,34}"
        r"|0x[a-fA-F0-9]{40})\b",
        None,
    ),
    "url_secret": (
        r"https?://[^\s<>\"']*[?&](?:token|access_token|api_key|apikey|key|secret|password"
        r"|passwd|session|sessionid|auth|code)=[^\s<>\"'&]+",
        None,
    ),
    "date_of_birth": (
        r"\b(?:(?:19|20)\d{2}[-/.](?:0?[1-9]|1[0-2])[-/.](?:0?[1-9]|[12]\d|3[01])"
        r"|(?:0?[1-9]|[12]\d|3[01])[-/.](?:0?[1-9]|1[0-2])[-/.](?:19|20)\d{2})\b",
        date_valid,
    ),
    "passport_mrz": (r"(?<![A-Z0-9<])[A-Z0-9<]{28,44}(?![A-Z0-9<])", mrz_valid),
    "driver_license": (r"\b[A-Z]{1,2}\d{5,8}\b", None),
    "national_id": (r"(?<!\d)\d{8,12}(?!\d)", None),
    "employee_id": (r"\bEMP[-\s]?\d{4,8}\b", None),
    "vin": (r"\b[A-HJ-NPR-Z0-9]{17}\b", vin_valid),
    "username": (r"(?<![\w@])@[A-Za-z0-9_.]{2,30}\b", None),
}

_HIGH_FALSE_POSITIVE = {"driver_license", "national_id", "bank_account"}


class PatternRegistry:
    def __init__(self) -> None:
        self._cache: dict[str, PatternSpec] = {}

    def resolve(self, name_or_regex: str) -> PatternSpec:
        if name_or_regex in self._cache:
            return self._cache[name_or_regex]
        if name_or_regex in _PATTERN_DEFS:
            raw, validator = _PATTERN_DEFS[name_or_regex]
            spec = PatternSpec(name_or_regex, re.compile(raw, re.IGNORECASE), validator)
        else:
            spec = PatternSpec(name_or_regex, re.compile(name_or_regex, re.IGNORECASE), None)
        self._cache[name_or_regex] = spec
        return spec

    def names(self) -> list[str]:
        return sorted(_PATTERN_DEFS)


PATTERNS = PatternRegistry()


def _entity_specs(name: str, pattern: str | None, patterns: list[str]) -> list[PatternSpec]:
    raw_patterns = patterns or ([pattern] if pattern else [])
    specs = [PATTERNS.resolve(item) for item in raw_patterns]
    if not specs and name in _PATTERN_DEFS:
        specs = [PATTERNS.resolve(name)]
    return specs


def find_text_detections(
    spans: list[TextSpan],
    profile: ProfileConfig,
    *,
    capture_text: bool = False,
    entity_names: set[str] | None = None,
) -> list[Detection]:
    detections: list[Detection] = []
    for entity_name, cfg in profile.entities.items():
        if not cfg.enabled or cfg.detector != "ocr_regex":
            continue
        if entity_names is not None and entity_name not in entity_names:
            continue
        specs = _entity_specs(entity_name, cfg.pattern, cfg.patterns)
        for span in spans:
            for spec in specs:
                for match in spec.regex.finditer(span.text):
                    value = match.group(0)
                    if spec.validator is not None and not spec.validator(value):
                        continue
                    box: Box = span.sub_box(match.start(), match.end())
                    detections.append(
                        Detection(
                            entity=entity_name,
                            box=box,
                            confidence=span.confidence,
                            source=f"ocr_regex:{spec.name}",
                            action=cfg.action,
                            text=value if capture_text else None,
                        )
                    )
    return detections


def text_entities(profile: ProfileConfig) -> dict[str, object]:
    return {
        name: cfg
        for name, cfg in profile.entities.items()
        if cfg.enabled and cfg.detector == "ocr_regex"
    }
