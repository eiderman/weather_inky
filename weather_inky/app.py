"""Main weather_inky daemon controller and zero-polling event loop."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import os
import selectors
import signal
import time
from typing import Any, Callable

from weather_inky.buttons import BUTTON_D_DOWN, BUTTON_D_UP, ButtonInterface
from weather_inky.config import Config
from weather_inky.display import Display
from weather_inky.fetcher import FetchResult, fetch_snapshot
from weather_inky.i18n import DEFAULT_STRINGS, Strings, load_strings
from weather_inky.renderer import LOWER_HALF_REGION, render_error_screen, render_weather
from weather_inky.snapshot import snapshot_age_minutes
from weather_inky.state import DisplayState, load_state, save_state
from weather_inky.wifi_setup import (
    WifiSetupCredentials,
    create_credentials,
    find_wifi_connect,
    render_wifi_setup_screen,
    run_wifi_connect,
)

logger = logging.getLogger(__name__)

BUTTON_D_HOLD_SECONDS = 3.0


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class WeatherInkyApp:
    """Coordinates scheduled weather polling, button mode switching, and e-ink rendering."""

    def __init__(
        self,
        config: Config,
        display: Display,
        buttons: ButtonInterface | None = None,
        *,
        clock: Callable[[], datetime] = _utc_now,
        monotonic_clock: Callable[[], float] = time.monotonic,
        fetcher: Callable[..., FetchResult] = fetch_snapshot,
        strings: Strings | None = None,
        wifi_available: Callable[[], bool] | None = None,
        wifi_runner: Callable[[WifiSetupCredentials], bool] | None = None,
        d_hold_seconds: float = BUTTON_D_HOLD_SECONDS,
    ) -> None:
        self.config = config
        self.display = display
        self.buttons = buttons
        self._clock = clock
        self._monotonic = monotonic_clock
        self._fetcher = fetcher
        self.strings: Strings = strings if strings is not None else (
            load_strings(config.strings_file) if config.strings_file is not None else DEFAULT_STRINGS
        )
        self._wifi_available = (
            wifi_available if wifi_available is not None else lambda: find_wifi_connect() is not None
        )
        self._wifi_runner = (
            wifi_runner
            if wifi_runner is not None
            else lambda creds: run_wifi_connect(creds, should_stop=lambda: self._stopped)
        )
        self._d_hold_seconds = d_hold_seconds
        self._d_press_started_at: float | None = None
        self._d_hold_fired: bool = False

        self.state: DisplayState = load_state(config.state_file)
        if self.state.mode is None:
            self.state.mode = config.default_mode
        if self.state.units is None:
            self.state.units = config.units

        self.current_snapshot: dict[str, Any] | None = None
        self.current_offline: bool = False
        self.last_error: str | None = None
        self._auto_return_at: datetime | None = None

        # Self-pipe for clean, zero-polling shutdown on SIGTERM/SIGINT.
        self._stop_r, self._stop_w = os.pipe()
        os.set_blocking(self._stop_r, False)
        os.set_blocking(self._stop_w, False)
        self._stopped = False

    def _set_led(self, on: bool) -> None:
        if self.buttons is not None:
            self.buttons.set_led(on)

    def _drain_buttons(self) -> None:
        if self.buttons is not None:
            self.buttons.drain_events()
        self._d_press_started_at = None

    def _schedule_auto_return(self, mode: str) -> None:
        if self.config.auto_return_minutes > 0 and mode != "A":
            self._auto_return_at = self._clock() + timedelta(minutes=self.config.auto_return_minutes)
        else:
            self._auto_return_at = None

    def _fetch(self, *, force: bool = False) -> FetchResult:
        result = self._fetcher(
            self.config.source,
            cache_file=self.config.cache_file,
            etag=None if force else self.state.etag,
            last_modified=None if force else self.state.last_modified,
            timeout=self.config.http_timeout_seconds,
        )
        if result.etag is not None:
            self.state.etag = result.etag
        if result.last_modified is not None:
            self.state.last_modified = result.last_modified
        if result.snapshot is not None:
            self.current_snapshot = result.snapshot
        self.current_offline = result.offline
        self.last_error = result.error
        return result

    def _draw_full(self, image) -> None:
        self._set_led(True)
        try:
            self.display.show_image(image, saturation=self.config.saturation)
        finally:
            self._set_led(False)
            self._drain_buttons()

    def _draw_region(self, image, region: tuple[int, int, int, int]) -> None:
        self._set_led(True)
        try:
            self.display.show_region(image, region, saturation=self.config.saturation)
        finally:
            self._set_led(False)
            self._drain_buttons()

    def refresh(self, *, force: bool = False, allow_partial: bool = False) -> bool:
        """Fetch weather data (unless switching mode on cached data) and redraw if needed.

        Returns True if the e-ink panel was refreshed, False if skipped.
        """
        result = self._fetch(force=force)
        now = self._clock()

        if self.current_snapshot is None:
            err_msg = result.error or "No snapshot available"
            logger.error("No weather snapshot or cache available: %s", err_msg)
            img = render_error_screen(err_msg, self.config.source, strings=self.strings)
            self._draw_full(img)
            self.state.last_rendered_mode = None
            self.state.last_rendered_offline = True
            save_state(self.config.state_file, self.state)
            return True

        gen_at = (self.current_snapshot.get("meta") or {}).get("generated_at_utc")
        is_stale = snapshot_age_minutes(self.current_snapshot, now_utc=now) > self.config.stale_minutes

        needs_redraw = (
            force
            or self.state.last_rendered_mode != self.state.mode
            or self.state.last_rendered_units != self.state.units
            or self.state.last_generated_at_utc != gen_at
            or self.state.last_rendered_stale != is_stale
            or self.state.last_rendered_offline != self.current_offline
        )

        if not needs_redraw:
            logger.info("Snapshot unchanged (%s, mode=%s, units=%s); skipping e-ink refresh", gen_at, self.state.mode, self.state.units)
            save_state(self.config.state_file, self.state)
            return False

        return self._render_and_show(
            now=now,
            allow_partial=(
                allow_partial
                and (self.state.last_generated_at_utc == gen_at)
                and (self.state.last_rendered_units == self.state.units)
                and (self.state.last_rendered_stale == is_stale)
                and (self.state.last_rendered_offline == self.current_offline)
            ),
        )

    def _render_and_show(self, *, now: datetime, allow_partial: bool = False) -> bool:
        if self.current_snapshot is None:
            return False

        gen_at = (self.current_snapshot.get("meta") or {}).get("generated_at_utc")
        is_stale = snapshot_age_minutes(self.current_snapshot, now_utc=now) > self.config.stale_minutes
        prev_mode = self.state.last_rendered_mode

        img = render_weather(
            self.current_snapshot,
            mode=self.state.mode,
            units=self.state.units,
            forecast_days=self.config.forecast_days,
            smart_summer_uv=self.config.smart_summer_uv,
            stale_minutes=self.config.stale_minutes,
            offline=self.current_offline,
            now_utc=now,
            art_color_boost=self.config.art_color_boost,
            art_contrast=self.config.art_contrast,
            art_night_shadow_lift=self.config.art_night_shadow_lift,
            strings=self.strings,
        )

        can_partial = (
            allow_partial
            and self.config.partial_mode_switch
            and prev_mode in ("A", "B")
            and self.state.mode in ("A", "B")
            and prev_mode != self.state.mode
        )
        if can_partial:
            logger.info("Switching %s -> %s via lower-half partial refresh", prev_mode, self.state.mode)
            self._draw_region(img, LOWER_HALF_REGION)
        else:
            logger.info("Full refresh (mode=%s, generated_at=%s, stale=%s, offline=%s)", self.state.mode, gen_at, is_stale, self.current_offline)
            self._draw_full(img)

        self.state.last_generated_at_utc = gen_at
        self.state.last_rendered_mode = self.state.mode
        self.state.last_rendered_units = self.state.units
        self.state.last_rendered_stale = is_stale
        self.state.last_rendered_offline = self.current_offline
        save_state(self.config.state_file, self.state)
        return True

    def switch_mode(self, mode: str) -> bool:
        """Switch to display mode A, B, or C using the current snapshot if already loaded."""
        target = mode.upper()
        if target not in ("A", "B", "C"):
            return False

        if self.state.mode == target and self.state.last_rendered_mode == target:
            logger.info("Already in mode %s; acknowledging with LED blink", target)
            if self.buttons is not None:
                self.buttons.blink_led(times=1)
            return False

        self.state.mode = target
        self._schedule_auto_return(target)

        if self.current_snapshot is not None:
            now = self._clock()
            is_stale = snapshot_age_minutes(self.current_snapshot, now_utc=now) > self.config.stale_minutes
            gen_at = (self.current_snapshot.get("meta") or {}).get("generated_at_utc")
            same_top = (
                self.state.last_generated_at_utc == gen_at
                and self.state.last_rendered_stale == is_stale
                and self.state.last_rendered_offline == self.current_offline
            )
            return self._render_and_show(now=now, allow_partial=same_top)

        return self.refresh(force=True, allow_partial=False)

    def toggle_units(self) -> bool:
        """Toggle between imperial and metric units and trigger a refresh."""
        current = self.state.units or self.config.units
        self.state.units = "metric" if current == "imperial" else "imperial"
        logger.info("Button D pressed; switched units %s -> %s and refreshing", current, self.state.units)
        return self.refresh(force=True, allow_partial=False)

    def trigger_wifi_setup(self) -> bool:
        """Launch balena wifi-connect if installed and display temporary AP credentials."""
        if not self._wifi_available():
            logger.info(
                "Button D held for %.1fs, but wifi-connect is not installed; ignoring",
                self._d_hold_seconds,
            )
            return False

        credentials = create_credentials(prefix="WeatherInky")
        logger.info("Starting Wi-Fi setup portal (SSID=%s)", credentials.ssid)
        if self.buttons is not None:
            self.buttons.blink_led(times=3)

        setup_image = render_wifi_setup_screen(self.display.resolution, credentials)
        self._set_led(True)
        try:
            self.display.show_image(setup_image, saturation=self.config.saturation)
            return self._wifi_runner(credentials)
        finally:
            self._set_led(False)
            if not self._stopped and self.current_snapshot is not None:
                self._render_and_show(now=self._clock(), allow_partial=False)
            elif not self._stopped and self.last_error is not None:
                img = render_error_screen(self.last_error, self.config.source, strings=self.strings)
                self._draw_full(img)
            else:
                self._drain_buttons()

    def handle_button(self, label: str) -> None:
        if label in ("A", "B", "C"):
            self.switch_mode(label)
        elif label == "D":
            self.toggle_units()
        elif label == "D_HOLD":
            self.trigger_wifi_setup()
        else:
            logger.debug("Ignoring unknown button %s", label)

    def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        try:
            os.write(self._stop_w, b"x")
        except OSError:
            pass

    def close(self) -> None:
        for fd in (self._stop_r, self._stop_w):
            try:
                os.close(fd)
            except OSError:
                pass
        if self.buttons is not None:
            self.buttons.close()

    def _install_signal_handlers(self) -> dict[int, object]:
        previous: dict[int, object] = {}

        def _on_signal(signum: int, _frame: object) -> None:
            logger.info("Received signal %d; shutting down", signum)
            self.stop()

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                previous[sig] = signal.getsignal(sig)
                signal.signal(sig, _on_signal)
            except ValueError:
                pass
        return previous

    def _restore_signal_handlers(self, previous: dict[int, object]) -> None:
        for sig, handler in previous.items():
            try:
                signal.signal(sig, handler)  # type: ignore[arg-type]
            except ValueError:
                pass

    def run(self) -> None:
        """Run the zero-polling interrupt-driven daemon loop until stopped."""
        prev_handlers = self._install_signal_handlers()
        selector = selectors.DefaultSelector()
        try:
            selector.register(self._stop_r, selectors.EVENT_READ, data="stop")
            if self.buttons is not None:
                selector.register(self.buttons.fileno(), selectors.EVENT_READ, data="buttons")

            self._schedule_auto_return(self.state.mode)
            self.refresh(force=self.config.refresh_on_start)

            poll_delta = timedelta(minutes=self.config.poll_minutes)
            next_poll = self._clock() + poll_delta
            logger.info("Next scheduled check at %s", next_poll.isoformat(timespec="seconds"))

            while not self._stopped:
                now = self._clock()
                next_wake = next_poll
                if self._auto_return_at is not None and self._auto_return_at < next_wake:
                    next_wake = self._auto_return_at

                schedule_timeout = max(0.0, (next_wake - now).total_seconds())
                if self._d_press_started_at is not None:
                    hold_remaining = max(
                        0.0,
                        self._d_hold_seconds - (self._monotonic() - self._d_press_started_at),
                    )
                    timeout = min(schedule_timeout, hold_remaining)
                else:
                    timeout = schedule_timeout

                ready = selector.select(timeout=timeout)

                if not ready:
                    if self._d_press_started_at is not None:
                        elapsed = self._monotonic() - self._d_press_started_at
                        if elapsed >= self._d_hold_seconds:
                            self._d_press_started_at = None
                            self._d_hold_fired = True
                            if self.buttons is None or self.buttons.is_pressed("D"):
                                self.handle_button("D_HOLD")
                    now = self._clock()
                    if not self._stopped and self._auto_return_at is not None and now >= self._auto_return_at:
                        self._auto_return_at = None
                        if self.state.mode != "A":
                            logger.info("Auto-returning to Mode A after %dm", self.config.auto_return_minutes)
                            self.switch_mode("A")
                    if not self._stopped and now >= next_poll:
                        self.refresh(force=False)
                        next_poll = self._clock() + poll_delta
                        logger.info("Next scheduled check at %s", next_poll.isoformat(timespec="seconds"))
                    continue

                for key, _mask in ready:
                    if key.data == "stop":
                        try:
                            os.read(self._stop_r, 64)
                        except OSError:
                            pass
                        self._stopped = True
                        break
                    if key.data == "buttons" and self.buttons is not None:
                        labels = self.buttons.read_events()
                        if labels:
                            for label in labels:
                                if label == BUTTON_D_DOWN:
                                    self._d_press_started_at = self._monotonic()
                                    self._d_hold_fired = False
                                elif label == BUTTON_D_UP:
                                    was_waiting = self._d_press_started_at is not None
                                    was_hold = self._d_hold_fired
                                    self._d_press_started_at = None
                                    self._d_hold_fired = False
                                    if was_waiting and not was_hold:
                                        self.handle_button("D")
                                        break
                                else:
                                    self.handle_button(label)
                                    break
        finally:
            selector.close()
            self._restore_signal_handlers(prev_handlers)
            self.close()
