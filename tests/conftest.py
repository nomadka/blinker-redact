"""Shared test fixtures. Never use real personal data in this repo."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from blinker_redact.detectors.face import YUNET_FILENAME


@pytest.fixture(autouse=True)
def isolated_blinker_home(tmp_path, monkeypatch):
    home = tmp_path / "blinker-home"
    models = home / "models"
    models.mkdir(parents=True)
    real_model = Path.home() / ".blinker-redact" / "models" / YUNET_FILENAME
    if real_model.is_file():
        shutil.copy2(real_model, models / YUNET_FILENAME)

    monkeypatch.setenv("BLINKER_REDACT_HOME", str(home))
    monkeypatch.setenv("BLINKER_REDACT_MODEL_DIR", str(models))
    monkeypatch.setenv("BLINKER_REDACT_DB", str(home / "usage.sqlite3"))
    return home
