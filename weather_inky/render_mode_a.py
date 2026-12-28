"""Mode A renderer: Next 48 Hours meteogram with collapsed blue precip-chance strip."""

from __future__ import annotations

from datetime import datetime
import math
from typing import Any

from PIL import Image, ImageDraw

from weather_inky.icons import draw_snowflake, draw_sun_marker
from weather_inky.palette import (
    ALERT_ADVISORY_TINT,
    ALERT_HAZARD_TINT,
    ALERT_OPP_TINT,
    AMBER,
    BLACK,
    BLUE,
    DARK_BLUE,
    DARK_GRAY,
    DAY_TINT,
    GREEN,
    HEIGHT,
    MID_GRAY,
    NIGHT_TINT,
    ORANGE,
    PRECIP_HIGH,
    PRECIP_LOW,
    PRECIP_MED,
    RED,
    WHITE,
    WIDTH,
    WIND_COLORS,
    YELLOW,
    load_font,
    precip_prob_color,
)
from weather_inky.render_top import DIVIDER_Y
from weather_inky.snapshot import (
    build_day_night_segments,
    collect_chart_alert_regions,
    collect_sun_markers,
    compute_hourly_day_extremes,
    fmt_precip_mm,
    fmt_snowfall_mm,
    parse_utc,
    snapshot_tz,
    temp_in_units,
    wind_gust_tier,
)

# Shared horizontal plot bounds so Mode A and Mode B align on the exact same x-axis.
PLOT_X0 = 46
PLOT_X1 = WIDTH - 10  # 790
PLOT_W = PLOT_X1 - PLOT_X0  # 744


def draw_dashed_line(
    draw: ImageDraw.ImageDraw,
    pts: list[tuple[float, float]],
    *,
    fill: tuple[int, int, int],
    width: int = 2,
    dash: int = 5,
    gap: int = 4,
) -> None:
    """Draw a dashed polyline across `pts`."""
    if len(pts) < 2:
        return
    draw_on = True
    rem = float(dash)
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        seg_len = math.hypot(x1 - x0, y1 - y0)
        if seg_len <= 0:
            continue
        dx = (x1 - x0) / seg_len
        dy = (y1 - y0) / seg_len
        pos = 0.0
        while pos < seg_len:
            step = min(rem, seg_len - pos)
            nx = x0 + dx * (pos + step)
            ny = y0 + dy * (pos + step)
            if draw_on:
                draw.line((x0 + dx * pos, y0 + dy * pos, nx, ny), fill=fill, width=width)
            pos += step
            rem -= step
            if rem <= 1e-6:
                draw_on = not draw_on
                rem = float(dash if draw_on else gap)


