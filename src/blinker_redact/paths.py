"""Filesystem locations for user data, models, profiles, and the usage ledger."""

from __future__ import annotations

import os
from pathlib import Path

APP_DIR_NAME = ".blinker-redact"


def home_dir() -> Path:
    override = os.environ.get("BLINKER_REDACT_HOME")
    if override:
        return Path(override).expanduser()
    return Path.home() / APP_DIR_NAME


def ensure_home() -> Path:
    path = home_dir()
    path.mkdir(parents=True, exist_ok=True)
    return path


def model_dir() -> Path:
    override = os.environ.get("BLINKER_REDACT_MODEL_DIR")
    if override:
        return Path(override).expanduser()
    return home_dir() / "models"


def profiles_dir() -> Path:
    override = os.environ.get("BLINKER_REDACT_PROFILE_DIR")
    if override:
        return Path(override).expanduser()
    return home_dir() / "profiles"


def db_path() -> Path:
    override = os.environ.get("BLINKER_REDACT_DB")
    if override:
        return Path(override).expanduser()
    return home_dir() / "usage.sqlite3"


def repo_model_dir() -> Path:
    """Convenience fallback for development checkouts."""
    return Path.cwd() / "models"


def find_model(filename: str) -> Path | None:
    """Return the first existing model path, or None."""
    candidates = [model_dir() / filename, repo_model_dir() / filename]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None
