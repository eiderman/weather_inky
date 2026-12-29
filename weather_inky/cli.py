"""Command-line interface for weather_inky daemon and offline PNG preview."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import logging
from pathlib import Path
import sys

from weather_inky.app import WeatherInkyApp
from weather_inky.config import ConfigError, DEFAULT_CONFIG_PATH, load_config
from weather_inky.fetcher import fetch_snapshot
from weather_inky.i18n import load_strings
from weather_inky.palette import simulate_spectra6
from weather_inky.renderer import render_error_screen, render_weather


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="weather-inky",
        description="Multi-source weather display for Pimoroni Inky Impression (Spectra 6).",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help=f"Path to TOML config file (default: {DEFAULT_CONFIG_PATH} if present).",
    )
    parser.add_argument(
        "--source",
        type=str,
        default=None,
        help="Override weather.json URL or local file path.",
    )
    parser.add_argument(
        "--mode",
        type=str,
        choices=("A", "B", "C", "a", "b", "c"),
        default=None,
        help="Override display mode (A=48h graph, B=7-day + compact 48h, C=details).",
    )
    parser.add_argument(
        "--units",
        type=str,
        choices=("imperial", "metric"),
        default=None,
        help="Override display units.",
    )
    parser.add_argument(
        "--forecast-days",
        type=int,
        choices=(5, 6, 7),
        default=None,
        help="Override number of forecast days shown in Mode B.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Fetch once, update the Inky display, and exit.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force a display redraw even if the snapshot timestamp is unchanged.",
    )
    parser.add_argument(
        "--render-png",
        type=Path,
        default=None,
        help="Render the screen to a PNG file without touching Inky hardware (offline preview).",
    )
    parser.add_argument(
        "--dither-preview",
        action="store_true",
        help="With --render-png, simulate 6-color Spectra 6 Floyd-Steinberg dithering.",
    )
    parser.add_argument(
        "--check-config",
        action="store_true",
        help="Validate configuration and print resolved settings, then exit.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    config_path = args.config
    if config_path is None and DEFAULT_CONFIG_PATH.expanduser().is_file():
        config_path = DEFAULT_CONFIG_PATH

    overrides = {
        "source": args.source,
        "default_mode": args.mode.upper() if args.mode else None,
        "units": args.units,
        "forecast_days": args.forecast_days,
    }
    try:
        config = load_config(config_path, overrides=overrides)
        strings = load_strings(config.strings_file)
    except (ConfigError, ValueError) as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    if args.check_config:
        print("Configuration OK:")
        print(f"  source:              {config.source}")
        print(f"  poll_minutes:        {config.poll_minutes}")
        print(f"  default_mode:        {config.default_mode}")
        print(f"  units:               {config.units}")
        print(f"  forecast_days:       {config.forecast_days}")
        print(f"  smart_summer_uv:     {config.smart_summer_uv}")
        print(f"  auto_return_minutes: {config.auto_return_minutes}")
        print(f"  partial_mode_switch: {config.partial_mode_switch}")
        print(f"  saturation:          {config.saturation}")
        print(f"  rotation:            {config.rotation}")
        print(f"  state_file:          {config.state_file}")
        print(f"  cache_file:          {config.cache_file}")
        print(f"  strings_file:        {config.strings_file or '(built-in en)'}")
        return 0

    if args.render_png is not None:
        from weather_inky.config import is_url

        result = fetch_snapshot(
            config.source,
            cache_file=config.cache_file if is_url(config.source) else None,
            timeout=config.http_timeout_seconds,
        )
        if result.snapshot is None:
            img = render_error_screen(result.error or "No data", config.source, strings=strings)
        else:
            # For offline previews of historical fixtures, default reference clock to snapshot time
            # unless user wants real-time staleness.
            gen_iso = (result.snapshot.get("meta") or {}).get("generated_at_utc")
            now_utc = datetime.now(timezone.utc)
            if gen_iso and not config.source.startswith("http"):
                from weather_inky.snapshot import parse_utc

                parsed = parse_utc(gen_iso)
                if parsed is not None:
                    now_utc = parsed
            img = render_weather(
                result.snapshot,
                mode=config.default_mode,
                units=config.units,
                forecast_days=config.forecast_days,
                smart_summer_uv=config.smart_summer_uv,
                stale_minutes=config.stale_minutes,
                offline=result.offline,
                now_utc=now_utc,
                art_color_boost=config.art_color_boost,
                art_contrast=config.art_contrast,
                art_night_shadow_lift=config.art_night_shadow_lift,
                strings=strings,
            )

        if args.dither_preview:
            img = simulate_spectra6(img)
        args.render_png.parent.mkdir(parents=True, exist_ok=True)
        img.save(args.render_png)
        print(f"Rendered {args.render_png} ({img.width}x{img.height}, mode={config.default_mode})")
        return 0

    # Real Inky hardware path
    from weather_inky.buttons import InkyButtons
    from weather_inky.display import InkyDisplay

    display = InkyDisplay(rotation=config.rotation)
    if args.once:
        app = WeatherInkyApp(config, display, buttons=None)
        try:
            app.refresh(force=args.force or True)
        finally:
            app.close()
        return 0

    buttons = InkyButtons(native_resolution=display.native_resolution)
    app = WeatherInkyApp(config, display, buttons=buttons)
    app.run()
    return 0
