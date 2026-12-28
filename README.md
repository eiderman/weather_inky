# weather_inky

Low-power **Pimoroni Inky Impression 7.3" Spectra 6 (`800×480`)** weather display for Old Blewett Pass, driven by `weather.json` snapshots produced by [`weatherstation`](https://github.com/eiderman/weatherstation) and reusing the woodblock-engraving weather artwork from [`blewett_weather`](https://github.com/eiderman/blewett_weather).

## Modes & Buttons

- **Button A (default):** Current Conditions hero + 6 metric tiles (Wind/Gusts, Snow Depth—or UV & Solar in summer when snow depth is 0—Precip Today, Tonight's Aurora, Air Quality, Moon Phase) + **Next 48 Hours** temperature/feels-like graph with a collapsed shades-of-blue precip-chance strip and wind gusts ribbon.
- **Button B:** Same top half + compact **3-bar 48h timeline** (day/night yellow-grey shading with alert overlay and high/low numerals + precip % bar + gusts bar) + **multi-day visual Day/Night artwork strip** (default 6 days at `122×86`, configurable 5–7 days). Switching A↔B on the same snapshot uses a fast lower-half partial refresh.
- **Button C:** Detail view — active alert summaries, observed **SNOTEL Snowpack** (depth, SWE, deltas, water year), **3-Night dark-hours Aurora & Meteor** strip, and source health status.
- **Button D:** Force-fetch latest `weather.json` and perform a full-screen redraw.

Active NWS and synthetic alerts render as a narrow `26px` banner right across the top edge on every mode (and highlight active windows on the 48h charts) so you can tell at a glance when to check the web dashboard.

## Configuration

Copy `config.example.toml` to `~/.config/weather_inky/config.toml`.

`source` accepts either an HTTP(S) URL or a local file path:
- Default online source: `https://raw.githubusercontent.com/eiderman/blewett_weather/main/weather.json` (uses `ETag` / `If-Modified-Since` caching with a local fallback file). GitHub `/blob/` URLs are automatically rewritten to `raw.githubusercontent.com`.
- Local file alternative: `source = "~/blewett_weather/weather.json"`.

## Local Preview (No Inky Hardware Required)

```bash
# Validate config
python3 -m weather_inky --config config.example.toml --check-config

# Render Mode A / B / C to PNG (add --dither-preview to simulate Spectra 6 6-color dithering)
python3 -m weather_inky --source ~/blewett_weather/weather.json --mode A --render-png out_a.png --dither-preview
python3 -m weather_inky --source ~/blewett_weather/weather.json --mode B --forecast-days 6 --render-png out_b.png --dither-preview
python3 -m weather_inky --source ~/blewett_weather/test_alerts.json --mode C --render-png out_c.png --dither-preview
```

## Running on Raspberry Pi

Runs directly from the repo root under Pimoroni's existing virtualenv (`~/.virtualenvs/pimoroni/`) with zero extra build steps:

```bash
# One-shot display update
~/.virtualenvs/pimoroni/bin/python -m weather_inky --once

# Install & enable systemd service
./scripts/install-service.sh
journalctl -u weather-inky.service -f
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

[GNU General Public License v3.0 (GPL-3.0)](./LICENSE).