def draw_precip_prob_strip(
    draw: ImageDraw.ImageDraw,
    hourly: list[dict[str, Any]],
    times: list[datetime],
    x_of,
    *,
    y0: int,
    height: int,
    label: str = "Precip",
    units: str = "imperial",
    show_snow_badge: bool = True,
) -> None:
    """Draw the collapsed precipitation probability bar in shades of blue (+ snow hatch)."""
    font_lbl = load_font(11, bold=True)
    draw.text((PLOT_X0 - 5, y0 + height // 2), label, font=font_lbl, fill=BLACK, anchor="rm")
    draw.rectangle((PLOT_X0, y0, PLOT_X1, y0 + height), fill=WHITE, outline=BLACK, width=1)

    n = len(hourly)
    if n < 2:
        return
    seg_w = PLOT_W / max(n - 1, 1)

    max_snow = 0.0
    max_snow_idx = -1
    for i, pt in enumerate(hourly):
        prob = pt.get("precipitation_probability")
        snow = float(pt.get("snowfall") or 0.0)
        rain = float(pt.get("precipitation") or 0.0)
        if snow > max_snow:
            max_snow = snow
            max_snow_idx = i

        # Ensure measurable precip always shows at least light blue even if prob is missing/low.
        eff_prob = prob
        if (snow > 0 or rain > 0) and (eff_prob is None or eff_prob < 25):
            eff_prob = 35.0
        color = precip_prob_color(eff_prob)
        cx = x_of(times[i])
        sx0 = max(PLOT_X0 + 1, int(round(cx - seg_w / 2)))
        sx1 = min(PLOT_X1 - 1, int(round(cx + seg_w / 2)))
        if sx1 < sx0:
            continue
        if color != WHITE:
            draw.rectangle((sx0, y0 + 1, sx1, y0 + height - 1), fill=color)
        # Distinguish snow hours on 6-color e-ink with crisp diagonal white ticks.
        if snow > 0:
            hatch_color = WHITE if color in (PRECIP_HIGH, PRECIP_MED) else DARK_BLUE
            step = 5
            for hx in range(sx0, sx1 + height, step):
                lx0 = max(sx0, hx - height + 2)
                ly0 = y0 + height - 1 - (hx - lx0 - (height - 2) if hx - (height - 2) < sx0 else 0)
                # Simple diagonal line clipped to segment box
                p0x = max(sx0, hx - (height - 2))
                p0y = y0 + 1 + (p0x - (hx - (height - 2)))
                p1x = min(sx1, hx)
                p1y = y0 + height - 1 - (hx - p1x)
                if p1x >= p0x:
                    draw.line((p0x, p1y, p1x, p0y), fill=hatch_color, width=1)

    # Re-stroke border cleanly on top of segments.
    draw.rectangle((PLOT_X0, y0, PLOT_X1, y0 + height), outline=BLACK, width=1)

    if show_snow_badge and max_snow > 0 and max_snow_idx >= 0 and height >= 14:
        total_snow = sum(float(p.get("snowfall") or 0.0) for p in hourly)
        badge_txt = fmt_snowfall_mm(total_snow, units)
        if badge_txt:
            f_badge = load_font(11, bold=True)
            bb = draw.textbbox((0, 0), badge_txt, font=f_badge)
            bw = (bb[2] - bb[0]) + 18
            bx = int(round(x_of(times[max_snow_idx]))) - bw // 2
            bx = max(PLOT_X0 + 4, min(PLOT_X1 - bw - 4, bx))
            draw.rectangle((bx, y0 + 1, bx + bw, y0 + height - 1), fill=WHITE, outline=BLUE, width=1)
            draw_snowflake(draw, bx + 7, y0 + height / 2.0, 4.0, color=BLUE, width=1)
            draw.text((bx + 14, y0 + height // 2), badge_txt, font=f_badge, fill=DARK_BLUE, anchor="lm")


def draw_gust_strip(
    draw: ImageDraw.ImageDraw,
    hourly: list[dict[str, Any]],
    times: list[datetime],
    x_of,
    *,
    y0: int,
    height: int,
    label: str = "Gusts",
) -> None:
    """Draw the NWS wind-gust color ribbon."""
    font_lbl = load_font(11, bold=True)
    draw.text((PLOT_X0 - 5, y0 + height // 2), label, font=font_lbl, fill=BLACK, anchor="rm")
    draw.rectangle((PLOT_X0, y0, PLOT_X1, y0 + height), fill=WHITE, outline=BLACK, width=1)

    n = len(hourly)
    if n < 2:
        return
    seg_w = PLOT_W / max(n - 1, 1)
    for i, pt in enumerate(hourly):
        _, _, tier = wind_gust_tier(pt.get("wind_gusts"))
        color = WIND_COLORS.get(tier)
        if color is None:
            continue
        cx = x_of(times[i])
        sx0 = max(PLOT_X0 + 1, int(round(cx - seg_w / 2)))
        sx1 = min(PLOT_X1 - 1, int(round(cx + seg_w / 2)))
        if sx1 >= sx0:
            draw.rectangle((sx0, y0 + 1, sx1, y0 + height - 1), fill=color)
    draw.rectangle((PLOT_X0, y0, PLOT_X1, y0 + height), outline=BLACK, width=1)


def draw_time_axis(
    draw: ImageDraw.ImageDraw,
    hourly: list[dict[str, Any]],
    times: list[datetime],
    x_of,
    tz,
    *,
    y_text: int,
    tick_top: int | None = None,
    day_at_midnight: bool = False,
) -> None:
    """Draw 6-hour local time ticks (`12a` or weekday name at midnight, `6a`, `12p`, `6p`)."""
    font_tick = load_font(11, bold=False)
    font_day = load_font(11, bold=True)
    last_x = -999.0
    for dt in times:
        local = dt.astimezone(tz)
        if local.hour % 6 != 0:
            continue
        x = x_of(dt)
        if x - last_x < 28:
            continue
        last_x = x
        hr = local.hour
        if hr == 0 and day_at_midnight:
            lbl = local.strftime("%a")
            fnt = font_day
        else:
            lbl = "12a" if hr == 0 else ("12p" if hr == 12 else (f"{hr}a" if hr < 12 else f"{hr - 12}p"))
            fnt = font_tick
        if tick_top is not None:
            draw.line((x, tick_top, x, tick_top + 3), fill=BLACK, width=1)
        # Keep edge labels inside canvas
        anchor = "ma"
        tx = x
        if x < PLOT_X0 + 10:
            anchor = "la"
            tx = PLOT_X0
        elif x > PLOT_X1 - 10:
            anchor = "ra"
            tx = PLOT_X1
        draw.text((tx, y_text), lbl, font=fnt, fill=BLACK, anchor=anchor)


def render_mode_a_lower(
    img: Image.Image,
    snapshot: dict[str, Any],
    *,
    units: str = "imperial",
) -> None:
    """Render Mode A's lower half (y=213..480): 48h temperature graph + precip & gust bars."""
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, DIVIDER_Y + 1, WIDTH - 1, HEIGHT - 1), fill=WHITE)

    tz = snapshot_tz(snapshot)
    raw_hourly = ((snapshot.get("forecast") or {}).get("open_meteo_hourly") or [])[:48]
    parsed: list[tuple[dict[str, Any], datetime]] = []
    for pt in raw_hourly:
        dt = parse_utc(pt.get("time_utc"))
        if dt is not None:
            parsed.append((pt, dt))

    if len(parsed) < 2:
        draw.text(
            (WIDTH // 2, (DIVIDER_Y + HEIGHT) // 2),
            "48-hour forecast data unavailable",
            font=load_font(16, bold=True),
            fill=DARK_GRAY,
            anchor="mm",
        )
        return

    hourly = [p[0] for p in parsed]
    times = [p[1] for p in parsed]
    t_min, t_max = times[0], times[-1]
    t_span = max((t_max - t_min).total_seconds(), 1.0)

    def x_of(dt: datetime) -> float:
        return PLOT_X0 + ((dt - t_min).total_seconds() / t_span) * PLOT_W

    # Section Header + Legend (y=216..234)
    head_y = DIVIDER_Y + 12
    font_head = load_font(14, bold=True)
    font_leg = load_font(11, bold=False)
    draw.rectangle((8, head_y - 7, 12, head_y + 7), fill=BLUE)
    draw.text((17, head_y), "Next 48 Hours", font=font_head, fill=DARK_BLUE, anchor="lm")

    # Optional total snow/rain summary right next to title
    total_snow = sum(float(p.get("snowfall") or 0.0) for p in hourly)
    total_rain = sum(float(p.get("precipitation") or 0.0) for p in hourly if float(p.get("snowfall") or 0.0) == 0)
    hx = 132
    if total_snow > 0:
        draw_snowflake(draw, hx + 5, head_y, 4.5, color=BLUE, width=1)
        st = f" {fmt_snowfall_mm(total_snow, units)} snow"
        draw.text((hx + 11, head_y), st, font=load_font(12, bold=True), fill=DARK_BLUE, anchor="lm")
    elif total_rain >= 0.5:
        rt = f"Rain {fmt_precip_mm(total_rain, units)}"
        draw.text((hx, head_y), rt, font=load_font(12, bold=True), fill=BLUE, anchor="lm")

    # Compact legend on the right
    lx = PLOT_X1
    # Gust ramp swatch
    for label, swatches in (
        ("Gusts", (YELLOW, ORANGE, RED)),
        ("Precip %", (PRECIP_LOW, PRECIP_MED, PRECIP_HIGH)),
    ):
        lb = draw.textbbox((0, 0), label, font=font_leg)
        lw = lb[2] - lb[0]
        draw.text((lx, head_y), label, font=font_leg, fill=BLACK, anchor="rm")
        lx -= lw + 4
        sw_w = 7
        for c in reversed(swatches):
            draw.rectangle((lx - sw_w, head_y - 4, lx, head_y + 4), fill=c, outline=BLACK, width=1)
            lx -= sw_w
        lx -= 10

    # Feels dashed swatch
    fb = draw.textbbox((0, 0), "Feels", font=font_leg)
    fw = fb[2] - fb[0]
    draw.text((lx, head_y), "Feels", font=font_leg, fill=BLACK, anchor="rm")
    lx -= fw + 4
    draw.line((lx - 14, head_y, lx - 9, head_y), fill=BLACK, width=2)
    draw.line((lx - 6, head_y, lx - 1, head_y), fill=BLACK, width=2)
    lx -= 24

    # Temp solid red swatch
    tb = draw.textbbox((0, 0), "Temp", font=font_leg)
    tw = tb[2] - tb[0]
    draw.text((lx, head_y), "Temp", font=font_leg, fill=BLACK, anchor="rm")
    lx -= tw + 4
    draw.line((lx - 14, head_y, lx, head_y), fill=RED, width=3)

    # Geometry for Temperature Plot + Collapsed Precip + Gust Ribbon
    astro_y = DIVIDER_Y + 29
    plot_y0 = DIVIDER_Y + 40     # 252
    plot_h = 146
    plot_y1 = plot_y0 + plot_h   # 398
    precip_y0 = plot_y1 + 6      # 404
    precip_h = 18                # 404..422
    gust_y0 = precip_y0 + precip_h + 4  # 426
    gust_h = 12                  # 426..438
    axis_y = gust_y0 + gust_h + 4       # 442

    # Compute temperature range
    temps = [temp_in_units(p.get("temperature"), units) for p in hourly]
    feels = [temp_in_units(p.get("apparent_temperature"), units) for p in hourly]
    valid_vals = [v for v in (*temps, *feels) if v is not None]
    raw_min = min(valid_vals) if valid_vals else 0.0
    raw_max = max(valid_vals) if valid_vals else 40.0
    pad_t = max(3.0, (raw_max - raw_min) * 0.18)
    y_min = math.floor(raw_min - pad_t)
    y_max = math.ceil(raw_max + pad_t)
    y_span = max(y_max - y_min, 1)

    def y_of(val: float) -> float:
        return plot_y0 + ((y_max - val) / y_span) * plot_h

    # 1. Day/Night shaded bands
    for seg_start, seg_end, is_day in build_day_night_segments(snapshot, t_min, t_max):
        sx0 = max(PLOT_X0, int(round(x_of(seg_start))))
        sx1 = min(PLOT_X1, int(round(x_of(seg_end))))
        if sx1 > sx0:
            draw.rectangle(
                (sx0, plot_y0, sx1, plot_y1),
                fill=DAY_TINT if is_day else NIGHT_TINT,
            )

    # 2. Alert region overlays (draw lowest-priority first so hazards sit cleanly on top)
    alert_regions = collect_chart_alert_regions(snapshot, t_min, t_max)
    for reg in reversed(alert_regions):
        rx0 = max(PLOT_X0, int(round(x_of(reg.start))))
        rx1 = min(PLOT_X1, max(rx0 + 4, int(round(x_of(reg.end)))))
        accent = GREEN if reg.kind == "opportunity" else (AMBER if reg.kind == "advisory" else RED)
        tint = ALERT_OPP_TINT if reg.kind == "opportunity" else (ALERT_ADVISORY_TINT if reg.kind == "advisory" else ALERT_HAZARD_TINT)
        # Keep day/night readability by tinting upper band + solid 4px top bar
        draw.rectangle((rx0, plot_y0, rx1, plot_y0 + 18), fill=tint)
        draw.rectangle((rx0, plot_y0, rx1, plot_y0 + 4), fill=accent)

    # 3. Sunrise / sunset vector markers along astro rail
    last_sun_x = -999.0
    for dt_ev, kind in collect_sun_markers(snapshot, t_min, t_max):
        sx = x_of(dt_ev)
        if sx - last_sun_x < 22:
            continue
        last_sun_x = sx
        draw_sun_marker(draw, sx, astro_y, is_sunrise=(kind == "sunrise"))

    # 4. Horizontal gridlines & Y-axis labels
    font_axis = load_font(11, bold=False)
    y_ticks = 4
    for i in range(y_ticks + 1):
        val = y_min + (y_span * i) / y_ticks
        gy = y_of(val)
        draw_dashed_line(
            draw,
            [(PLOT_X0, gy), (PLOT_X1, gy)],
            fill=MID_GRAY,
            width=1,
            dash=2,
            gap=4,
        )
        draw.text((PLOT_X0 - 5, gy), f"{round(val)}°", font=font_axis, fill=BLACK, anchor="rm")

    # 5. Freezing line (32°F / 0°C) if inside Y range
    freeze_val = 32.0 if units == "imperial" else 0.0
    if y_min < freeze_val < y_max:
        fy = y_of(freeze_val)
        draw_dashed_line(draw, [(PLOT_X0, fy), (PLOT_X1, fy)], fill=BLUE, width=2, dash=6, gap=4)
        draw.text((PLOT_X1 - 4, fy - 2), f"{int(freeze_val)}°", font=load_font(10, bold=True), fill=BLUE, anchor="rb")

    # 6. Midnight day dividers + day labels
    prev_dk = times[0].astimezone(tz).strftime("%Y-%m-%d")
    font_day = load_font(11, bold=True)
    for dt in times[1:]:
        local = dt.astimezone(tz)
        dk = local.strftime("%Y-%m-%d")
        if dk != prev_dk:
            prev_dk = dk
            mx = x_of(dt)
            draw_dashed_line(draw, [(mx, plot_y0), (mx, plot_y1)], fill=BLACK, width=1, dash=4, gap=3)
            day_lbl = local.strftime("%a %b %-d")
            if mx + 55 < PLOT_X1:
                draw.text((mx + 4, plot_y0 + 7), day_lbl, font=font_day, fill=BLACK, anchor="la")

    # 7. Feels-like dashed polyline & Temperature bold red polyline
    feels_pts = [(x_of(times[i]), y_of(v)) for i, v in enumerate(feels) if v is not None]
    temp_pts = [(x_of(times[i]), y_of(v)) for i, v in enumerate(temps) if v is not None]
    if len(feels_pts) >= 2:
        draw_dashed_line(draw, feels_pts, fill=BLACK, width=2, dash=5, gap=4)
    if len(temp_pts) >= 2:
        draw.line(temp_pts, fill=RED, width=3, joint="curve")

    # 8. Per-day High / Low markers & crisp labels
    font_ext = load_font(12, bold=True)
    for ext in compute_hourly_day_extremes(hourly, tz, units=units, min_hours=6):
        max_v = temps[ext.max_idx]
        if max_v is not None:
            mx = x_of(times[ext.max_idx])
            my = y_of(max_v)
            draw.ellipse((mx - 4, my - 4, mx + 4, my + 4), fill=RED, outline=WHITE, width=1)
            ly = max(plot_y0 + 18, my - 10)
            lx_clamped = max(PLOT_X0 + 14, min(PLOT_X1 - 14, mx))
            lbl = f"{ext.max_val}°"
            bb = draw.textbbox((lx_clamped, ly), lbl, font=font_ext, anchor="mb")
            draw.rectangle((bb[0] - 2, bb[1] - 1, bb[2] + 2, bb[3] + 1), fill=WHITE)
            draw.text((lx_clamped, ly), lbl, font=font_ext, fill=RED, anchor="mb")

        if ext.min_idx != ext.max_idx:
            min_v = temps[ext.min_idx]
            if min_v is not None:
                nx = x_of(times[ext.min_idx])
                ny = y_of(min_v)
                draw.ellipse((nx - 4, ny - 4, nx + 4, ny + 4), fill=BLUE, outline=WHITE, width=1)
                ly = min(plot_y1 - 4, ny + 18)
                lx_clamped = max(PLOT_X0 + 14, min(PLOT_X1 - 14, nx))
                lbl = f"{ext.min_val}°"
                bb = draw.textbbox((lx_clamped, ly), lbl, font=font_ext, anchor="mb")
                draw.rectangle((bb[0] - 2, bb[1] - 1, bb[2] + 2, bb[3] + 1), fill=WHITE)
                draw.text((lx_clamped, ly), lbl, font=font_ext, fill=BLUE, anchor="mb")

    # Crisp frame around temp plot
    draw.rectangle((PLOT_X0, plot_y0, PLOT_X1, plot_y1), outline=BLACK, width=1)

    # 9. Collapsed Precip % Strip + Wind Gusts Ribbon + Time Axis
    draw_precip_prob_strip(
        draw,
        hourly,
        times,
        x_of,
        y0=precip_y0,
        height=precip_h,
        label="Precip",
        units=units,
        show_snow_badge=True,
    )
    draw_gust_strip(
        draw,
        hourly,
        times,
        x_of,
        y0=gust_y0,
        height=gust_h,
        label="Gusts",
    )
    draw_time_axis(draw, hourly, times, x_of, tz, y_text=axis_y, tick_top=gust_y0 + gust_h)

    # Quiet wind/precip legend along bottom edge (pure BLACK for crisp e-ink legibility)
    leg_y = HEIGHT - 10
    draw.text(
        (PLOT_X0, leg_y),
        "Precip: light 15% · med 40% · dark 70%+ (hatched = snow)   |   Gusts: yel 15 · amb 20 · org 25 · red 35+ mph",
        font=load_font(10, bold=False),
        fill=BLACK,
        anchor="lm",
    )
