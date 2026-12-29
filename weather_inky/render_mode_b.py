"""Mode B renderer: Compact 48h 3-bar strip + multi-day visual Day/Night tiles."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from PIL import Image, ImageDraw

from weather_inky.i18n import DEFAULT_STRINGS, Strings
from weather_inky.icons import draw_snowflake, load_weather_art
from weather_inky.palette import (
    AMBER,
    BLACK,
    BLUE,
    DARK_BLUE,
    DARK_GRAY,
    DAY_TINT,
    GREEN,
    HEIGHT,
    NIGHT_TINT,
    ORANGE,
    RED,
    WHITE,
    WIDTH,
    crisp_draw,
    draw_outlined_text,
    load_font,
)
from weather_inky.render_mode_a import (
    PLOT_W,
    PLOT_X0,
    PLOT_X1,
    draw_gust_strip,
    draw_precip_prob_strip,
    draw_time_axis,
)
from weather_inky.render_top import DIVIDER_Y
from weather_inky.snapshot import (
    build_day_night_segments,
    build_forecast_days,
    collect_chart_alert_regions,
    compute_hourly_band_extremes,
    fmt_precip_mm,
    fmt_snowfall_mm,
    fmt_temp_short,
    parse_utc,
    snapshot_tz,
    wind_gust_tier,
)


def _draw_compact_48h_bars(
    draw: ImageDraw.ImageDraw,
    snapshot: dict[str, Any],
    *,
    units: str,
    strings: Strings = DEFAULT_STRINGS,
) -> int:
    """Draw the 3-bar 48h summary (Time/High-Low/Alerts + Precip + Gusts) and return bottom y."""
    tz = snapshot_tz(snapshot)
    raw_hourly = ((snapshot.get("forecast") or {}).get("open_meteo_hourly") or [])[:48]
    parsed: list[tuple[dict[str, Any], datetime]] = []
    for pt in raw_hourly:
        dt = parse_utc(pt.get("time_utc"))
        if dt is not None:
            parsed.append((pt, dt))

    bar1_y0 = DIVIDER_Y + 6    # 218
    bar1_h = 24                # 218..242
    precip_y0 = bar1_y0 + bar1_h + 3   # 245
    precip_h = 10                      # 245..255
    gust_y0 = precip_y0 + precip_h + 3  # 258
    gust_h = 8                         # 258..266
    axis_y = gust_y0 + gust_h + 2      # 268..280

    if len(parsed) < 2:
        draw.text(
            (WIDTH // 2, bar1_y0 + 24),
            strings.get("mode_b.unavailable"),
            font=load_font(12, bold=True),
            fill=DARK_GRAY,
            anchor="mm",
        )
        return axis_y + 14

    hourly = [p[0] for p in parsed]
    times = [p[1] for p in parsed]
    t_min, t_max = times[0], times[-1]
    t_span = max((t_max - t_min).total_seconds(), 1.0)

    def x_of(dt: datetime) -> float:
        return PLOT_X0 + ((dt - t_min).total_seconds() / t_span) * PLOT_W

    # Bar 1: Yellow (day) / Grey (night) shading + warning overlay + High/Low temps
    draw.text((PLOT_X0 - 5, bar1_y0 + bar1_h // 2), strings.get("mode_b.bar_48h"), font=load_font(12, bold=True), fill=BLACK, anchor="rm")
    for seg_start, seg_end, is_day in build_day_night_segments(snapshot, t_min, t_max):
        sx0 = max(PLOT_X0, int(round(x_of(seg_start))))
        sx1 = min(PLOT_X1, int(round(x_of(seg_end))))
        if sx1 > sx0:
            draw.rectangle(
                (sx0, bar1_y0, sx1, bar1_y0 + bar1_h),
                fill=DAY_TINT if is_day else NIGHT_TINT,
            )

    # Alert overlays along top & bottom edges of the 48h bar (hazards on top of lower-priority alerts)
    for reg in reversed(collect_chart_alert_regions(snapshot, t_min, t_max)):
        rx0 = max(PLOT_X0 + 1, int(round(x_of(reg.start))))
        rx1 = min(PLOT_X1 - 1, max(rx0 + 4, int(round(x_of(reg.end)))))
        accent = GREEN if reg.kind == "opportunity" else (AMBER if reg.kind == "advisory" else RED)
        draw.rectangle((rx0, bar1_y0 + 1, rx1, bar1_y0 + 4), fill=accent)
        draw.rectangle((rx0, bar1_y0 + bar1_h - 4, rx1, bar1_y0 + bar1_h - 1), fill=accent)

    # Midnight divider lines (weekday labels sit cleanly on the time axis below to avoid collisions)
    prev_dk = times[0].astimezone(tz).strftime("%Y-%m-%d")
    for dt in times[1:]:
        local = dt.astimezone(tz)
        dk = local.strftime("%Y-%m-%d")
        if dk != prev_dk:
            prev_dk = dk
            mx = int(round(x_of(dt)))
            draw.line((mx, bar1_y0, mx, bar1_y0 + bar1_h), fill=BLACK, width=1)

    # High / Low numerals positioned directly at their day-high / night-low hour
    font_hl = load_font(13, bold=True)
    markers: list[tuple[float, str, tuple[int, int, int]]] = []
    for ext in compute_hourly_band_extremes(snapshot, hourly, times, tz, units=units, min_hours=4):
        if ext.is_high:
            markers.append((x_of(times[ext.idx]), strings.get("mode_b.high_label", temp=ext.val), RED))
        else:
            markers.append((x_of(times[ext.idx]), strings.get("mode_b.low_label", temp=ext.val), DARK_BLUE))
    markers.sort(key=lambda m: m[0])

    placed_right = PLOT_X0 + 2
    for mx, txt, color in markers:
        bb = draw.textbbox((0, 0), txt, font=font_hl)
        tw = bb[2] - bb[0]
        cx = max(PLOT_X0 + tw / 2 + 4, min(PLOT_X1 - tw / 2 - 4, mx))
        if cx - tw / 2 - 4 < placed_right:
            cx = placed_right + tw / 2 + 4
        if cx + tw / 2 + 2 > PLOT_X1:
            continue
        placed_right = cx + tw / 2 + 4
        draw.rectangle(
            (cx - tw / 2 - 3, bar1_y0 + 5, cx + tw / 2 + 3, bar1_y0 + bar1_h - 5),
            fill=WHITE,
        )
        draw.text((cx, bar1_y0 + bar1_h // 2), txt, font=font_hl, fill=color, anchor="mm")

    draw.rectangle((PLOT_X0, bar1_y0, PLOT_X1, bar1_y0 + bar1_h), outline=BLACK, width=1)

    # Bar 2: Collapsed Precip % Blue Strip
    draw_precip_prob_strip(
        draw,
        hourly,
        times,
        x_of,
        y0=precip_y0,
        height=precip_h,
        label=strings.get("mode_b.strip_precip"),
        units=units,
        show_snow_badge=False,
    )

    # Bar 3: Wind Gusts Ribbon
    draw_gust_strip(
        draw,
        hourly,
        times,
        x_of,
        y0=gust_y0,
        height=gust_h,
        label=strings.get("mode_b.strip_gusts"),
    )

    draw_time_axis(
        draw,
        hourly,
        times,
        x_of,
        tz,
        y_text=axis_y,
        tick_top=gust_y0 + gust_h,
        day_at_midnight=True,
    )
    return axis_y + 14


def _tile_frame_color(icon_name: str, opp_accent: str | None) -> tuple[tuple[int, int, int], int]:
    if opp_accent == "red":
        return (RED, 3)
    if opp_accent == "green":
        return (GREEN, 3)
    if opp_accent == "blue":
        return (BLUE, 3)
    if icon_name.startswith("storm"):
        return (RED, 2)
    if icon_name.startswith(("clear-day", "partly-cloudy-day")):
        return (AMBER, 2)
    return (BLACK, 2)


def _draw_forecast_tile(
    img: Image.Image,
    *,
    x: int,
    y: int,
    w: int,
    h: int,
    icon_name: str,
    temp_str: str,
    snow_str: str = "",
    rain_str: str = "",
    gust_tier: str = "calm",
    opp_accent: str | None = None,
    opp_pill: str | None = None,
    art_color_boost: float = 1.35,
    art_contrast: float = 1.12,
    art_night_shadow_lift: float = 0.15,
    strings: Strings = DEFAULT_STRINGS,
) -> None:
    """Draw a single compact Day or Night visual tile with no word description."""
    art = load_weather_art(
        icon_name,
        (w, h),
        color_boost=art_color_boost,
        contrast=art_contrast,
        night_shadow_lift=art_night_shadow_lift,
    )
    img.paste(art, (x, y))
    draw = crisp_draw(img)

    # Color-coded frame around every artwork tile (thicker on Aurora/Meteor nights).
    frame_c, frame_w = _tile_frame_color(icon_name, opp_accent)
    draw.rectangle((x, y, x + w - 1, y + h - 1), outline=frame_c, width=frame_w)

    # Top-right badge: Opportunity pill > Snow pill > Rain pill
    font_pill = load_font(12, bold=True)
    if opp_pill:
        p_bg = RED if opp_accent == "red" else (GREEN if opp_accent == "green" else BLUE)
        pb = draw.textbbox((0, 0), opp_pill, font=font_pill)
        pw = (pb[2] - pb[0]) + 8
        draw.rectangle((x + w - pw - 3, y + 3, x + w - 3, y + 18), fill=p_bg, outline=WHITE, width=1)
        draw.text((x + w - 3 - pw // 2, y + 10), opp_pill, font=font_pill, fill=WHITE, anchor="mm")
    elif snow_str:
        pb = draw.textbbox((0, 0), snow_str, font=font_pill)
        pw = (pb[2] - pb[0]) + 18
        px0 = x + w - pw - 3
        draw.rectangle((px0, y + 3, x + w - 3, y + 18), fill=WHITE, outline=BLUE, width=1)
        draw_snowflake(draw, px0 + 7, y + 10.5, 3.8, color=BLUE, width=1)
        draw.text((px0 + 14, y + 10), snow_str, font=font_pill, fill=DARK_BLUE, anchor="lm")
    elif rain_str:
        pb = draw.textbbox((0, 0), rain_str, font=font_pill)
        pw = (pb[2] - pb[0]) + 8
        px0 = x + w - pw - 3
        draw.rectangle((px0, y + 3, x + w - 3, y + 18), fill=WHITE, outline=BLUE, width=1)
        draw.text((px0 + pw // 2, y + 10), rain_str, font=font_pill, fill=BLUE, anchor="mm")

    # Small wind-gust warning badge in bottom-right if Windy / Strong (>= 25 mph)
    if gust_tier in ("windy", "strong"):
        w_bg = RED if gust_tier == "strong" else ORANGE
        draw.rectangle((x + w - 22, y + h - 17, x + w - 3, y + h - 3), fill=w_bg, outline=WHITE, width=1)
        draw.text((x + w - 12, y + h - 10), strings.get("mode_b.wind_badge"), font=load_font(10, bold=True), fill=WHITE, anchor="mm")

    # Bottom-left: crisp bold temperature numeral (artwork keeps bottom-left dark)
    font_temp = load_font(20 if h >= 82 else 18, bold=True)
    draw_outlined_text(
        draw,
        (x + 6, y + h - 4),
        temp_str,
        font=font_temp,
        fill=WHITE,
        stroke_fill=BLACK,
        stroke_width=3,
        anchor="lb",
    )


def render_mode_b_lower(
    img: Image.Image,
    snapshot: dict[str, Any],
    *,
    units: str = "imperial",
    forecast_days: int = 6,
    art_color_boost: float = 1.35,
    art_contrast: float = 1.12,
    art_night_shadow_lift: float = 0.15,
    strings: Strings = DEFAULT_STRINGS,
) -> None:
    """Render Mode B's lower half: 3-bar 48h strip + visual multi-day Day/Night tiles."""
    draw = crisp_draw(img)
    draw.rectangle((0, DIVIDER_Y + 1, WIDTH - 1, HEIGHT - 1), fill=WHITE)

    next_y = _draw_compact_48h_bars(draw, snapshot, units=units, strings=strings)

    tz = snapshot_tz(snapshot)
    days = build_forecast_days(snapshot, tz, max_days=forecast_days, strings=strings)
    if not days:
        draw.text(
            (WIDTH // 2, (next_y + HEIGHT) // 2),
            strings.get("mode_b.forecast_unavailable"),
            font=load_font(15, bold=True),
            fill=DARK_GRAY,
            anchor="mm",
        )
        return

    n_days = len(days)
    margin_x = 8
    avail_w = WIDTH - 2 * margin_x  # 784
    header_y = next_y + 2           # ~284
    header_h = 16
    tile_top = header_y + header_h  # ~300
    tile_gap_y = 4
    avail_h = HEIGHT - 6 - tile_top  # ~174
    tile_h = (avail_h - tile_gap_y) // 2  # ~85px per tile

    # Choose clean column geometry close to 4:3 without excessive cropping.
    if n_days == 7:
        gap_x = 7
        col_w = (avail_w - gap_x * (n_days - 1)) // n_days  # 106px
    elif n_days == 6:
        gap_x = 10
        col_w = (avail_w - gap_x * (n_days - 1)) // n_days  # 122px
    else:
        # 5 days (or fewer): cap width near 4:3 (~132px) and distribute cleanly
        col_w = min(132, (avail_w - 12 * max(n_days - 1, 0)) // max(n_days, 1))
        gap_x = (avail_w - col_w * n_days) // max(n_days - 1, 1) if n_days > 1 else 0

    total_row_w = col_w * n_days + gap_x * max(n_days - 1, 0)
    start_x = (WIDTH - total_row_w) // 2

    font_day = load_font(13, bold=True)
    font_date = load_font(12, bold=False)

    for idx, d in enumerate(days):
        cx = start_x + idx * (col_w + gap_x)
        # Column header: colorful Blue pill for Today, blue weekday + black date for subsequent days
        hdr_label = d.label
        hdr_date = f" {d.month_day}" if d.month_day and col_w >= 115 else ""
        if idx == 0:
            draw.rectangle((cx, header_y, cx + col_w - 1, header_y + header_h - 2), fill=BLUE)
            draw.text((cx + 5, header_y + 7), f"{hdr_label}{hdr_date}", font=font_day, fill=WHITE, anchor="lm")
        else:
            draw.text((cx + 2, header_y + 7), hdr_label, font=font_day, fill=DARK_BLUE, anchor="lm")
            if hdr_date:
                lb = draw.textbbox((0, 0), hdr_label, font=font_day)
                draw.text((cx + 2 + (lb[2] - lb[0]), header_y + 7), hdr_date, font=font_date, fill=BLACK, anchor="lm")

        # Day tile (blanked out for Today after sunset)
        if not d.day_past:
            day_snow = fmt_snowfall_mm(d.day_snow_mm, units)
            day_rain = fmt_precip_mm(d.day_precip_mm, units).replace(" in", '"') if (not day_snow and d.day_precip_mm >= 1.0) else ""
            _, _, day_gust_tier = wind_gust_tier(d.day_gusts_max_mps)
            _draw_forecast_tile(
                img,
                x=cx,
                y=tile_top,
                w=col_w,
                h=tile_h,
                icon_name=d.day_icon,
                temp_str=fmt_temp_short(d.high_c, units),
                snow_str=day_snow,
                rain_str=day_rain,
                gust_tier=day_gust_tier,
                art_color_boost=art_color_boost,
                art_contrast=art_contrast,
                art_night_shadow_lift=art_night_shadow_lift,
                strings=strings,
            )

        # Night tile
        night_snow = fmt_snowfall_mm(d.night_snow_mm, units) if not d.night_opp_pill else ""
        night_rain = (
            fmt_precip_mm(d.night_precip_mm, units).replace(" in", '"')
            if (not d.night_opp_pill and not night_snow and d.night_precip_mm >= 1.0)
            else ""
        )
        _draw_forecast_tile(
            img,
            x=cx,
            y=tile_top + tile_h + tile_gap_y,
            w=col_w,
            h=tile_h,
            icon_name=d.night_icon,
            temp_str=fmt_temp_short(d.low_c, units),
            snow_str=night_snow,
            rain_str=night_rain,
            opp_accent=d.night_opp_accent,
            opp_pill=d.night_opp_pill,
            art_color_boost=art_color_boost,
            art_contrast=art_contrast,
            art_night_shadow_lift=art_night_shadow_lift,
            strings=strings,
        )
