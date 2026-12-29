# Working with Inky Impression (Spectra 6)

Hardware-specific quirks and non-obvious details discovered while building Sageframe on a Raspberry Pi Zero 2 W with an Inky Impression 7.3" Spectra 6 (`E673`, 800×480).

## 1. Display Auto-Detection & Import Path
- Import `auto` as `from inky.auto import auto` (NOT `import inky.auto; inky.auto.auto()` — `inky/__init__.py` re-exports the function `auto`, which shadows the `inky.auto` submodule attribute).
- `auto(ask_user=False)` reads the HAT EEPROM over I²C and returns `inky.inky_e673.Inky` for the 7.3" Spectra 6 panel.

## 2. Button GPIO Pin Mapping Varies by Display Size
- Standard Inky Impression models (4", 5.7", 7.3") map buttons A, B, C, D to BCM GPIOs **5, 6, 16, 24**.
- On the **13.3" Inky Impression (1600×1200)**, GPIO 16 is used by the display itself, so **Button C moves to GPIO 25**. Always check `inky.resolution == (1600, 1200)` when selecting the Button C pin.
- Buttons are active-low (`Bias.PULL_UP`, `Edge.FALLING`) and benefit from hardware/kernel debouncing (`debounce_period=timedelta(milliseconds=50)` in `gpiod.LineSettings`).

## 3. Onboard Activity LED (GPIO 13)
- The Inky Impression has a user-controllable LED on **GPIO 13** (PIN 33), configured as `Direction.OUTPUT, Bias.DISABLED`.
- Because e-ink refreshes are slow (and silent), lighting the LED during `inky.show()` and blinking it for non-visual actions (like marking a favorite with Button C) gives immediate physical feedback without triggering a screen flash.

## 4. Partial Refresh (`set_region`) Pitfalls on Spectra 6
- The E673 driver supports partial refresh via `inky.set_region(x, y, w, h)` (`EL673_PTLW` + `EL673_DRF_PARTIAL` with `EL673_CDI_BORDER_FLOAT`).
- **Region state persists across `show()` calls**: once `set_region()` is called, every subsequent `show()` will only refresh that sub-window until you explicitly call `inky.reset_region()`. Always wrap partial refreshes in `try ... finally: inky.reset_region()`.
- **4-pixel column alignment**: the E673 driver snaps horizontal window bounds to 4-pixel boundaries (`c0 & ~3`, `c1 | 3`). Full-width horizontal strips (like the bottom filename bar, `x=0, w=800`) align cleanly.
- **Speed vs. colour vividness**: `inky.speed` can be `NORMAL` (dynamic frame rate, best colour), `MEDIUM` (75 Hz), or `FAST` (120 Hz, faster but noticeably washed-out blues/greens). Keep `NORMAL` for photos.

## 5. Exact Image Resolution & Palette Remapping
- `inky.set_image(image, saturation=0.5)` raises `ValueError` if `image.size != (inky.width, inky.height)` — it does not resize for you.
- Internally, Spectra 6 hardware uses 6 native colour indices with index `4` skipped (`0=BLACK, 1=WHITE, 2=YELLOW, 3=RED, 5=BLUE, 6=GREEN`); `set_image()` handles Floyd-Steinberg dithering and remapping automatically for RGB images.
- Older/non-Spectra Inky drivers may not accept the `saturation` keyword argument, so wrap `set_image(img, saturation=...)` with a `TypeError` fallback.

## 6. Blocking Refreshes & Queued Button Presses
- `inky.show()` on E673 always blocks in `_busy_wait(40.0)` (ignoring the `busy_wait` parameter) for ~15–30 seconds while the panel updates.
- Any button presses made during a refresh accumulate in the `libgpiod` kernel edge-event ring buffer. Drain queued events right after `show()` returns (`while request.wait_edge_events(0): request.read_edge_events()`) so impatient presses don't trigger a cascade of back-to-back refreshes.

## 7. GPIO Line Ownership & Permissions
- `inky_e673.Inky.setup()` claims SPI/display GPIOs `8 (CS0), 22 (DC), 27 (RESET), 17 (BUSY)` under consumer `"inky"`. It does **not** claim the button pins or LED pin, so a separate `gpiod` line request on the same chip (`gpiodevice.find_chip_by_platform()`) coexists cleanly.
- Running as a non-root user requires membership in the `gpio`, `spi`, and `i2c` groups (or `SupplementaryGroups=gpio spi i2c` in systemd).

## 8. Power Characteristics
- At the end of every `_update()`, `inky_e673` sends `EL673_POF` (Power Off). The e-ink panel draws effectively zero power while holding an image, and retains the image across Raspberry Pi reboots and power loss.
- `libgpiod`'s `request.fd` can be passed directly to Python's `selectors` (`epoll`/`poll`), allowing the daemon to sleep in the kernel with 0% CPU and zero polling wakeups until a GPIO falling-edge interrupt or scheduled refresh timeout occurs.
