"""Externalized UI strings loader with optional TOML override file support."""

from __future__ import annotations

import logging
from pathlib import Path
import tomllib
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_STRINGS_PATH = Path(__file__).resolve().parent / "assets" / "i18n" / "en.toml"


class Strings:
    """Read-only lookup for localized UI strings using `section.key` paths."""

    def __init__(self, data: dict[str, dict[str, str]]) -> None:
        self._data = data

    def get(self, key: str, /, **kwargs: Any) -> str:
        section, _, name = key.partition(".")
        if not name:
            raise KeyError(f"String key must be 'section.name', got {key!r}")
        template = self._data.get(section, {}).get(name)
        if template is None:
            raise KeyError(f"Unknown i18n string key: {key!r}")
        if kwargs:
            return template.format(**kwargs)
        return template

    def wmo(self, code: int | None) -> str:
        section = self._data.get("wmo", {})
        if code is None:
            return section.get("default", "Cloudy")
        return section.get(str(code), section.get("default", "Cloudy"))


def _read_toml_dict(path: Path) -> dict[str, Any]:
    with path.open("rb") as fh:
        return tomllib.load(fh)


def load_strings(override_path: Path | None = None) -> Strings:
    """Load the bundled English strings and optionally overlay a user TOML file."""
    base_raw = _read_toml_dict(DEFAULT_STRINGS_PATH)
    merged: dict[str, dict[str, str]] = {}
    for sec, values in base_raw.items():
        if isinstance(values, dict):
            merged[sec] = {str(k): str(v) for k, v in values.items()}

    if override_path is not None:
        resolved = Path(override_path).expanduser()
        if not resolved.is_file():
            raise ValueError(f"strings_file not found: {resolved}")
        try:
            override_raw = _read_toml_dict(resolved)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ValueError(f"Failed to parse strings_file {resolved}: {exc}") from exc

        for sec, values in override_raw.items():
            if not isinstance(values, dict):
                logger.warning("Ignoring non-table section %r in %s", sec, resolved)
                continue
            if sec not in merged:
                logger.warning("Ignoring unknown section %r in %s", sec, resolved)
                continue
            for k, v in values.items():
                sk = str(k)
                if sk not in merged[sec]:
                    logger.warning("Ignoring unknown string key %r.%r in %s", sec, sk, resolved)
                    continue
                merged[sec][sk] = str(v)

    return Strings(merged)


DEFAULT_STRINGS = load_strings()
