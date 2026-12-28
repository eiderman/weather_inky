# Design Decisions (`weather_inky`)

Non-obvious architectural, hardware, and Spectra 6 visual decisions not immediately evident from reading individual modules.

## 1. Why This Exists
[`weatherstation`](https://github.com/eiderman/weatherstation) aggregates mountain-specific weather for **Old Blewett Pass, WA** (`4,290 ft`, straddling NWS zones `WAZ522` and `WAZ048`, plus nearby SNOTEL `352:WA:SNTL`, wildfire smoke, and dark-hours aurora/meteor forecasts) into a static `weather.json`. [`blewett_weather`](https://github.com/eiderman/blewett_weather) renders the full interactive web dashboard.

`weather_inky` is the **always-on, zero-glare physical wall/desk companion** on a Raspberry Pi + Pimoroni Inky Impression 7.3" Spectra 6 (`800×480`). Because Spectra 6 refreshes take ~15–30 seconds and resolution is limited, the UI is deliberately split into button-selected modes rather than trying to cram the whole web page onto one screen:
- **Mode A (default):** Current conditions + 6 key tiles + Next 48 Hours temperature/feels graph with precip collapsed into a blue probability strip.
- **Mode B:** Same top half + compact 3-bar 48h timeline (replacing the tall graph with a day/night bar carrying alert overlays and high/low numerals) + 6-day Day/Night visual artwork tiles (descriptions dropped to fit).
- **Mode C:** Detail view (active alert summaries, observed SNOTEL snowpack, 3-night dark-hours aurora/meteors, and source health).
- **Mode D:** Developer/manual force-fetch and full redraw.

Active alerts always render as a **narrow 26px top banner** across all modes—sized intentionally as a flag to open `blewett_weather` for full NWS prose rather than burning screen space on walls of text.

## 2. Pixel-Identical Top Half for Safe A ↔ B Partial Refresh
The top bar (`y=0..26`) contains **zero mode-specific indicators**, and the hero + 6-tile grid (`y=30..212`) is shared verbatim between Mode A and Mode B. Because `y=0..212` is 100% pixel-identical between the two modes (verified by unit test), switching A ↔ B on the same snapshot refreshes only the lower half (`(0, 212, 800, 268)`, full-width 800px so it aligns cleanly to Spectra 6's 4-pixel column boundaries) without flashing the hero artwork. `InkyDisplay.show_region()` always calls `reset_region()` inside a `finally` block so a failed or interrupted partial refresh can never clip subsequent full-screen redraws.

## 3. Spectra 6 Typography: Alpha-Thresholded Ubuntu (Not Default AA or `fontmode="1"`)
Pimoroni's `set_image()` applies Floyd-Steinberg dithering across the whole RGB frame against 6 native pigments (`BLACK, WHITE, YELLOW, RED, BLUE, GREEN`). Two naive text strategies both fail at 12–14px on 128 DPI Spectra 6:
- **Standard anti-aliased TrueType (`fontmode="L"`):** Leaves gray edge pixels around thin strokes that Floyd-Steinberg turns into rainbow speckles and broken stems.
- **Raw 1-bit monochrome (`fontmode="1"`):** Eliminates speckles, but FreeType's monochrome grid-fitter makes curved sans glyphs look jagged and stiff.

`CrispDraw` in [palette.py](weather_inky/palette.py) renders bundled **Ubuntu** (`Medium` / `Bold`) via FreeType's smooth anti-aliased rasterizer onto a tight bounding-box alpha mask and thresholds coverage (`alpha >= 130`) before pasting pure solid ink. That preserves friendly rounded humanist curves and balanced kerning with zero dither halo.

## 4. Daytime vs. Nighttime Icon Grading on 6-Color E-Ink
The engraving icons copied from `blewett_weather` use neutral silver-gray skies for daytime overcast/snow/rain/mix/fog and deep midnight-navy for night. Spectra 6 has **no native gray pigment**:
- Neutral mid-gray skies dither into muddy salt-and-pepper noise, and downscaling `480×360` → `122×86` blurs fine woodcut lines into mid-gray.
- Making daytime snow skies solid blue makes Day and Night tiles look too similar indoors.

`_grade_day_overcast()` in [icons.py](weather_inky/icons.py) therefore applies post-resize unsharp masking to recover woodcut linework, snaps cloud outlines to pure **black**, shifts daytime overcast skies to **bright warm daylight cream/white** (matching the 48h daytime bands), and renders daytime falling snowflakes/rain streaks in solid royal **blue** (gold lightning on `storm-day`). Night tiles retain deep midnight-navy skies with pure **white** precip (plus subtle shadow lift so blues don't collapse to flat black). The result separates Day from Night instantly across a room.

## 5. Solid-Polygon Vector Glyphs (Zero SVG Native Deps)
Alert badges, compass wind arrows, snowflakes, moon phases, and sunrise/sunset markers are drawn directly with Pillow rather than rasterizing SVGs (avoiding `cairosvg`/`librsvg` native dependencies on Raspberry Pi Zero 2 W). Thin diagonal `draw.line()` strokes drop pixels at certain angles under Spectra 6 quantization, so `draw_wind_arrow()` and `draw_snowflake()` in [icons.py](weather_inky/icons.py) render as solid filled polygons that stay unbroken at every angle.

## 6. Tile Selection & Summer UV Swap
`800×480` cleanly fits a `3×2` grid of 6 tiles (`175×86` px each) beside the `238×178` (exact 4:3) hero card. Dropping **Yesterday L/H** and **UV & Solar** preserves Wind/Gusts, Snow Depth, Precip Today, Tonight's Aurora, Air Quality, and Moon Phase without cramping. Because high-elevation UV matters on snow-free summer days, `smart_summer_uv = true` automatically swaps the Snow Depth slot to **UV & Solar** whenever `snow_depth == 0`. Source/fallback diagnostics stay off the Mode A/B header (shown only on Mode C's footer) so normally-offline optional sensors (like CWOP) don't create permanent warning noise.

## 7. Online-First Fetching, ETag Gating & Skip-Redraw Logic
`source` accepts either an HTTPS URL or a local file path. Fetching `raw.githubusercontent.com` (or GitHub Pages) over HTTPS avoids SSH keys, git merge conflicts, and SD-card object churn on the display Pi. Because users naturally copy browser URLs, `normalize_source()` automatically rewrites `github.com/<owner>/<repo>/blob/...` HTML URLs to `raw.githubusercontent.com/...`.

Every `poll_minutes` (default 15), the fetcher sends `If-None-Match` / `If-Modified-Since` (getting a cheap `304 Not Modified` when unchanged) and caches the last valid JSON atomically for offline fallback. `WeatherInkyApp.refresh()` skips the ~20-second e-ink flash unless `meta.generated_at_utc`, active mode, stale state (`>75m`), or offline status actually changed.

## 8. Zero-Polling Daemon, Reboot Persistence & Hardware Safety
Following the patterns from `sageframe` and `working_with_inky.md`:
- **0% idle CPU:** `selectors.DefaultSelector` sleeps directly on `libgpiod`'s `request.fd` + a non-blocking shutdown self-pipe (`SIGTERM`/`SIGINT`) with timeout until the next poll tick.
- **Queued press draining:** `inky.show()` blocks for ~15–30 seconds while GPIO edge events buffer in the kernel. `buttons.drain_events()` runs in a `finally` block after every `show()` so impatient presses don't cascade refreshes; GPIO 13 LED lights during refreshes and blinks once if pressing the already-active mode.
- **Reboot-safe mode & state:** `state.json` is written atomically (`mkstemp` + `flush` + `fsync` + `os.replace`) and preserves the user's selected mode (`A`/`B`/`C`) across reboots—even if a boot happens while offline and shows the fallback error screen.
- **Flat package & system `systemd` unit:** Runs directly from the repo root under `~/.virtualenvs/pimoroni/bin/python -m weather_inky` with zero build step and installs as a system unit (`SupplementaryGroups=gpio spi i2c`, `After=network-online.target time-sync.target`) so boot startup works without `loginctl` user lingering.
- **Font licensing:** `weather_inky/assets/fonts/Ubuntu[wdth,wght].ttf` is bundled unmodified under the Ubuntu Font Licence 1.0 as an aggregate asset separate from the GPL-3.0 Python source.
