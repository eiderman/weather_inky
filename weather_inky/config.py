"""Configuration loading and validation for weather_inky."""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import math
import os
from pathlib import Path
import re
import tempfile
import tomllib
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_SOURCE = "~/weather-feed-data/weather.json"
DEFAULT_CONFIG_PATH = Path("~/.config/weather_inky/config.toml")
DEFAULT_STATE_FILE = Path("~/.local/state/weather_inky/state.json")
DEFAULT_CACHE_FILE = Path("~/.local/state/weather_inky/weather_cache.json")

VALID_MODES = ("A", "B", "C")
VALID_UNITS = ("imperial", "metric")
VALID_ROTATIONS = (0, 90, 180, 270)

CONFIG_KEYS: tuple[str, ...] = (
    "source",
    "poll_minutes",
    "default_mode",
    "units",
    "forecast_days",
    "smart_summer_uv",
    "auto_return_minutes",
    "partial_mode_switch",
    "stale_minutes",
    "saturation",
    "art_color_boost",
    "art_contrast",
    "art_night_shadow_lift",
    "rotation",
    "refresh_on_start",
    "http_timeout_seconds",
    "state_file",
    "cache_file",
    "strings_file",
)
_OPTIONAL_PATH_KEYS = frozenset({"state_file", "cache_file", "strings_file"})
_INT_KEYS = frozenset(
    {
        "poll_minutes",
        "forecast_days",
        "auto_return_minutes",
        "stale_minutes",
        "rotation",
        "http_timeout_seconds",
    }
)
_FLOAT_KEYS = frozenset(
    {
        "saturation",
        "art_color_boost",
        "art_contrast",
        "art_night_shadow_lift",
    }
)
_BOOL_KEYS = frozenset(
    {
        "smart_summer_uv",
        "partial_mode_switch",
        "refresh_on_start",
    }
)

_GITHUB_BLOB_RE = re.compile(
    r"^https?://github\.com/(?P<owner>[^/]+)/(?P<repo>[^/]+)/blob/(?P<rest>.+)$"
)


class ConfigError(ValueError):
    """Raised when configuration values are invalid or unreadable."""


def is_url(source: str) -> bool:
    """Return True if `source` looks like an HTTP(S) URL."""
    lower = source.strip().lower()
    return lower.startswith("http://") or lower.startswith("https://")


def normalize_source(source: str) -> str:
    """Normalize a configured weather.json source URL or local file path.

    GitHub web `/blob/` URLs return HTML instead of JSON; automatically rewrite
    them to `raw.githubusercontent.com` so pasting a browser URL works cleanly.
    """
    cleaned = source.strip()
    if not cleaned:
        raise ConfigError("`source` must be a non-empty URL or file path.")

    if is_url(cleaned):
        match = _GITHUB_BLOB_RE.match(cleaned)
        if match:
            raw_url = (
                f"https://raw.githubusercontent.com/"
                f"{match.group('owner')}/{match.group('repo')}/{match.group('rest')}"
            )
            logger.info("Rewrote GitHub blob URL to raw URL: %s", raw_url)
            return raw_url
        return cleaned

    return str(Path(cleaned).expanduser())


