"""Weather artwork loader and crisp Pillow vector glyph drawers."""

from __future__ import annotations

from functools import lru_cache
import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageEnhance, ImageOps

from weather_inky.palette import BLACK, BLUE, DARK_BLUE, RED, WHITE, YELLOW

ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "icons"


_DAY_CLOUDY_ICONS = frozenset({"cloudy-day"})
_DAY_PRECIP_OVERCAST_ICONS = frozenset({"snow-day", "rain-day", "mix-day", "fog-day", "storm-day"})


def _grade_day_overcast(img: Image.Image, *, mode: str, preserve_gold: bool = False) -> Image.Image:
    """Grade neutral silver-gray daytime engravings into crisp, non-muddy Spectra 6 tones.

    Spectra 6 has no native gray pigment, so neutral mid-gray skies dither into
    washed-out salt-and-pepper noise. Mapping midtones into clean cool slate-blue
    keeps white snowflakes/rain/clouds razor-sharp while staying much brighter
    than the deep midnight-navy night icons.
    """
    rgb = img.convert("RGB")
    w, h = rgb.size
    src = rgb.load()
    out = Image.new("RGB", (w, h))
    dst = out.load()

    for y in range(h):
        for x in range(w):
            r, g, b = src[x, y]
            if preserve_gold and (r - b) > 35 and r > 120:
                dst[x, y] = (min(255, int(r * 1.1)), min(255, int(g * 1.05)), max(0, int(b * 0.65)))
                continue

            lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
            if mode == "cloudy":
                if lum > 0.86:
                    t = (lum - 0.86) / 0.14
                    v = int(225 + 30 * t)
                    dst[x, y] = (v, v, min(255, v + 4))
                elif lum < 0.38:
                    v = int((lum / 0.38) ** 1.3 * 75)
                    dst[x, y] = (v, v, min(255, int(v * 1.25)))
                else:
                    u = (lum - 0.38) / 0.48
                    dst[x, y] = (
                        int(75 + u * 135),
                        int(88 + u * 135),
                        min(255, int(125 + u * 120)),
                    )
            else:
                if lum > 0.82:
                    t = (lum - 0.82) / 0.18
                    v = int(235 + 20 * t)
                    dst[x, y] = (v, v, 255)
                elif lum < 0.35:
                    v = int((lum / 0.35) ** 1.2 * 65)
                    dst[x, y] = (v, v, min(255, int(v * 1.35)))
                else:
                    u = (lum - 0.35) / 0.47
                    dst[x, y] = (
                        int(68 + u * 88),
                        int(102 + u * 92),
                        min(255, int(172 + u * 78)),
                    )
    return out


def _enhance_art(
    img: Image.Image,
    *,
    icon_name: str,
    color_boost: float,
    contrast: float,
    night_shadow_lift: float,
) -> Image.Image:
    """Boost artwork colour, contrast, and daytime/nighttime Spectra 6 separation."""
    if icon_name in _DAY_CLOUDY_ICONS:
        return _grade_day_overcast(img, mode="cloudy")
    if icon_name in _DAY_PRECIP_OVERCAST_ICONS:
        return _grade_day_overcast(img, mode="precip", preserve_gold=(icon_name == "storm-day"))

    is_night = icon_name.endswith("-night") or "aurora-night" in icon_name or "meteor-night" in icon_name
    out = img
    if is_night and night_shadow_lift > 0.0:
        k = night_shadow_lift
        lut = [
            min(255, round(255.0 * (x + 2.0 * k * x * ((1.0 - x) ** 3))))
            for x in (i / 255.0 for i in range(256))
        ]
        out = out.point(lut * 3)
    if contrast != 1.0:
        out = ImageEnhance.Contrast(out).enhance(contrast)
    if color_boost != 1.0:
        out = ImageEnhance.Color(out).enhance(color_boost)
    return out


@lru_cache(maxsize=96)
def load_weather_art(
    icon_name: str,
    size: tuple[int, int],
    *,
    color_boost: float = 1.35,
    contrast: float = 1.12,
    night_shadow_lift: float = 0.15,
) -> Image.Image:
    """Load, aspect-fit, and colour-enhance a copied engraving icon JPEG for Spectra 6."""
    path = ASSETS_DIR / f"{icon_name}.jpg"
    if not path.is_file():
        icon_name = "cloudy-day"
        path = ASSETS_DIR / "cloudy-day.jpg"
    with Image.open(path) as img:
        rgb = img.convert("RGB")
        fitted = rgb.copy() if rgb.size == size else ImageOps.fit(rgb, size, method=Image.Resampling.LANCZOS)
        return _enhance_art(
            fitted,
            icon_name=icon_name,
            color_boost=color_boost,
            contrast=contrast,
            night_shadow_lift=night_shadow_lift,
        )


