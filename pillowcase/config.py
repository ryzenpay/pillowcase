"""Environment settings and pillowcase.yml profile loading."""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import yaml

from .errors import ConfigError
from .profiles import PROFILE_KEYS, Profile

#: Pillow's own default. Overridable via PILLOWCASE_MAX_PIXELS.
DEFAULT_MAX_PIXELS = 89_478_485


@dataclass
class Settings:
    input: Path
    output: Path
    config_path: Path
    quality: int
    strip_metadata: bool
    reencode: bool
    resize: bool
    convert: bool
    continue_on_error: bool
    jobs: int
    max_pixels: int


def _default_jobs() -> int:
    getter = getattr(os, "process_cpu_count", None) or os.cpu_count
    return max(1, getter() or 1)


def _env_bool(env: Mapping[str, str], key: str, default: bool) -> bool:
    raw = env.get(key)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized == "true":
        return True
    if normalized == "false":
        return False
    raise ConfigError(f"{key} must be 'true' or 'false', got {raw!r}")


QUALITY_BOUNDS = (1, 100)
JOBS_BOUNDS = (1, 1024)
MAX_PIXELS_BOUNDS = (1, 2**40)


def _check_int_range(label: str, value: int, bounds: tuple[int, int]) -> None:
    """Validate an integer is within the specified inclusive range.

    Args:
        label: How to name the setting in the error message — the env var
            name for the environment path, ``override 'name'`` for the CLI path
        value: The integer to validate
        bounds: Inclusive (low, high) pair

    Raises:
        ConfigError if value is outside the bounds
    """
    low, high = bounds
    if not low <= value <= high:
        raise ConfigError(f"{label} must be between {low} and {high}, got {value}")


def _env_int(env: Mapping[str, str], key: str, default: int,
             bounds: tuple[int, int]) -> int:
    raw = env.get(key)
    if raw is None:
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        raise ConfigError(f"{key} must be an integer, got {raw!r}") from None
    _check_int_range(key, value, bounds)
    return value


def _apply_overrides(settings: Settings, overrides: Mapping[str, Any]) -> None:
    """Apply CLI overrides to settings with validation.

    Rejects unknown keys and validates values against the same constraints
    as environment variables.
    """
    valid_keys = set(Settings.__dataclass_fields__.keys())
    for key, value in overrides.items():
        if key not in valid_keys:
            raise ConfigError(f"unknown override key {key!r}")
        if value is None:
            continue
        # Validate the override value using the same constraints as env parsing
        if key == "quality":
            _check_quality("override", value)
        elif key in ("jobs", "max_pixels"):
            if not isinstance(value, int) or isinstance(value, bool):
                raise ConfigError(f"override {key!r} must be an integer, got {value!r}")
            bounds = JOBS_BOUNDS if key == "jobs" else MAX_PIXELS_BOUNDS
            _check_int_range(f"override {key!r}", value, bounds)
        elif key in ("strip_metadata", "reencode", "resize", "convert",
                     "continue_on_error"):
            if not isinstance(value, bool):
                raise ConfigError(f"override {key!r} must be true or false, got {value!r}")
        setattr(settings, key, value)


def load_settings(env: Mapping[str, str],
                  overrides: Mapping[str, Any] | None = None) -> Settings:
    """Build Settings from the environment, then apply CLI overrides.

    Precedence: overrides (CLI) > environment > default.
    """
    settings = Settings(
        input=Path(env.get("PILLOWCASE_INPUT", "/input")),
        output=Path(env.get("PILLOWCASE_OUTPUT", "/output")),
        config_path=Path(env.get("PILLOWCASE_CONFIG", "/config/pillowcase.yml")),
        quality=_env_int(env, "PILLOWCASE_QUALITY", 82, QUALITY_BOUNDS),
        strip_metadata=_env_bool(env, "PILLOWCASE_STRIP_METADATA", False),
        reencode=_env_bool(env, "PILLOWCASE_REENCODE", True),
        resize=_env_bool(env, "PILLOWCASE_RESIZE", True),
        convert=_env_bool(env, "PILLOWCASE_CONVERT", True),
        continue_on_error=_env_bool(env, "PILLOWCASE_CONTINUE_ON_ERROR", False),
        jobs=_env_int(env, "PILLOWCASE_JOBS", _default_jobs(), JOBS_BOUNDS),
        max_pixels=_env_int(env, "PILLOWCASE_MAX_PIXELS", DEFAULT_MAX_PIXELS,
                            MAX_PIXELS_BOUNDS),
    )
    _apply_overrides(settings, overrides or {})
    return settings


