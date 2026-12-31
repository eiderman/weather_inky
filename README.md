# weather_inky

An always-on, multi-source weather display for a Raspberry Pi and a **Pimoroni Inky Impression 7.3" Spectra 6 (`800×480`)**. It reads `weather.json` snapshots produced by [`weather-feed`](https://github.com/eiderman/weather-feed) and reuses woodcut sky tiles from [`blewett_weather`](https://github.com/eiderman/blewett_weather).

## Why

Ordinary forecast apps assume a valley town. [`weather-feed`](https://github.com/eiderman/weather-feed) merges elevation-adjusted forecasts, NWS alerts and border zones, optional SNOTEL snowpack, wildfire smoke/AQI, and dark-sky aurora and meteor windows into one static `weather.json`—working anywhere Open-Meteo reaches, and earning its keep in mountain and rural locations where those extra signals matter.

`weather_inky` puts that snapshot on a quiet sheet of six-color e-ink. Between polls the daemon sleeps in the kernel at 0% CPU, and when `weather.json` hasn't moved it leaves the screen alone instead of flashing for twenty seconds. Four hardware buttons trade breadth for depth. Active hazards and viewing opportunities claim a narrow `26px` stripe across the top—enough to tell you at a glance when to check a full forecast or companion web dashboard for detailed NWS prose.

The quirks of six-color dithering, partial refresh, and hardware sleep live in [design.md](./design.md).

## Renderings

*Mode A — 48-hour meteogram (top: raw canvas, bottom: simulated Spectra 6 dithering):*

![Mode A simulated Spectra 6 dithered preview](docs/mode_a_dithered.png)

*Mode B — Compact 48-hour strip and 6-day Day/Night tiles with active hazard & aurora promotion:*

![Mode B 6-day forecast with alerts and aurora](docs/mode_b_alerts.png)

*Mode C — Alert details, SNOTEL snowpack, and dark-hours aurora/meteor nights:*

![Mode C detail view](docs/mode_c.png)

## Modes & Buttons

- **Button A (default):** Current conditions hero, six metric tiles (Wind/Gusts, Snow Depth—swapped for UV & Solar in summer when snow depth hits `0`—Precip Today, Tonight's Aurora, Air Quality, Moon Phase), and the **Next 48 Hours** temperature/feels-like curve over a shaded blue precip-chance strip and wind gusts ribbon.
- **Button B:** The same top half over a compact **3-bar 48h strip** (day/night shading with alert edges and high/low numerals, precip %, gusts) and **six days of Day/Night artwork tiles** (`122×86`, configurable 5–7 days). Switching **A ↔ B** on an unchanged snapshot repaints only the lower half.
- **Button C:** Detail view—active alert summaries, observed **SNOTEL Snowpack** (depth, SWE, deltas, water year), **3-Night dark-hours Aurora & Meteor** strip, and source health.
- **Button D:** Short press toggles between **imperial** and **metric** units (persisted across reboots) and triggers a fresh fetch and full redraw. Holding for **3 seconds** launches [`balena-os/wifi-connect`](https://github.com/balena-os/wifi-connect) (if installed) and displays temporary AP credentials on screen.

Active alerts highlight both the `26px` top banner and the matching hours on the 48-hour charts. Your chosen mode and units survive reboots in `~/.local/state/weather_inky/state.json`.

## Running on Raspberry Pi

For a fresh Raspberry Pi OS Lite install (including `git`/`curl`, `raspi-config`, `dtoverlay=spi0-0cs`, unattended upgrades, and Pimoroni's installer), see the [Raspberry Pi Setup Guide](docs/raspberry_pi_setup.md).

### Prerequisites
- Raspberry Pi with an Inky Impression 7.3" Spectra 6 and Pimoroni's virtualenv at `~/.virtualenvs/pimoroni/` (`inky`, `gpiod`, `gpiodevice`, `pillow`; Python 3.11+).
- User membership in `gpio`, `spi`, and `i2c` for interactive runs (`systemd` grants these via `SupplementaryGroups=gpio spi i2c`).

### 1. Set Up the Local Producer (`weather-feed`, Default)

The simplest and default architecture runs **`weather-feed` and `weather_inky` side by side on the same Pi** using local files—no Git repo, SSH deploy keys, or external hosting required. `weather-feed` writes snapshots atomically (`tempfile` + `fsync` + `os.replace`), so `weather_inky` never reads a half-written file.

```bash
git clone https://github.com/eiderman/weather-feed.git ~/weather-feed
cd ~/weather-feed

# Single site -> ~/weather-feed-data/weather.json
./deploy/install.sh \
  --local-only \
  --config sites/seattle.json \
  --user-agent "(my-inky-pi, you@example.com)"
```

Replace `sites/seattle.json` with your own site config (see [`weather-feed`'s Raspberry Pi guide](https://github.com/eiderman/weather-feed/blob/main/deploy/RASPBERRY_PI.md) for custom sites, SNOTEL backfills, and `--cadence 15min`).

For a **multi-site** local install, pass `--config-dir` to `weather-feed` (`--local-only --config-dir ~/weather-feed-data/sites`), which writes `~/weather-feed-data/weather/<slug>.json` for each site, then point `weather_inky`'s `source` at whichever `<slug>.json` you want displayed.

### 2. Clone & Configure `weather_inky`
```bash
git clone https://github.com/eiderman/weather_inky.git ~/weather_inky
cd ~/weather_inky

mkdir -p ~/.config/weather_inky
cp config.example.toml ~/.config/weather_inky/config.toml
```

Adjust `~/.config/weather_inky/config.toml` if needed (all knobs are documented in [config.example.toml](./config.example.toml)):
- `source` takes a local file path (default) or an HTTP(S) URL:
  - **Default local file:** `source = "~/weather-feed-data/weather.json"` (matches `weather-feed/deploy/install.sh --local-only`). For multi-site local installs, use `~/weather-feed-data/weather/<site-slug>.json`.
  - **Remote HTTPS alternative:** If `weather-feed` publishes to GitHub Pages or another host, set `source = "https://<you>.github.io/<repo>/weather.json"`. Uses `ETag` / `If-Modified-Since` with a local offline cache, and automatically rewrites pasted GitHub `/blob/` URLs to `raw.githubusercontent.com`.
- `poll_minutes = 15`: poll cadence; redraws only when `generated_at_utc` or stale/offline state changes.
- `forecast_days = 6`: number of days in Mode B (`5`, `6`, or `7`).
- `smart_summer_uv = true`: swaps Snow Depth to UV & Solar when snow depth is `0`.
- `strings_file`: optional path to a TOML file overriding UI text (defaults to [weather_inky/assets/i18n/en.toml](./weather_inky/assets/i18n/en.toml); missing keys fall back to English).

Check the config without touching hardware:
```bash
~/.virtualenvs/pimoroni/bin/python -m weather_inky --check-config
```

### 3. Test Interactively
Flat package layout—runs straight from the repo root with zero build step:

```bash
cd ~/weather_inky

# One-shot read + full draw, then exit
~/.virtualenvs/pimoroni/bin/python -m weather_inky --once -v

# Foreground daemon (buttons, LED, scheduled polling; Ctrl-C to stop)
~/.virtualenvs/pimoroni/bin/python -m weather_inky -v
```

### 4. Install & Manage the Boot Service (`systemd`)
```bash
cd ~/weather_inky
./scripts/install-service.sh
```
Creates `~/.config/weather_inky/config.toml` if missing, renders `/etc/systemd/system/weather-inky.service` for the current user and checkout path, and enables + starts the service. In an interactive shell it also prompts whether to install `balena-os/wifi-connect` (Button D 3-second hold Wi-Fi setup), whether to enable daily automatic `git pull` + restart updates (`weather-inky-auto-update.timer`), and whether to install the web configuration UI (`http://<hostname>.local/` via `nginx`). Non-interactive installs skip all three unless `--with-wifi-connect`, `--with-auto-update`, or `--with-web-ui` is passed.

### 5. Web Configuration UI (Optional)

Run `./scripts/install-web-ui.sh` (or pass `--with-web-ui` to `install-service.sh`) to install a lightweight, LAN-only configuration UI (`weather-inky-web.service` on `127.0.0.1:8081`) behind a shared `nginx` portal on port 80 (`http://weather.local/`):
- Edits `~/.config/weather_inky/config.toml` atomically, validates via `load_config()`, and restarts `weather-inky.service`.
- Shows display/snapshot status and a live PNG preview (Modes A/B/C with optional Spectra 6 dither simulation).
- Uses drop-ins under `/etc/nginx/weather-portal.d/*.conf` + `/usr/local/sbin/update-weather-portal-index` so a separate service like `weather-feed` can register its own path (e.g. `/feed/`). With one app registered, `/` redirects straight to `/inky/`; with two or more, `/` becomes a landing page linking all of them.
- When `wifi-connect` is installed via `./scripts/install-wifi-connect.sh`, it runs through `/usr/local/sbin/wifi-connect-wrapper`, which pauses `nginx` while port 80 is needed for the captive portal and restarts it on exit.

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
  --source URL_OR_PATH   Override weather.json local file path or URL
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
python3 -m weather_inky --source ~/weather-feed-data/weather.json --mode A --render-png out_a.png --dither-preview
python3 -m weather_inky --source ~/weather-feed-data/weather.json --mode B --forecast-days 6 --render-png out_b.png --dither-preview
python3 -m weather_inky --source ~/weather-feed-data/weather.json --mode C --render-png out_c.png --dither-preview
```

## State & Cache Files

- `~/.local/state/weather_inky/state.json` — atomically saved active mode, last rendered timestamp, and HTTP `ETag` / `Last-Modified`.
- `~/.local/state/weather_inky/weather_cache.json` — last good `weather.json` for `304 Not Modified` responses and offline/read-error fallback.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

- Application code: [GNU General Public License v3.0 (GPL-3.0)](./LICENSE).
- Bundled font (`weather_inky/assets/fonts/Ubuntu[wdth,wght].ttf`): distributed unmodified under the [Ubuntu Font Licence 1.0](./weather_inky/assets/fonts/UBUNTU_FONT_LICENSE.txt) (Copyright Canonical Ltd) as a separate aggregate asset.
