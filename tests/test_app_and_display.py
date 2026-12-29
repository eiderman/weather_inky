"""Hardware-independent tests for InkyDisplay and WeatherInkyApp event/refresh logic."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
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
        self.led_history: list[bool] = []
        self.blinks: list[int] = []
        self.drain_calls = 0

    def fileno(self) -> int:
        return -1

    def read_events(self) -> list[str]:
        return []

    def drain_events(self) -> None:
        self.drain_calls += 1

    def set_led(self, on: bool) -> None:
        self.led_history.append(on)

    def blink_led(self, times: int = 1, duration: float = 0.12) -> None:
        self.blinks.append(times)

    def close(self) -> None:
        return None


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


if __name__ == "__main__":
    unittest.main()
