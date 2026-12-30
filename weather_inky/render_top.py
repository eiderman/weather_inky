"""Shared top bar (narrow alert overlay / calm header) and current conditions half."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from PIL import Image

from weather_inky.i18n import DEFAULT_STRINGS, Strings
from weather_inky.icons import (
    draw_alert_glyph,
    draw_moon_phase,
    draw_snowflake,
    draw_wind_arrow,
    load_weather_art,
)
from weather_inky.palette import (
    AMBER,
    BLACK,
    BLUE,
    DARK_BLUE,
    DARK_GRAY,
    GREEN,
    HEIGHT,
    ORANGE,
    RED,
    WHITE,
    WIDTH,
    YELLOW,
    crisp_draw,
    draw_outlined_text,
    load_font,
    truncate_text,
)
from weather_inky.snapshot import (
    AlertItem,
    aurora_thresholds,
    aqi_tier,
    collect_alerts,
    find_tonight_peak_kp,
    fmt_elev,
    fmt_local_day_time,
    fmt_local_time_compact,
    fmt_precip_mm,
    fmt_snow_depth,
    fmt_speed,
    fmt_temp,
    is_currently_night,
    kp_tier,
    parse_utc,
    snapshot_age_minutes,
    snapshot_tz,
    source_short_tag,
    wind_gust_tier,
    wmo_short_label,
    wmo_to_icon_base,
)

# Shared vertical layout geometry (all x/width aligned to 4px for E673 partial refresh).
TOP_BAR_H = 26
TOP_HALF_Y = 30
TOP_HALF_H = 178
DIVIDER_Y = 212
LOWER_HALF_REGION = (0, DIVIDER_Y, WIDTH, HEIGHT - DIVIDER_Y)  # (0, 212, 800, 268)


def _alert_colors(alert: AlertItem) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """Return `(bg_color, fg_color)` for the narrow top alert bar."""
    if alert.tone == "opportunity":
        if alert.severity == "prime":
            return (GREEN, WHITE)
        return (BLUE, WHITE)
    if alert.severity in ("extreme", "severe", "warning", "watch"):
        return (RED, WHITE)
    return (YELLOW, BLACK)


def render_top_bar(
    img: Image.Image,
    snapshot: dict[str, Any],
    *,
    mode: str,
    units: str = "imperial",
    stale_minutes: int = 75,
    offline: bool = False,
    now_utc: datetime | None = None,
    strings: Strings = DEFAULT_STRINGS,
) -> None:
    """Draw either the narrow active-alert overlay or the calm header bar at y=0..26."""
    draw = crisp_draw(img)
    tz = snapshot_tz(snapshot)
    alerts = collect_alerts(snapshot)

    gen_dt = parse_utc((snapshot.get("meta") or {}).get("generated_at_utc"))
    age_min = snapshot_age_minutes(snapshot, now_utc=now_utc)
    is_stale = age_min > stale_minutes
    time_str = fmt_local_time_compact(gen_dt, tz) if gen_dt else "—"
    if offline:
        status_str = strings.get("top_bar.offline", time=time_str)
    elif is_stale:
        status_str = strings.get("top_bar.stale", time=time_str)
    else:
        status_str = strings.get("top_bar.updated", time=time_str)

    font_bold = load_font(15, bold=True)
    font_small = load_font(13, bold=True)

    if alerts:
        primary = alerts[0]
        bg, fg = _alert_colors(primary)
        draw.rectangle((0, 0, WIDTH - 1, TOP_BAR_H - 1), fill=bg)
        draw.line((0, TOP_BAR_H - 1, WIDTH - 1, TOP_BAR_H - 1), fill=BLACK, width=1)

        # Right side: compact timestamp so user always knows freshness.
        right_x = WIDTH - 8
        st_bbox = draw.textbbox((0, 0), status_str, font=font_small)
        st_w = st_bbox[2] - st_bbox[0]
        draw.text((right_x, TOP_BAR_H // 2), status_str, font=font_small, fill=fg, anchor="rm")
        right_x -= st_w + 10

        # If a hazard is primary AND there is also a viewing opportunity, show a compact right chip.
        opp_alerts = [a for a in alerts[1:] if a.tone == "opportunity"]
        remaining_count = len(alerts) - 1
        if primary.tone == "hazard" and opp_alerts:
            opp = opp_alerts[0]
            opp_bg, opp_fg = _alert_colors(opp)
            opp_label = strings.get("top_bar.chip_aurora" if opp.icon_key == "aurora" else "top_bar.chip_meteors")
            ob = draw.textbbox((0, 0), opp_label, font=font_small)
            ow = (ob[2] - ob[0]) + 14
            ox0 = right_x - ow
            draw.rectangle((ox0, 3, right_x, TOP_BAR_H - 4), fill=opp_bg, outline=WHITE, width=1)
            draw.text((ox0 + ow // 2, TOP_BAR_H // 2), opp_label, font=font_small, fill=opp_fg, anchor="mm")
            right_x = ox0 - 8
            remaining_count -= 1

        # Left side: alert glyph + concise title + valid-until + optional "+N more"
        draw_alert_glyph(draw, 8, 5, 16, primary.icon_key, fg=fg, bg=bg)
        until_str = fmt_local_day_time(primary.valid_until, tz) if primary.valid_until else ""
        parts = [primary.title.upper()]
        if until_str:
            parts.append(strings.get("top_bar.until", time=until_str))
        if remaining_count > 0:
            parts.append(strings.get("top_bar.more_alerts", count=remaining_count))
        headline = " · ".join(parts)
        max_w = max(40, right_x - 32)
        fitted = truncate_text(draw, headline, font_bold, max_w)
        draw.text((30, TOP_BAR_H // 2), fitted, font=font_bold, fill=fg, anchor="lm")
        return

    # Calm header bar (no active alerts): rich royal blue bar with crisp white text.
    draw.rectangle((0, 0, WIDTH - 1, TOP_BAR_H - 1), fill=BLUE)
    draw.line((0, TOP_BAR_H - 1, WIDTH - 1, TOP_BAR_H - 1), fill=DARK_BLUE, width=1)

    loc = snapshot.get("location") or {}
    site_name = str(loc.get("name") or strings.get("top_bar.default_site_name"))
    elev = fmt_elev(loc.get("elevation"), units)
    left_title = f"{site_name} · {elev}" if elev else site_name
    draw.text((8, TOP_BAR_H // 2), left_title, font=font_bold, fill=WHITE, anchor="lm")

    # Right side: Updated time (source diagnostics live on Mode C to keep the header calm).
    right_x = WIDTH - 8
    if is_stale or offline:
        sb = draw.textbbox((0, 0), status_str, font=font_small)
        sw = (sb[2] - sb[0]) + 10
        draw.rectangle((right_x - sw, 3, right_x, TOP_BAR_H - 4), fill=YELLOW, outline=BLACK, width=1)
        draw.text((right_x - sw // 2, TOP_BAR_H // 2), status_str, font=font_small, fill=BLACK, anchor="mm")
    else:
        draw.text(
            (right_x, TOP_BAR_H // 2),
            status_str,
            font=font_small,
            fill=WHITE,
            anchor="rm",
        )


def _hero_frame_color(base_icon: str, is_night: bool) -> tuple[int, int, int]:
    if base_icon == "storm":
        return RED
    if not is_night and base_icon in ("clear", "partly-cloudy"):
        return AMBER
    return BLACK


def _draw_hero_card(
    img: Image.Image,
    snapshot: dict[str, Any],
    *,
    units: str,
    art_color_boost: float = 1.35,
    art_contrast: float = 1.12,
    art_night_shadow_lift: float = 0.15,
    strings: Strings = DEFAULT_STRINGS,
) -> None:
    """Draw the 238x178 (4:3) current conditions artwork hero card."""
    x0, y0 = 8, TOP_HALF_Y
    w, h = 238, TOP_HALF_H

    cur = snapshot.get("current") or {}
    night = is_currently_night(snapshot)
    rain_mm = ((cur.get("rain") or {}).get("value")) or 0.0
    base = wmo_to_icon_base(cur.get("weather_code"), 0.0, float(rain_mm))
    art = load_weather_art(
        f"{base}-{'night' if night else 'day'}",
        (w, h),
        color_boost=art_color_boost,
        contrast=art_contrast,
        night_shadow_lift=art_night_shadow_lift,
    )
    img.paste(art, (x0, y0))

    draw = crisp_draw(img)
    frame_color = _hero_frame_color(base, night)
    draw.rectangle((x0, y0, x0 + w - 1, y0 + h - 1), outline=frame_color, width=2)

    # Top-left: condition description with deep-navy pill backdrop for vivid contrast.
    desc = str(cur.get("weather_description") or wmo_short_label(cur.get("weather_code"), strings=strings))
    font_desc = load_font(14, bold=True)
    font_tag = load_font(12, bold=True)

    src_tag = source_short_tag((cur.get("temperature") or {}).get("source"))
    tag_w = 0
    if src_tag:
        tb = draw.textbbox((0, 0), src_tag, font=font_tag)
        tag_w = (tb[2] - tb[0]) + 10
        draw.rectangle((x0 + w - tag_w - 6, y0 + 6, x0 + w - 6, y0 + 24), fill=DARK_BLUE)
        draw.text((x0 + w - 6 - tag_w // 2, y0 + 15), src_tag, font=font_tag, fill=WHITE, anchor="mm")

    max_desc_w = w - tag_w - 22
    desc_fit = truncate_text(draw, desc, font_desc, max_desc_w)
    db = draw.textbbox((0, 0), desc_fit, font=font_desc)
    dw = (db[2] - db[0]) + 10
    draw.rectangle((x0 + 6, y0 + 6, x0 + 6 + dw, y0 + 25), fill=DARK_BLUE)
    draw.text((x0 + 11, y0 + 15), desc_fit, font=font_desc, fill=WHITE, anchor="lm")

    # Bottom navy sub-bar with gold accent rule for crisp temperature + feels-like readout.
    bar_top = y0 + h - 30
    draw.rectangle((x0 + 2, bar_top, x0 + w - 3, y0 + h - 3), fill=DARK_BLUE)
    draw.line((x0 + 2, bar_top, x0 + w - 3, bar_top), fill=YELLOW, width=1)

    temp_c = (cur.get("temperature") or {}).get("value")
    temp_str = fmt_temp(temp_c, units, digits=1)
    font_temp = load_font(40, bold=True)
    draw_outlined_text(
        draw,
        (x0 + 10, bar_top - 3),
        temp_str,
        font=font_temp,
        fill=WHITE,
        stroke_fill=BLACK,
        stroke_width=3,
        anchor="lb",
    )

    feels_c = (cur.get("apparent_temperature") or {}).get("value")
    rh = cur.get("relative_humidity")
    dew = cur.get("dew_point")
    sub_parts = [strings.get("hero.feels_like", temp=fmt_temp(feels_c, units, digits=0))]
    if rh is not None:
        sub_parts.append(strings.get("hero.humidity", rh=round(rh)))
    if dew is not None:
        sub_parts.append(strings.get("hero.dew_point", temp=fmt_temp(dew, units, digits=0)))
    sub_str = " · ".join(sub_parts)
    font_sub = load_font(13, bold=True)
    sub_fit = truncate_text(draw, sub_str, font_sub, w - 14)
    draw.text((x0 + 8, y0 + h - 15), sub_fit, font=font_sub, fill=WHITE, anchor="lm")


def _wind_value_color(tier: str) -> tuple[int, int, int]:
    return {
        "strong": RED,
        "windy": ORANGE,
        "gusty": AMBER,
        "breezy": DARK_GRAY,
    }.get(tier, BLACK)


def _draw_metric_tiles(
    img: Image.Image,
    snapshot: dict[str, Any],
    *,
    units: str,
    smart_summer_uv: bool = True,
    strings: Strings = DEFAULT_STRINGS,
) -> None:
    """Draw the 3x2 grid of 6 metric tiles (175x86 px each) beside the hero."""
    draw = crisp_draw(img)
    tz = snapshot_tz(snapshot)
    cur = snapshot.get("current") or {}
    snowpack = snapshot.get("snowpack") or {}
    aq = snapshot.get("air_quality") or {}
    sm = (snapshot.get("astronomy") or {}).get("sun_moon") or {}

    # 1. Wind / Gusts
    wind = cur.get("wind") or {}
    w_speed = fmt_speed(wind.get("speed"), units)
    w_dir = f" {wind['direction_cardinal']}" if wind.get("direction_cardinal") else ""
    _, w_term, w_tier = wind_gust_tier(wind.get("gusts"), strings=strings)
    if wind.get("gusts") is not None:
        g_speed = fmt_speed(wind.get("gusts"), units)
        gust_detail = (
            strings.get("tiles.wind_gusts_with_term", speed=g_speed, term=w_term)
            if w_term
            else strings.get("tiles.wind_gusts", speed=g_speed)
        )
    else:
        gust_detail = strings.get("tiles.wind_no_gusts")

    # 2. Snow Depth (or UV & Solar in summer when snow depth == 0)
    snow_depth_m = (cur.get("snow_depth") or {}).get("value")
    use_uv_swap = (
        smart_summer_uv
        and (snow_depth_m is None or snow_depth_m <= 0.0)
        and (cur.get("uv_index") is not None)
    )
    if use_uv_swap:
        uv_val = cur.get("uv_index")
        rad = cur.get("shortwave_radiation")
        uv_accent = RED if (uv_val is not None and uv_val >= 8) else (AMBER if (uv_val is not None and uv_val >= 6) else YELLOW)
        tile2 = {
            "kind": "text",
            "label": strings.get("tiles.uv_label"),
            "accent": uv_accent,
            "tag": "Meteo",
            "tag_bg": None,
            "value": strings.get("tiles.uv_value", value=f"{uv_val:.1f}") if uv_val is not None else "—",
            "value_color": RED if (uv_val is not None and uv_val >= 8) else (AMBER if (uv_val is not None and uv_val >= 6) else BLACK),
            "detail": f"{round(rad)} W/m²" if rad is not None else strings.get("tiles.uv_solar_fallback"),
        }
    else:
        hist_depth = (snowpack.get("historical_comparison") or {}).get("snow_depth") or {}
        delta_24 = (snowpack.get("deltas") or {}).get("snow_depth_24h")
        if snow_depth_m and hist_depth.get("percent_of_median") is not None:
            snow_detail = strings.get(
                "tiles.snow_pct_median",
                pct=round(hist_depth["percent_of_median"]),
                median=fmt_snow_depth(hist_depth.get("median"), units),
            )
        elif delta_24 is not None:
            snow_detail = strings.get("tiles.snow_24h", delta=fmt_snow_depth(delta_24, units, signed=True))
        else:
            snow_detail = strings.get("tiles.snow_observed")
        tile2 = {
            "kind": "snow" if (snow_depth_m or 0) > 0 else "text",
            "label": strings.get("tiles.snow_label"),
            "accent": BLUE,
            "tag": source_short_tag((cur.get("snow_depth") or {}).get("source")),
            "tag_bg": None,
            "value": fmt_snow_depth(snow_depth_m, units),
            "value_color": BLUE if (snow_depth_m or 0) > 0 else BLACK,
            "detail": snow_detail,
        }

    # 3. Precip Today
    p_today = (cur.get("precip_today") or {}).get("value")
    p_yest = (cur.get("precip_yesterday") or {}).get("value")
    tile3 = {
        "kind": "text",
        "label": strings.get("tiles.precip_label"),
        "accent": BLUE,
        "tag": source_short_tag((cur.get("precip_today") or {}).get("source")),
        "tag_bg": None,
        "value": fmt_precip_mm(p_today, units),
        "value_color": BLUE if (p_today or 0) > 0 else BLACK,
        "detail": strings.get("tiles.precip_yesterday", amount=fmt_precip_mm(p_yest, units)),
    }

    # 4. Tonight's Aurora
    tonight_kp = find_tonight_peak_kp(snapshot)
    kp_val = tonight_kp.get("kp") if tonight_kp else (snapshot.get("aurora") or {}).get("observed_kp")
    kp_label, kp_t = kp_tier(kp_val, aurora_thresholds(snapshot), strings=strings)
    kp_color = RED if kp_t == "storm" else (GREEN if kp_t == "active" else BLACK)
    kp_time = parse_utc(tonight_kp.get("time_utc")) if tonight_kp else None
    kp_detail = (
        strings.get("tiles.aurora_peak", time=fmt_local_time_compact(kp_time, tz, include_minutes=False))
        if kp_time
        else strings.get("tiles.aurora_observed")
    )
    tile4 = {
        "kind": "text",
        "label": strings.get("tiles.aurora_label"),
        "accent": RED if kp_t == "storm" else GREEN,
        "tag": kp_label,
        "tag_bg": GREEN if kp_t in ("active", "storm") else None,
        "value": strings.get("tiles.aurora_value", value=f"{kp_val:.1f}") if kp_val is not None else "—",
        "value_color": kp_color if kp_val is not None else BLACK,
        "detail": kp_detail,
    }

    # 5. Air Quality
    aqi_val = aq.get("us_aqi")
    aq_label, aq_t = aqi_tier(aqi_val, strings=strings)
    aq_color = RED if aq_t == "bad" else (AMBER if aq_t == "warn" else GREEN)
    aq_accent = RED if aq_t == "bad" else (YELLOW if aq_t == "warn" else GREEN)
    aq_tag_bg = RED if aq_t == "bad" else (YELLOW if aq_t == "warn" else None)
    pm25 = aq.get("pm2_5")
    tile5 = {
        "kind": "text",
        "label": strings.get("tiles.aqi_label"),
        "accent": aq_accent,
        "tag": aq_label,
        "tag_bg": aq_tag_bg,
        "tag_color": GREEN if aq_t == "good" else BLACK,
        "value": strings.get("tiles.aqi_value", value=round(aqi_val)) if aqi_val is not None else "—",
        "value_color": aq_color if aqi_val is not None else BLACK,
        "detail": strings.get("tiles.aqi_pm25", value=f"{pm25:.1f}") if pm25 is not None else "",
    }

    # 6. Moon Phase
    moon_pct = sm.get("moon_illumination_pct")
    moon_name = str(sm.get("moon_phase_name") or "—")
    moon_rise = parse_utc(sm.get("moonrise_utc"))
    moon_set = parse_utc(sm.get("moonset_utc"))
    if moon_rise:
        moon_detail = strings.get("tiles.moon_rise", time=fmt_local_time_compact(moon_rise, tz))
    elif moon_set:
        moon_detail = strings.get("tiles.moon_set", time=fmt_local_time_compact(moon_set, tz))
    else:
        moon_detail = ""
    tile6 = {
        "kind": "moon",
        "label": strings.get("tiles.moon_label"),
        "accent": YELLOW,
        "tag": strings.get("tiles.moon_lit", pct=round(moon_pct)) if moon_pct is not None else "",
        "tag_bg": None,
        "value": moon_name,
        "phase_days": sm.get("moon_phase_days"),
        "detail": moon_detail,
    }

    wind_accent = {
        "strong": RED,
        "windy": ORANGE,
        "gusty": AMBER,
        "breezy": YELLOW,
    }.get(w_tier, BLUE)

    tiles = [
        {
            "kind": "wind",
            "label": strings.get("tiles.wind_label"),
            "accent": wind_accent,
            "tag": source_short_tag(wind.get("source")),
            "tag_bg": None,
            "value": f"{w_speed}{w_dir}",
            "value_color": _wind_value_color(w_tier),
            "direction": wind.get("direction"),
            "detail": gust_detail,
        },
        tile2,
        tile3,
        tile4,
        tile5,
        tile6,
    ]

    grid_x = 254
    grid_y = TOP_HALF_Y
    tile_w = 175
    tile_h = 86
    gap = 6

    font_label = load_font(12, bold=True)
    font_tag = load_font(11, bold=True)
    font_val = load_font(22, bold=True)
    font_val_sm = load_font(16, bold=True)
    font_detail = load_font(13, bold=False)

    for idx, t in enumerate(tiles):
        col = idx % 3
        row = idx // 3
        x = grid_x + col * (tile_w + gap)
        y = grid_y + row * (tile_h + gap)
        draw.rectangle((x, y, x + tile_w - 1, y + tile_h - 1), fill=WHITE, outline=BLACK, width=1)
        # Vibrant 4px Spectra-6 top accent bar per metric category
        draw.rectangle((x + 1, y + 1, x + tile_w - 2, y + 4), fill=t.get("accent", BLUE))

        # Top row: label left + quiet tag right (1-bit crisp pure BLACK)
        draw.text((x + 7, y + 8), t["label"], font=font_label, fill=BLACK, anchor="la")
        tag = t.get("tag") or ""
        if tag:
            tb = draw.textbbox((0, 0), tag, font=font_tag)
            tw = tb[2] - tb[0]
            tag_bg = t.get("tag_bg")
            if tag_bg is not None:
                fg_t = WHITE if tag_bg in (RED, GREEN, BLUE) else BLACK
                draw.rectangle((x + tile_w - tw - 12, y + 6, x + tile_w - 5, y + 21), fill=tag_bg)
                draw.text((x + tile_w - 8, y + 13), tag, font=font_tag, fill=fg_t, anchor="rm")
            else:
                draw.text((x + tile_w - 7, y + 8), tag, font=font_tag, fill=t.get("tag_color", BLACK), anchor="ra")

        # Value row
        val_y = y + 46
        if t["kind"] == "wind" and t.get("direction") is not None:
            draw_wind_arrow(draw, x + 17, val_y, 20, t["direction"], color=BLUE)
            val_txt = truncate_text(draw, t["value"], font_val, tile_w - 38)
            draw.text((x + 31, val_y), val_txt, font=font_val, fill=t["value_color"], anchor="lm")
        elif t["kind"] == "snow":
            draw_snowflake(draw, x + 16, val_y, 8.5, color=BLUE)
            val_txt = truncate_text(draw, t["value"], font_val, tile_w - 36)
            draw.text((x + 30, val_y), val_txt, font=font_val, fill=t["value_color"], anchor="lm")
        elif t["kind"] == "moon":
            draw_moon_phase(draw, x + 21, val_y, 14, t.get("phase_days"))
            val_txt = truncate_text(draw, t["value"], font_val_sm, tile_w - 46)
            draw.text((x + 41, val_y), val_txt, font=font_val_sm, fill=BLACK, anchor="lm")
        else:
            val_txt = truncate_text(draw, t["value"], font_val, tile_w - 14)
            draw.text((x + 7, val_y), val_txt, font=font_val, fill=t.get("value_color", BLACK), anchor="lm")

        # Detail row
        detail = truncate_text(draw, t.get("detail") or "", font_detail, tile_w - 12)
        draw.text((x + 7, y + tile_h - 11), detail, font=font_detail, fill=BLACK, anchor="lm")


def render_shared_top(
    img: Image.Image,
    snapshot: dict[str, Any],
    *,
    mode: str,
    units: str = "imperial",
    smart_summer_uv: bool = True,
    stale_minutes: int = 75,
    offline: bool = False,
    now_utc: datetime | None = None,
    art_color_boost: float = 1.35,
    art_contrast: float = 1.12,
    art_night_shadow_lift: float = 0.15,
    strings: Strings = DEFAULT_STRINGS,
) -> None:
    """Render the shared top bar, current conditions hero, 6 tiles, and divider."""
    render_top_bar(
        img,
        snapshot,
        mode=mode,
        units=units,
        stale_minutes=stale_minutes,
        offline=offline,
        now_utc=now_utc,
        strings=strings,
    )
    _draw_hero_card(
        img,
        snapshot,
        units=units,
        art_color_boost=art_color_boost,
        art_contrast=art_contrast,
        art_night_shadow_lift=art_night_shadow_lift,
        strings=strings,
    )
    _draw_metric_tiles(img, snapshot, units=units, smart_summer_uv=smart_summer_uv, strings=strings)

    draw = crisp_draw(img)
    draw.line((8, DIVIDER_Y, WIDTH - 9, DIVIDER_Y), fill=BLUE, width=2)
