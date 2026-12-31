"""Tests for snapshot parsing, alert prioritization, and rendering contracts."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import unittest

from weather_inky.icons import load_weather_art
from weather_inky.palette import HEIGHT, SPECTRA6_PREVIEW_RGB, WHITE, WIDTH, simulate_spectra6
from weather_inky.render_top import DIVIDER_Y
from weather_inky.renderer import render_error_screen, render_weather
from weather_inky.snapshot import (
    aurora_thresholds,
    kp_tier,
    build_day_night_segments,
    build_forecast_days,
    collect_alerts,
    collect_chart_alert_regions,
    compute_hourly_band_extremes,
    compute_hourly_day_extremes,
    snapshot_tz,
)


def make_fixture_snapshot(*, with_alerts: bool = False, summer: bool = False) -> dict:
    base_dt = datetime(2026, 12, 28, 21, 0, tzinfo=timezone.utc)
    hourly = []
    for i in range(48):
        dt = base_dt + timedelta(hours=i)
        temp = (22.0 if summer else -2.0) + 3.0 * ((i % 24) - 12) / 12.0
        hourly.append(
            {
                "time_utc": dt.isoformat().replace("+00:00", "Z"),
                "temperature": temp,
                "apparent_temperature": temp - 3.0,
                "precipitation": 0.0 if summer else (1.5 if 20 <= i <= 26 else 0.0),
                "snowfall": 0.0 if summer else (8.0 if 20 <= i <= 26 else 0.0),
                "precipitation_probability": 5.0 if summer else (80.0 if 20 <= i <= 26 else 20.0),
                "cloud_cover": 10.0,
                "wind_speed": 4.0,
                "wind_gusts": 12.0 if 14 <= i <= 18 else 5.0,
                "weather_code": 0 if summer else (73 if 20 <= i <= 26 else 3),
            }
        )

    daily = []
    for d in range(7):
        day_dt = datetime(2026, 12, 28, tzinfo=timezone.utc) + timedelta(days=d)
        daily.append(
            {
                "date": day_dt.strftime("%Y-%m-%d"),
                "weather_code": 0 if summer else 73,
                "temperature_max": 28.0 if summer else 1.5,
                "temperature_min": 12.0 if summer else -6.0,
                "precipitation_sum": 0.0 if summer else 4.0,
                "snowfall_sum": 0.0 if summer else 25.4,
                "precipitation_probability_max": 10.0 if summer else 75.0,
                "wind_gusts_max": 12.0,
                "sunrise_utc": (day_dt + timedelta(hours=15, minutes=49)).isoformat().replace("+00:00", "Z"),
                "sunset_utc": (day_dt + timedelta(hours=24, minutes=19)).isoformat().replace("+00:00", "Z"),
            }
        )

    alerts = {"nws": [], "synthetic": []}
    if with_alerts:
        alerts = {
            "nws": [
                {
                    "event": "Winter Storm Warning",
                    "severity": "Severe",
                    "category": "winter",
                    "headline": "Heavy snow above 3500 ft",
                    "onset_utc": (base_dt + timedelta(hours=2)).isoformat().replace("+00:00", "Z"),
                    "expires_utc": (base_dt + timedelta(hours=14)).isoformat().replace("+00:00", "Z"),
                    "zones": ["WAZ048", "WAZ522"],
                },
                {
                    "event": "Red Flag Warning",
                    "severity": "Extreme",
                    "category": "fire",
                    "headline": "Critical fire weather",
                    "onset_utc": base_dt.isoformat().replace("+00:00", "Z"),
                    "expires_utc": (base_dt + timedelta(hours=8)).isoformat().replace("+00:00", "Z"),
                    "zones": ["WAZ048"],
                },
            ],
            "synthetic": [
                {
                    "category": "aurora",
                    "severity": "prime",
                    "tone": "opportunity",
                    "title": "Prime Aurora Viewing Opportunity",
                    "summary": "Kp 6.3 under clear skies",
                    "metrics": {"kp": 6.3, "g_scale": 2},
                    "valid_from_utc": "2026-12-29T02:20:00Z",
                    "valid_until_utc": "2026-12-29T13:50:00Z",
                }
            ],
        }

    return {
        "meta": {"generated_at_utc": "2026-12-28T21:20:00Z", "cadence_minutes": 60},
        "location": {
            "name": "Old Blewett Pass",
            "elevation": 1308.0,
            "timezone": "America/Los_Angeles",
        },
        "alerts": alerts,
        "current": {
            "temperature": {"value": 24.0 if summer else -2.5, "source": "snotel", "is_fallback": False},
            "apparent_temperature": {"value": 27.0 if summer else -6.1, "source": "open_meteo", "is_fallback": False},
            "relative_humidity": 65.0,
            "dew_point": 10.0 if summer else -4.8,
            "weather_code": 0 if summer else 3,
            "weather_description": "Clear" if summer else "Overcast",
            "wind": {
                "speed": 4.0,
                "gusts": 8.0,
                "direction": 21.0,
                "direction_cardinal": "NNE",
                "source": "open_meteo",
                "is_fallback": True,
            },
            "snow_depth": {"value": 0.0 if summer else 0.559, "source": "snotel", "is_fallback": False},
            "precip_today": {"value": 0.0, "source": "snotel", "is_fallback": False},
            "precip_yesterday": {"value": 2.5, "source": "snotel", "is_fallback": False},
            "rain": {"value": 0.0, "source": "snotel", "is_fallback": False},
            "uv_index": 8.5 if summer else 0.6,
            "shortwave_radiation": 780.0 if summer else 200.0,
        },
        "air_quality": {"us_aqi": 30.0, "pm2_5": 2.4},
        "snowpack": {
            "snotel_current": {
                "station_triplet": "352:WA:SNTL",
                "snow_depth": 0.0 if summer else 0.559,
                "swe": 0.0 if summer else 116.8,
                "water_year_precip": 315.0,
            },
            "deltas": {
                "snow_depth_24h": -0.025,
                "snow_depth_72h": -0.025,
                "swe_24h": 0.0,
                "swe_72h": 2.5,
                "precip_24h": 0.0,
                "precip_48h": 2.5,
                "precip_72h": 10.2,
            },
            "historical_comparison": {
                "snow_depth": {"median": 0.508, "percent_of_median": 110.0},
                "precip": {"median": 345.4, "percent_of_median": 91.2},
            },
        },
        "astronomy": {
            "sun_moon": {
                "sunrise_utc": "2026-12-28T15:49:00Z",
                "sunset_utc": "2026-12-29T00:19:00Z",
                "moonrise_utc": "2026-12-29T06:39:00Z",
                "moon_phase_days": 19.5,
                "moon_phase_name": "Waning Gibbous",
                "moon_illumination_pct": 75.0,
            },
            "upcoming_darkness_windows": [
                {"start_utc": "2026-12-29T02:20:00Z", "end_utc": "2026-12-29T13:50:00Z", "kind": "astronomical"},
                {"start_utc": "2026-12-30T02:21:00Z", "end_utc": "2026-12-30T13:50:00Z", "kind": "astronomical"},
            ],
            "meteor_showers": [],
        },
        "aurora": {
            "observed_kp": 1.67,
            "kp_forecast": [
                {"time_utc": "2026-12-29T03:00:00Z", "kp": 6.3 if with_alerts else 1.7, "in_darkness": True},
                {"time_utc": "2026-12-30T03:00:00Z", "kp": 2.0, "in_darkness": True},
            ],
            "solar_wind": {"bz_gsm_nt": -4.2, "speed_kms": 520.0},
            "ovation": {"overhead_probability": 15, "north_horizon_max_probability": 42},
        },
        "forecast": {
            "open_meteo_hourly": hourly,
            "open_meteo_daily": daily,
        },
        "source_status": {
            "nws": {"status": "ok", "error": None},
            "snotel": {"status": "ok", "error": None},
            "cwop": {"status": "offline", "error": "No observations"},
        },
    }


class SnapshotAndRendererTests(unittest.TestCase):
    def test_alert_priority_orders_extreme_before_severe_before_opportunity(self) -> None:
        snap = make_fixture_snapshot(with_alerts=True)
        alerts = collect_alerts(snap)
        self.assertEqual([a.title for a in alerts], [
            "Red Flag Warning",
            "Winter Storm Warning",
            "Prime Aurora Viewing Opportunity",
        ])

    def test_nws_alert_prefers_ends_utc_and_skips_inverted_chart_regions(self) -> None:
        snap = make_fixture_snapshot()
        t_min = datetime(2026, 12, 28, 21, 0, tzinfo=timezone.utc)
        t_max = t_min + timedelta(hours=47)
        snap["alerts"] = {
            "nws": [
                {
                    "event": "Coastal Flood Warning",
                    "severity": "Severe",
                    "category": "flood",
                    "onset_utc": "2026-12-29T14:00:00Z",    # Tue 6:00 AM PST
                    "expires_utc": "2026-12-29T06:30:00Z",  # Mon 10:30 PM PST (bulletin expiry)
                    "ends_utc": "2026-12-29T20:00:00Z",     # Tue 12:00 PM PST
                },
                {
                    "event": "Inverted Bulletin Only",
                    "severity": "Moderate",
                    "category": "wind",
                    "onset_utc": "2026-12-29T14:00:00Z",
                    "expires_utc": "2026-12-29T06:30:00Z",
                },
                {
                    "event": "Expires Only",
                    "severity": "Moderate",
                    "category": "fog",
                    "onset_utc": "2026-12-29T02:00:00Z",
                    "expires_utc": "2026-12-29T06:00:00Z",
                },
            ],
            "synthetic": [],
        }

        alerts = {a.title: a for a in collect_alerts(snap)}
        self.assertEqual(
            alerts["Coastal Flood Warning"].valid_until,
            datetime(2026, 12, 29, 20, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(
            alerts["Expires Only"].valid_until,
            datetime(2026, 12, 29, 6, 0, tzinfo=timezone.utc),
        )

        regions = collect_chart_alert_regions(snap, t_min, t_max)
        self.assertEqual([r.label for r in regions], ["Coastal Flood Warning", "Expires Only"])
        self.assertEqual(regions[0].start, datetime(2026, 12, 29, 14, 0, tzinfo=timezone.utc))
        self.assertEqual(regions[0].end, datetime(2026, 12, 29, 20, 0, tzinfo=timezone.utc))

    def test_day_night_segments_cover_range(self) -> None:
        snap = make_fixture_snapshot()
        t0 = datetime(2026, 12, 28, 21, 0, tzinfo=timezone.utc)
        t1 = t0 + timedelta(hours=47)
        segs = build_day_night_segments(snap, t0, t1)
        self.assertGreaterEqual(len(segs), 3)
        self.assertEqual(segs[0][0], t0)
        self.assertEqual(segs[-1][1], t1)
        for i in range(len(segs) - 1):
            self.assertEqual(segs[i][1], segs[i + 1][0])
            self.assertNotEqual(segs[i][2], segs[i + 1][2])

    def test_aurora_opportunity_promotes_night_tile(self) -> None:
        snap = make_fixture_snapshot(with_alerts=True)
        tz = snapshot_tz(snap)
        days = build_forecast_days(snap, tz, max_days=6)
        self.assertEqual(len(days), 6)
        self.assertEqual(days[0].night_icon, "aurora-night-red")
        self.assertEqual(days[0].night_opp_accent, "red")

    def test_forecast_prefers_daytime_high_and_overnight_low(self) -> None:
        snap = make_fixture_snapshot()
        daily = snap["forecast"]["open_meteo_daily"]
        # Explicit daytime/overnight fields take precedence over midnight-midnight min/max.
        daily[0]["daytime_temperature_max"] = 0.0
        daily[0]["temperature_max"] = 4.0
        daily[0]["overnight_temperature_min"] = -8.5
        daily[0]["temperature_min"] = -5.0
        # Explicit None falls back to temperature_max/temperature_min.
        daily[1]["daytime_temperature_max"] = None
        daily[1]["temperature_max"] = 3.0
        daily[1]["overnight_temperature_min"] = None
        daily[1]["temperature_min"] = -4.0

        days = build_forecast_days(snap, snapshot_tz(snap), max_days=3)
        self.assertEqual(days[0].high_c, 0.0)
        self.assertEqual(days[0].low_c, -8.5)
        self.assertEqual(days[1].high_c, 3.0)
        self.assertEqual(days[1].low_c, -4.0)
        # Missing fields (daily[2]) fall back to temperature_max/temperature_min.
        self.assertEqual(days[2].high_c, 1.5)
        self.assertEqual(days[2].low_c, -6.0)

    def test_forecast_does_not_recreate_aurora_alert_from_kp(self) -> None:
        snap = make_fixture_snapshot(with_alerts=True)
        snap["alerts"]["synthetic"] = []
        days = build_forecast_days(snap, snapshot_tz(snap), max_days=6)
        self.assertNotIn("aurora", days[0].night_icon or "")

    def test_kp_tier_uses_server_thresholds(self) -> None:
        snap = make_fixture_snapshot()
        self.assertEqual(kp_tier(4.6, aurora_thresholds(snap))[1], "quiet")
        snap["aurora"]["visibility_thresholds"] = {"kp_min": 4.0, "kp_prime_min": 5.0}
        th = aurora_thresholds(snap)
        self.assertEqual(kp_tier(4.6, th)[1], "active")
        self.assertEqual(kp_tier(5.0, th)[1], "storm")

    def test_today_day_tile_blanked_after_sunset(self) -> None:
        # Sunset on 2026-12-28 is 2026-12-29T00:19:00Z (4:19 PM PST).
        for gen_iso, expected_past in (
            ("2026-12-28T10:00:00Z", False),  # 2:00 AM PST (pre-sunrise)
            ("2026-12-28T21:20:00Z", False),  # 1:20 PM PST (daytime)
            ("2026-12-29T00:19:00Z", True),   # 4:19 PM PST (exact sunset)
            ("2026-12-29T01:00:00Z", True),   # 5:00 PM PST (after sunset)
        ):
            snap = make_fixture_snapshot()
            snap["meta"]["generated_at_utc"] = gen_iso
            days = build_forecast_days(snap, snapshot_tz(snap), max_days=6)
            self.assertEqual(days[0].day_past, expected_past, f"failed for {gen_iso}")
            self.assertTrue(all(not d.day_past for d in days[1:]))

        # Fallback to astronomy.sun_moon.sunset_utc when daily[0] omits sunset_utc.
        snap_fallback = make_fixture_snapshot()
        snap_fallback["meta"]["generated_at_utc"] = "2026-12-29T01:00:00Z"
        snap_fallback["forecast"]["open_meteo_daily"][0].pop("sunset_utc")
        days_fb = build_forecast_days(snap_fallback, snapshot_tz(snap_fallback), max_days=6)
        self.assertTrue(days_fb[0].day_past)

        # Render Mode B after sunset and confirm Today's Day tile region is blank WHITE
        # while Today's Night tile and Tomorrow's Day tile are drawn.
        snap_eve = make_fixture_snapshot()
        snap_eve["meta"]["generated_at_utc"] = "2026-12-29T01:00:00Z"
        now = datetime(2026, 12, 29, 1, 5, tzinfo=timezone.utc)
        img_b = render_weather(snap_eve, mode="B", forecast_days=6, now_utc=now)

        # 6-day layout: start_x=9, col_w=122, gap_x=10, tile_top=300, tile_h=85, tile_gap_y=4
        today_day_box = img_b.crop((9, 300, 9 + 122, 300 + 85))
        self.assertEqual(set(today_day_box.getdata()), {WHITE})

        today_night_box = img_b.crop((9, 389, 9 + 122, 389 + 85))
        self.assertNotEqual(set(today_night_box.getdata()), {WHITE})

        tomorrow_day_box = img_b.crop((9 + 132, 300, 9 + 132 + 122, 300 + 85))
        self.assertNotEqual(set(tomorrow_day_box.getdata()), {WHITE})

    def test_hourly_extremes_pick_first_occurrence(self) -> None:
        tz = snapshot_tz({"location": {"timezone": "America/Los_Angeles"}})
        base = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
        hourly = [
            {"time_utc": (base + timedelta(hours=i)).isoformat().replace("+00:00", "Z"), "temperature": 0.0}
            for i in range(8)
        ]
        extremes = compute_hourly_day_extremes(hourly, tz, units="metric", min_hours=6)
        self.assertEqual(len(extremes), 1)
        self.assertEqual(extremes[0].min_idx, 0)
        self.assertEqual(extremes[0].max_idx, 0)

    def test_hourly_band_extremes_use_sun_bands_lag_and_fallback(self) -> None:
        # Seattle-like Dec 28-30 PST: sunrise 7:57 AM PST (15:57Z), sunset 4:24 PM PST (00:24Z)
        tz = snapshot_tz({"location": {"timezone": "America/Los_Angeles"}})
        base = datetime(2026, 12, 28, 22, 0, tzinfo=timezone.utc)  # 2:00 PM PST (only 3h stub before sunset)
        hourly = []
        times = []
        for i in range(36):
            dt = base + timedelta(hours=i)
            times.append(dt)
            # Monotonically cool all night past midnight, bottoming out at 8:00 AM PST (i=18, 3 min after sunrise)
            if i < 18:
                temp_c = 10.0 - 0.3 * i
            elif i == 18:
                temp_c = 3.9  # 8:00 AM PST post-sunrise trough
            elif i == 24:
                temp_c = 12.0  # 2:00 PM PST daytime high
            elif i == 25:
                temp_c = 12.0  # rounded tie picks first occurrence (i=24)
            elif i == 27:
                temp_c = 13.0  # 5:00 PM PST (36 min after sunset, within +60 min lag)
            else:
                temp_c = 7.0
            hourly.append({"time_utc": dt.isoformat().replace("+00:00", "Z"), "temperature": temp_c})

        snap = {
            "location": {"timezone": "America/Los_Angeles"},
            "forecast": {
                "open_meteo_daily": [
                    {"sunrise_utc": "2026-12-28T15:57:00Z", "sunset_utc": "2026-12-29T00:24:00Z"},
                    {"sunrise_utc": "2026-12-29T15:57:00Z", "sunset_utc": "2026-12-30T00:24:00Z"},
                ]
            },
        }
        extremes = compute_hourly_band_extremes(snap, hourly, times, tz, units="metric", min_hours=4)
        # Left 2:00-4:24 PM stub (3 points: 2, 3, 4 PM) is skipped.
        # Night band (5 PM..7 AM) catches the 8:00 AM trough (i=18, 3.9 -> 4°C) via +90 min lag.
        # Day band (8 AM..4 PM) catches the 5:00 PM peak (i=27, 13°C) via +60 min lag.
        # Right night stub (5 PM..9 AM -> i=27..35 = 9 points) gets one low.
        self.assertEqual([(e.idx, e.val, e.is_high) for e in extremes], [
            (18, 4, False),
            (27, 13, True),
            (28, 7, False),
        ])

        # Tie-break still picks the first occurrence within a band.
        hourly[27]["temperature"] = 7.0
        extremes_tie = compute_hourly_band_extremes(snap, hourly, times, tz, units="metric", min_hours=4)
        self.assertEqual(extremes_tie[1].idx, 24)
        self.assertEqual(extremes_tie[1].val, 12)
        self.assertTrue(extremes_tie[1].is_high)

        # Fallback to calendar-day bucketing when no sunrise/sunset data is present.
        no_sun = {"location": {"timezone": "America/Los_Angeles"}, "forecast": {"open_meteo_daily": []}}
        fb = compute_hourly_band_extremes(no_sun, hourly, times, tz, units="metric", min_hours=4)
        expected_fb = compute_hourly_day_extremes(hourly, tz, units="metric", min_hours=6)
        self.assertEqual(len(fb), sum(2 if e.min_idx != e.max_idx else 1 for e in expected_fb))

    def test_mode_a_and_b_share_pixel_identical_top_half(self) -> None:
        now = datetime(2026, 12, 28, 21, 30, tzinfo=timezone.utc)
        for with_alerts in (False, True):
            snap = make_fixture_snapshot(with_alerts=with_alerts)
            img_a = render_weather(snap, mode="A", now_utc=now)
            img_b = render_weather(snap, mode="B", forecast_days=6, now_utc=now)
            self.assertEqual(img_a.size, (WIDTH, HEIGHT))
            self.assertEqual(img_b.size, (WIDTH, HEIGHT))
            top_a = img_a.crop((0, 0, WIDTH, DIVIDER_Y)).tobytes()
            top_b = img_b.crop((0, 0, WIDTH, DIVIDER_Y)).tobytes()
            self.assertEqual(top_a, top_b, "Top half must match so A<->B partial refresh is exact")

    def test_render_all_modes_and_variants(self) -> None:
        now = datetime(2026, 12, 28, 21, 30, tzinfo=timezone.utc)
        for snap in (
            make_fixture_snapshot(with_alerts=False, summer=False),
            make_fixture_snapshot(with_alerts=True, summer=False),
            make_fixture_snapshot(with_alerts=False, summer=True),
        ):
            for mode in ("A", "B", "C"):
                for days in (5, 6, 7):
                    if mode != "B" and days != 6:
                        continue
                    img = render_weather(snap, mode=mode, forecast_days=days, now_utc=now)
                    self.assertEqual(img.size, (WIDTH, HEIGHT))
                    self.assertEqual(img.mode, "RGB")

        dithered = simulate_spectra6(render_weather(make_fixture_snapshot(), mode="A", now_utc=now))
        self.assertEqual(dithered.size, (WIDTH, HEIGHT))

        err_img = render_error_screen("Connection timed out", "https://example.com/weather.json")
        self.assertEqual(err_img.size, (WIDTH, HEIGHT))

    def test_fog_day_preserves_wave_lines_and_mist_bands(self) -> None:
        for size in ((122, 86), (238, 178)):
            img = load_weather_art("fog-day", size)
            w, h = size
            upper = [img.getpixel((x, y)) for y in range(int(h * 0.72)) for x in range(w)]
            black_frac = sum(1 for c in upper if c == (0, 0, 0)) / len(upper)
            cream_frac = sum(1 for c in upper if c == (246, 234, 166)) / len(upper)
            self.assertGreater(black_frac, 0.05, f"fog-day {size} upper sky lost wave lines")
            self.assertGreater(cream_frac, 0.15, f"fog-day {size} upper sky lost mist bands")

    def test_clear_and_partly_cloudy_day_skies_stay_bright_on_spectra6(self) -> None:
        s6_black, s6_white, _, _, s6_blue, _ = SPECTRA6_PREVIEW_RGB
        for size in ((122, 86), (238, 178)):
            w, h = size
            sky_box = (4, 4, int(w * 0.32), int(h * 0.35))
            for icon in ("clear-day", "partly-cloudy-day"):
                dith = simulate_spectra6(load_weather_art(icon, size)).crop(sky_box)
                pixels = list(dith.getdata())
                white_frac = sum(1 for c in pixels if c == s6_white) / len(pixels)
                blue_frac = sum(1 for c in pixels if c == s6_blue) / len(pixels)
                black_frac = sum(1 for c in pixels if c == s6_black) / len(pixels)
                self.assertGreater(white_frac, 0.30, f"{icon} {size} sky too dark on Spectra 6")
                self.assertGreater(blue_frac, 0.45, f"{icon} {size} sky lost blue tint on Spectra 6")
                self.assertEqual(black_frac, 0.0, f"{icon} {size} sky has black night pixels")

            night_dith = simulate_spectra6(load_weather_art("clear-night", size)).crop(sky_box)
            night_pixels = list(night_dith.getdata())
            night_black_frac = sum(1 for c in night_pixels if c == s6_black) / len(night_pixels)
            self.assertGreater(night_black_frac, 0.35, f"clear-night {size} sky should remain dark")


if __name__ == "__main__":
    unittest.main()
