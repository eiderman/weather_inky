"""Fetch weather.json from an HTTP(S) URL or local file with ETag and cache fallback."""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import tempfile
from typing import Any, Callable
import urllib.error
import urllib.request

from weather_inky.config import is_url

logger = logging.getLogger(__name__)

USER_AGENT = "weather-inky/0.1 (+https://github.com/eiderman/weather_inky)"


@dataclass(frozen=True)
class FetchResult:
    snapshot: dict[str, Any] | None
    changed: bool
    from_cache: bool
    offline: bool
    error: str | None = None
    etag: str | None = None
    last_modified: str | None = None


def _validate_snapshot_json(data: Any, source: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object from {source}, got {type(data).__name__}")
    if "current" not in data and "meta" not in data:
        raise ValueError(
            f"JSON from {source} does not look like a weather.json snapshot (missing 'current'/'meta')"
        )
    return data


def _write_cache_atomic(cache_file: Path, raw_bytes: bytes) -> None:
    resolved = cache_file.expanduser()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{resolved.name}.",
        suffix=".tmp",
        dir=resolved.parent,
    )
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw_bytes)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, resolved)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _read_cache(cache_file: Path) -> dict[str, Any] | None:
    resolved = cache_file.expanduser()
    if not resolved.is_file():
        return None
    try:
        data = json.loads(resolved.read_text(encoding="utf-8"))
        return _validate_snapshot_json(data, str(resolved))
    except Exception as exc:
        logger.warning("Ignoring unreadable cache file %s: %s", resolved, exc)
        return None


def _fetch_local(source: str, cache_file: Path | None) -> FetchResult:
    src_path = Path(source).expanduser()
    try:
        raw_bytes = src_path.read_bytes()
        data = _validate_snapshot_json(json.loads(raw_bytes.decode("utf-8")), str(src_path))
    except Exception as exc:
        logger.warning("Failed to read local weather source %s: %s", src_path, exc)
        cached = _read_cache(cache_file) if cache_file is not None else None
        return FetchResult(
            snapshot=cached,
            changed=False,
            from_cache=cached is not None,
            offline=True,
            error=str(exc),
        )

    if cache_file is not None:
        try:
            _write_cache_atomic(cache_file, raw_bytes)
        except Exception as exc:
            logger.warning("Could not update cache %s: %s", cache_file, exc)

    return FetchResult(
        snapshot=data,
        changed=True,
        from_cache=False,
        offline=False,
    )


def _fetch_http(
    url: str,
    *,
    cache_file: Path,
    etag: str | None,
    last_modified: str | None,
    timeout: int,
    urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
) -> FetchResult:
    def _do_request(use_conditional: bool) -> FetchResult:
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        }
        if use_conditional:
            if etag:
                headers["If-None-Match"] = etag
            if last_modified:
                headers["If-Modified-Since"] = last_modified

        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urlopen_fn(req, timeout=timeout) as resp:
                raw_bytes = resp.read()
                resp_headers = resp.headers
                new_etag = resp_headers.get("ETag") if resp_headers else None
                new_lm = resp_headers.get("Last-Modified") if resp_headers else None
        except urllib.error.HTTPError as exc:
            if exc.code == 304:
                cached = _read_cache(cache_file)
                if cached is not None:
                    return FetchResult(
                        snapshot=cached,
                        changed=False,
                        from_cache=True,
                        offline=False,
                        etag=etag,
                        last_modified=last_modified,
                    )
                if use_conditional:
                    logger.info("Received 304 Not Modified but cache is missing; re-fetching full body")
                    return _do_request(use_conditional=False)
            raise

        data = _validate_snapshot_json(json.loads(raw_bytes.decode("utf-8")), url)
        try:
            _write_cache_atomic(cache_file, raw_bytes)
        except Exception as exc:
            logger.warning("Could not write cache %s: %s", cache_file, exc)

        return FetchResult(
            snapshot=data,
            changed=True,
            from_cache=False,
            offline=False,
            etag=new_etag or etag,
            last_modified=new_lm or last_modified,
        )

    try:
        return _do_request(use_conditional=True)
    except Exception as exc:
        logger.warning("Failed to fetch weather from %s: %s", url, exc)
        cached = _read_cache(cache_file)
        return FetchResult(
            snapshot=cached,
            changed=False,
            from_cache=cached is not None,
            offline=True,
            error=str(exc),
            etag=etag,
            last_modified=last_modified,
        )


def fetch_snapshot(
    source: str,
    *,
    cache_file: Path | None,
    etag: str | None = None,
    last_modified: str | None = None,
    timeout: int = 15,
    urlopen_fn: Callable[..., Any] = urllib.request.urlopen,
) -> FetchResult:
    """Load weather.json from either an HTTP(S) URL or a local file path."""
    if is_url(source):
        if cache_file is None:
            raise ValueError("cache_file is required for HTTP(S) sources")
        return _fetch_http(
            source,
            cache_file=cache_file,
            etag=etag,
            last_modified=last_modified,
            timeout=timeout,
            urlopen_fn=urlopen_fn,
        )
    return _fetch_local(source, cache_file=cache_file)
