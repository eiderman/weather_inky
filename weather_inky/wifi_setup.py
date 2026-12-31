"""Standalone helper for running balena-os/wifi-connect with an e-ink prompt.

Kept free of project-specific imports so it can be reused directly in other
Raspberry Pi display projects.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
from typing import Callable

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

WIFI_CONNECT_BIN_CANDIDATES = (
    "/usr/local/sbin/wifi-connect-wrapper",
    "/usr/local/sbin/wifi-connect",
    "/usr/sbin/wifi-connect",
    "/usr/bin/wifi-connect",
)
WIFI_CONNECT_UI_CANDIDATES = (
    "/usr/local/share/wifi-connect/ui",
    "/usr/share/wifi-connect/ui",
)
DEFAULT_ACTIVITY_TIMEOUT = 300
_PASSPHRASE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789"
_FALLBACK_FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)
_MONO_FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
)


@dataclass(frozen=True)
class WifiSetupCredentials:
    """Temporary AP credentials displayed while wifi-connect is active."""

    ssid: str
    passphrase: str
    timeout_seconds: int = DEFAULT_ACTIVITY_TIMEOUT


def find_wifi_connect() -> str | None:
    """Return the path to the `wifi-connect` wrapper or binary, or None if not installed."""
    wrapper = Path("/usr/local/sbin/wifi-connect-wrapper")
    if wrapper.is_file() and os.access(wrapper, os.X_OK):
        return str(wrapper)
    found = shutil.which("wifi-connect-wrapper")
    if found:
        return found
    found = shutil.which("wifi-connect")
    if found:
        return found
    for candidate in WIFI_CONNECT_BIN_CANDIDATES:
        path = Path(candidate)
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


def find_wifi_connect_ui_dir() -> str | None:
    """Return the path to the `wifi-connect` web UI directory if present."""
    for candidate in WIFI_CONNECT_UI_CANDIDATES:
        if Path(candidate).is_dir():
            return candidate
    return None


def default_ssid(prefix: str = "Setup") -> str:
    """Build a short, recognizable SSID (<= 32 UTF-8 bytes)."""
    hostname = socket.gethostname().split(".")[0] or "device"
    raw = f"{prefix}-{hostname}-WiFi"
    encoded = raw.encode("utf-8")[:32]
    return encoded.decode("utf-8", errors="ignore")


def generate_passphrase(groups: int = 3, group_size: int = 4) -> str:
    """Generate a readable WPA2 passphrase (default format: XXXX-XXXX-XXXX)."""
    parts = [
        "".join(secrets.choice(_PASSPHRASE_ALPHABET) for _ in range(group_size))
        for _ in range(groups)
    ]
    return "-".join(parts)


def create_credentials(
    *,
    prefix: str = "Setup",
    ssid: str | None = None,
    passphrase: str | None = None,
    timeout_seconds: int = DEFAULT_ACTIVITY_TIMEOUT,
) -> WifiSetupCredentials:
    """Create credentials for a wifi-connect captive-portal session."""
    return WifiSetupCredentials(
        ssid=ssid if ssid else default_ssid(prefix),
        passphrase=passphrase if passphrase else generate_passphrase(),
        timeout_seconds=timeout_seconds,
    )


def build_wifi_connect_command(
    binary: str,
    credentials: WifiSetupCredentials,
    *,
    ui_dir: str | None = None,
    use_sudo: bool | None = None,
) -> list[str]:
    """Build the command list used to invoke `wifi-connect`."""
    if use_sudo is None:
        use_sudo = os.geteuid() != 0

    cmd: list[str] = ["sudo", "-n"] if use_sudo else []
    cmd.extend(
        [
            binary,
            "--portal-ssid",
            credentials.ssid,
            "--portal-passphrase",
            credentials.passphrase,
        ]
    )
    if ui_dir:
        cmd.extend(["--ui-directory", ui_dir])
    if credentials.timeout_seconds > 0:
        cmd.extend(["--activity-timeout", str(credentials.timeout_seconds)])
    return cmd


def _load_font(
    size: int,
    *,
    monospace: bool = False,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if not monospace:
        try:
            from font_source_sans_pro import SourceSansProSemibold

            return ImageFont.truetype(SourceSansProSemibold, size)
        except Exception:
            pass

    paths = _MONO_FONT_PATHS + _FALLBACK_FONT_PATHS if monospace else _FALLBACK_FONT_PATHS
    for font_path in paths:
        if Path(font_path).is_file():
            try:
                return ImageFont.truetype(font_path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    start_size: int,
    *,
    min_size: int = 16,
    monospace: bool = False,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    size = start_size
    while size >= min_size:
        font = _load_font(size, monospace=monospace)
        bbox = draw.textbbox((0, 0), text, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            return font
        size -= 2
    return _load_font(min_size, monospace=monospace)


def _draw_crisp_text(
    image: Image.Image,
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    *,
    fill: tuple[int, int, int],
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    anchor: str,
    alpha_threshold: int = 130,
) -> None:
    """Render alpha-thresholded text so Spectra 6 dithering leaves no gray halos."""
    if not text:
        return
    bbox = draw.textbbox(xy, text, font=font, anchor=anchor)
    pad = 2
    x0 = max(0, int(bbox[0]) - pad)
    y0 = max(0, int(bbox[1]) - pad)
    x1 = min(image.width, int(bbox[2]) + pad)
    y1 = min(image.height, int(bbox[3]) + pad)
    if x1 <= x0 or y1 <= y0:
        return
    mask = Image.new("L", (x1 - x0, y1 - y0), 0)
    md = ImageDraw.Draw(mask)
    md.text((xy[0] - x0, xy[1] - y0), text, fill=255, font=font, anchor=anchor)
    bw = mask.point(lambda a: 255 if a >= alpha_threshold else 0)
    image.paste(fill, (x0, y0), bw)


def render_wifi_setup_screen(
    resolution: tuple[int, int],
    credentials: WifiSetupCredentials,
    *,
    title: str = "Wi-Fi Setup",
) -> Image.Image:
    """Render a high-contrast setup screen showing the temporary AP SSID and password."""
    width, height = resolution
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    margin = max(24, width // 18)
    header_h = max(56, min(88, height // 6))

    # Solid black header bar for instant readability from across a room.
    draw.rectangle((0, 0, width - 1, header_h - 1), fill=(0, 0, 0))
    title_font = _load_font(max(24, int(header_h * 0.48)))
    _draw_crisp_text(
        img,
        draw,
        (width // 2, header_h // 2),
        title,
        fill=(255, 255, 255),
        font=title_font,
        anchor="mm",
    )

    body_top = header_h + max(20, height // 24)
    footer_h = max(52, height // 8)
    available_h = max(160, height - body_top - footer_h)

    subtitle_text = "Join this temporary Wi-Fi network:"
    subtitle_start = max(18, min(28, int(min(width, height) * 0.048)))
    subtitle_font = _fit_font(
        draw,
        subtitle_text,
        width - (margin * 2),
        subtitle_start,
        min_size=14,
    )
    subtitle_bbox = draw.textbbox((0, 0), subtitle_text, font=subtitle_font)
    subtitle_h = subtitle_bbox[3] - subtitle_bbox[1]
    _draw_crisp_text(
        img,
        draw,
        (margin, body_top),
        subtitle_text,
        fill=(0, 0, 0),
        font=subtitle_font,
        anchor="lt",
    )

    cards_top = body_top + subtitle_h + max(20, height // 26)
    card_gap = max(18, available_h // 14)
    card_h = max(78, min(140, (available_h - subtitle_h - card_gap - 24) // 2))
    card_inner_w = width - (margin * 2) - 36

    label_size = max(16, min(22, int(card_h * 0.24)))
    label_font = _load_font(label_size)
    value_start = max(24, min(46, int(card_h * 0.44)))

    cards = (
        ("NETWORK (SSID)", credentials.ssid, False),
        ("PASSWORD", credentials.passphrase, True),
    )
    for idx, (label, value, is_mono) in enumerate(cards):
        y0 = cards_top + idx * (card_h + card_gap)
        y1 = y0 + card_h
        draw.rectangle(
            (margin, y0, width - margin, y1),
            fill=(255, 255, 255),
            outline=(0, 0, 0),
            width=3,
        )
        _draw_crisp_text(
            img,
            draw,
            (margin + 18, y0 + 12),
            label,
            fill=(0, 0, 0),
            font=label_font,
            anchor="lt",
        )
        value_font = _fit_font(
            draw,
            value,
            card_inner_w,
            value_start,
            monospace=is_mono,
        )
        _draw_crisp_text(
            img,
            draw,
            (margin + 18, y1 - max(14, card_h // 6)),
            value,
            fill=(0, 0, 0),
            font=value_font,
            anchor="lb",
        )

    footer_start = max(15, min(21, int(min(width, height) * 0.036)))
    if credentials.timeout_seconds > 0:
        minutes = max(1, round(credentials.timeout_seconds / 60))
        footer = f"Setup page opens automatically. Exits after {minutes} min idle."
        footer_lines = (
            "Setup page opens automatically.",
            f"Exits after {minutes} min idle.",
        )
    else:
        footer = "Setup page opens automatically once connected."
        footer_lines = (
            "Setup page opens automatically",
            "once connected.",
        )

    max_footer_w = width - (margin * 2)
    single_font = _load_font(footer_start)
    single_bbox = draw.textbbox((0, 0), footer, font=single_font)
    if (single_bbox[2] - single_bbox[0]) <= max_footer_w:
        _draw_crisp_text(
            img,
            draw,
            (width // 2, height - max(18, footer_h // 2)),
            footer,
            fill=(0, 0, 0),
            font=single_font,
            anchor="mm",
        )
    else:
        longest_line = max(footer_lines, key=len)
        footer_font = _fit_font(draw, longest_line, max_footer_w, footer_start, min_size=14)
        line_bbox = draw.textbbox((0, 0), longest_line, font=footer_font)
        line_step = int((line_bbox[3] - line_bbox[1]) * 1.45)
        center_y = height - max(28, footer_h // 2)
        _draw_crisp_text(
            img,
            draw,
            (width // 2, center_y - line_step // 2),
            footer_lines[0],
            fill=(0, 0, 0),
            font=footer_font,
            anchor="mm",
        )
        _draw_crisp_text(
            img,
            draw,
            (width // 2, center_y + line_step // 2),
            footer_lines[1],
            fill=(0, 0, 0),
            font=footer_font,
            anchor="mm",
        )
    return img


def run_wifi_connect(
    credentials: WifiSetupCredentials,
    *,
    binary: str | None = None,
    ui_dir: str | None = None,
    use_sudo: bool | None = None,
    should_stop: Callable[[], bool] | None = None,
    poll_interval: float = 0.25,
) -> bool:
    """Launch `wifi-connect` and wait until it exits or `should_stop()` becomes True.

    Returns True on exit code 0, False if not installed, terminated, or failed.
    """
    resolved_bin = binary if binary is not None else find_wifi_connect()
    if not resolved_bin:
        logger.info("wifi-connect is not installed; skipping Wi-Fi setup portal")
        return False

    resolved_ui = ui_dir if ui_dir is not None else find_wifi_connect_ui_dir()
    cmd = build_wifi_connect_command(
        resolved_bin,
        credentials,
        ui_dir=resolved_ui,
        use_sudo=use_sudo,
    )
    # Redact passphrase when logging the command line.
    safe_cmd = [
        "***" if i > 0 and cmd[i - 1] == "--portal-passphrase" else part
        for i, part in enumerate(cmd)
    ]
    logger.info("Starting wifi-connect: %s", " ".join(safe_cmd))

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except OSError as exc:
        logger.error("Failed to launch wifi-connect: %s", exc)
        return False

    try:
        while True:
            try:
                _stdout, stderr = proc.communicate(timeout=poll_interval)
                break
            except subprocess.TimeoutExpired:
                if should_stop is not None and should_stop():
                    logger.info("Stopping wifi-connect due to shutdown request")
                    proc.terminate()
                    try:
                        _stdout, stderr = proc.communicate(timeout=5.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        _stdout, stderr = proc.communicate()
                    return False
    except Exception:
        proc.kill()
        proc.wait()
        raise

    if proc.returncode != 0:
        detail = (stderr or "").strip()
        if "a password is required" in detail.lower():
            logger.error(
                "wifi-connect requires passwordless sudo. Run scripts/install-wifi-connect.sh "
                "to configure /etc/sudoers.d/wifi-connect."
            )
        else:
            logger.error(
                "wifi-connect exited with code %d%s",
                proc.returncode,
                f": {detail}" if detail else "",
            )
        return False

    logger.info("wifi-connect exited cleanly")
    return True
