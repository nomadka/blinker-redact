from __future__ import annotations

from typer.testing import CliRunner

from blinker_redact.cli import app

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert "blinker-redact" in result.stdout


def test_entities() -> None:
    result = runner.invoke(app, ["entities"])
    assert result.exit_code == 0
    assert "credit_card" in result.stdout
    assert "face" in result.stdout


def test_profiles() -> None:
    result = runner.invoke(app, ["profiles"])
    assert result.exit_code == 0
    assert "screenshot-default" in result.stdout


def test_help() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "redact" in result.stdout
