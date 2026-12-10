"""Profile loading, merging, and per-task overrides."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .errors import ConfigError
from .paths import profiles_dir
from .types import RedactionAction

PACKAGE_PROFILE_DIR = Path(__file__).parent / "configs" / "profiles"


class VerificationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    mode: Literal["full", "regions"] = "full"  # full re-reads; regions re-checks redacted boxes
    reocr: bool = True
    qr_recheck: bool = True
    face_recheck: bool = True


class OutputConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    jpeg_quality: int = Field(default=95, ge=1, le=100)
    webp_quality: int = Field(default=95, ge=1, le=100)
    strip_metadata: bool = True
    manifest: bool = True


class RedactionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: RedactionAction = RedactionAction.FILL
    margin_px: int = Field(default=3, ge=0, le=64)
    color: tuple[int, int, int] = (0, 0, 0)
    blur_radius: int = Field(default=18, ge=1, le=200)
    pixelate_blocks: int = Field(default=12, ge=2, le=200)


class EntityConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    detector: str
    action: RedactionAction | None = None
    threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    pattern: str | None = None
    patterns: list[str] = Field(default_factory=list)
    labels: list[str] = Field(default_factory=list)
    description: str = ""
    options: dict[str, Any] = Field(default_factory=dict)


class ProfileConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = 1
    name: str
    extends: str | None = None
    description: str = ""
    entities: dict[str, EntityConfig] = Field(default_factory=dict)
    verification: VerificationConfig = Field(default_factory=VerificationConfig)
    output: OutputConfig = Field(default_factory=OutputConfig)
    redaction: RedactionConfig = Field(default_factory=RedactionConfig)

    def enabled_entities(self) -> dict[str, EntityConfig]:
        return {name: cfg for name, cfg in self.entities.items() if cfg.enabled}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if key == "extends":
            continue
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _profile_dirs() -> tuple[Path, Path]:
    return profiles_dir(), PACKAGE_PROFILE_DIR


def _find_profile_path(name_or_path: str, preferred_dir: Path | None = None) -> Path:
    candidate = Path(name_or_path).expanduser()
    if candidate.is_file():
        return candidate

    names = [name_or_path]
    if not name_or_path.endswith((".yaml", ".yml")):
        names = [f"{name_or_path}.yaml", f"{name_or_path}.yml"]

    dirs: list[Path] = []
    if preferred_dir is not None:
        dirs.append(preferred_dir)
    user_dir, package_dir = _profile_dirs()
    dirs.extend([user_dir, package_dir, Path.cwd()])

    for directory in dirs:
        for name in names:
            path = directory / name
            if path.is_file():
                return path

    available = ", ".join(list_profiles())
    raise ConfigError(f"Unknown profile '{name_or_path}'. Available: {available}")


def _load_raw(path: Path, stack: tuple[Path, ...] = ()) -> dict[str, Any]:
    if path in stack:
        cycle = " -> ".join(p.name for p in (*stack, path))
        raise ConfigError(f"Profile extends cycle: {cycle}")

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise ConfigError(f"Profile {path} must be a YAML mapping")

    extends = raw.get("extends")
    if extends:
        if not isinstance(extends, str):
            raise ConfigError(f"'extends' must be a string in {path}")
        base_path = _find_profile_path(extends, preferred_dir=path.parent)
        base = _load_raw(base_path, (*stack, path))
        raw = _deep_merge(base, raw)
        raw["extends"] = extends  # keep the declared base for round-tripping

    raw.setdefault("name", path.stem)
    return raw


def load_profile(name_or_path: str = "screenshot-default") -> ProfileConfig:
    path = _find_profile_path(name_or_path)
    raw = _load_raw(path)
    try:
        return ProfileConfig.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"Invalid profile {path}:\n{exc}") from exc


def list_profiles() -> list[str]:
    names: set[str] = set()
    for directory in _profile_dirs():
        if directory.is_dir():
            for path in directory.glob("*.y*ml"):
                names.add(path.stem)
    return sorted(names)


def apply_overrides(
    profile: ProfileConfig,
    *,
    enable: Iterable[str] | None = None,
    disable: Iterable[str] | None = None,
    thresholds: dict[str, float] | None = None,
    actions: dict[str, RedactionAction] | None = None,
) -> ProfileConfig:
    data = profile.model_dump(mode="python")
    entities: dict[str, Any] = data["entities"]

    for name in enable or []:
        if name not in entities:
            raise ConfigError(
                f"Cannot enable unknown entity '{name}'. "
                f"Known entities: {', '.join(sorted(entities))}"
            )
        entities[name]["enabled"] = True

    for name in disable or []:
        if name not in entities:
            raise ConfigError(f"Cannot disable unknown entity '{name}'")
        entities[name]["enabled"] = False

    for name, threshold in (thresholds or {}).items():
        if name not in entities:
            raise ConfigError(f"Cannot set threshold for unknown entity '{name}'")
        if not 0.0 <= threshold <= 1.0:
            raise ConfigError(f"Threshold for '{name}' must be between 0 and 1")
        entities[name]["threshold"] = threshold

    for name, action in (actions or {}).items():
        if name not in entities:
            raise ConfigError(f"Cannot set action for unknown entity '{name}'")
        entities[name]["action"] = action

    try:
        return ProfileConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(f"Invalid profile overrides:\n{exc}") from exc


def finalize_profile(profile: ProfileConfig) -> ProfileConfig:
    """Fill defaults that depend on the profile-level redaction config."""
    data = profile.model_dump(mode="python")
    for entity in data["entities"].values():
        if entity.get("action") is None:
            entity["action"] = data["redaction"]["action"]
    return ProfileConfig.model_validate(data)


def parse_name_list(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def parse_thresholds(values: list[str] | None) -> dict[str, float]:
    parsed: dict[str, float] = {}
    for item in values or []:
        if "=" not in item:
            raise ConfigError(f"Threshold must be NAME=VALUE, got '{item}'")
        name, raw = item.split("=", 1)
        try:
            parsed[name.strip()] = float(raw)
        except ValueError as exc:
            raise ConfigError(f"Invalid threshold value '{raw}'") from exc
    return parsed


def save_profile(name: str, config: dict[str, Any], extends: str | None = None) -> Path:
    """Save a custom profile to the user profile directory."""
    user_dir, _ = _profile_dirs()
    user_dir.mkdir(parents=True, exist_ok=True)

    data = config.copy()
    data["name"] = name
    if extends:
        data["extends"] = extends

    path = user_dir / f"{name}.yml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path