@dataclass(frozen=True)
class Config:
    source: str = DEFAULT_SOURCE
    poll_minutes: int = 15
    default_mode: str = "A"
    units: str = "imperial"
    forecast_days: int = 6
    smart_summer_uv: bool = True
    auto_return_minutes: int = 0
    partial_mode_switch: bool = True
    stale_minutes: int = 75
    saturation: float = 0.85
    art_color_boost: float = 1.35
    art_contrast: float = 1.12
    art_night_shadow_lift: float = 0.15
    rotation: int = 0
    refresh_on_start: bool = False
    http_timeout_seconds: int = 15
    state_file: Path = DEFAULT_STATE_FILE
    cache_file: Path = DEFAULT_CACHE_FILE
    strings_file: Path | None = None

    def __post_init__(self) -> None:
        normalized_source = normalize_source(self.source)
        object.__setattr__(self, "source", normalized_source)
        object.__setattr__(self, "state_file", Path(self.state_file).expanduser())
        object.__setattr__(self, "cache_file", Path(self.cache_file).expanduser())
        if self.strings_file is not None:
            object.__setattr__(self, "strings_file", Path(self.strings_file).expanduser())

        mode = str(self.default_mode).upper()
        if mode not in VALID_MODES:
            raise ConfigError(f"Invalid default_mode {self.default_mode!r}; expected one of {VALID_MODES}")
        object.__setattr__(self, "default_mode", mode)

        units = str(self.units).lower()
        if units not in VALID_UNITS:
            raise ConfigError(f"Invalid units {self.units!r}; expected one of {VALID_UNITS}")
        object.__setattr__(self, "units", units)

        if self.poll_minutes < 1:
            raise ConfigError(f"poll_minutes must be >= 1, got {self.poll_minutes}")
        if self.forecast_days not in (5, 6, 7):
            raise ConfigError(f"forecast_days must be 5, 6, or 7, got {self.forecast_days}")
        if self.auto_return_minutes < 0:
            raise ConfigError(f"auto_return_minutes must be >= 0, got {self.auto_return_minutes}")
        if self.stale_minutes < 1:
            raise ConfigError(f"stale_minutes must be >= 1, got {self.stale_minutes}")
        if not (0.0 <= self.saturation <= 1.0):
            raise ConfigError(f"saturation must be between 0.0 and 1.0, got {self.saturation}")
        if self.art_color_boost < 0.0:
            raise ConfigError(f"art_color_boost must be >= 0.0, got {self.art_color_boost}")
        if self.art_contrast < 0.0:
            raise ConfigError(f"art_contrast must be >= 0.0, got {self.art_contrast}")
        if not (0.0 <= self.art_night_shadow_lift <= 1.0):
            raise ConfigError(f"art_night_shadow_lift must be between 0.0 and 1.0, got {self.art_night_shadow_lift}")
        if self.rotation not in VALID_ROTATIONS:
            raise ConfigError(f"rotation must be one of {VALID_ROTATIONS}, got {self.rotation}")
        if self.http_timeout_seconds < 1:
            raise ConfigError(f"http_timeout_seconds must be >= 1, got {self.http_timeout_seconds}")


def _parse_rotation(val: Any) -> int:
    if isinstance(val, str):
        alias = val.strip().lower()
        if alias == "horizontal":
            return 0
        if alias == "vertical":
            return 90
        try:
            return int(alias)
        except ValueError as exc:
            raise ConfigError(f"Invalid rotation value: {val!r}") from exc
    if isinstance(val, bool) or not isinstance(val, int):
        raise ConfigError(f"Invalid rotation value: {val!r}")
    return val


def load_config(
    config_path: Path | None = None,
    *,
    overrides: dict[str, Any] | None = None,
) -> Config:
    """Load TOML configuration (optional if missing when using defaults) + CLI overrides."""
    raw: dict[str, Any] = {}
    if config_path is not None:
        resolved = Path(config_path).expanduser()
        if not resolved.is_file():
            raise ConfigError(f"Config file not found: {resolved}")
        try:
            with resolved.open("rb") as fh:
                raw = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"Failed to parse config file {resolved}: {exc}") from exc

    merged = dict(raw)
    if overrides:
        for key, value in overrides.items():
            if value is not None:
                merged[key] = value

    allowed_keys = set(CONFIG_KEYS)
    unknown = sorted(set(merged) - allowed_keys)
    if unknown:
        raise ConfigError(f"Unknown configuration key(s): {', '.join(unknown)}")

    if "rotation" in merged:
        merged["rotation"] = _parse_rotation(merged["rotation"])

    try:
        return Config(**merged)
    except TypeError as exc:
        raise ConfigError(f"Invalid configuration option types: {exc}") from exc


def default_config_values() -> dict[str, Any]:
    """Return unexpanded default config values suitable for editing and TOML output."""
    return {
        "source": DEFAULT_SOURCE,
        "poll_minutes": 15,
        "default_mode": "A",
        "units": "imperial",
        "forecast_days": 6,
        "smart_summer_uv": True,
        "auto_return_minutes": 0,
        "partial_mode_switch": True,
        "stale_minutes": 75,
        "saturation": 0.85,
        "art_color_boost": 1.35,
        "art_contrast": 1.12,
        "art_night_shadow_lift": 0.15,
        "rotation": 0,
        "refresh_on_start": False,
        "http_timeout_seconds": 15,
        "state_file": "",
        "cache_file": "",
        "strings_file": "",
    }


