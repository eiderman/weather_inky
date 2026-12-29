"""Top-level rendering facade for Modes A, B, C, and offline/error screens."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from PIL import Image

from weather_inky.i18n import DEFAULT_STRINGS, Strings
from weather_inky.palette import BLACK, DARK_GRAY, HEIGHT, RED, WHITE, WIDTH, crisp_draw, load_font, truncate_text
from weather_inky.render_mode_a import render_mode_a_lower
from weather_inky.render_mode_b import render_mode_b_lower
from weather_inky.render_mode_c import render_mode_c
from weather_inky.render_top import LOWER_HALF_REGION, render_shared_top

__all__ = ["LOWER_HALF_REGION", "render_weather", "render_error_screen"]


def render_weather(
    snapshot: dict[str, Any],
    *,
    mode: str = "A",
    units: str = "imperial",
    forecast_days: int = 6,
    smart_summer_uv: bool = True,
    stale_minutes: int = 75,
    offline: bool = False,
    now_utc: datetime | None = None,
    art_color_boost: float = 1.35,
    art_contrast: float = 1.12,
    art_night_shadow_lift: float = 0.15,
    strings: Strings = DEFAULT_STRINGS,
) -> Image.Image:
    """Render an 800x480 RGB image for the requested display mode ('A', 'B', or 'C')."""
    mode_up = mode.upper()
    img = Image.new("RGB", (WIDTH, HEIGHT), WHITE)

    if mode_up == "C":
        render_mode_c(
            img,
            snapshot,
            units=units,
            stale_minutes=stale_minutes,
            offline=offline,
            now_utc=now_utc,
            strings=strings,
        )
        return img

    render_shared_top(
        img,
        snapshot,
        mode=mode_up,
        units=units,
        smart_summer_uv=smart_summer_uv,
        stale_minutes=stale_minutes,
        offline=offline,
        now_utc=now_utc,
        art_color_boost=art_color_boost,
        art_contrast=art_contrast,
        art_night_shadow_lift=art_night_shadow_lift,
        strings=strings,
    )

    if mode_up == "B":
        render_mode_b_lower(
            img,
            snapshot,
            units=units,
            forecast_days=forecast_days,
            art_color_boost=art_color_boost,
            art_contrast=art_contrast,
            art_night_shadow_lift=art_night_shadow_lift,
            strings=strings,
        )
    else:
        render_mode_a_lower(img, snapshot, units=units, strings=strings)

    return img


def render_error_screen(
    message: str,
    source: str,
    *,
    strings: Strings = DEFAULT_STRINGS,
) -> Image.Image:
    """Render a clear fallback screen when no weather snapshot or cache is available."""
    img = Image.new("RGB", (WIDTH, HEIGHT), WHITE)
    draw = crisp_draw(img)
    draw.rectangle((0, 0, WIDTH - 1, 32), fill=RED)
    draw.text((12, 16), strings.get("error.banner"), font=load_font(16, bold=True), fill=WHITE, anchor="lm")

    draw.text(
        (WIDTH // 2, 180),
        strings.get("error.title"),
        font=load_font(26, bold=True),
        fill=BLACK,
        anchor="mm",
    )
    draw.text(
        (WIDTH // 2, 230),
        truncate_text(draw, strings.get("error.source", source=source), load_font(14, bold=False), WIDTH - 60),
        font=load_font(14, bold=False),
        fill=DARK_GRAY,
        anchor="mm",
    )
    draw.text(
        (WIDTH // 2, 265),
        truncate_text(draw, message, load_font(14, bold=True), WIDTH - 60),
        font=load_font(14, bold=True),
        fill=RED,
        anchor="mm",
    )
    draw.text(
        (WIDTH // 2, 340),
        strings.get("error.hint"),
        font=load_font(14, bold=False),
        fill=BLACK,
        anchor="mm",
    )
    return img
