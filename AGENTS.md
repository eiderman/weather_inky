# AGENTS.md

Low-power **Pimoroni Inky Impression 7.3" Spectra 6 (`800×480`)** multi-source weather display daemon, consuming `weather.json` from `eiderman/weatherstation` (default: local file `~/weatherstation-data/weather.json`) and reusing woodcut artwork from `eiderman/blewett_weather`.

Read [design.md](./design.md) before changing layout, Spectra 6 rendering, icon grading, or hardware event-loop behavior.

## Repository Layout

Flat Python package (runs directly with `python -m weather_inky` under `~/.virtualenvs/pimoroni/`, zero build step):
- `weather_inky/config.py` — TOML config loader, validation, and GitHub `/blob/` → `raw.githubusercontent.com` URL normalization.
- `weather_inky/state.py` — Atomic `fsync` + `os.replace` JSON state persistence (`mode`, `last_generated_at_utc`, `etag`).
- `weather_inky/fetcher.py` — Local file and HTTP(S) `ETag`/`If-Modified-Since` fetcher with cached offline fallback.
- `weather_inky/snapshot.py` — Pure metric → Imperial/Metric formatting, WMO mapping, alert prioritization, day/night bands, and aurora/meteor night promotion (mirrors `blewett_weather/app.js`).
- `weather_inky/palette.py` — Spectra 6 colors, bundled Ubuntu font loader, `CrispDraw` (alpha-thresholded halo-free text), and `simulate_spectra6()` dither previewer.
- `weather_inky/icons.py` — Weather artwork loader/grader (bright daylight cream + black woodcut + blue precip vs. midnight-navy night) and solid-polygon Pillow vector glyphs.
- `weather_inky/render_top.py`, `render_mode_a.py`, `render_mode_b.py`, `render_mode_c.py`, `renderer.py` — Screen renderers (`y=0..212` is pixel-identical between Mode A and B for safe lower-half partial refresh).
- `weather_inky/display.py`, `buttons.py`, `app.py`, `cli.py` — Inky E673 wrapper (`finally: reset_region()`), `libgpiod` buttons + GPIO 13 LED, zero-polling `selectors` loop, CLI.
- `weather_inky/assets/icons/` — Copied `480×360` engraving `.jpg` assets from `blewett_weather`.
- `weather_inky/assets/fonts/` — Unmodified `Ubuntu[wdth,wght].ttf` + `UBUNTU_FONT_LICENSE.txt` (UFL 1.0 aggregate).
- `tests/` — Hardware-independent `unittest` suite (`FakeDisplay`, `FakeButtons`).
- `systemd/weather-inky.service`, `scripts/install-service.sh` — System `systemd` unit and installer.

## Common Commands

```bash
# Run unit tests (no hardware required)
python3 -m unittest discover -s tests -v

# Validate config
python3 -m weather_inky --config config.example.toml --check-config

# Offline PNG + Spectra 6 dithered visual QA
python3 -m weather_inky --source ~/weatherstation-data/weather.json --mode A --render-png /tmp/a.png --dither-preview
python3 -m weather_inky --source ~/weatherstation-data/weather.json --mode B --render-png /tmp/b.png --dither-preview
python3 -m weather_inky --source ~/weatherstation-data/weather.json --mode C --render-png /tmp/c.png --dither-preview

# On Raspberry Pi (Pimoroni venv)
~/.virtualenvs/pimoroni/bin/python -m weather_inky --once -v
~/.virtualenvs/pimoroni/bin/python -m weather_inky -v
./scripts/install-service.sh
sudo systemctl restart weather-inky.service
```

## Constraints to Preserve
- Keep `y=0..212` pixel-identical between Mode A and Mode B (tested in `tests/test_renderer.py`) so A↔B partial refresh stays exact.
- Always render UI text through `crisp_draw()` (never raw anti-aliased `ImageDraw.Draw` on small text) and keep vector icons as filled polygons rather than thin diagonal lines.
- Always wrap `set_region()` in `try ... finally: reset_region()` and call `drain_events()` after every blocking `show()`.
- Keep `weather_inky/assets/fonts/Ubuntu[wdth,wght].ttf` unmodified with its UFL 1.0 license file.
