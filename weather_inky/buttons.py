"""Interrupt-driven GPIO button listener and activity LED controller."""

from __future__ import annotations

from datetime import timedelta
import logging
import time
from typing import Protocol

logger = logging.getLogger(__name__)

# BCM GPIO pin numbers for Inky Impression buttons and onboard activity LED.
SW_A = 5
SW_B = 6
SW_C_DEFAULT = 16
SW_C_13_3 = 25  # 13.3" Impression uses GPIO 16 for the display, moving Button C to GPIO 25.
SW_D = 24
LED_PIN = 13

BUTTON_LABELS = ("A", "B", "C", "D")
BUTTON_D_DOWN = "D_DOWN"
BUTTON_D_UP = "D_UP"


class ButtonInterface(Protocol):
    """Minimal interface for button input and LED feedback."""

    def fileno(self) -> int: ...

    def read_events(self) -> list[str]: ...

    def drain_events(self) -> None: ...

    def is_pressed(self, label: str) -> bool: ...

    def set_led(self, on: bool) -> None: ...

    def blink_led(self, times: int = 1, duration: float = 0.12) -> None: ...

    def close(self) -> None: ...


class InkyButtons:
    """Listens to Inky Impression tactile buttons via libgpiod edge events.

    Exposes `fileno()` so the daemon sleeps in `selectors` with 0% CPU until
    a GPIO falling-edge interrupt or scheduled refresh timer fires.
    """

    def __init__(
        self,
        native_resolution: tuple[int, int] = (800, 480),
        *,
        debounce_ms: int = 50,
    ) -> None:
        import gpiod
        import gpiodevice
        from gpiod.line import Bias, Direction, Edge, Value

        self._Value = Value
        self._EdgeEventType = gpiod.EdgeEvent.Type
        sw_c = SW_C_13_3 if native_resolution == (1600, 1200) else SW_C_DEFAULT
        pins = (SW_A, SW_B, sw_c, SW_D)

        self._chip = gpiodevice.find_chip_by_platform()
        button_settings = gpiod.LineSettings(
            direction=Direction.INPUT,
            bias=Bias.PULL_UP,
            edge_detection=Edge.FALLING,
            debounce_period=timedelta(milliseconds=debounce_ms),
        )
        # Track both edges on Button D so we can distinguish short press from 3s hold.
        hold_button_settings = gpiod.LineSettings(
            direction=Direction.INPUT,
            bias=Bias.PULL_UP,
            edge_detection=Edge.BOTH,
            debounce_period=timedelta(milliseconds=debounce_ms),
        )
        led_settings = gpiod.LineSettings(
            direction=Direction.OUTPUT,
            bias=Bias.DISABLED,
            output_value=Value.INACTIVE,
        )

        self._offset_to_label: dict[int, str] = {}
        self._label_to_offset: dict[str, int] = {}
        line_config = {}
        for pin, label in zip(pins, BUTTON_LABELS):
            offset = self._chip.line_offset_from_id(pin)
            self._offset_to_label[offset] = label
            self._label_to_offset[label] = offset
            line_config[offset] = hold_button_settings if label == "D" else button_settings

        self._led_offset = self._chip.line_offset_from_id(LED_PIN)
        line_config[self._led_offset] = led_settings

        self._request = self._chip.request_lines(consumer="weather_inky", config=line_config)
        logger.info("Listening for Inky buttons on GPIOs %s (LED on GPIO %d)", pins, LED_PIN)

    def fileno(self) -> int:
        return self._request.fd

    def read_events(self) -> list[str]:
        """Read pending button edge events and return their labels.

        Buttons A/B/C emit 'A'/'B'/'C' on press (falling edge). Button D emits
        'D_DOWN' on press and 'D_UP' on release so callers can detect long holds.
        """
        events = self._request.read_edge_events()
        labels: list[str] = []
        for event in events:
            label = self._offset_to_label.get(event.line_offset)
            if label == "D":
                if event.event_type == self._EdgeEventType.FALLING_EDGE:
                    labels.append(BUTTON_D_DOWN)
                elif event.event_type == self._EdgeEventType.RISING_EDGE:
                    labels.append(BUTTON_D_UP)
            elif label is not None:
                labels.append(label)
        return labels

    def is_pressed(self, label: str) -> bool:
        """Return True if the active-low button for `label` is currently held down."""
        offset = self._label_to_offset.get(label)
        if offset is None:
            return False
        return self._request.get_value(offset) == self._Value.INACTIVE

    def drain_events(self) -> None:
        """Discard any button presses queued while the display was refreshing."""
        while self._request.wait_edge_events(0):
            self._request.read_edge_events()

    def set_led(self, on: bool) -> None:
        self._request.set_value(
            self._led_offset,
            self._Value.ACTIVE if on else self._Value.INACTIVE,
        )

    def blink_led(self, times: int = 1, duration: float = 0.12) -> None:
        for i in range(times):
            self.set_led(True)
            time.sleep(duration)
            self.set_led(False)
            if i + 1 < times:
                time.sleep(duration)

    def close(self) -> None:
        try:
            self.set_led(False)
        except Exception:
            pass
        try:
            self._request.release()
        except Exception:
            pass
        try:
            self._chip.close()
        except Exception:
            pass
