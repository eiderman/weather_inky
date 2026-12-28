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

_BUNDLED_UBUNTU_FONT = Path(__file__).resolve().parent / "assets" / "fonts" / "Ubuntu[wdth,wght].ttf"

_REGULAR_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/ubuntu/Ubuntu[wdth,wght].ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)

_BOLD_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/ubuntu/Ubuntu[wdth,wght].ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)


def _load_ubuntu_var(path: Path, size: int, *, bold: bool) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(path), size)
    # Use Bold for headings/values and Medium for secondary text so strokes stay warm and sturdy on e-ink.
    target_weight = "Bold" if bold else "Medium"
    try:
        font.set_variation_by_name(target_weight)
    except Exception:
        try:
            font.set_variation_by_axes([100, 700 if bold else 500])
        except Exception:
            pass
    return font


@lru_cache(maxsize=64)
def load_font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load the bundled friendly Ubuntu humanist sans font, with system fallbacks."""
    if _BUNDLED_UBUNTU_FONT.is_file():
        try:
            return _load_ubuntu_var(_BUNDLED_UBUNTU_FONT, size, bold=bold)
        except OSError:
            pass

    candidates = _BOLD_FONT_CANDIDATES if bold else _REGULAR_FONT_CANDIDATES
    for candidate in candidates:
        p = Path(candidate)
        if p.is_file():
            try:
                if "Ubuntu[" in p.name:
                    return _load_ubuntu_var(p, size, bold=bold)
                return ImageFont.truetype(str(p), size)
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


class CrispDraw(ImageDraw.ImageDraw):
    """ImageDraw subclass that keeps humanist curves smooth while eliminating e-ink dither halos.

    Renders text via FreeType's smooth anti-aliased rasterizer onto a tight alpha
    mask and thresholds coverage (`>= 130`) before pasting solid `fill` pixels.
    This preserves friendly font proportions/kerning without leaving gray edge
    pixels that Floyd-Steinberg would turn into rainbow speckles on Spectra 6.
    """

    def __init__(self, image: Image.Image, *, alpha_threshold: int = 130) -> None:
        super().__init__(image)
        self._target_image = image
        self._alpha_threshold = alpha_threshold

    def text(
        self,
        xy,
        text,
        fill=None,
        font=None,
        anchor=None,
        spacing=4,
        align="left",
        direction=None,
        features=None,
        language=None,
        stroke_width=0,
        stroke_fill=None,
        embedded_color=False,
        *args,
        **kwargs,
    ) -> None:
        if not text or stroke_width or embedded_color or fill is None:
            super().text(
                xy,
                text,
                fill=fill,
                font=font,
                anchor=anchor,
                spacing=spacing,
                align=align,
                direction=direction,
                features=features,
                language=language,
                stroke_width=stroke_width,
                stroke_fill=stroke_fill,
                embedded_color=embedded_color,
                *args,
                **kwargs,
            )
            return

        bbox = self.textbbox(
            xy,
            text,
            font=font,
            anchor=anchor,
            spacing=spacing,
            align=align,
            direction=direction,
            features=features,
            language=language,
        )
        pad = 2
        x0 = max(0, int(bbox[0]) - pad)
        y0 = max(0, int(bbox[1]) - pad)
        x1 = min(self._target_image.width, int(bbox[2]) + pad)
        y1 = min(self._target_image.height, int(bbox[3]) + pad)
        if x1 <= x0 or y1 <= y0:
            return

        mask = Image.new("L", (x1 - x0, y1 - y0), 0)
        md = ImageDraw.Draw(mask)
        md.text(
            (xy[0] - x0, xy[1] - y0),
            text,
            fill=255,
            font=font,
            anchor=anchor,
            spacing=spacing,
            align=align,
            direction=direction,
            features=features,
            language=language,
        )
        thresh = self._alpha_threshold
        bw = mask.point(lambda a: 255 if a >= thresh else 0)
        self._target_image.paste(fill, (x0, y0), bw)


def crisp_draw(image: Image.Image) -> CrispDraw:
    """Create a Spectra-6-friendly drawing context with crisp, halo-free text."""
    return CrispDraw(image)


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
