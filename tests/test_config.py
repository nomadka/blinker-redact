from __future__ import annotations

import pytest

from blinker_redact.config import (
    apply_overrides,
    finalize_profile,
    list_profiles,
    load_profile,
    parse_thresholds,
)
from blinker_redact.errors import ConfigError


def test_profiles_exist() -> None:
    names = list_profiles()
    for expected in (
        "base",
        "screenshot-default",
        "browser-agent",
        "documents-strict",
        "photo-standard",
        "financial",
        "faces-only",
    ):
        assert expected in names


def test_extends_and_defaults() -> None:
    profile = load_profile("screenshot-default")
    assert profile.name == "screenshot-default"
    assert profile.entities["email"].enabled
    assert profile.entities["email"].action.value == "fill"
    assert not profile.entities["person_name"].enabled
    assert profile.verification.enabled


def test_overrides() -> None:
    profile = apply_overrides(
        load_profile("screenshot-default"),
        enable=["person_name"],
        disable=["phone"],
        thresholds={"face": 0.9},
    )
    assert profile.entities["person_name"].enabled
    assert not profile.entities["phone"].enabled
    assert profile.entities["face"].threshold == 0.9


def test_finalize_fills_action() -> None:
    profile = finalize_profile(load_profile("base"))
    assert profile.entities["email"].action is not None


def test_unknown_profile() -> None:
    with pytest.raises(ConfigError):
        load_profile("not-a-real-profile")


def test_threshold_parser() -> None:
    assert parse_thresholds(["face=0.8", "qr_code=0.5"]) == {
        "face": 0.8,
        "qr_code": 0.5,
    }
    with pytest.raises(ConfigError):
        parse_thresholds(["face"])


def test_extends_cycle_detection(tmp_path) -> None:
    a = tmp_path / "a.yaml"
    b = tmp_path / "b.yaml"
    a.write_text("name: a\nextends: b\nentities: {}\n", encoding="utf-8")
    b.write_text("name: b\nextends: a\nentities: {}\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_profile(str(a))
