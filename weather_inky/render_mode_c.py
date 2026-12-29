"""Mode C renderer: Active Alert details, SNOTEL Snowpack, and 3-Night Aurora/Meteors."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from PIL import Image

from weather_inky.i18n import DEFAULT_STRINGS, Strings
from weather_inky.icons import draw_alert_glyph
from weather_inky.palette import (
    ALERT_OPP_TINT,
    AMBER,
    BLACK,
    BLUE,
    DARK_GRAY,
    GREEN,
    HEIGHT,
    RED,
    WHITE,
    WIDTH,
    crisp_draw,
    load_font,
    truncate_text,
)
from weather_inky.render_top import TOP_BAR_H, render_top_bar
from weather_inky.snapshot import (
    build_night_sky_cards,
    collect_alerts,
    collect_source_errors,
    fmt_local_day_time,
    fmt_precip_mm,
    fmt_snow_depth,
    snapshot_tz,
)


def render_mode_c(
    img: Image.Image,
    snapshot: dict[str, Any],
    *,
    units: str = "imperial",
    stale_minutes: int = 75,
    offline: bool = False,
    now_utc: datetime | None = None,
    strings: Strings = DEFAULT_STRINGS,
) -> None:
    """Render Mode C full-screen detail view (Alerts + SNOTEL Snowpack + 3-Night Sky)."""
    draw = crisp_draw(img)
    draw.rectangle((0, 0, WIDTH - 1, HEIGHT - 1), fill=WHITE)

    render_top_bar(
        img,
        snapshot,
        mode="C",
        units=units,
        stale_minutes=stale_minutes,
        offline=offline,
        now_utc=now_utc,
        strings=strings,
    )

    tz = snapshot_tz(snapshot)
    alerts = collect_alerts(snapshot)
    y = TOP_BAR_H + 8

    font_sec = load_font(14, bold=True)
    font_bold = load_font(13, bold=True)
    font_reg = load_font(13, bold=False)
    font_sm = load_font(12, bold=False)
    font_val = load_font(20, bold=True)

    # 1. Active Alerts Summary (compact, up to 3 alerts)
    if alerts:
        draw.text((10, y), strings.get("mode_c.active_alerts", count=len(alerts)), font=font_sec, fill=BLACK, anchor="la")
        y += 20
        shown = alerts[:3]
        for alert in shown:
            if alert.tone == "opportunity":
                border_c = GREEN if alert.severity == "prime" else BLUE
            elif alert.severity in ("extreme", "severe", "warning", "watch"):
                border_c = RED
            else:
                border_c = AMBER

            box_h = 40
            # Crisp white background + bold left accent stripe so small text stays razor-sharp on Spectra 6.
            draw.rectangle((10, y, WIDTH - 11, y + box_h), fill=WHITE, outline=border_c, width=2)
            draw.rectangle((10, y, 16, y + box_h), fill=border_c)
            draw_alert_glyph(draw, 22, y + 6, 16, alert.icon_key, fg=border_c, bg=WHITE)

            until = fmt_local_day_time(alert.valid_until, tz) if alert.valid_until else ""
            zones = f" [{', '.join(alert.zones)}]" if alert.zones else ""
            title_line = f"{alert.title}{zones}"
            if until:
                title_line += f" · {strings.get('mode_c.until', time=until)}"
            draw.text(
                (44, y + 6),
                truncate_text(draw, title_line, font_bold, WIDTH - 62),
                font=font_bold,
                fill=BLACK,
                anchor="la",
            )
            summary = truncate_text(
                draw,
                alert.summary or strings.get("mode_c.alert_fallback_summary"),
                font_sm,
                WIDTH - 62,
            )
            draw.text((44, y + 23), summary, font=font_sm, fill=BLACK, anchor="la")
            y += box_h + 6

        if len(alerts) > 3:
            draw.text(
                (10, y),
                strings.get("mode_c.more_alerts", count=len(alerts) - 3),
                font=font_sm,
                fill=RED,
                anchor="la",
            )
            y += 16

    # 2. Two-column lower body: Left = SNOTEL Snowpack, Right = 3-Night Aurora & Meteors
    body_top = y + 4
    body_bottom = HEIGHT - 28
    mid_x = 396

    # Left Column: Observed Snowpack (SNOTEL)
    sp = snapshot.get("snowpack") or {}
    sc = sp.get("snotel_current") or {}
    deltas = sp.get("deltas") or {}
    hist = sp.get("historical_comparison") or {}

    draw.text((10, body_top), strings.get("mode_c.snowpack_title"), font=font_sec, fill=BLACK, anchor="la")
    sy = body_top + 22
    if sc:
        cards = [
            (
                strings.get("mode_c.snow_depth"),
                fmt_snow_depth(sc.get("snow_depth"), units),
                f"24h {fmt_snow_depth(deltas.get('snow_depth_24h'), units, signed=True)} · 72h {fmt_snow_depth(deltas.get('snow_depth_72h'), units, signed=True)}",
            ),
            (
                strings.get("mode_c.swe"),
                fmt_precip_mm(sc.get("swe"), units),
                f"24h {fmt_precip_mm(deltas.get('swe_24h'), units, signed=True)} · 72h {fmt_precip_mm(deltas.get('swe_72h'), units, signed=True)}",
            ),
            (
                strings.get("mode_c.recent_precip"),
                fmt_precip_mm(deltas.get("precip_24h"), units),
                f"48h {fmt_precip_mm(deltas.get('precip_48h'), units)} · 72h {fmt_precip_mm(deltas.get('precip_72h'), units)}",
            ),
            (
                strings.get("mode_c.water_year"),
                fmt_precip_mm(sc.get("water_year_precip"), units),
                (
                    strings.get(
                        "mode_c.pct_of_median",
                        pct=round(hist["precip"]["percent_of_median"]),
                        median=fmt_precip_mm(hist["precip"].get("median"), units),
                    )
                    if isinstance(hist.get("precip"), dict) and hist["precip"].get("percent_of_median") is not None
                    else str(sc.get("station_triplet") or "")
                ),
            ),
        ]
        card_w = 184
        card_h = max(62, min(86, (body_bottom - sy - 8) // 2))
        for idx, (lbl, val, det) in enumerate(cards):
            cx = 10 + (idx % 2) * (card_w + 8)
            cy = sy + (idx // 2) * (card_h + 8)
            draw.rectangle((cx, cy, cx + card_w - 1, cy + card_h - 1), fill=WHITE, outline=BLACK, width=1)
            draw.rectangle((cx + 1, cy + 1, cx + card_w - 2, cy + 4), fill=BLUE)
            draw.text((cx + 7, cy + 7), lbl.upper(), font=load_font(12, bold=True), fill=BLACK, anchor="la")
            draw.text((cx + 7, cy + card_h // 2 + 2), val, font=font_val, fill=BLUE if idx < 2 else BLACK, anchor="lm")
            draw.text(
                (cx + 7, cy + card_h - 9),
                truncate_text(draw, det, font_sm, card_w - 14),
                font=font_sm,
                fill=BLACK,
                anchor="lm",
            )
    else:
        draw.text((10, sy + 10), strings.get("mode_c.snowpack_unavailable"), font=font_reg, fill=DARK_GRAY, anchor="la")

    # Right Column: Night Sky & Aurora (Next 3 Nights)
    draw.text((mid_x + 8, body_top), strings.get("mode_c.night_sky_title"), font=font_sec, fill=BLACK, anchor="la")
    ny = body_top + 22
    nights = build_night_sky_cards(snapshot, tz, max_nights=3, strings=strings)
    col_w = WIDTH - mid_x - 18
    if nights:
        card_h = max(44, min(56, (body_bottom - ny - 36) // len(nights) - 6))
        for card in nights:
            hl = (card.peak_kp is not None and card.peak_kp >= 5.0) or bool(card.meteor_names)
            border_c = GREEN if hl else BLACK
            draw.rectangle(
                (mid_x + 8, ny, mid_x + 8 + col_w, ny + card_h),
                fill=ALERT_OPP_TINT if hl else WHITE,
                outline=border_c,
                width=2 if hl else 1,
            )
            draw.rectangle((mid_x + 8, ny, mid_x + 12, ny + card_h), fill=GREEN if hl else BLUE)
            kp_c = RED if card.kp_tier_key == "storm" else (GREEN if card.kp_tier_key in ("g1", "active") else BLACK)
            kp_txt = f"Kp {card.peak_kp:.1f} ({card.peak_time_str})" if card.peak_kp is not None else strings.get("mode_c.no_kp")
            draw.text((mid_x + 18, ny + 6), f"{card.title}  {card.window_str}", font=font_bold, fill=BLACK, anchor="la")
            draw.text((mid_x + col_w, ny + 6), kp_txt, font=font_bold, fill=kp_c, anchor="ra")

            meta_parts = [card.kp_label]
            if card.avg_cloud_pct is not None:
                meta_parts.append(strings.get("mode_c.clouds", pct=round(card.avg_cloud_pct)))
            if card.meteor_names:
                meta_parts.append("★ " + ", ".join(card.meteor_names))
            draw.text(
                (mid_x + 18, ny + card_h - 10),
                truncate_text(draw, " · ".join(meta_parts), font_sm, col_w - 18),
                font=font_sm,
                fill=BLACK,
                anchor="lm",
            )
            ny += card_h + 6

    # Solar wind / OVATION summary footer in right column
    aurora = snapshot.get("aurora") or {}
    sw = aurora.get("solar_wind") or {}
    ov = aurora.get("ovation") or {}
    astro_bits = []
    if aurora.get("observed_kp") is not None:
        astro_bits.append(strings.get("mode_c.obs_kp", value=f"{aurora['observed_kp']:.1f}"))
    if sw.get("bz_gsm_nt") is not None:
        astro_bits.append(strings.get("mode_c.bz", value=f"{sw['bz_gsm_nt']:.1f}"))
    if sw.get("speed_kms") is not None:
        astro_bits.append(f"{round(sw['speed_kms'])} km/s")
    if ov.get("north_horizon_max_probability") is not None:
        astro_bits.append(strings.get("mode_c.ovation_north", pct=round(ov["north_horizon_max_probability"])))
    if astro_bits and ny + 14 <= body_bottom:
        draw.text(
            (mid_x + 8, ny + 4),
            truncate_text(draw, " · ".join(astro_bits), font_sm, col_w),
            font=font_sm,
            fill=BLACK,
            anchor="la",
        )

    # 3. Bottom status bar: source health summary + button hint
    draw.line((8, HEIGHT - 22, WIDTH - 9, HEIGHT - 22), fill=BLACK, width=1)
    sources = snapshot.get("source_status") or {}
    src_parts = [
        f"{name}:{info.get('status')}"
        for name, info in sorted(sources.items())
        if isinstance(info, dict) and info.get("status") != "disabled"
    ]
    issues = collect_source_errors(snapshot)
    left_status = "  ".join(src_parts) if src_parts else strings.get("mode_c.sources_unknown")
    if issues:
        warn_key = "mode_c.warning_singular" if len(issues) == 1 else "mode_c.warning_plural"
        left_status += f"  ({strings.get(warn_key, count=len(issues))})"
    draw.text(
        (10, HEIGHT - 11),
        truncate_text(draw, left_status, font_sm, WIDTH - 150),
        font=font_sm,
        fill=BLACK,
        anchor="lm",
    )
    draw.text(
        (WIDTH - 10, HEIGHT - 11),
        strings.get("mode_c.button_d_hint"),
        font=load_font(12, bold=True),
        fill=BLACK,
        anchor="rm",
    )