def draw_wind_arrow(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    size: int,
    direction_deg: float | None,
    color: tuple[int, int, int] = BLUE,
) -> None:
    """Draw a wind-direction arrow pointing where the wind blows TO (deg + 180)."""
    if direction_deg is None:
        return
    rad = math.radians((float(direction_deg) + 180.0) % 360.0)
    # Screen coordinates: 0 deg = North (up = -y), 90 deg = East (+x).
    sin_a = math.sin(rad)
    cos_a = -math.cos(rad)

    def _rot(lx: float, ly: float) -> tuple[float, float]:
        # Local frame: (0, +1) is arrow tip (forward), (+1, 0) is perpendicular.
        return (
            cx + ly * sin_a + lx * (-cos_a),
            cy + ly * cos_a + lx * sin_a,
        )

    r = size * 0.46
    tail = _rot(0.0, -r * 0.85)
    tip = _rot(0.0, r)
    shaft_end = _rot(0.0, r * 0.25)
    left = _rot(-r * 0.55, r * 0.1)
    right = _rot(r * 0.55, r * 0.1)
    notch = _rot(0.0, r * 0.35)

    draw.line([tail, shaft_end], fill=color, width=max(2, size // 8))
    draw.polygon([tip, left, notch, right], fill=color)


def draw_moon_phase(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    radius: int,
    phase_days: float | None,
) -> None:
    """Draw a clean geometric golden moon disc on astral's 0..28 phase scale."""
    cycle = 28.0
    p = (((phase_days or 0.0) % cycle) + cycle) % cycle
    f = p / cycle

    # Vivid royal-navy disc with crisp blue/black rim so the gold moon pops on e-ink.
    outer_r = radius + 1
    draw.ellipse(
        (cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r),
        fill=DARK_BLUE,
        outline=BLACK,
        width=1,
    )

    if p < 1.0 or p >= 27.0:
        return  # New Moon

    gold = YELLOW
    if 13.0 <= p <= 15.0:
        draw.ellipse(
            (cx - radius + 1, cy - radius + 1, cx + radius - 1, cy + radius - 1),
            fill=gold,
        )
        return

    # Horizontal scanline fill for crisp crescent/gibbous terminator without artifacts.
    r_inner = radius - 1
    cos_phase = math.cos(f * 2.0 * math.pi)
    waxing = f <= 0.5
    for dy in range(-r_inner, r_inner + 1):
        half_w = math.sqrt(max(0.0, r_inner * r_inner - dy * dy))
        term_x = half_w * cos_phase
        if waxing:
            # Right limb lit from term_x .. +half_w
            x0 = cx + term_x
            x1 = cx + half_w
        else:
            # Left limb lit from -half_w .. -term_x
            x0 = cx - half_w
            x1 = cx - term_x
        if x1 >= x0:
            draw.line((x0, cy + dy, x1, cy + dy), fill=gold, width=1)


def draw_snowflake(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    radius: float,
    color: tuple[int, int, int] = BLUE,
    width: int = 1,
) -> None:
    """Draw a crisp 6-arm snowflake icon."""
    for i in range(3):
        ang = math.radians(i * 60.0 + 30.0)
        dx = math.cos(ang) * radius
        dy = math.sin(ang) * radius
        draw.line((cx - dx, cy - dy, cx + dx, cy + dy), fill=color, width=width)


def draw_sun_marker(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    *,
    is_sunrise: bool,
    color: tuple[int, int, int] = (200, 120, 0),
) -> None:
    """Draw a tiny horizon + half-sun + up/down arrow for the 48h astro rail."""
    # Horizon line
    draw.line((cx - 7, cy + 2, cx + 7, cy + 2), fill=BLACK, width=1)
    # Half sun above horizon
    draw.pieslice((cx - 4, cy - 2, cx + 4, cy + 6), start=180, end=360, fill=YELLOW, outline=color)
    # Tiny arrow beside/above sun
    ax = cx + 6
    if is_sunrise:
        draw.line((ax, cy + 1, ax, cy - 5), fill=color, width=1)
        draw.polygon([(ax, cy - 6), (ax - 2, cy - 3), (ax + 2, cy - 3)], fill=color)
    else:
        draw.line((ax, cy - 5, ax, cy + 1), fill=BLUE, width=1)
        draw.polygon([(ax, cy + 2), (ax - 2, cy - 1), (ax + 2, cy - 1)], fill=BLUE)


def draw_alert_glyph(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    size: int,
    icon_key: str,
    *,
    fg: tuple[int, int, int] = WHITE,
    bg: tuple[int, int, int] = RED,
) -> None:
    """Draw a compact vector hazard/opportunity glyph inside `(x, y, size, size)`."""
    cx = x + size / 2.0
    cy = y + size / 2.0
    r = size * 0.42

    if icon_key == "winter":
        draw_snowflake(draw, cx, cy, r, color=fg, width=2)
    elif icon_key == "aurora":
        # Stylized sweeping ribbon
        pts = [
            (x + 2, y + size - 3),
            (cx - 2, y + 4),
            (cx + 2, y + size - 5),
            (x + size - 2, y + 3),
        ]
        draw.line(pts, fill=fg, width=2)
    elif icon_key == "meteor":
        # 4-point star + tail
        draw.line((x + 2, y + size - 3, cx + 2, cy - 2), fill=fg, width=2)
        draw.polygon(
            [(cx + 3, cy - 5), (cx + 5, cy - 2), (cx + 3, cy + 1), (cx + 1, cy - 2)],
            fill=fg,
        )
    elif icon_key == "wind":
        for dy in (-3, 0, 3):
            draw.line((x + 2, cy + dy, x + size - 3, cy + dy), fill=fg, width=2)
    elif icon_key == "fire":
        draw.polygon(
            [(cx, y + 1), (x + size - 3, cy + 2), (cx, y + size - 1), (x + 3, cy + 2)],
            fill=fg,
        )
    elif icon_key == "storm":
        draw.polygon(
            [(cx + 1, y + 1), (cx - 4, cy + 1), (cx, cy + 1), (cx - 2, y + size - 1), (cx + 4, cy - 1), (cx, cy - 1)],
            fill=fg,
        )
    else:
        # Classic warning triangle with exclamation mark
        draw.polygon([(cx, y + 1), (x + size - 1, y + size - 1), (x + 1, y + size - 1)], outline=fg, width=2)
        draw.line((cx, y + 5, cx, y + size - 6), fill=fg, width=2)
        draw.rectangle((cx - 1, y + size - 4, cx + 1, y + size - 2), fill=fg)
