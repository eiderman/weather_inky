# weather_inky

Low-power **Pimoroni Inky Impression 7.3" Spectra 6 (`800×480`)** weather display for **Old Blewett Pass, WA** (`4,290 ft`), driven by `weather.json` snapshots produced by [`weatherstation`](https://github.com/eiderman/weatherstation) and reusing the woodblock-engraving weather artwork from [`blewett_weather`](https://github.com/eiderman/blewett_weather).

## Why

Checking mountain weather shouldn't require unlocking a phone, and generic forecast apps miss elevation-adjusted snowpack, the `WAZ522`/`WAZ048` NWS border seam, wildfire smoke, and dark-hours aurora/meteor viewing windows. `weather_inky` turns a Raspberry Pi + 7.3" 6-color e-ink panel into an always-on, zero-glare glanceable weather instrument that:
- Draws ~0% CPU while sleeping between checks and skips the ~20s e-ink flash whenever `weather.json` hasn't changed.
- Uses hardware buttons to switch between compact 48-hour, multi-day, and SNOTEL/aurora detail views suited to e-ink resolution and refresh times.
- Surfaces active hazards and viewing opportunities as a narrow top banner meant to flag when to open the full [`blewett_weather`](https://eiderman.github.io/blewett_weather/) dashboard.

For non-obvious Spectra 6 rendering, icon-grading, partial-refresh, and daemon architecture notes, see [design.md](./design.md).

## Modes & Buttons

- **Button A (default):** Current Conditions hero + 6 metric tiles (Wind/Gusts, Snow Depth—or UV & Solar in summer when snow depth is 0—Precip Today, Tonight's Aurora, Air Quality, Moon Phase) + **Next 48 Hours** temperature/feels-like graph with a collapsed shades-of-blue precip-chance strip and wind gusts ribbon.
- **Button B:** Same top half + compact **3-bar 48h timeline** (day/night yellow-grey shading with alert overlay and high/low numerals + precip % bar + gusts bar) + **multi-day visual Day/Night artwork strip** (default 6 days at `122×86`, configurable 5–7 days). Switching A↔B on the same snapshot uses a fast lower-half partial refresh.
- **Button C:** Detail view — active alert summaries, observed **SNOTEL Snowpack** (depth, SWE, deltas, water year), **3-Night dark-hours Aurora & Meteor** strip, and source health status.
- **Button D:** Force-fetch latest `weather.json` and perform a full-screen redraw.

Active NWS and synthetic alerts render as a narrow `26px` banner right across the top edge on every mode (and highlight active windows on the 48h charts) so you can tell at a glance when to check the web dashboard. The active mode persists across reboots in `~/.local/state/weather_inky/state.json`.

## Running on Raspberry Pi

### Prerequisites
- Raspberry Pi with an Inky Impression 7.3" Spectra 6 display and Pimoroni's virtualenv at `~/.virtualenvs/pimoroni/` (provides `inky`, `gpiod`, `gpiodevice`, `pillow`; Python 3.11+).
- User membership in the `gpio`, `spi`, and `i2c` groups for interactive runs (`systemd` grants these via `SupplementaryGroups=gpio spi i2c`).

### 1. Clone & Configure
```bash
git clone https://github.com/eiderman/weather_inky.git ~/weather_inky
cd ~/weather_inky

mkdir -p ~/.config/weather_inky
cp config.example.toml ~/.config/weather_inky/config.toml
```

Edit `~/.config/weather_inky/config.toml` if needed (all options are documented in [config.example.toml](./config.example.toml)):
- `source` accepts either an HTTP(S) URL or a local file path:
  - Default online source: `https://raw.githubusercontent.com/eiderman/blewett_weather/main/weather.json` (uses `ETag` / `If-Modified-Since` caching with a local fallback file). GitHub `/blob/` URLs are automatically rewritten to `raw.githubusercontent.com`.
  - Local file alternative (if `weatherstation` runs on the same Pi): `source = "~/blewett_weather/weather.json"`.
- `poll_minutes = 15`: checks for a new snapshot every 15 minutes and skips redrawing the e-ink panel when `generated_at_utc` hasn't changed.
- `forecast_days = 6`: number of days in Mode B (`5`, `6`, or `7`).
- `smart_summer_uv = true`: swaps Snow Depth → UV & Solar when snow depth is `0`.

Validate your config without touching hardware:
```bash
~/.virtualenvs/pimoroni/bin/python -m weather_inky --check-config
```

### 2. Test Interactively
The package uses a flat layout and runs directly from the repo root with zero build/install steps:

```bash
cd ~/weather_inky

# One-shot fetch + full screen draw, then exit
~/.virtualenvs/pimoroni/bin/python -m weather_inky --once -v

# Run the daemon in the foreground (buttons + LED + scheduled polling; Ctrl-C to exit)
~/.virtualenvs/pimoroni/bin/python -m weather_inky -v
```

### 3. Install & Manage the Boot Service (`systemd`)
```bash
cd ~/weather_inky
./scripts/install-service.sh
```
This creates `~/.config/weather_inky/config.toml` if missing, renders `/etc/systemd/system/weather-inky.service` for the current user and repo path, and enables + starts the service.

Common service commands:
```bash
# Follow live logs
journalctl -u weather-inky.service -f

# Apply code updates or config changes (install-service.sh does not restart a running service)
cd ~/weather_inky && git pull
sudo systemctl restart weather-inky.service

# Stop / check status
sudo systemctl status weather-inky.service
sudo systemctl stop weather-inky.service
```

## CLI Options

```text
python -m weather_inky [options]
  --config PATH          TOML config file (default: ~/.config/weather_inky/config.toml if present)
  --source URL_OR_PATH   Override weather.json URL or local file path
  --mode {A,B,C}         Override display mode
  --units {imperial,metric}
  --forecast-days {5,6,7}
  --once                 Fetch once, update the Inky display, and exit
  --force                Force a display redraw even if the snapshot timestamp is unchanged
  --render-png PATH      Render to a PNG file without touching Inky hardware
  --dither-preview       With --render-png, simulate 6-color Spectra 6 Floyd-Steinberg dithering
  --check-config         Validate configuration and print resolved settings
  -v, --verbose          Enable debug logging
```

## Local Preview (No Inky Hardware Required)

```bash
# Render Mode A / B / C to PNG (add --dither-preview to simulate Spectra 6 6-color dithering)
python3 -m weather_inky --source ~/blewett_weather/weather.json --mode A --render-png out_a.png --dither-preview
python3 -m weather_inky --source ~/blewett_weather/weather.json --mode B --forecast-days 6 --render-png out_b.png --dither-preview
python3 -m weather_inky --source ~/blewett_weather/test_alerts.json --mode C --render-png out_c.png --dither-preview
```

## State & Cache Files

- `~/.local/state/weather_inky/state.json` — atomically persisted active mode, last rendered timestamp, and HTTP `ETag`/`Last-Modified`.
- `~/.local/state/weather_inky/weather_cache.json` — last valid `weather.json` used for `304 Not Modified` responses and offline fallback.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

- Application code: [GNU General Public License v3.0 (GPL-3.0)](./LICENSE).
- Bundled font (`weather_inky/assets/fonts/Ubuntu[wdth,wght].ttf`): distributed unmodified under the [Ubuntu Font Licence 1.0](./weather_inky/assets/fonts/UBUNTU_FONT_LICENSE.txt) (Copyright Canonical Ltd) as a separate aggregate asset.
