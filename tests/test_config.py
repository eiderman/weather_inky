"""Tests for configuration loading, URL normalization, and validation."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from weather_inky.config import Config, ConfigError, is_url, load_config, normalize_source


class ConfigTests(unittest.TestCase):
    def test_github_blob_url_rewritten_to_raw(self) -> None:
        blob = "https://github.com/eiderman/blewett_weather/blob/main/weather.json"
        self.assertEqual(
            normalize_source(blob),
            "https://raw.githubusercontent.com/eiderman/blewett_weather/main/weather.json",
        )

    def test_raw_and_pages_urls_preserved(self) -> None:
        pages = "https://eiderman.github.io/blewett_weather/weather.json"
        self.assertTrue(is_url(pages))
        self.assertEqual(normalize_source(pages), pages)

    def test_default_source_is_local_weatherstation_path(self) -> None:
        cfg = Config()
        self.assertFalse(is_url(cfg.source))
        self.assertTrue(cfg.source.endswith("/weatherstation-data/weather.json"))
        self.assertNotIn("~", cfg.source)

    def test_local_path_expanded(self) -> None:
        local = normalize_source("~/weatherstation-data/weather.json")
        self.assertFalse(is_url(local))
        self.assertTrue(local.endswith("/weatherstation-data/weather.json"))
        self.assertNotIn("~", local)

    def test_load_toml_and_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.toml"
            cfg_path.write_text(
                'source = "https://github.com/eiderman/blewett_weather/blob/main/weather.json"\n'
                'poll_minutes = 20\n'
                'forecast_days = 5\n'
                'rotation = "vertical"\n',
                encoding="utf-8",
            )
            cfg = load_config(cfg_path, overrides={"default_mode": "b", "units": "metric"})
            self.assertEqual(
                cfg.source,
                "https://raw.githubusercontent.com/eiderman/blewett_weather/main/weather.json",
            )
            self.assertEqual(cfg.poll_minutes, 20)
            self.assertEqual(cfg.forecast_days, 5)
            self.assertEqual(cfg.rotation, 90)
            self.assertEqual(cfg.default_mode, "B")
            self.assertEqual(cfg.units, "metric")

    def test_invalid_values_raise_config_error(self) -> None:
        with self.assertRaises(ConfigError):
            Config(forecast_days=4)
        with self.assertRaises(ConfigError):
            Config(default_mode="Z")
        with self.assertRaises(ConfigError):
            Config(saturation=1.5)
        with self.assertRaises(ConfigError):
            Config(source="   ")


if __name__ == "__main__":
    unittest.main()