def read_config_values(config_path: Path | None = None) -> dict[str, Any]:
    """Read raw config values merged over defaults without expanding `~` paths."""
    values = default_config_values()
    if config_path is None:
        return values
    resolved = Path(config_path).expanduser()
    if not resolved.is_file():
        return values
    try:
        with resolved.open("rb") as fh:
            raw = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"Failed to parse config file {resolved}: {exc}") from exc

    unknown = sorted(set(raw) - set(CONFIG_KEYS))
    if unknown:
        raise ConfigError(f"Unknown configuration key(s): {', '.join(unknown)}")

    for key, val in raw.items():
        if key == "rotation":
            values[key] = _parse_rotation(val)
        elif key in _OPTIONAL_PATH_KEYS and val is None:
            values[key] = ""
        else:
            values[key] = val
    return values


def _validate_and_coerce_values(values: dict[str, Any]) -> dict[str, Any]:
    unknown = sorted(set(values) - set(CONFIG_KEYS))
    if unknown:
        raise ConfigError(f"Unknown configuration key(s): {', '.join(unknown)}")

    cleaned: dict[str, Any] = {}
    for key in CONFIG_KEYS:
        if key not in values:
            continue
        raw = values[key]
        if key in _OPTIONAL_PATH_KEYS:
            if raw is None or (isinstance(raw, str) and not raw.strip()):
                continue
            if not isinstance(raw, str):
                raise ConfigError(f"{key} must be a string path.")
            cleaned[key] = raw.strip()
        elif key in _BOOL_KEYS:
            if not isinstance(raw, bool):
                raise ConfigError(f"{key} must be a boolean.")
            cleaned[key] = raw
        elif key in _INT_KEYS:
            if key == "rotation":
                cleaned[key] = _parse_rotation(raw)
            else:
                if isinstance(raw, bool) or not isinstance(raw, int):
                    raise ConfigError(f"{key} must be an integer.")
                cleaned[key] = raw
        elif key in _FLOAT_KEYS:
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise ConfigError(f"{key} must be a number.")
            val_f = float(raw)
            if not math.isfinite(val_f):
                raise ConfigError(f"{key} must be a finite number.")
            cleaned[key] = val_f
        elif key == "source":
            if not isinstance(raw, str) or not raw.strip():
                raise ConfigError("`source` must be a non-empty URL or file path.")
            cleaned[key] = raw.strip()
        elif key == "default_mode":
            if not isinstance(raw, str):
                raise ConfigError("default_mode must be a string ('A', 'B', or 'C').")
            cleaned[key] = raw.strip().upper()
        elif key == "units":
            if not isinstance(raw, str):
                raise ConfigError("units must be a string ('imperial' or 'metric').")
            cleaned[key] = raw.strip().lower()

    # Validate full semantics through Config without discarding unexpanded `~` paths.
    Config(**cleaned)
    return cleaned


def _format_toml_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        return repr(val)
    if isinstance(val, str):
        return json.dumps(val, ensure_ascii=False)
    raise ConfigError(f"Unsupported TOML value type: {type(val).__name__}")


def format_config_toml(values: dict[str, Any]) -> str:
    """Validate and serialize config values to a clean TOML string."""
    return _format_cleaned_toml(_validate_and_coerce_values(values))


def _format_cleaned_toml(cleaned: dict[str, Any]) -> str:
    lines = [
        "# weather_inky configuration",
        "# Managed via weather_inky.web (or edit directly and restart weather-inky.service).",
        "",
    ]
    for key in CONFIG_KEYS:
        if key in cleaned:
            lines.append(f"{key} = {_format_toml_value(cleaned[key])}")
    return "\n".join(lines) + "\n"


def write_config_toml(config_path: Path, values: dict[str, Any]) -> Config:
    """Validate and atomically write config values to `config_path`."""
    cleaned = _validate_and_coerce_values(values)
    validated = Config(**cleaned)
    payload = _format_cleaned_toml(cleaned)
    resolved = Path(config_path).expanduser()
    resolved.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{resolved.name}.",
        suffix=".tmp",
        dir=resolved.parent,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, resolved)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return validated
