"""Shared error types."""

from __future__ import annotations


class BlinkerError(Exception):
    """Base error for Blinker."""


class ConfigError(BlinkerError):
    """Invalid profile or override."""


class InputError(BlinkerError):
    """Unsupported or unreadable input."""


class DetectorUnavailable(BlinkerError):
    """A detector is enabled but its dependency or model is missing."""


class VerificationError(BlinkerError):
    """Verification could not run."""
