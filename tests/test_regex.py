from __future__ import annotations

import pytest

from blinker_redact.config import apply_overrides, load_profile
from blinker_redact.detectors.regex import (
    find_text_detections,
    iban_valid,
    luhn_valid,
    mrz_valid,
    phone_valid,
    vin_valid,
)
from blinker_redact.types import Box, TextSpan


def span(text: str) -> TextSpan:
    return TextSpan(text=text, box=Box(x=0.1, y=0.1, w=0.8, h=0.05), confidence=0.98)


def entities_for(text: str, profile_name: str = "screenshot-default") -> set[str]:
    profile = load_profile(profile_name)
    return {d.entity for d in find_text_detections([span(text)], profile)}


def test_luhn() -> None:
    assert luhn_valid("4111 1111 1111 1111")
    assert luhn_valid("5500005555555559")
    assert not luhn_valid("4111 1111 1111 1112")


def test_iban() -> None:
    assert iban_valid("GB82 WEST 1234 5698 7654 32")
    assert not iban_valid("GB00 WEST 1234 5698 7654 32")


def test_phone_excludes_cards() -> None:
    assert phone_valid("+1 415 555 0134")
    assert not phone_valid("4111 1111 1111 1111")  # Luhn-valid card


def test_vin_and_mrz() -> None:
    assert vin_valid("1HGCM82633A004352")
    assert not vin_valid("12345678901234567")
    assert mrz_valid("P<GBRJOHNSON<<ALICE<<<<<<<<<<<<<<<<<<<<<<<<")
    assert not mrz_valid("Hello world")


def test_email_phone_card_detected() -> None:
    found = entities_for("Email alice@example.com phone +1 415 555 0134")
    assert "email" in found
    assert "phone" in found

    found = entities_for("Card 4111 1111 1111 1111")
    assert "credit_card" in found


def test_invalid_card_not_detected() -> None:
    assert "credit_card" not in entities_for("Card 4111 1111 1111 1112")


def test_api_key_and_jwt_detected() -> None:
    found = entities_for("key sk-proj-abcdefghijklmnopqrstuvwxyz123456")
    assert "api_key" in found

    jwt = (
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0."
        "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
    )
    assert "jwt" in entities_for(f"token {jwt}")


def test_custom_entity_enabled_by_override() -> None:
    profile = apply_overrides(load_profile("screenshot-default"), enable=["employee_id"])
    found = {
        d.entity
        for d in find_text_detections([span("Badge EMP-482913")], profile)
    }
    assert "employee_id" in found


def test_disable_entity() -> None:
    profile = apply_overrides(load_profile("screenshot-default"), disable=["email"])
    found = {d.entity for d in find_text_detections([span("a@b.com")], profile)}
    assert "email" not in found


def test_sub_box_is_within_span() -> None:
    text_span = TextSpan(
        text="contact alice@example.com now",
        box=Box(x=0.2, y=0.3, w=0.4, h=0.05),
        confidence=1.0,
    )
    box = text_span.sub_box(8, 25)
    assert text_span.box.x <= box.x < text_span.box.x2
    assert text_span.box.y == box.y
    assert box.x2 <= text_span.box.x2 + 1e-9


def test_unknown_entity_override_fails() -> None:
    from blinker_redact.errors import ConfigError

    with pytest.raises(ConfigError):
        apply_overrides(load_profile("base"), enable=["does_not_exist"])
