"""Display abstraction wrapping Pimoroni Inky Impression (Spectra 6) hardware."""

from __future__ import annotations

import logging
from typing import Protocol

from PIL import Image, ImageOps

logger = logging.getLogger(__name__)


class Display(Protocol):
    """Minimal display interface for weather_inky."""

    @property
    def resolution(self) -> tuple[int, int]: ...

    @property
    def native_resolution(self) -> tuple[int, int]: ...

    def show_image(self, image: Image.Image, *, saturation: float = 0.55) -> None: ...

    def show_region(
        self,
        image: Image.Image,
        region: tuple[int, int, int, int],
        *,
        saturation: float = 0.55,
    ) -> None: ...


class InkyDisplay:
    """Pimoroni Inky Impression display driver wrapper with safe partial refresh."""

    def __init__(self, inky_device=None, *, rotation: int = 0) -> None:
        if rotation not in (0, 90, 180, 270):
            raise ValueError(f"Unsupported rotation: {rotation!r}")
        if inky_device is None:
            from inky.auto import auto

            inky_device = auto(ask_user=False, verbose=False)
        self._inky = inky_device
        self.rotation = rotation
        logger.info(
            "Initialized Inky display %s (%dx%d, rotation=%d, partial_refresh=%s)",
            type(self._inky).__name__,
            self._inky.resolution[0],
            self._inky.resolution[1],
            self.rotation,
            hasattr(self._inky, "set_region"),
        )

    @property
    def native_resolution(self) -> tuple[int, int]:
        return tuple(self._inky.resolution)

    @property
    def resolution(self) -> tuple[int, int]:
        w, h = self._inky.resolution
        return (h, w) if self.rotation in (90, 270) else (w, h)

    def _fit_and_rotate(self, image: Image.Image) -> Image.Image:
        rgb = image.convert("RGB")
        if rgb.size != self.resolution:
            rgb = ImageOps.pad(rgb, self.resolution, method=Image.Resampling.LANCZOS, color=(255, 255, 255))
        if self.rotation == 0:
            return rgb
        return rgb.rotate(self.rotation, expand=True)

    def _rotate_region(self, region: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        x, y, w, h = region
        logical_w, logical_h = self.resolution
        if self.rotation == 0:
            return region
        if self.rotation == 90:
            return (y, logical_w - (x + w), h, w)
        if self.rotation == 180:
            return (logical_w - (x + w), logical_h - (y + h), w, h)
        if self.rotation == 270:
            return (logical_h - (y + h), x, h, w)
        raise ValueError(f"Unsupported rotation: {self.rotation!r}")

    def _set_image(self, image: Image.Image, saturation: float) -> None:
        prepared = self._fit_and_rotate(image)
        try:
            self._inky.set_image(prepared, saturation=saturation)
        except TypeError:
            self._inky.set_image(prepared)

    def show_image(self, image: Image.Image, *, saturation: float = 0.55) -> None:
        """Perform a full-screen refresh."""
        if hasattr(self._inky, "reset_region"):
            self._inky.reset_region()
        self._set_image(image, saturation)
        self._inky.show()

    def show_region(
        self,
        image: Image.Image,
        region: tuple[int, int, int, int],
        *,
        saturation: float = 0.55,
    ) -> None:
        """Perform a partial refresh of `(x, y, w, h)` when supported, resetting region afterward."""
        if not hasattr(self._inky, "set_region") or image.size != self.resolution:
            self.show_image(image, saturation=saturation)
            return

        x, y, w, h = self._rotate_region(region)
        try:
            self._set_image(image, saturation)
            self._inky.set_region(x, y, w, h)
            self._inky.show()
        finally:
            if hasattr(self._inky, "reset_region"):
                self._inky.reset_region()
