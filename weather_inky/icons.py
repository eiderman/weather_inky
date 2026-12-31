"""Weather artwork loader and crisp Pillow vector glyph drawers."""

from __future__ import annotations

from functools import lru_cache
import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from weather_inky.palette import BLACK, BLUE, DARK_BLUE, RED, WHITE, YELLOW

ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "icons"


_DAY_CLEAR_ICONS = frozenset({"clear-day", "partly-cloudy-day"})
_DAY_CLOUDY_ICONS = frozenset({"cloudy-day"})
_DAY_FOG_ICONS = frozenset({"fog-day"})
_DAY_PRECIP_OVERCAST_ICONS = frozenset({"snow-day", "rain-day", "mix-day", "storm-day"})


def _grade_day_clear(
    img: Image.Image,
    *,
    color_boost: float,
    contrast: float,
    sky_lift: float = 0.20,
) -> Image.Image:
    """Keep clear/partly-cloudy daytime skies airy blue on Spectra 6 without crushing them dark.

    Applying global contrast + color boost to light sky-blue pixels pushes them
    toward Spectra 6's dark royal blue (~90% blue / 10% white dither), making
    daytime tiles read too close to night on reflective e-ink. Sharpening and
    boosting the sun/cloud artwork while gently lifting sky-blue pixels keeps
    the sky around ~40% white / 60% blue with crisp woodcut rays at both hero
    (238x178) and forecast-tile (122x86) scales.
    """
    sharp = img.convert("RGB").filter(ImageFilter.UnsharpMask(radius=0.9, percent=140, threshold=2))
    boosted = sharp
    if contrast != 1.0:
        boosted = ImageEnhance.Contrast(boosted).enhance(contrast)
    if color_boost != 1.0:
        boosted = ImageEnhance.Color(boosted).enhance(color_boost)

    w, h = sharp.size
    sp = sharp.load()
    bp = boosted.load()
    out = Image.new("RGB", (w, h))
    op = out.load()

    for y in range(h):
        for x in range(w):
            r, g, b = sp[x, y]
            blue_excess = min(b - r, (b - g) * 1.4)
            if blue_excess > 35:
                t = min(1.0, (blue_excess - 35.0) / 55.0)
                lr = int(r + (255 - r) * sky_lift)
                lg = int(g + (255 - g) * sky_lift)
                lb = int(b + (255 - b) * (sky_lift * 0.65))
                br, bg, bb = bp[x, y]
                op[x, y] = (
                    int(br * (1.0 - t) + lr * t),
                    int(bg * (1.0 - t) + lg * t),
                    int(bb * (1.0 - t) + lb * t),
                )
            else:
                op[x, y] = bp[x, y]
    return out


def _grade_day_overcast(img: Image.Image, *, mode: str, preserve_gold: bool = False) -> Image.Image:
    """Grade daytime silver-gray engravings into bright daylight cream + bold blue precip.

    Night icons own deep midnight-navy blue on Spectra 6. Giving daytime clouds
    and precip a bright warm daylight cream/white backdrop with crisp black
    woodblock cloud outlines and vivid royal-blue snowflakes/rain streaks creates
    instant Day-vs-Night separation and maximum contrast even at 122x86.
    """
    sharp = img.convert("RGB").filter(ImageFilter.UnsharpMask(radius=1.1, percent=220, threshold=2))
    w, h = sharp.size
    src = sharp.load()
    out = Image.new("RGB", (w, h))
    dst = out.load()

    cloud_band_h = int(h * 0.31)
    for y in range(h):
        in_cloud_band = y < cloud_band_h
        for x in range(w):
            r, g, b = src[x, y]
            if preserve_gold and (r - b) > 35 and r > 120:
                # Vivid golden lightning bolt outlined cleanly against daylight storm sky
                dst[x, y] = (240, 180, 0)
                continue

            lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
            if mode == "cloudy":
                if lum < 0.52:
                    dst[x, y] = (0, 0, 0)
                elif lum > 0.78:
                    dst[x, y] = (255, 255, 255)
                else:
                    u = (lum - 0.52) / 0.26
                    # Subtle warm sunlit parchment shading on bright white cloud billows
                    dst[x, y] = (
                        int(215 + u * 40),
                        int(208 + u * 44),
                        int(145 + u * 90),
                    )
            else:
                # snow-day / rain-day / mix-day / storm-day:
                # Top cloud bank = crisp black woodcut + bright white cloud billows.
                # Sky below = bright warm cream daylight + vivid royal-BLUE snow/rain!
                if in_cloud_band:
                    if lum < 0.36:
                        dst[x, y] = (0, 0, 0)
                    elif lum > 0.72:
                        dst[x, y] = (255, 255, 255)
                    else:
                        u = (lum - 0.36) / 0.36
                        dst[x, y] = (
                            int(175 + u * 80),
                            int(180 + u * 75),
                            int(190 + u * 65),
                        )
                else:
                    if lum > 0.73:
                        # Falling snow / rain streaks pop in crisp solid royal BLUE
                        dst[x, y] = (18, 76, 206)
                    elif lum < 0.24:
                        dst[x, y] = (0, 0, 0)
                    else:
                        u = (lum - 0.24) / 0.49
                        # Bright warm daylight cream-yellow sky (unmistakably DAY!)
                        dst[x, y] = (
                            int(242 + u * 13),
                            int(238 + u * 16),
                            int(184 + u * 54),
                        )
    return out


