# weather_inky

An always-on weather display for **Old Blewett Pass, WA** (`4,290 ft`), built for a Raspberry Pi and a **Pimoroni Inky Impression 7.3" Spectra 6 (`800×480`)**. It reads `weather.json` from [`weatherstation`](https://github.com/eiderman/weatherstation) and borrows its woodcut sky tiles from [`blewett_weather`](https://github.com/eiderman/blewett_weather).

## Why

Ordinary forecast apps assume a valley town. Old Blewett Pass sits on a ridge straddling two NWS zones (`WAZ522` and `WAZ048`), with its own SNOTEL snowpack, summer smoke, and dark-sky aurora windows. You shouldn't have to fish out a phone just to see whether the pass is turning white or the sky is turning green.

`weather_inky` puts that snapshot on a quiet sheet of six-color e-ink. Between polls the daemon sleeps in the kernel at 0% CPU, and when `weather.json` hasn't moved it leaves the screen alone instead of flashing for twenty seconds. Four hardware buttons trade breadth for depth. Active hazards and viewing opportunities claim a narrow `26px` stripe across the top—enough to tell you when to open [`blewett_weather`](https://eiderman.github.io/blewett_weather/) for the full NWS prose.

The quirks of six-color dithering, partial refresh, and hardware sleep live in [design.md](./design.md).

## Modes & Buttons

- **Button A (default):** Current conditions hero, six metric tiles (Wind/Gusts, Snow Depth—swapped for UV & Solar in summer when snow depth hits `0`—Precip Today, Tonight's Aurora, Air Quality, Moon Phase), and the **Next 48 Hours** temperature/feels-like curve over a shaded blue precip-chance strip and wind gusts ribbon.
- **Button B:** The same top half over a compact **3-bar 48h strip** (day/night shading with alert edges and high/low numerals, precip %, gusts) and **six days of Day/Night artwork tiles** (`122×86`, configurable 5–7 days). Switching **A ↔ B** on an unchanged snapshot repaints only the lower half.
- **Button C:** Detail view—active alert summaries, observed **SNOTEL Snowpack** (depth, SWE, deltas, water year), **3-Night dark-hours Aurora & Meteor** strip, and source health.
- **Button D:** Force-fetch the latest `weather.json` and run a full redraw.

Active alerts highlight both the `26px` top banner and the matching hours on the 48-hour charts. Your chosen mode survives reboots in `~/.local/state/weather_inky/state.json`.

## Running on Raspberry Pi

### Prerequisites
- Raspberry Pi with an Inky Impression 7.3" Spectra 6 and Pimoroni's virtualenv at `~/.virtualenvs/pimoroni/` (`inky`, `gpiod`, `gpiodevice`, `pillow`; Python 3.11+).
- User membership in `gpio`, `spi`, and `i2c` for interactive runs (`systemd` grants these via `SupplementaryGroups=gpio spi i2c`).

### 1. Clone & Configure
```bash
git clone https://github.com/eiderman/weather_inky.git ~/weather_inky
cd ~/weather_inky

mkdir -p ~/.config/weather_inky
cp config.example.toml ~/.config/weather_inky/config.toml
```

Adjust `~/.config/weather_inky/config.toml` if needed (all knobs are documented in [config.example.toml](./config.example.toml)):
- `source` takes an HTTP(S) URL or a local path:
  - Default online source: `https://raw.githubusercontent.com/eiderman/blewett_weather/main/weather.json` (uses `ETag` / `If-Modified-Since` with a local offline cache). Pasted GitHub `/blob/` URLs are rewritten to `raw.githubusercontent.com` automatically.
  - Local file alternative (when `weatherstation` lives on the same Pi): `source = "~/blewett_weather/weather.json"`.
- `poll_minutes = 15`: poll cadence; redraws only when `generated_at_utc` or stale/offline state changes.
- `forecast_days = 6`: number of days in Mode B (`5`, `6`, or `7`).
- `smart_summer_uv = true`: swaps Snow Depth to UV & Solar when snow depth is `0`.

Check the config without touching hardware:
```bash
~/.virtualenvs/pimoroni/bin/python -m weather_inky --check-config
```

### 2. Test Interactively
Flat package layout—runs straight from the repo root with zero build step:

```bash
cd ~/weather_inky

# One-shot fetch + full draw, then exit
~/.virtualenvs/pimoroni/bin/python -m weather_inky --once -v

# Foreground daemon (buttons, LED, scheduled polling; Ctrl-C to stop)
~/.virtualenvs/pimoroni/bin/python -m weather_inky -v
```

### 3. Install & Manage the Boot Service (`systemd`)
```bash
cd ~/weather_inky
./scripts/install-service.sh
```
Creates `~/.config/weather_inky/config.toml` if missing, renders `/etc/systemd/system/weather-inky.service` for the current user and checkout path, and enables + starts the service.

Day-to-day commands:
```bash
# Follow logs
journalctl -u weather-inky.service -f

# Apply code or config updates (install-service.sh won't restart a running unit)
cd ~/weather_inky && git pull
sudo systemctl restart weather-inky.service

# Status / stop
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
# Render Mode A / B / C to PNG (--dither-preview simulates Spectra 6 quantization)
python3 -m weather_inky --source ~/blewett_weather/weather.json --mode A --render-png out_a.png --dither-preview
python3 -m weather_inky --source ~/blewett_weather/weather.json --mode B --forecast-days 6 --render-png out_b.png --dither-preview
python3 -m weather_inky --source ~/blewett_weather/test_alerts.json --mode C --render-png out_c.png --dither-preview
```

## State & Cache Files

- `~/.local/state/weather_inky/state.json` — atomically saved active mode, last rendered timestamp, and HTTP `ETag` / `Last-Modified`.
- `~/.local/state/weather_inky/weather_cache.json` — last good `weather.json` for `304 Not Modified` responses and offline fallback.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

- Application code: [GNU General Public License v3.0 (GPL-3.0)](./LICENSE).
- Bundled font (`weather_inky/assets/fonts/Ubuntu[wdth,wght].ttf`): distributed unmodified under the [Ubuntu Font Licence 1.0](./weather_inky/assets/fonts/UBUNTU_FONT_LICENSE.txt) (Copyright Canonical Ltd) as a separate aggregate asset.
