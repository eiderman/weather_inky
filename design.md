# Design Decisions (`weather_inky`)

Why `weather_inky` is shaped the way it is—mostly lessons taught the hard way by a slow, six-color piece of glass.

## 1. Why This Exists
[`weather-feed`](https://github.com/eiderman/weather-feed) gathers multi-source telemetry—elevation-adjusted forecasts, NWS zones and alerts, optional local CWOP and SNOTEL snowpack, wildfire smoke, aurora, and meteor showers—into one static `weather.json`. A static web frontend (such as [`blewett_weather`](https://github.com/eiderman/blewett_weather)) can turn that snapshot into a full web page.

`weather_inky` is the quiet wall fixture, built for mountain, rural, or any multi-source `weather-feed` site. A Spectra 6 panel takes 15 to 30 seconds to repaint and gives you `800×480` pixels to work with, so cramming the whole dashboard onto one frame would turn it into illegible confetti. Four buttons divide the job:
- **Mode A (default):** Current conditions, six metric tiles, and the next 48 hours—temperature and feels-like on the curve, precipitation collapsed into a shaded blue ribbon, wind gusts underneath.
- **Mode B:** The same top half over a three-bar 48-hour strip (day/night shading, alert edges, and high/low numerals where the graph used to sit) plus six days of Day/Night artwork tiles with the prose stripped away.
- **Mode C:** Detail view—active alert summaries, observed SNOTEL snowpack, three dark-hours nights of aurora and meteors, and source health.
- **Mode D:** Toggle between imperial and metric units, forcing a fresh fetch and full redraw.

Alerts always claim a `26px` bar along the top edge. That banner is there to flag hazards at a glance; nobody wants to read an NWS novel on e-ink.

## 2. Pixel-Identical Top Half for Partial Refresh
The top `212` rows (`y=0..212`) are identical down to the last pixel in Mode A and Mode B, enforced by unit test. Keeping mode badges out of the top bar is what buys this: pressing **A** or **B** against an unchanged snapshot repaints only `(0, 212, 800, 268)`, a full-width strip that lands cleanly on Spectra 6's 4-pixel column alignment and leaves the hero artwork untouched.

Because the E673 driver remembers its partial window across `show()` calls, `InkyDisplay.show_region()` resets the region inside a `finally` block. Even a mid-refresh SPI hiccup leaves the next full redraw unclipped.

## 3. Typography on Six Pigments
Pimoroni's `set_image()` runs Floyd-Steinberg dithering across the entire RGB canvas against six native pigments (`BLACK`, `WHITE`, `YELLOW`, `RED`, `BLUE`, `GREEN`). Small text suffers under both obvious approaches at 128 DPI:
- Standard anti-aliasing (`fontmode="L"`) wraps thin stems in gray fringe that dithering scatters into rainbow dust.
- Raw 1-bit monochrome (`fontmode="1"`) stops the speckle, at the cost of stiff, lumpy curves from FreeType's monochrome grid-fitter.

`CrispDraw` in [palette.py](weather_inky/palette.py) takes a middle road. It renders bundled **Ubuntu** (`Medium` and `Bold`) smoothly onto a tight alpha mask, thresholds coverage at `alpha >= 130`, and stamps pure solid ink onto the canvas. You keep Ubuntu's warm curves and clean kerning without feeding a single gray edge pixel to the ditherer.

## 4. Telling Day from Night Without Gray
The bundled woodcut sky tiles (originally from `blewett_weather`) use silver-gray skies for daytime overcast and precipitation, and deep midnight-navy for night. Spectra 6 has no gray ink. Left alone, neutral gray skies break into muddy salt-and-pepper noise, while shrinking `480×360` tiles down to `122×86` blurs fine engraving lines right out of existence.

Simply tinting daytime snow skies blue runs into a second snag: indoors on reflective glass, blue daytime snow looks too much like navy nighttime snow.

`_grade_day_overcast()` in [icons.py](weather_inky/icons.py) splits them cleanly. After downscaling it sharpens the engraving lines back to pure black, warms daytime overcast skies into bright cream-white (matching the 48-hour daytime bands), and drops daytime snow and rain in solid royal blue—gold for lightning on `storm-day`. Night tiles keep their midnight-navy sky and white precipitation, lifted slightly in the shadows so the blues hold their depth. From across the room, the top row reads bright day and the bottom row reads dark night.

## 5. Solid-Polygon Glyphs
Wind arrows, snowflakes, moon phases, sun markers, and alert badges are drawn directly in Pillow so a Raspberry Pi Zero 2 W never has to wrestle with `cairosvg` or `librsvg`. Thin diagonal lines vanish piecemeal under quantization at awkward angles; `draw_wind_arrow()` and `draw_snowflake()` in [icons.py](weather_inky/icons.py) build filled polygons instead, holding their shape all the way around the compass.

## 6. Six Tiles and the Summer Swap
Beside a `238×178` (4:3) hero card, six `175×86` tiles in a `3×2` grid leave everything legible without squeezing. Dropping **Yesterday L/H** and **UV & Solar** keeps Wind/Gusts, Snow Depth, Precip Today, Tonight's Aurora, Air Quality, and Moon Phase intact. Once the snowpack melts to `0`, `smart_summer_uv = true` quietly trades Snow Depth for **UV & Solar**—right when high-elevation sun starts mattering again.

Sensor health and fallback warnings stay tucked in Mode C's footer. Optional hardware like CWOP goes offline for months at a time; flagging it in the Mode A/B header would only train you to ignore the header.

## 7. Local Files by Default, HTTP Without the Flash
`source` takes a local file path (default: `~/weather-feed-data/weather.json`) or an HTTPS URL. Running `weather-feed --local-only` alongside `weather_inky` on the same Pi skips Git repos, SSH deploy keys, and network hosting entirely: `weather-feed` replaces the JSON file atomically via `tempfile` + `fsync` + `os.replace`, and `weather_inky` reads it straight off disk.

When `weather-feed` runs elsewhere, pointing `source` at GitHub Pages or `raw.githubusercontent.com` avoids SD-card git churn. Paste a GitHub browser URL (`github.com/.../blob/...`) by habit and `normalize_source()` quietly rewrites it to raw JSON instead of choking on HTML. Every `poll_minutes` (default 15), the HTTP fetcher sends `If-None-Match` and `If-Modified-Since`, taking a cheap `304 Not Modified` whenever nothing changed and caching the last good payload atomically for outages.

In both modes, `WeatherInkyApp.refresh()` leaves the panel untouched unless `meta.generated_at_utc`, mode, stale status (`>75m`), or offline status actually moved.

## 8. Sleep Loop, Power Loss, and Hardware Manners
Adapted from `sageframe` and [working_with_inky.md](./working_with_inky.md):
- **Zero polling:** `selectors.DefaultSelector` blocks on `libgpiod`'s `request.fd` and a non-blocking shutdown self-pipe (`SIGTERM`/`SIGINT`), waking only for a button edge or the next poll deadline.
- **Drained buttons:** `inky.show()` blocks for 15–30 seconds while impatient clicks pile up in the kernel ring buffer. `buttons.drain_events()` clears them in a `finally` block after every refresh. The GPIO 13 LED stays lit while the screen paints and blinks once if you press the mode you are already on.
- **Reboot-proof state:** `state.json` writes through `mkstemp`, `fsync`, and `os.replace`. The chosen mode (`A`, `B`, or `C`) survives power pulls—even if the Pi wakes up offline and has to draw the error screen first.
- **Flat layout and system unit:** Runs straight from the repo root under `~/.virtualenvs/pimoroni/bin/python -m weather_inky` with no build step, and installs as a system `systemd` service (`SupplementaryGroups=gpio spi i2c`, `After=network-online.target time-sync.target`) so boot startup doesn't depend on `loginctl` user lingering.
- **Font licensing:** `weather_inky/assets/fonts/Ubuntu[wdth,wght].ttf` ships unmodified under the Ubuntu Font Licence 1.0 as an aggregate asset alongside the GPL-3.0 Python source.
