"""Atomic JSON state persistence for weather_inky."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import logging
import os
from pathlib import Path
import tempfile

logger = logging.getLogger(__name__)


@dataclass
class DisplayState:
    mode: str | None = None
    units: str | None = None
    last_generated_at_utc: str | None = None
    last_rendered_mode: str | None = None
    last_rendered_units: str | None = None
    last_rendered_stale: bool = False
    last_rendered_offline: bool = False
    etag: str | None = None
    last_modified: str | None = None


def load_state(path: Path) -> DisplayState:
    """Load persisted state from JSON, returning defaults if missing or corrupt."""
    resolved = path.expanduser()
    if not resolved.is_file():
        return DisplayState()
    try:
        data = json.loads(resolved.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("State root must be a JSON object")
    except Exception as exc:
        logger.warning("Failed to read state file %s (%s); starting fresh", resolved, exc)
        return DisplayState()

    raw_mode = data.get("mode")
    mode = str(raw_mode).upper() if raw_mode is not None else None
    if mode not in ("A", "B", "C"):
        mode = None
    raw_units = data.get("units")
    units = str(raw_units).lower() if raw_units is not None else None
    if units not in ("imperial", "metric"):
        units = None
    return DisplayState(
        mode=mode,
        units=units,
        last_generated_at_utc=data.get("last_generated_at_utc"),
        last_rendered_mode=data.get("last_rendered_mode"),
        last_rendered_units=data.get("last_rendered_units"),
        last_rendered_stale=bool(data.get("last_rendered_stale", False)),
        last_rendered_offline=bool(data.get("last_rendered_offline", False)),
        etag=data.get("etag"),
        last_modified=data.get("last_modified"),
    )


def save_state(path: Path, state: DisplayState) -> None:
    """Atomically write state JSON to disk with fsync to survive sudden power loss."""
    resolved = path.expanduser()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(asdict(state), indent=2, sort_keys=True) + "\n"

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
