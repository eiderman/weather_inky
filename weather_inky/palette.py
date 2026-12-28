"""Spectra 6 color palette, font loading, and e-ink dither simulation."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

# Canvas dimensions for Inky Impression 7.3" Spectra 6.
WIDTH = 800
HEIGHT = 480

# Native Spectra 6-friendly crisp colors (minimal dithering for text & lines).
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
RED = (205, 22, 22)
DARK_RED = (165, 16, 16)
BLUE = (18, 76, 196)
DARK_BLUE = (14, 48, 130)
GREEN = (18, 138, 52)
YELLOW = (255, 224, 0)
AMBER = (224, 140, 12)
ORANGE = (224, 84, 12)
DARK_GRAY = (64, 72, 82)
MID_GRAY = (120, 128, 138)
LIGHT_GRAY = (214, 220, 228)

# Soft area tints designed to dither cleanly and vibrantly on Spectra 6.
DAY_TINT = (255, 236, 152)
NIGHT_TINT = (206, 224, 248)
ALERT_HAZARD_TINT = (254, 212, 212)
ALERT_ADVISORY_TINT = (255, 234, 150)
ALERT_OPP_TINT = (204, 244, 214)

# Precip probability shades of blue (0..100%).
PRECIP_NONE = WHITE
PRECIP_LOW = (184, 214, 252)      # 15-39%
PRECIP_MED = (96, 152, 238)       # 40-69%
PRECIP_HIGH = (20, 74, 206)       # 70-100%

# NWS wind-only gust tier colors.
WIND_COLORS: dict[str, tuple[int, int, int] | None] = {
    "calm": None,
    "breezy": (255, 224, 0),      # 15-19 mph
    "gusty": (232, 154, 16),      # 20-24 mph
    "windy": (228, 86, 16),       # 25-34 mph
    "strong": (208, 22, 22),      # 35+ mph
}

# Approximate physical Spectra 6 reflectance pigments for realistic dither preview.
SPECTRA6_PREVIEW_RGB = (
    (20, 20, 22),      # Black
    (242, 242, 238),   # White
    (240, 208, 36),    # Yellow
    (190, 34, 34),     # Red
    (28, 74, 168),     # Blue
    (36, 132, 62),     # Green
)

_REGULAR_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)

_BOLD_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)


@lru_cache(maxsize=64)
def load_font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load a crisp sans-serif TrueType font, preferring Pimoroni/system fonts."""
    try:
        if bold:
            from font_source_sans_pro import SourceSansProBold

            return ImageFont.truetype(SourceSansProBold, size)
        from font_source_sans_pro import SourceSansProSemibold

        return ImageFont.truetype(SourceSansProSemibold, size)
    except Exception:
        pass

    candidates = _BOLD_FONT_CANDIDATES if bold else _REGULAR_FONT_CANDIDATES
    for candidate in candidates:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                continue

    return ImageFont.load_default()


def precip_prob_color(prob: float | None) -> tuple[int, int, int]:
    """Map precipitation probability (0-100) to shades of blue."""
    if prob is None or prob < 15:
        return PRECIP_NONE
    if prob < 40:
        return PRECIP_LOW
    if prob < 70:
        return PRECIP_MED
    return PRECIP_HIGH


def truncate_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
) -> str:
    """Truncate `text` with an ellipsis so it fits within `max_width` pixels."""
    if max_width <= 0:
        return ""
    bbox = draw.textbbox((0, 0), text, font=font)
    if bbox[2] - bbox[0] <= max_width:
        return text
    out = text
    while len(out) > 1:
        out = out[:-1]
        cand = out.rstrip() + "…"
        bbox = draw.textbbox((0, 0), cand, font=font)
        if bbox[2] - bbox[0] <= max_width:
            return cand
    return "…"


def crisp_draw(image: Image.Image) -> ImageDraw.ImageDraw:
    """Create an ImageDraw with 1-bit font rasterization to prevent e-ink text dithering.

    Anti-aliased gray edges on small TrueType fonts turn into speckled rainbow
    noise under Spectra 6 Floyd-Steinberg dithering. `fontmode = "1"` keeps
    every glyph pixel pure solid colour (black, blue, red, green, white).
    """
    draw = ImageDraw.Draw(image)
    draw.fontmode = "1"
    return draw


def draw_outlined_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    *,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int] = WHITE,
    stroke_fill: tuple[int, int, int] = BLACK,
    stroke_width: int = 2,
    anchor: str = "la",
) -> None:
    """Draw high-contrast text with a crisp outline over artwork."""
    draw.text(
        xy,
        text,
        font=font,
        fill=fill,
        stroke_width=stroke_width,
        stroke_fill=stroke_fill,
        anchor=anchor,
    )


def simulate_spectra6(image: Image.Image) -> Image.Image:
    """Simulate 6-color Spectra 6 Floyd-Steinberg dithering for local visual QA."""
    pal_img = Image.new("P", (1, 1))
    flat_palette: list[int] = []
    for rgb in SPECTRA6_PREVIEW_RGB:
        flat_palette.extend(rgb)
    # Pad palette to 256 RGB entries.
    flat_palette.extend([0, 0, 0] * (256 - len(SPECTRA6_PREVIEW_RGB)))
    pal_img.putpalette(flat_palette)
    quantized = image.convert("RGB").quantize(
        palette=pal_img,
        dither=Image.Dither.FLOYDSTEINBERG,
    )
    return quantized.convert("RGB")