def _check_quality(where: str, value: Any) -> None:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ConfigError(f"{where}: 'quality' must be an integer, got {value!r}")
    _check_int_range(f"{where}: 'quality'", value, QUALITY_BOUNDS)


def _check_widths(where: str, value: Any) -> None:
    if not isinstance(value, list):
        raise ConfigError(f"{where}: 'widths' must be a list, got {value!r}")
    if not value:
        raise ConfigError(f"{where}: 'widths' must be a non-empty list")
    for entry in value:
        if entry == "original":
            continue
        if isinstance(entry, int) and not isinstance(entry, bool) and entry > 0:
            continue
        raise ConfigError(
            f"{where}: 'widths' entries must be positive integers or "
            f'"original", got {entry!r}'
        )


def _check_formats(where: str, value: Any) -> None:
    if not isinstance(value, list):
        raise ConfigError(f"{where}: 'formats' must be a list, got {value!r}")
    if not value:
        raise ConfigError(f"{where}: 'formats' must be a non-empty list")
    for entry in value:
        if not isinstance(entry, str) or not entry.strip():
            raise ConfigError(
                f"{where}: 'formats' entries must be non-empty strings, got {entry!r}"
            )


def _check_str(where: str, key: str, value: Any) -> None:
    if not isinstance(value, str):
        raise ConfigError(f"{where}: {key!r} must be a string, got {value!r}")


def _check_bool(where: str, key: str, value: Any) -> None:
    if not isinstance(value, bool):
        raise ConfigError(f"{where}: {key!r} must be true or false, got {value!r}")


_VALIDATORS = {
    "match": lambda w, v: _check_str(w, "match", v),
    "filename": lambda w, v: _check_str(w, "filename", v),
    "quality": _check_quality,
    "widths": _check_widths,
    "formats": _check_formats,
    "strip_metadata": lambda w, v: _check_bool(w, "strip_metadata", v),
    "reencode": lambda w, v: _check_bool(w, "reencode", v),
    "resize": lambda w, v: _check_bool(w, "resize", v),
    "convert": lambda w, v: _check_bool(w, "convert", v),
}


def load_profiles(path: Path) -> list[Profile]:
    if not path.exists():
        return []
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except yaml.YAMLError as e:
        raise ConfigError(f"could not parse {path}: {e}") from e
    if not isinstance(data, dict):
        raise ConfigError(
            "pillowcase.yml must be a mapping with a top-level 'profiles' key, "
            f"got {type(data).__name__}"
        )
    unknown_top = set(data) - {"profiles"}
    if unknown_top:
        raise ConfigError(
            f"pillowcase.yml has unknown top-level keys: {sorted(unknown_top)}"
        )
    raw_profiles = data.get("profiles", [])
    if raw_profiles is None:
        raw_profiles = []
    if not isinstance(raw_profiles, list):
        raise ConfigError("'profiles' must be a list")

    result = []
    for i, entry in enumerate(raw_profiles):
        where = f"profile #{i + 1}"
        if not isinstance(entry, dict):
            raise ConfigError(f"{where} must be a mapping")
        unknown = set(entry) - PROFILE_KEYS
        if unknown:
            raise ConfigError(f"{where} has unknown keys: {sorted(unknown)}")
        if "match" not in entry or entry["match"] is None:
            raise ConfigError(f"{where} is missing required 'match'")
        if not isinstance(entry["match"], str) or not entry["match"]:
            raise ConfigError(
                f"{where}: 'match' must be a non-empty string, got {entry['match']!r}"
            )
        for key, value in entry.items():
            if value is not None:
                _VALIDATORS[key](where, value)
        result.append(Profile(**entry))
    return result