def _grade_day_fog(img: Image.Image) -> Image.Image:
    """Grade daytime fog woodcut into crisp black wave lines over bright white/cream mist bands.

    The source `fog-day.jpg` has delicate horizontal lines and light gray bands that
    sit mostly above 0.5 luminance after downscaling, causing simple luminance
    thresholding to wash out to a nearly blank white tile on Spectra 6. Using local
    background subtraction preserves the wavy mist lines in pure black at both
    hero (238x178) and forecast-tile (122x86) sizes while a smoothed band mask
    keeps the alternating bright white and warm daylight cream bands legible without
    neutral-gray rainbow speckle.
    """
    rgb = img.convert("RGB")
    w, h = rgb.size
    gray = ImageOps.grayscale(rgb)
    band_gray = gray.filter(ImageFilter.GaussianBlur(radius=max(1.8, w / 65.0)))
    sharp = gray.filter(ImageFilter.UnsharpMask(radius=1.0, percent=240, threshold=2))
    local_bg = gray.filter(ImageFilter.GaussianBlur(radius=max(1.6, w / 80.0)))

    bp = band_gray.load()
    sp = sharp.load()
    lp = local_bg.load()
    gp = gray.load()
    out = Image.new("RGB", (w, h))
    op = out.load()

    # Slightly tighter local contrast threshold on compact tiles keeps wave lines intact.
    diff_cut = 0.065 if w >= 180 else 0.047
    sharp_cut = 0.44 if w >= 180 else 0.50

    for y in range(h):
        for x in range(w):
            band_lum = bp[x, y] / 255.0
            diff = (lp[x, y] - gp[x, y]) / 255.0
            sharp_lum = sp[x, y] / 255.0
            if diff > diff_cut or sharp_lum < sharp_cut:
                op[x, y] = (0, 0, 0)
            elif band_lum > 0.85:
                op[x, y] = (255, 255, 255)
            elif band_lum < 0.65:
                # Grounding lower mist bank (warm muted tone; avoids Spectra 6 red/blue speckle).
                op[x, y] = (158, 160, 134)
            else:
                op[x, y] = (246, 234, 166)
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
    if icon_name in _DAY_CLEAR_ICONS:
        return _grade_day_clear(img, color_boost=color_boost, contrast=contrast)
    if icon_name in _DAY_CLOUDY_ICONS:
        return _grade_day_overcast(img, mode="cloudy")
    if icon_name in _DAY_FOG_ICONS:
        return _grade_day_fog(img)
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
    """Draw a solid-polygon wind arrow pointing where wind blows TO (deg + 180).

    Uses a single filled polygon with a sturdy shaft so diagonal angles never
    drop thin line pixels under Spectra 6 quantization.
    """
    if direction_deg is None:
        return
    rad = math.radians((float(direction_deg) + 180.0) % 360.0)
    sin_a = math.sin(rad)
    cos_a = -math.cos(rad)

    def _rot(lx: float, ly: float) -> tuple[float, float]:
        return (
            cx + ly * sin_a + lx * (-cos_a),
            cy + ly * cos_a + lx * sin_a,
        )

    r = size * 0.48
    hw = max(1.9, size * 0.11)
    pts = [
        _rot(-hw, -r * 0.88),
        _rot(hw, -r * 0.88),
        _rot(hw, r * 0.12),
        _rot(r * 0.62, r * 0.02),
        _rot(0.0, r),
        _rot(-r * 0.62, r * 0.02),
        _rot(-hw, r * 0.12),
    ]
    draw.polygon(pts, fill=color)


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
    """Draw a bold 6-arm snowflake using filled polygon bars so diagonal arms stay unbroken."""
    hw = 0.85 if radius < 6.0 else max(1.5, radius * 0.19)
    for i in range(3):
        ang = math.radians(i * 60.0 + 30.0)
        dx, dy = math.cos(ang), math.sin(ang)
        px, py = -dy * hw, dx * hw
        draw.polygon(
            [
                (cx - dx * radius - px, cy - dy * radius - py),
                (cx - dx * radius + px, cy - dy * radius + py),
                (cx + dx * radius + px, cy + dy * radius + py),
                (cx + dx * radius - px, cy + dy * radius - py),
            ],
            fill=color,
        )
        if radius >= 7.0:
            for sign in (-1.0, 1.0):
                bx = cx + sign * dx * radius * 0.62
                by = cy + sign * dy * radius * 0.62
                for side in (-1.0, 1.0):
                    bang = ang + side * math.radians(48.0)
                    bdx, bdy = math.cos(bang) * radius * 0.36, math.sin(bang) * radius * 0.36
                    draw.line((bx, by, bx + sign * bdx, by + sign * bdy), fill=color, width=2)
    hub = 1.0 if radius < 6.0 else max(1.8, radius * 0.28)
    draw.ellipse((cx - hub, cy - hub, cx + hub, cy + hub), fill=color)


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
