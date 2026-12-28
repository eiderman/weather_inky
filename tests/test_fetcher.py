"""Tests for local/HTTP snapshot fetching, ETag 304 handling, and offline cache fallback."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
import urllib.error

from weather_inky.fetcher import fetch_snapshot
from weather_inky.state import DisplayState, load_state, save_state


class _FakeHTTPResponse:
    def __init__(self, body: bytes, headers: dict[str, str] | None = None) -> None:
        self._body = body
        self.headers = headers or {}

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *_exc) -> None:
        return None


class FetcherAndStateTests(unittest.TestCase):
    def _sample_snapshot(self, gen: str = "2026-12-28T21:20:42Z") -> dict:
        return {"meta": {"generated_at_utc": gen}, "current": {"temperature": {"value": -2.5}}}

    def test_local_source_and_cache_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "weather.json"
            cache = Path(tmp) / "cache.json"
            src.write_text(json.dumps(self._sample_snapshot()), encoding="utf-8")

            res = fetch_snapshot(str(src), cache_file=cache)
            self.assertIsNotNone(res.snapshot)
            self.assertTrue(res.changed)
            self.assertFalse(res.offline)
            self.assertTrue(cache.is_file())

            # Delete source -> falls back to cached snapshot with offline=True
            src.unlink()
            res2 = fetch_snapshot(str(src), cache_file=cache)
            self.assertIsNotNone(res2.snapshot)
            self.assertTrue(res2.from_cache)
            self.assertTrue(res2.offline)
            self.assertIsNotNone(res2.error)

    def test_http_200_then_304_not_modified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache.json"
            snap = self._sample_snapshot()
            seen_headers: list[dict[str, str]] = []

            def fake_urlopen(req, timeout=15):
                seen_headers.append(dict(req.header_items()))
                if req.get_header("If-none-match") == '"v1"':
                    raise urllib.error.HTTPError(req.full_url, 304, "Not Modified", {}, None)
                return _FakeHTTPResponse(
                    json.dumps(snap).encode("utf-8"),
                    headers={"ETag": '"v1"', "Last-Modified": "Mon, 28 Dec 2026 21:20:42 GMT"},
                )

            url = "https://raw.githubusercontent.com/eiderman/blewett_weather/main/weather.json"
            r1 = fetch_snapshot(url, cache_file=cache, urlopen_fn=fake_urlopen)
            self.assertTrue(r1.changed)
            self.assertFalse(r1.offline)
            self.assertEqual(r1.etag, '"v1"')

            r2 = fetch_snapshot(url, cache_file=cache, etag=r1.etag, urlopen_fn=fake_urlopen)
            self.assertFalse(r2.changed)
            self.assertTrue(r2.from_cache)
            self.assertFalse(r2.offline)
            self.assertEqual(r2.snapshot["meta"]["generated_at_utc"], "2026-12-28T21:20:42Z")

            # If cache was wiped before 304, fetcher retries cleanly without If-None-Match
            cache.unlink()
            r3 = fetch_snapshot(url, cache_file=cache, etag=r1.etag, urlopen_fn=fake_urlopen)
            self.assertTrue(r3.changed)
            self.assertFalse(r3.offline)

    def test_http_rejects_html_and_uses_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache.json"
            cache.write_text(json.dumps(self._sample_snapshot()), encoding="utf-8")

            def html_urlopen(req, timeout=15):
                return _FakeHTTPResponse(b"<html>not json</html>")

            res = fetch_snapshot(
                "https://example.com/weather.json",
                cache_file=cache,
                urlopen_fn=html_urlopen,
            )
            self.assertTrue(res.offline)
            self.assertTrue(res.from_cache)
            self.assertIsNotNone(res.snapshot)

    def test_state_atomic_roundtrip_and_corrupt_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            st_path = Path(tmp) / "state.json"
            original = DisplayState(
                mode="B",
                last_generated_at_utc="2026-12-28T21:20:42Z",
                last_rendered_mode="B",
                etag='"abc"',
            )
            save_state(st_path, original)
            loaded = load_state(st_path)
            self.assertEqual(loaded, original)

            st_path.write_text("{not valid json", encoding="utf-8")
            recovered = load_state(st_path)
            self.assertIsNone(recovered.mode)
            self.assertIsNone(recovered.last_rendered_mode)


if __name__ == "__main__":
    unittest.main()
