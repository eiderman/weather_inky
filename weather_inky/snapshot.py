"""Weather snapshot parsing, unit conversions, and view-model builders.

Mirrors the semantics of blewett_weather/app.js so the e-ink display and web
dashboard agree on icons, wind tiers, alert priority, day/night boundaries,
and aurora/meteor night promotions.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from weather_inky.i18n import DEFAULT_STRINGS, Strings


# ---------------------------------------------------------------------------
# Unit Conversions & Formatting (input weather.json is pure metric)
# ---------------------------------------------------------------------------


def c_to_f(c: float) -> float:
    return (c * 9.0) / 5.0 + 32.0


def m_to_ft(m: float) -> float:
    return m * 3.28084


def m_to_in(m: float) -> float:
    return m * 39.3701


def mm_to_in(mm: float) -> float:
    return mm / 25.4


def mps_to_mph(mps: float) -> float:
    return mps * 2.23694


def temp_in_units(c: float | None, units: str = "imperial") -> float | None:
    if c is None:
        return None
    return c_to_f(c) if units == "imperial" else c


def fmt_temp(c: float | None, units: str = "imperial", digits: int = 0) -> str:
    val = temp_in_units(c, units)
    if val is None:
        return "—"
    suffix = "°F" if units == "imperial" else "°C"
    return f"{val:.{digits}f}{suffix}"


def fmt_temp_short(c: float | None, units: str = "imperial") -> str:
    val = temp_in_units(c, units)
    if val is None:
        return "—"
    return f"{round(val)}°"


def fmt_elev(m: float | None, units: str = "imperial") -> str:
    if m is None:
        return ""
    if units == "imperial":
        return f"{round(m_to_ft(m)):,} ft"
    return f"{round(m):,} m"


def fmt_snow_depth(m: float | None, units: str = "imperial", signed: bool = False) -> str:
    if m is None:
        return "—"
    sign = "+" if signed and m > 0 else ""
    if units == "imperial":
        return f"{sign}{m_to_in(m):.1f} in"
    return f"{sign}{(m * 100.0):.1f} cm"


def fmt_precip_mm(mm: float | None, units: str = "imperial", signed: bool = False) -> str:
    if mm is None:
        return "—"
    sign = "+" if signed and mm > 0 else ""
    if units == "imperial":
        inches = mm_to_in(mm)
        digits = 1 if inches >= 10 else 2
        return f"{sign}{inches:.{digits}f} in"
    return f"{sign}{mm:.1f} mm"


def fmt_snowfall_mm(mm: float | None, units: str = "imperial") -> str:
    if mm is None or mm <= 0:
        return ""
    if units == "imperial":
        inches = mm_to_in(mm)
        return '<0.1"' if inches < 0.1 else f'{inches:.1f}"'
    return f"{mm / 10.0:.1f}cm"


def fmt_speed(mps: float | None, units: str = "imperial") -> str:
    if mps is None:
        return "—"
    if units == "imperial":
        return f"{round(mps_to_mph(mps))} mph"
    return f"{mps:.1f} m/s"


# ---------------------------------------------------------------------------
# Time & Timezone Helpers
# ---------------------------------------------------------------------------


def parse_utc(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        s = iso.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def snapshot_tz(snapshot: dict[str, Any]) -> ZoneInfo:
    name = (snapshot.get("location") or {}).get("timezone") or "America/Los_Angeles"
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def fmt_local_time_compact(dt: datetime | None, tz: ZoneInfo, include_minutes: bool = True) -> str:
    if dt is None:
        return "—"
    local = dt.astimezone(tz)
    hour12 = local.hour % 12 or 12
    ampm = "a" if local.hour < 12 else "p"
    if include_minutes and local.minute != 0:
        return f"{hour12}:{local.minute:02d}{ampm}"
    if include_minutes:
        return f"{hour12}:{local.minute:02d}{ampm}"
    return f"{hour12}{ampm}"


def fmt_local_day_time(dt: datetime | None, tz: ZoneInfo) -> str:
    if dt is None:
        return ""
    local = dt.astimezone(tz)
    day = local.strftime("%a")
    hour12 = local.hour % 12 or 12
    ampm = "a" if local.hour < 12 else "p"
    if local.minute:
        return f"{day} {hour12}:{local.minute:02d}{ampm}"
    return f"{day} {hour12}{ampm}"


def snapshot_age_minutes(snapshot: dict[str, Any], now_utc: datetime | None = None) -> float:
    gen = parse_utc((snapshot.get("meta") or {}).get("generated_at_utc"))
    if gen is None:
        return float("inf")
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return max(0.0, (now - gen).total_seconds() / 60.0)


# ---------------------------------------------------------------------------
# WMO Codes, Wind Tiers, Kp, AQI
# ---------------------------------------------------------------------------


def wmo_to_icon_base(code: int | None, snowfall_mm: float = 0.0, precip_mm: float = 0.0) -> str:
    if code is None:
        return "snow" if snowfall_mm > 0 else "cloudy"
    if code == 0:
        return "clear"
    if code in (1, 2):
        return "partly-cloudy"
    if code == 3:
        return "cloudy"
    if code in (45, 48):
        return "fog"
    if code in (56, 57, 66, 67):
        return "mix"
    if (71 <= code <= 77) or code in (85, 86):
        return "snow"
    if (51 <= code <= 65) or (80 <= code <= 82):
        return "mix" if (snowfall_mm > 0 and precip_mm > 0) else "rain"
    if code >= 95:
        return "storm"
    return "snow" if snowfall_mm > 0 else "cloudy"


def wmo_short_label(code: int | None, *, strings: Strings = DEFAULT_STRINGS) -> str:
    return strings.wmo(code)


def wind_gust_tier(
    gust_mps: float | None,
    *,
    strings: Strings = DEFAULT_STRINGS,
) -> tuple[float, str, str]:
    """Return `(mph, term, tier_key)` using NWS wind-only terminology."""
    if gust_mps is None:
        return (0.0, "", "calm")
    mph = mps_to_mph(gust_mps)
    if mph >= 40:
        return (mph, strings.get("terms.wind_strong"), "strong")
    if mph >= 35:
        return (mph, strings.get("terms.wind_very_windy"), "strong")
    if mph >= 25:
        return (mph, strings.get("terms.wind_windy"), "windy")
    if mph >= 20:
        return (mph, strings.get("terms.wind_gusty"), "gusty")
    if mph >= 15:
        return (mph, strings.get("terms.wind_breezy"), "breezy")
    return (mph, "", "calm")


@dataclass(frozen=True)
class AuroraThresholds:
    kp_min: float = 5.0
    kp_prime_min: float = 6.0
    g_prime_min: float = 2.0


def aurora_thresholds(snapshot: dict[str, Any]) -> AuroraThresholds:
    """Server-published, location-dependent visibility thresholds (defaults if absent)."""
    v = (snapshot.get("aurora") or {}).get("visibility_thresholds") or {}
    d = AuroraThresholds()
    return AuroraThresholds(
        kp_min=float(v.get("kp_min", d.kp_min)),
        kp_prime_min=float(v.get("kp_prime_min", d.kp_prime_min)),
        g_prime_min=float(v.get("g_scale_prime_min", d.g_prime_min)),
    )


def kp_tier(
    kp: float | None,
    th: AuroraThresholds = AuroraThresholds(),
    *,
    strings: Strings = DEFAULT_STRINGS,
) -> tuple[str, str]:
    if kp is None:
        return ("—", "quiet")
    if kp >= th.kp_prime_min:
        return (strings.get("terms.kp_storm"), "storm")
    if kp >= th.kp_min:
        return (strings.get("terms.kp_active"), "active")
    return (strings.get("terms.kp_quiet"), "quiet")


def aqi_tier(aqi: float | None, *, strings: Strings = DEFAULT_STRINGS) -> tuple[str, str]:
    if aqi is None:
        return ("—", "muted")
    if aqi <= 50:
        return (strings.get("terms.aqi_good"), "good")
    if aqi <= 100:
        return (strings.get("terms.aqi_moderate"), "warn")
    if aqi <= 150:
        return (strings.get("terms.aqi_usg"), "warn")
    return (strings.get("terms.aqi_unhealthy"), "bad")


def source_short_tag(source: str | None) -> str:
    if not source:
        return ""
    if source == "open_meteo":
        return "Meteo"
    return source.upper()


# ---------------------------------------------------------------------------
# Current Conditions Helpers & Source Health
# ---------------------------------------------------------------------------


def is_currently_night(snapshot: dict[str, Any]) -> bool:
    sm = (snapshot.get("astronomy") or {}).get("sun_moon") or {}
    now = parse_utc((snapshot.get("meta") or {}).get("generated_at_utc"))
    rise = parse_utc(sm.get("sunrise_utc"))
    sunset = parse_utc(sm.get("sunset_utc"))
    if now is None or rise is None or sunset is None:
        return False
    return now < rise or now > sunset


def find_tonight_peak_kp(snapshot: dict[str, Any]) -> dict[str, Any] | None:
    aurora = snapshot.get("aurora") or {}
    kp_list = aurora.get("kp_forecast") or []
    if not kp_list:
        return None
    astro = snapshot.get("astronomy") or {}
    windows = astro.get("upcoming_darkness_windows") or []
    win = windows[0] if windows else (astro.get("sun_moon") or {}).get("darkness_window")
    if not win:
        return None
    w_start = parse_utc(win.get("start_utc"))
    w_end = parse_utc(win.get("end_utc"))
    if w_start is None or w_end is None:
        return None
    best: dict[str, Any] | None = None
    for pt in kp_list:
        t0 = parse_utc(pt.get("time_utc"))
        if t0 is None or pt.get("kp") is None:
            continue
        t1 = t0 + timedelta(hours=3)
        if t0 < w_end and t1 > w_start:
            if best is None or pt["kp"] > best["kp"]:
                best = pt
    return best


def collect_source_errors(snapshot: dict[str, Any]) -> list[dict[str, str]]:
    """Collect degraded/offline source issues and modeled fallbacks."""
    issues: list[dict[str, str]] = []
    sources = snapshot.get("source_status") or {}
    for name, info in sources.items():
        if not isinstance(info, dict) or info.get("status") == "disabled":
            continue
        if info.get("status") != "ok" or info.get("error"):
            issues.append(
                {
                    "source": name,
                    "status": str(info.get("status") or "error"),
                    "error": str(info.get("error") or f"Source is {info.get('status')}"),
                }
            )
        for sub_name, sub_info in (info.get("sub_sources") or {}).items():
            if not isinstance(sub_info, dict) or sub_info.get("status") == "disabled":
                continue
            if sub_info.get("status") != "ok" or sub_info.get("error"):
                issues.append(
                    {
                        "source": f"{name}/{sub_name}",
                        "status": str(sub_info.get("status") or "error"),
                        "error": str(sub_info.get("error") or f"Sub-source is {sub_info.get('status')}"),
                    }
                )

    for feed, msg in ((snapshot.get("aurora") or {}).get("feed_errors") or {}).items():
        issues.append({"source": f"aurora/{feed}", "status": "degraded", "error": str(msg)})

    cur = snapshot.get("current") or {}
    for label, key in (
        ("Temperature", "temperature"),
        ("Wind", "wind"),
        ("Snow Depth", "snow_depth"),
        ("Rain", "rain"),
        ("Precip Today", "precip_today"),
        ("Precip Yesterday", "precip_yesterday"),
        ("Yesterday Temps", "yesterday_temperature"),
    ):
        metric = cur.get(key)
        if isinstance(metric, dict) and metric.get("is_fallback"):
            issues.append(
                {
                    "source": f"{label} (fallback)",
                    "status": "degraded",
                    "error": f"Using modeled {source_short_tag(metric.get('source'))} fallback",
                }
            )
    return issues


# ---------------------------------------------------------------------------
# Alerts Prioritization & Chart Regions
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AlertItem:
    source: str  # "nws" | "synthetic"
    tone: str  # "hazard" | "opportunity"
    severity: str  # "extreme" | "severe" | "warning" | "watch" | "moderate" | "advisory" | "prime" | "info"
    priority: int  # lower = higher priority
    icon_key: str  # winter, fire, wind, flood, storm, heat, cold, fog, smoke, aurora, meteor, warning
    title: str
    summary: str
    valid_from: datetime | None
    valid_until: datetime | None
    zones: tuple[str, ...] = ()


def _nws_icon_key(alert: dict[str, Any]) -> str:
    cat = (alert.get("category") or "").lower()
    mapping = {
        "wind": "wind",
        "winter": "winter",
        "fire": "fire",
        "flood": "flood",
        "heat": "heat",
        "cold": "cold",
        "storm": "storm",
        "fog": "fog",
        "air_quality": "smoke",
    }
    if cat in mapping:
        return mapping[cat]
    ev = (alert.get("event") or "").lower()
    if "red flag" in ev or "fire" in ev:
        return "fire"
    if any(k in ev for k in ("winter", "snow", "blizzard", "ice")):
        return "winter"
    if "wind" in ev or "gale" in ev:
        return "wind"
    if "flood" in ev:
        return "flood"
    if "thunderstorm" in ev or "tornado" in ev:
        return "storm"
    if "heat" in ev:
        return "heat"
    if any(k in ev for k in ("freeze", "frost", "cold", "chill")):
        return "cold"
    if "fog" in ev:
        return "fog"
    if "air quality" in ev or "smoke" in ev:
        return "smoke"
    return "warning"


def _synthetic_icon_key(alert: dict[str, Any]) -> str:
    cat = (alert.get("category") or "").lower()
    return {
        "aurora": "aurora",
        "meteor_shower": "meteor",
        "wind": "wind",
        "heat_solar": "heat",
        "air_quality": "smoke",
    }.get(cat, "warning")


def _synthetic_tone(alert: dict[str, Any]) -> str:
    tone = (alert.get("tone") or "").lower()
    if tone in ("opportunity", "hazard"):
        return tone
    if alert.get("category") in ("aurora", "meteor_shower"):
        return "opportunity"
    return "hazard"


def collect_alerts(snapshot: dict[str, Any]) -> list[AlertItem]:
    """Return all active NWS and synthetic alerts sorted highest-priority first."""
    alerts_sec = snapshot.get("alerts") or {}
    items: list[AlertItem] = []

    for a in alerts_sec.get("nws") or []:
        sev = (a.get("severity") or "severe").lower()
        prio = {"extreme": 0, "severe": 1, "moderate": 3, "minor": 5}.get(sev, 2)
        items.append(
            AlertItem(
                source="nws",
                tone="hazard",
                severity=sev,
                priority=prio,
                icon_key=_nws_icon_key(a),
                title=str(a.get("event") or "NWS Alert"),
                summary=str(a.get("headline") or a.get("description") or ""),
                valid_from=parse_utc(a.get("onset_utc") or a.get("effective_utc")),
                valid_until=parse_utc(a.get("ends_utc")) or parse_utc(a.get("expires_utc")),
                zones=tuple(a.get("zones") or ()),
            )
        )

    for a in alerts_sec.get("synthetic") or []:
        tone = _synthetic_tone(a)
        sev = (a.get("severity") or "advisory").lower()
        if tone == "opportunity":
            prio = 6 if sev == "prime" else 7
        else:
            prio = 2 if sev in ("warning", "watch") else 4
        items.append(
            AlertItem(
                source="synthetic",
                tone=tone,
                severity=sev,
                priority=prio,
                icon_key=_synthetic_icon_key(a),
                title=str(a.get("title") or "Weather Alert"),
                summary=str(a.get("summary") or ""),
                valid_from=parse_utc(a.get("valid_from_utc")),
                valid_until=parse_utc(a.get("valid_until_utc")),
            )
        )

    items.sort(key=lambda x: (x.priority, x.title))
    return items


@dataclass(frozen=True)
class ChartAlertRegion:
    start: datetime
    end: datetime
    kind: str  # "hazard" | "advisory" | "opportunity"
    label: str


def collect_chart_alert_regions(
    snapshot: dict[str, Any],
    t_min: datetime,
    t_max: datetime,
) -> list[ChartAlertRegion]:
    gen = parse_utc((snapshot.get("meta") or {}).get("generated_at_utc")) or t_min
    regions: list[ChartAlertRegion] = []
    for item in collect_alerts(snapshot):
        start = item.valid_from or gen
        if item.valid_until is not None:
            end = item.valid_until
        elif item.source == "nws":
            end = t_max
        else:
            end = min(start + timedelta(hours=6), t_max)
        if end <= start or end <= t_min or start >= t_max:
            continue
        if item.tone == "opportunity":
            kind = "opportunity"
        elif item.severity in ("moderate", "minor", "advisory", "info"):
            kind = "advisory"
        else:
            kind = "hazard"
        regions.append(
            ChartAlertRegion(
                start=max(start, t_min),
                end=min(end, t_max),
                kind=kind,
                label=item.title,
            )
        )
    return regions


# ---------------------------------------------------------------------------
# 48-Hour Timeline Helpers (Day/Night Bands, Astro Markers, Daily Extremes)
# ---------------------------------------------------------------------------


def _collect_sun_events(snapshot: dict[str, Any]) -> list[tuple[datetime, bool]]:
    events: list[tuple[datetime, bool]] = []
    for d in (snapshot.get("forecast") or {}).get("open_meteo_daily") or []:
        sr = parse_utc(d.get("sunrise_utc"))
        ss = parse_utc(d.get("sunset_utc"))
        if sr is not None:
            events.append((sr, True))
        if ss is not None:
            events.append((ss, False))
    if not events:
        sm = (snapshot.get("astronomy") or {}).get("sun_moon") or {}
        sr = parse_utc(sm.get("sunrise_utc"))
        ss = parse_utc(sm.get("sunset_utc"))
        if sr is not None:
            events.append((sr, True))
        if ss is not None:
            events.append((ss, False))
    return events


def build_day_night_segments(
    snapshot: dict[str, Any],
    t_min: datetime,
    t_max: datetime,
) -> list[tuple[datetime, datetime, bool]]:
    """Return `[(start, end, is_day), ...]` covering `[t_min, t_max]`."""
    events = _collect_sun_events(snapshot)
    if not events:
        return [(t_min, t_max, True)]

    events.sort(key=lambda e: e[0])
    unique: list[tuple[datetime, bool]] = []
    for ev in events:
        if not unique or unique[-1][1] != ev[1]:
            unique.append(ev)

    cur_is_day = (not unique[0][1]) if unique[0][0] > t_min else unique[0][1]
    for ts, is_day in unique:
        if ts <= t_min:
            cur_is_day = is_day
        else:
            break

    in_range = [(ts, is_day) for ts, is_day in unique if t_min < ts < t_max]
    points = [(t_min, cur_is_day), *in_range, (t_max, cur_is_day)]
    segments: list[tuple[datetime, datetime, bool]] = []
    for idx in range(len(points) - 1):
        segments.append((points[idx][0], points[idx + 1][0], points[idx][1]))
    return segments


def collect_sun_markers(
    snapshot: dict[str, Any],
    t_min: datetime,
    t_max: datetime,
) -> list[tuple[datetime, str]]:
    """Return `[(dt, 'sunrise'|'sunset'), ...]` within `[t_min, t_max]`."""
    markers: list[tuple[datetime, str]] = []
    for d in (snapshot.get("forecast") or {}).get("open_meteo_daily") or []:
        sr = parse_utc(d.get("sunrise_utc"))
        ss = parse_utc(d.get("sunset_utc"))
        if sr is not None and t_min <= sr <= t_max:
            markers.append((sr, "sunrise"))
        if ss is not None and t_min <= ss <= t_max:
            markers.append((ss, "sunset"))
    markers.sort(key=lambda m: m[0])
    return markers


@dataclass(frozen=True)
class DayExtreme:
    date_key: str
    min_idx: int
    max_idx: int
    min_val: int
    max_val: int
    count: int


@dataclass(frozen=True)
class HourlyExtreme:
    idx: int
    val: int
    is_high: bool  # True for daytime high, False for overnight low


def compute_hourly_band_extremes(
    snapshot: dict[str, Any],
    hourly: list[dict[str, Any]],
    times: list[datetime],
    tz: ZoneInfo,
    units: str = "imperial",
    min_hours: int = 4,
) -> list[HourlyExtreme]:
    """Compute one high per day band and one low per night band with thermal-lag buffers.

    Falls back to calendar-day bucketing when no sunrise/sunset data is available.
    """
    if not hourly or not times:
        return []

    if not _collect_sun_events(snapshot):
        out: list[HourlyExtreme] = []
        for ext in compute_hourly_day_extremes(hourly, tz, units=units, min_hours=6):
            out.append(HourlyExtreme(idx=ext.max_idx, val=ext.max_val, is_high=True))
            if ext.min_idx != ext.max_idx:
                out.append(HourlyExtreme(idx=ext.min_idx, val=ext.min_val, is_high=False))
        out.sort(key=lambda e: e.idx)
        return out

    t_min, t_max = times[0], times[-1]
    segments = build_day_night_segments(snapshot, t_min, t_max)
    temps = [temp_in_units(pt.get("temperature"), units) for pt in hourly]

    extremes: list[HourlyExtreme] = []
    last_seg = len(segments) - 1
    for seg_idx, (seg_start, seg_end, is_day) in enumerate(segments):
        lag = timedelta(minutes=60 if is_day else 90)
        scan_end = min(seg_end + lag, t_max)
        base_count = 0
        best_idx: int | None = None
        best_val = 0

        for idx, (dt, val) in enumerate(zip(times, temps)):
            if val is None or dt < seg_start or dt > scan_end:
                continue
            in_base = (dt <= seg_end) if seg_idx == last_seg else (dt < seg_end)
            if in_base:
                base_count += 1
            rv = round(val)
            if best_idx is None:
                best_idx = idx
                best_val = rv
            elif is_day and rv > best_val:
                best_idx = idx
                best_val = rv
            elif not is_day and rv < best_val:
                best_idx = idx
                best_val = rv

        if base_count >= min_hours and best_idx is not None:
            extremes.append(HourlyExtreme(idx=best_idx, val=best_val, is_high=is_day))

    return extremes


def compute_hourly_day_extremes(
    hourly: list[dict[str, Any]],
    tz: ZoneInfo,
    units: str = "imperial",
    min_hours: int = 6,
) -> list[DayExtreme]:
    """Compute per-day high/low indices (first occurrence when rounded temp flattens)."""
    buckets: dict[str, dict[str, int]] = {}
    order: list[str] = []
    for idx, pt in enumerate(hourly):
        dt = parse_utc(pt.get("time_utc"))
        val = temp_in_units(pt.get("temperature"), units)
        if dt is None or val is None:
            continue
        rv = round(val)
        dk = dt.astimezone(tz).strftime("%Y-%m-%d")
        if dk not in buckets:
            buckets[dk] = {
                "min_idx": idx,
                "max_idx": idx,
                "min_val": rv,
                "max_val": rv,
                "count": 0,
            }
            order.append(dk)
        b = buckets[dk]
        b["count"] += 1
        if rv < b["min_val"]:
            b["min_val"] = rv
            b["min_idx"] = idx
        if rv > b["max_val"]:
            b["max_val"] = rv
            b["max_idx"] = idx

    return [
        DayExtreme(
            date_key=dk,
            min_idx=buckets[dk]["min_idx"],
            max_idx=buckets[dk]["max_idx"],
            min_val=buckets[dk]["min_val"],
            max_val=buckets[dk]["max_val"],
            count=buckets[dk]["count"],
        )
        for dk in order
        if buckets[dk]["count"] >= min_hours
    ]


# ---------------------------------------------------------------------------
# Visual Multi-Day Forecast (Mode B) & 3-Night Strip (Mode C)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ForecastDayTile:
    date: str
    label: str  # "Today", "Tue", ...
    month_day: str  # "Dec 28"
    day_icon: str
    night_icon: str
    high_c: float | None
    low_c: float | None
    day_snow_mm: float
    night_snow_mm: float
    day_precip_mm: float
    night_precip_mm: float
    day_gusts_max_mps: float
    night_opp_accent: str | None  # None | "green" | "red" | "blue"
    night_opp_pill: str | None
    day_past: bool = False


def _dominant_code(hourly_slice: list[dict[str, Any]], fallback: int | None) -> int | None:
    if not hourly_slice:
        return fallback

    def _prio(c: int | None) -> int:
        if c is None:
            return 0
        if c >= 95:
            return 7
        if (71 <= c <= 77) or c in (85, 86):
            return 6
        if c in (56, 57, 66, 67):
            return 5
        if (51 <= c <= 65) or (80 <= c <= 82):
            return 4
        if c in (45, 48):
            return 3
        if c == 3:
            return 2
        if c in (1, 2):
            return 1
        return 0

    best = fallback
    best_score = -1
    for pt in hourly_slice:
        code = pt.get("weather_code")
        sc = _prio(code)
        if sc > best_score:
            best_score = sc
            best = code
    return best


def _find_night_opportunity(
    snapshot: dict[str, Any],
    date_str: str,
    tz: ZoneInfo,
    night_cloud_pct: float | None,
    *,
    strings: Strings = DEFAULT_STRINGS,
) -> tuple[str, str, str] | None:
    """Return `(icon_name, accent, pill)` if a clear aurora/meteor opportunity matches `date_str`."""
    windows = (snapshot.get("astronomy") or {}).get("upcoming_darkness_windows") or []
    win = None
    for w in windows:
        ws = parse_utc(w.get("start_utc"))
        if ws is not None and ws.astimezone(tz).strftime("%Y-%m-%d") == date_str:
            win = w
            break
    if not win:
        return None
    w_start = parse_utc(win.get("start_utc"))
    w_end = parse_utc(win.get("end_utc"))
    if w_start is None or w_end is None:
        return None

    for a in (snapshot.get("alerts") or {}).get("synthetic") or []:
        if _synthetic_tone(a) != "opportunity":
            continue
        vf = parse_utc(a.get("valid_from_utc"))
        if vf is None or vf.astimezone(tz).strftime("%Y-%m-%d") != date_str:
            continue
        metrics = a.get("metrics") or {}
        if a.get("category") == "aurora":
            th = aurora_thresholds(snapshot)
            high = (
                a.get("severity") == "prime"
                or (metrics.get("kp") is not None and metrics["kp"] >= th.kp_prime_min)
                or (metrics.get("g_scale") is not None and metrics["g_scale"] >= th.g_prime_min)
            )
            return (
                "aurora-night-red" if high else "aurora-night",
                "red" if high else "green",
                strings.get("mode_b.aurora_pill_high" if high else "mode_b.aurora_pill"),
            )
        if a.get("category") == "meteor_shower":
            is_prime = a.get("severity") == "prime"
            return (
                "meteor-night",
                "green" if is_prime else "blue",
                strings.get("mode_b.meteors_pill_high" if is_prime else "mode_b.meteors_pill"),
            )

    moon_pct = ((snapshot.get("astronomy") or {}).get("sun_moon") or {}).get("moon_illumination_pct")
    if night_cloud_pct is not None and night_cloud_pct <= 35 and (moon_pct is None or moon_pct <= 50):
        for s in (snapshot.get("astronomy") or {}).get("meteor_showers") or []:
            if (s.get("zhr") or 0) < 20 or not s.get("peak_utc"):
                continue
            peak = parse_utc(s.get("peak_utc"))
            if peak is None:
                continue
            half = timedelta(hours=max(float(s.get("peak_duration_hours") or 12.0), 1.0) / 2.0)
            if peak - half <= w_end and peak + half >= w_start:
                is_prime = (s.get("zhr") or 0) >= 60 and night_cloud_pct <= 20 and (moon_pct or 100) <= 25
                return (
                    "meteor-night",
                    "green" if is_prime else "blue",
                    strings.get("mode_b.meteors_pill_high" if is_prime else "mode_b.meteors_pill"),
                )
    return None


def build_forecast_days(
    snapshot: dict[str, Any],
    tz: ZoneInfo,
    max_days: int = 6,
    *,
    strings: Strings = DEFAULT_STRINGS,
) -> list[ForecastDayTile]:
    daily = ((snapshot.get("forecast") or {}).get("open_meteo_daily") or [])[:max_days]
    hourly = (snapshot.get("forecast") or {}).get("open_meteo_hourly") or []
    gen_dt = parse_utc((snapshot.get("meta") or {}).get("generated_at_utc"))
    sm_sunset = parse_utc(((snapshot.get("astronomy") or {}).get("sun_moon") or {}).get("sunset_utc"))

    by_date: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for pt in hourly:
        dt = parse_utc(pt.get("time_utc"))
        if dt is None:
            continue
        local = dt.astimezone(tz)
        dk = local.strftime("%Y-%m-%d")
        hr = local.hour
        if 6 <= hr < 18:
            by_date.setdefault(dk, {"day": [], "night": []})["day"].append(pt)
        elif hr >= 18:
            by_date.setdefault(dk, {"day": [], "night": []})["night"].append(pt)
        else:
            prev_dk = (local - timedelta(days=1)).strftime("%Y-%m-%d")
            by_date.setdefault(prev_dk, {"day": [], "night": []})["night"].append(pt)

    result: list[ForecastDayTile] = []
    for idx, day in enumerate(daily):
        date_str = str(day.get("date") or "")
        try:
            d_obj = datetime.fromisoformat(f"{date_str}T12:00:00+00:00").astimezone(tz)
            weekday = d_obj.strftime("%a")
            month_day = d_obj.strftime("%b %-d")
        except ValueError:
            weekday = f"Day {idx + 1}"
            month_day = ""

        buckets = by_date.get(date_str, {"day": [], "night": []})
        day_pts = buckets["day"]
        night_pts = buckets["night"]

        day_snow = sum(float(p.get("snowfall") or 0.0) for p in day_pts) if day_pts else float(day.get("snowfall_sum") or 0.0)
        day_precip = sum(float(p.get("precipitation") or 0.0) for p in day_pts) if day_pts else float(day.get("precipitation_sum") or 0.0)
        day_code = _dominant_code(day_pts, day.get("weather_code"))
        day_icon = f"{wmo_to_icon_base(day_code, day_snow, day_precip)}-day"
        day_gusts = (
            max((float(p.get("wind_gusts") or 0.0) for p in day_pts), default=0.0)
            if day_pts
            else float(day.get("wind_gusts_max") or 0.0)
        )

        night_snow = sum(float(p.get("snowfall") or 0.0) for p in night_pts) if night_pts else 0.0
        night_precip = sum(float(p.get("precipitation") or 0.0) for p in night_pts) if night_pts else 0.0
        clouds = [float(p["cloud_cover"]) for p in night_pts if p.get("cloud_cover") is not None]
        night_cloud = (sum(clouds) / len(clouds)) if clouds else None
        opp = _find_night_opportunity(snapshot, date_str, tz, night_cloud, strings=strings)
        if opp is not None:
            night_icon, opp_accent, opp_pill = opp
        else:
            night_code = _dominant_code(night_pts, day.get("weather_code"))
            night_icon = f"{wmo_to_icon_base(night_code, night_snow, night_precip)}-night"
            opp_accent, opp_pill = None, None

        day_past = False
        if idx == 0 and gen_dt is not None:
            sunset = parse_utc(day.get("sunset_utc"))
            if sunset is None and sm_sunset is not None and sm_sunset.astimezone(tz).strftime("%Y-%m-%d") == date_str:
                sunset = sm_sunset
            if sunset is not None and gen_dt >= sunset:
                day_past = True

        high_c = day.get("daytime_temperature_max")
        if high_c is None:
            high_c = day.get("temperature_max")
        low_c = day.get("overnight_temperature_min")
        if low_c is None:
            low_c = day.get("temperature_min")

        result.append(
            ForecastDayTile(
                date=date_str,
                label=strings.get("mode_b.today") if idx == 0 else weekday,
                month_day=month_day,
                day_icon=day_icon,
                night_icon=night_icon,
                high_c=high_c,
                low_c=low_c,
                day_snow_mm=day_snow,
                night_snow_mm=night_snow,
                day_precip_mm=day_precip,
                night_precip_mm=night_precip,
                day_gusts_max_mps=day_gusts,
                night_opp_accent=opp_accent,
                night_opp_pill=opp_pill,
                day_past=day_past,
            )
        )
    return result


@dataclass(frozen=True)
class NightSkyCard:
    title: str
    window_str: str
    peak_kp: float | None
    peak_time_str: str
    kp_label: str
    kp_tier_key: str
    avg_cloud_pct: float | None
    meteor_names: tuple[str, ...]


def build_night_sky_cards(
    snapshot: dict[str, Any],
    tz: ZoneInfo,
    max_nights: int = 3,
    *,
    strings: Strings = DEFAULT_STRINGS,
) -> list[NightSkyCard]:
    astro = snapshot.get("astronomy") or {}
    aurora = snapshot.get("aurora") or {}
    hourly = (snapshot.get("forecast") or {}).get("open_meteo_hourly") or []
    windows = (astro.get("upcoming_darkness_windows") or [])[:max_nights]

    cards: list[NightSkyCard] = []
    for idx, win in enumerate(windows):
        w_start = parse_utc(win.get("start_utc"))
        w_end = parse_utc(win.get("end_utc"))
        if w_start is None or w_end is None:
            continue
        local_start = w_start.astimezone(tz)
        dk = local_start.strftime("%Y-%m-%d")
        title = (
            strings.get("mode_c.tonight")
            if idx == 0
            else strings.get("mode_c.night_title", day=local_start.strftime("%a"))
        )
        window_str = f"{fmt_local_time_compact(w_start, tz)}–{fmt_local_time_compact(w_end, tz)}"

        peak_kp: float | None = None
        peak_dt: datetime | None = None
        for pt in aurora.get("kp_forecast") or []:
            t0 = parse_utc(pt.get("time_utc"))
            if t0 is None or pt.get("kp") is None:
                continue
            t1 = t0 + timedelta(hours=3)
            if t0 < w_end and t1 > w_start:
                if peak_kp is None or float(pt["kp"]) > peak_kp:
                    peak_kp = float(pt["kp"])
                    peak_dt = t0

        clouds = []
        for h in hourly:
            ht = parse_utc(h.get("time_utc"))
            if ht is not None and w_start <= ht <= w_end and h.get("cloud_cover") is not None:
                clouds.append(float(h["cloud_cover"]))
        avg_cloud = (sum(clouds) / len(clouds)) if clouds else None

        meteors: list[str] = []
        for s in astro.get("meteor_showers") or []:
            peak = parse_utc(s.get("peak_utc"))
            if peak is not None:
                half = timedelta(hours=max(float(s.get("peak_duration_hours") or 12.0), 1.0) / 2.0)
                if peak - half <= w_end and peak + half >= w_start:
                    meteors.append(f"{s.get('name')} (~{s.get('zhr')}/hr)")
            elif s.get("peak_date") == dk:
                meteors.append(f"{s.get('name')} (~{s.get('zhr')}/hr)")

        label, tier = kp_tier(peak_kp, aurora_thresholds(snapshot), strings=strings)
        cards.append(
            NightSkyCard(
                title=title,
                window_str=window_str,
                peak_kp=peak_kp,
                peak_time_str=fmt_local_time_compact(peak_dt, tz, include_minutes=False) if peak_dt else "",
                kp_label=label,
                kp_tier_key=tier,
                avg_cloud_pct=avg_cloud,
                meteor_names=tuple(meteors),
            )
        )
    return cards
