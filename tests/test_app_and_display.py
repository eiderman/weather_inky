"""Hardware-independent tests for InkyDisplay and WeatherInkyApp event/refresh logic."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import tempfile
import threading
import unittest

from PIL import Image

from tests.test_renderer import make_fixture_snapshot
from weather_inky.app import WeatherInkyApp
from weather_inky.config import Config
from weather_inky.display import InkyDisplay
from weather_inky.fetcher import FetchResult
from weather_inky.renderer import LOWER_HALF_REGION


class _FakeInkyDevice:
    def __init__(self, resolution=(800, 480), *, fail_show: bool = False) -> None:
        self.resolution = resolution
        self.fail_show = fail_show
        self.region = None
        self.reset_calls = 0
        self.show_calls = 0
        self.last_image = None

    def set_image(self, image, saturation=0.5):
        self.last_image = image

    def set_region(self, x, y, w, h):
        self.region = (x, y, w, h)

    def reset_region(self):
        self.region = None
        self.reset_calls += 1

    def show(self):
        self.show_calls += 1
        if self.fail_show:
            raise RuntimeError("SPI failure")


class _FakeDisplay:
    def __init__(self) -> None:
        self.full_calls: list[Image.Image] = []
        self.region_calls: list[tuple[Image.Image, tuple[int, int, int, int]]] = []

    @property
    def resolution(self) -> tuple[int, int]:
        return (800, 480)

    @property
    def native_resolution(self) -> tuple[int, int]:
        return (800, 480)

    def show_image(self, image: Image.Image, *, saturation: float = 0.55) -> None:
        self.full_calls.append(image)

    def show_region(
        self,
        image: Image.Image,
        region: tuple[int, int, int, int],
        *,
        saturation: float = 0.55,
    ) -> None:
        self.region_calls.append((image, region))


class _FakeButtons:
    def __init__(self) -> None:
        self._r, self._w = os.pipe()
        os.set_blocking(self._r, False)
        os.set_blocking(self._w, False)
        self._queue: list[str] = []
        self.pressed: set[str] = set()
        self.led_history: list[bool] = []
        self.blinks: list[int] = []
        self.drain_calls = 0

    def push(self, label: str) -> None:
        if label == "D_DOWN":
            self.pressed.add("D")
        elif label == "D_UP":
            self.pressed.discard("D")
        self._queue.append(label)
        os.write(self._w, b"1")

    def is_pressed(self, label: str) -> bool:
        return label in self.pressed

    def fileno(self) -> int:
        return self._r

    def read_events(self) -> list[str]:
        try:
            os.read(self._r, 64)
        except OSError:
            pass
        events = list(self._queue)
        self._queue.clear()
        return events

    def drain_events(self) -> None:
        self.drain_calls += 1
        self._queue.clear()
        try:
            os.read(self._r, 64)
        except OSError:
            pass

    def set_led(self, on: bool) -> None:
        self.led_history.append(on)

    def blink_led(self, times: int = 1, duration: float = 0.12) -> None:
        self.blinks.append(times)

    def close(self) -> None:
        for fd in (self._r, self._w):
            try:
                os.close(fd)
            except OSError:
                pass


class DisplayAndAppTests(unittest.TestCase):
    def test_inky_display_always_resets_region_even_on_error(self) -> None:
        fake = _FakeInkyDevice(fail_show=True)
        disp = InkyDisplay(fake)
        img = Image.new("RGB", (800, 480), (255, 255, 255))
        with self.assertRaises(RuntimeError):
            disp.show_region(img, LOWER_HALF_REGION)
        self.assertIsNone(fake.region)
        self.assertEqual(fake.reset_calls, 1)

    def test_app_skips_unchanged_snapshot_and_partial_refreshes_a_to_b(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(
                source=str(Path(tmp) / "weather.json"),
                state_file=Path(tmp) / "state.json",
                cache_file=Path(tmp) / "cache.json",
                partial_mode_switch=True,
            )
            snap = make_fixture_snapshot()
            now = [datetime(2026, 12, 28, 21, 30, tzinfo=timezone.utc)]
            fetch_calls = []

            def fake_fetcher(source, **kwargs):
                fetch_calls.append(kwargs)
                return FetchResult(snapshot=snap, changed=True, from_cache=False, offline=False, etag='"e1"')

            disp = _FakeDisplay()
            btns = _FakeButtons()
            app = WeatherInkyApp(cfg, disp, btns, clock=lambda: now[0], fetcher=fake_fetcher)
            try:
                # 1. First refresh draws full Mode A
                self.assertTrue(app.refresh())
                self.assertEqual(len(disp.full_calls), 1)
                self.assertEqual(len(disp.region_calls), 0)
                self.assertEqual(btns.drain_calls, 1)
                self.assertEqual(btns.led_history[-2:], [True, False])

                # 2. Second poll with identical generated_at_utc skips redraw
                self.assertFalse(app.refresh())
                self.assertEqual(len(disp.full_calls), 1)

                # 3. Pressing A while already in Mode A blinks LED without refreshing
                app.handle_button("A")
                self.assertEqual(btns.blinks, [1])
                self.assertEqual(len(disp.full_calls), 1)
                self.assertEqual(len(disp.region_calls), 0)

                # 4. Pressing B switches A -> B via lower-half partial refresh!
                app.handle_button("B")
                self.assertEqual(len(disp.full_calls), 1)
                self.assertEqual(len(disp.region_calls), 1)
                self.assertEqual(disp.region_calls[0][1], LOWER_HALF_REGION)
                self.assertEqual(btns.drain_calls, 2)

                # 5. Pressing C switches B -> C via full refresh
                app.handle_button("C")
                self.assertEqual(len(disp.full_calls), 2)
                self.assertEqual(btns.drain_calls, 3)

                # 6. Pressing D toggles imperial -> metric and forces fresh fetch + full refresh
                self.assertEqual(app.state.units, "imperial")
                app.handle_button("D")
                self.assertEqual(app.state.units, "metric")
                self.assertEqual(app.state.last_rendered_units, "metric")
                self.assertEqual(len(disp.full_calls), 3)
                self.assertIsNone(fetch_calls[-1]["etag"])

                # 7. When snapshot ages past stale threshold, scheduled refresh redraws
                now[0] = now[0] + timedelta(minutes=90)
                self.assertTrue(app.refresh())
                self.assertEqual(len(disp.full_calls), 4)

                # 8. Pressing D again toggles metric -> imperial
                app.handle_button("D")
                self.assertEqual(app.state.units, "imperial")
                self.assertEqual(len(disp.full_calls), 5)
            finally:
                app.close()

    def test_selected_mode_persists_across_reboot_and_offline_boot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(
                source=str(Path(tmp) / "weather.json"),
                state_file=Path(tmp) / "state.json",
                cache_file=Path(tmp) / "cache.json",
                default_mode="A",
            )
            snap = make_fixture_snapshot()
            now = datetime(2026, 12, 28, 21, 30, tzinfo=timezone.utc)

            def ok_fetcher(source, **kwargs):
                return FetchResult(snapshot=snap, changed=True, from_cache=False, offline=False)

            def fail_fetcher(source, **kwargs):
                return FetchResult(snapshot=None, changed=False, from_cache=False, offline=True, error="no net")

            # Boot 1: start in A, switch to B
            app1 = WeatherInkyApp(cfg, _FakeDisplay(), _FakeButtons(), clock=lambda: now, fetcher=ok_fetcher)
            try:
                app1.refresh()
                app1.handle_button("B")
                self.assertEqual(app1.state.mode, "B")
            finally:
                app1.close()

            # Boot 2: offline error screen should NOT wipe persisted mode B
            app2 = WeatherInkyApp(cfg, _FakeDisplay(), _FakeButtons(), clock=lambda: now, fetcher=fail_fetcher)
            try:
                self.assertEqual(app2.state.mode, "B")
                app2.refresh()
                self.assertEqual(app2.state.mode, "B")
            finally:
                app2.close()

            # Boot 3: back online -> still restores Mode B
            disp3 = _FakeDisplay()
            app3 = WeatherInkyApp(cfg, disp3, _FakeButtons(), clock=lambda: now, fetcher=ok_fetcher)
            try:
                self.assertEqual(app3.state.mode, "B")
                self.assertTrue(app3.refresh())
                self.assertEqual(app3.state.last_rendered_mode, "B")
            finally:
                app3.close()

    def test_button_d_short_press_vs_hold_with_wifi_connect_installed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(
                source=str(Path(tmp) / "weather.json"),
                state_file=Path(tmp) / "state.json",
                cache_file=Path(tmp) / "cache.json",
            )
            snap = make_fixture_snapshot()
            now = datetime(2026, 12, 28, 21, 30, tzinfo=timezone.utc)

            def ok_fetcher(source, **kwargs):
                return FetchResult(snapshot=snap, changed=True, from_cache=False, offline=False)

            disp = _FakeDisplay()
            btns = _FakeButtons()
            seen_creds = []
            setup_done = threading.Event()

            def fake_runner(creds):
                seen_creds.append(creds)
                setup_done.set()
                return True

            app = WeatherInkyApp(
                cfg,
                disp,
                btns,
                clock=lambda: now,
                fetcher=ok_fetcher,
                wifi_available=lambda: True,
                wifi_runner=fake_runner,
                d_hold_seconds=0.08,
            )
            t = threading.Thread(target=app.run, daemon=True)
            t.start()

            wait = threading.Event()
            while len(disp.full_calls) < 1:
                wait.wait(0.01)

            # Short press: D_DOWN followed immediately by D_UP -> toggles units, no Wi-Fi setup.
            btns.push("D_DOWN")
            btns.push("D_UP")
            while len(disp.full_calls) < 2:
                wait.wait(0.01)
            self.assertEqual(app.state.units, "metric")
            self.assertEqual(seen_creds, [])

            # Long hold: D_DOWN held past d_hold_seconds -> Wi-Fi setup screen, runs wifi-connect, restores weather.
            btns.push("D_DOWN")
            self.assertTrue(setup_done.wait(timeout=2.0))
            while len(disp.full_calls) < 4:
                wait.wait(0.01)

            # Releasing D after hold fired must NOT toggle units back.
            btns.push("D_UP")
            wait.wait(0.05)

            app.stop()
            t.join(timeout=2.0)

            self.assertEqual(len(seen_creds), 1)
            self.assertTrue(seen_creds[0].ssid.startswith("WeatherInky-"))
            self.assertGreaterEqual(len(seen_creds[0].passphrase), 8)
            self.assertEqual(btns.blinks, [3])
            self.assertEqual(app.state.units, "metric")
            # Refreshes: 1) boot weather, 2) short-press unit toggle, 3) Wi-Fi setup screen, 4) restored weather
            self.assertEqual(len(disp.full_calls), 4)
            # Setup screen has a solid black header bar at top-center.
            self.assertEqual(disp.full_calls[2].getpixel((400, 10)), (0, 0, 0))
            # Restored weather screen does not keep the black setup header bar.
            self.assertNotEqual(disp.full_calls[3].getpixel((400, 10)), (0, 0, 0))

    def test_button_d_hold_ignored_when_wifi_connect_not_installed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(
                source=str(Path(tmp) / "weather.json"),
                state_file=Path(tmp) / "state.json",
                cache_file=Path(tmp) / "cache.json",
            )
            snap = make_fixture_snapshot()
            now = datetime(2026, 12, 28, 21, 30, tzinfo=timezone.utc)

            def ok_fetcher(source, **kwargs):
                return FetchResult(snapshot=snap, changed=True, from_cache=False, offline=False)

            disp = _FakeDisplay()
            btns = _FakeButtons()
            runner_called = False

            def fake_runner(_creds):
                nonlocal runner_called
                runner_called = True
                return True

            app = WeatherInkyApp(
                cfg,
                disp,
                btns,
                clock=lambda: now,
                fetcher=ok_fetcher,
                wifi_available=lambda: False,
                wifi_runner=fake_runner,
                d_hold_seconds=0.05,
            )
            t = threading.Thread(target=app.run, daemon=True)
            t.start()

            wait = threading.Event()
            while len(disp.full_calls) < 1:
                wait.wait(0.01)

            btns.push("D_DOWN")
            wait.wait(0.15)
            btns.push("D_UP")
            wait.wait(0.05)

            app.stop()
            t.join(timeout=2.0)

            self.assertFalse(runner_called)
            self.assertEqual(len(disp.full_calls), 1)
            self.assertEqual(btns.blinks, [])
            self.assertEqual(app.state.units, "imperial")

    def test_wifi_setup_restores_error_screen_when_no_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(
                source=str(Path(tmp) / "weather.json"),
                state_file=Path(tmp) / "state.json",
                cache_file=Path(tmp) / "cache.json",
            )
            now = datetime(2026, 12, 28, 21, 30, tzinfo=timezone.utc)

            def fail_fetcher(source, **kwargs):
                return FetchResult(snapshot=None, changed=False, from_cache=False, offline=True, error="no net")

            disp = _FakeDisplay()
            btns = _FakeButtons()
            app = WeatherInkyApp(
                cfg,
                disp,
                btns,
                clock=lambda: now,
                fetcher=fail_fetcher,
                wifi_available=lambda: True,
                wifi_runner=lambda _creds: False,
            )
            try:
                app.refresh()
                self.assertEqual(len(disp.full_calls), 1)
                app.handle_button("D_HOLD")
                # 1) initial error screen, 2) Wi-Fi setup screen, 3) restored error screen
                self.assertEqual(len(disp.full_calls), 3)
                self.assertEqual(disp.full_calls[1].getpixel((400, 10)), (0, 0, 0))
                self.assertNotEqual(disp.full_calls[2].getpixel((400, 10)), (0, 0, 0))
            finally:
                app.close()


if __name__ == "__main__":
    unittest.main()
