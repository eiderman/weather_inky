"""Lightweight stdlib HTTP configuration UI for weather_inky.

Designed to run standalone on localhost (`127.0.0.1:8081`) or behind a shared
nginx portal (`http://weather.local/inky/`). Uses relative URLs throughout so
no path prefix configuration is required.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from weather_inky.config import (
    CONFIG_KEYS,
    Config,
    ConfigError,
    DEFAULT_CONFIG_PATH,
    VALID_MODES,
    VALID_UNITS,
    default_config_values,
    load_config,
    read_config_values,
    write_config_toml,
)
from weather_inky.fetcher import fetch_snapshot
from weather_inky.i18n import DEFAULT_STRINGS, load_strings
from weather_inky.palette import simulate_spectra6
from weather_inky.renderer import render_error_screen, render_weather
from weather_inky.snapshot import snapshot_age_minutes
from weather_inky.state import load_state

logger = logging.getLogger(__name__)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8081
DEFAULT_SERVICE_NAME = "weather-inky.service"
MAX_BODY_BYTES = 64 * 1024


def restart_systemd_service(service_name: str, *, timeout: float = 15.0) -> tuple[bool, str]:
    """Restart a systemd service via sudo -n systemctl (or directly as root)."""
    systemctl_bin = shutil.which("systemctl")
    if not systemctl_bin:
        return False, "systemctl not found"

    cmd = [systemctl_bin, "restart", service_name]
    if os.geteuid() != 0:
        cmd = ["sudo", "-n", *cmd]

    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)

    if res.returncode != 0:
        detail = (res.stderr or res.stdout or f"exit {res.returncode}").strip()
        return False, detail
    return True, ""


def query_systemd_active(service_name: str, *, timeout: float = 5.0) -> str | None:
    """Return systemd active state (e.g. 'active', 'inactive', 'failed') or None."""
    systemctl_bin = shutil.which("systemctl")
    if not systemctl_bin:
        return None
    try:
        res = subprocess.run(
            [systemctl_bin, "is-active", service_name],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    state = res.stdout.strip()
    return state or None


@dataclass
class WebContext:
    config_path: Path
    service_name: str | None = DEFAULT_SERVICE_NAME
    restart_fn: Callable[[], tuple[bool, str]] | None = None
    service_status_fn: Callable[[], str | None] | None = None
    now_fn: Callable[[], datetime] = lambda: datetime.now(timezone.utc)

    def restart_service(self) -> tuple[bool, str]:
        if self.restart_fn is not None:
            return self.restart_fn()
        if not self.service_name:
            return False, "Service restart disabled"
        return restart_systemd_service(self.service_name)

    def service_status(self) -> str | None:
        if self.service_status_fn is not None:
            return self.service_status_fn()
        if not self.service_name:
            return None
        return query_systemd_active(self.service_name)


def _safe_load_config(config_path: Path) -> tuple[Config | None, str | None]:
    try:
        if config_path.expanduser().is_file():
            return load_config(config_path), None
        return load_config(None), None
    except ConfigError as exc:
        return None, str(exc)


def _build_status_payload(ctx: WebContext) -> dict[str, Any]:
    cfg, cfg_error = _safe_load_config(ctx.config_path)
    state_data: dict[str, Any] = {}
    snapshot_meta: dict[str, Any] = {}
    snapshot_error: str | None = None
    offline = False

    if cfg is not None:
        state = load_state(cfg.state_file)
        state_data = {
            "mode": state.mode or cfg.default_mode,
            "units": state.units or cfg.units,
            "last_generated_at_utc": state.last_generated_at_utc,
            "last_rendered_mode": state.last_rendered_mode,
            "last_rendered_units": state.last_rendered_units,
            "last_rendered_stale": state.last_rendered_stale,
            "last_rendered_offline": state.last_rendered_offline,
        }
        cache_path = cfg.cache_file if cfg.cache_file.is_file() else None
        result = _load_preview_snapshot(cfg, cache_path)
        offline = result["offline"]
        snapshot_error = result["error"]
        snap = result["snapshot"]
        if isinstance(snap, dict):
            meta = snap.get("meta") or {}
            loc = snap.get("location") or {}
            now = ctx.now_fn()
            age = snapshot_age_minutes(snap, now_utc=now)
            snapshot_meta = {
                "location": loc.get("name") or meta.get("site_name") or meta.get("location_name") or "",
                "generated_at_utc": meta.get("generated_at_utc"),
                "age_minutes": round(age, 1) if age != float("inf") else None,
                "is_stale": age > cfg.stale_minutes if age != float("inf") else False,
            }

    return {
        "config_path": str(ctx.config_path.expanduser()),
        "config_exists": ctx.config_path.expanduser().is_file(),
        "config_error": cfg_error,
        "service_name": ctx.service_name,
        "service_status": ctx.service_status(),
        "state": state_data,
        "snapshot": snapshot_meta,
        "offline": offline,
        "snapshot_error": snapshot_error,
    }


def _load_preview_snapshot(cfg: Config, cache_file: Path | None) -> dict[str, Any]:
    """Read local source or cache file without making slow HTTP requests on every status poll."""
    source = cfg.source
    if source.startswith("http://") or source.startswith("https://"):
        if cache_file is not None and cache_file.is_file():
            try:
                data = json.loads(cache_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return {"snapshot": data, "offline": False, "error": None}
            except (OSError, ValueError) as exc:
                return {"snapshot": None, "offline": True, "error": f"Cache unreadable: {exc}"}
        return {"snapshot": None, "offline": False, "error": "No cached snapshot yet for remote URL."}

    result = fetch_snapshot(source, cache_file=None, timeout=cfg.http_timeout_seconds)
    return {"snapshot": result.snapshot, "offline": result.offline, "error": result.error}


def _render_preview_png(
    ctx: WebContext,
    *,
    mode: str | None,
    units: str | None,
    dither: bool,
) -> bytes:
    cfg, cfg_error = _safe_load_config(ctx.config_path)
    if cfg is None:
        img = render_error_screen(cfg_error or "Invalid configuration", str(ctx.config_path))
    else:
        state = load_state(cfg.state_file)
        chosen_mode = (mode or state.mode or cfg.default_mode).upper()
        if chosen_mode not in VALID_MODES:
            chosen_mode = cfg.default_mode
        chosen_units = (units or state.units or cfg.units).lower()
        if chosen_units not in VALID_UNITS:
            chosen_units = cfg.units

        try:
            strings = load_strings(cfg.strings_file) if cfg.strings_file else DEFAULT_STRINGS
        except ValueError:
            strings = DEFAULT_STRINGS

        preview = _load_preview_snapshot(cfg, cfg.cache_file)
        if preview["snapshot"] is None:
            img = render_error_screen(
                preview["error"] or "No snapshot available",
                cfg.source,
                strings=strings,
            )
        else:
            img = render_weather(
                preview["snapshot"],
                mode=chosen_mode,
                units=chosen_units,
                forecast_days=cfg.forecast_days,
                smart_summer_uv=cfg.smart_summer_uv,
                stale_minutes=cfg.stale_minutes,
                offline=bool(preview["offline"]),
                now_utc=ctx.now_fn(),
                art_color_boost=cfg.art_color_boost,
                art_contrast=cfg.art_contrast,
                art_night_shadow_lift=cfg.art_night_shadow_lift,
                strings=strings,
            )

    if dither:
        img = simulate_spectra6(img)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


_INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>weather_inky Settings</title>
<style>
  :root {
    --bg: #f4f2ec;
    --card: #ffffff;
    --ink: #1a1f24;
    --muted: #5a646e;
    --border: #d8d3c8;
    --accent: #1d4e89;
    --accent-hover: #163c6a;
    --ok-bg: #e6f4ea;
    --ok-ink: #1e5631;
    --err-bg: #fce8e6;
    --err-ink: #9c1f1a;
    --warn-bg: #fef7e0;
    --warn-ink: #7a5200;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    padding: 20px 14px 48px;
    font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    background: var(--bg);
    color: var(--ink);
    line-height: 1.45;
  }
  main { max-width: 860px; margin: 0 auto; }
  header {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: baseline;
    gap: 8px;
    margin-bottom: 16px;
  }
  h1 { margin: 0; font-size: 1.45rem; letter-spacing: -0.01em; }
  .badge {
    display: inline-block;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 0.8rem;
    font-weight: 600;
    background: var(--border);
    color: var(--ink);
  }
  .badge.ok { background: var(--ok-bg); color: var(--ok-ink); }
  .badge.warn { background: var(--warn-bg); color: var(--warn-ink); }
  .badge.err { background: var(--err-bg); color: var(--err-ink); }
  .card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 16px 18px;
    margin-bottom: 16px;
  }
  .card h2 {
    margin: 0 0 12px;
    font-size: 1rem;
    color: var(--ink);
  }
  .status-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
    gap: 10px;
    font-size: 0.9rem;
  }
  .stat-label { color: var(--muted); font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.04em; }
  .stat-val { font-weight: 600; word-break: break-word; }
  .preview-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
    margin-bottom: 10px;
  }
  .preview-wrap {
    border: 1px solid var(--border);
    border-radius: 6px;
    overflow: hidden;
    background: #fff;
  }
  .preview-wrap img { display: block; width: 100%; height: auto; }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 12px 16px;
  }
  .field { display: flex; flex-direction: column; gap: 4px; }
  .field.full { grid-column: 1 / -1; }
  .field label { font-size: 0.86rem; font-weight: 600; }
  .field .hint { font-size: 0.78rem; color: var(--muted); }
  input[type="text"], input[type="number"], select {
    width: 100%;
    padding: 8px 10px;
    border: 1px solid var(--border);
    border-radius: 6px;
    font: inherit;
    font-size: 0.95rem;
    background: #fff;
    color: var(--ink);
  }
  input[type="checkbox"] { width: 18px; height: 18px; accent-color: var(--accent); }
  .check-row {
    display: flex;
    align-items: center;
    gap: 8px;
    padding-top: 18px;
    font-size: 0.92rem;
    font-weight: 500;
  }
  details {
    margin-top: 14px;
    border-top: 1px solid var(--border);
    padding-top: 12px;
  }
  summary {
    cursor: pointer;
    font-weight: 600;
    font-size: 0.92rem;
    color: var(--muted);
    margin-bottom: 10px;
  }
  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    margin-top: 18px;
    align-items: center;
  }
  button {
    appearance: none;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 9px 16px;
    font: inherit;
    font-size: 0.93rem;
    font-weight: 600;
    cursor: pointer;
  }
  button.primary { background: var(--accent); color: #fff; }
  button.primary:hover { background: var(--accent-hover); }
  button.secondary { background: #fff; color: var(--ink); border-color: var(--border); }
  button.secondary:hover { background: var(--bg); }
  button.tab { padding: 5px 12px; font-size: 0.85rem; }
  button.tab.active { background: var(--ink); color: #fff; }
  button:disabled { opacity: 0.6; cursor: wait; }
  .msg {
    display: none;
    margin-top: 12px;
    padding: 10px 12px;
    border-radius: 6px;
    font-size: 0.9rem;
  }
  .msg.ok { display: block; background: var(--ok-bg); color: var(--ok-ink); }
  .msg.err { display: block; background: var(--err-bg); color: var(--err-ink); }
  .msg.warn { display: block; background: var(--warn-bg); color: var(--warn-ink); }
  footer { font-size: 0.8rem; color: var(--muted); text-align: center; margin-top: 8px; }
</style>
</head>
<body>
<main>
  <header>
    <h1>weather_inky</h1>
    <span id="service-badge" class="badge">Loading…</span>
  </header>

  <section class="card">
    <h2>Display Status</h2>
    <div class="status-grid">
      <div><div class="stat-label">Location</div><div class="stat-val" id="st-location">—</div></div>
      <div><div class="stat-label">Active Mode / Units</div><div class="stat-val" id="st-mode">—</div></div>
      <div><div class="stat-label">Snapshot Age</div><div class="stat-val" id="st-age">—</div></div>
      <div><div class="stat-label">Last Rendered</div><div class="stat-val" id="st-rendered">—</div></div>
    </div>
    <div id="status-msg" class="msg"></div>
  </section>

  <section class="card">
    <h2>Live Preview</h2>
    <div class="preview-bar">
      <button type="button" class="secondary tab active" data-mode="A">Mode A</button>
      <button type="button" class="secondary tab" data-mode="B">Mode B</button>
      <button type="button" class="secondary tab" data-mode="C">Mode C</button>
      <label style="display:flex;align-items:center;gap:6px;margin-left:auto;font-size:0.86rem;">
        <input type="checkbox" id="dither-toggle" checked> Spectra 6 dither
      </label>
      <button type="button" class="secondary tab" id="refresh-preview">Reload</button>
    </div>
    <div class="preview-wrap">
      <img id="preview-img" alt="weather_inky screen preview">
    </div>
  </section>

  <section class="card">
    <h2>Configuration</h2>
    <form id="config-form">
      <div class="grid">
        <div class="field full">
          <label for="f-source">Weather Source (<code>weather.json</code>)</label>
          <input type="text" id="f-source" name="source" required>
          <span class="hint">Local path (default <code>~/weather-feed-data/weather.json</code>) or HTTPS URL (GitHub blob URLs auto-convert to raw).</span>
        </div>

        <div class="field">
          <label for="f-poll_minutes">Poll Interval (minutes)</label>
          <input type="number" id="f-poll_minutes" name="poll_minutes" min="1" step="1" required>
        </div>

        <div class="field">
          <label for="f-default_mode">Default Mode</label>
          <select id="f-default_mode" name="default_mode">
            <option value="A">A — 48h Chart</option>
            <option value="B">B — Multi-Day + Compact 48h</option>
            <option value="C">C — Details &amp; Snowpack</option>
          </select>
        </div>

        <div class="field">
          <label for="f-units">Units</label>
          <select id="f-units" name="units">
            <option value="imperial">Imperial (°F, in, mph)</option>
            <option value="metric">Metric (°C, mm/cm, m/s)</option>
          </select>
        </div>

        <div class="field">
          <label for="f-forecast_days">Mode B Forecast Days</label>
          <select id="f-forecast_days" name="forecast_days">
            <option value="5">5 days</option>
            <option value="6">6 days</option>
            <option value="7">7 days</option>
          </select>
        </div>

        <div class="field">
          <label for="f-rotation">Rotation (degrees)</label>
          <select id="f-rotation" name="rotation">
            <option value="0">0° (landscape)</option>
            <option value="90">90°</option>
            <option value="180">180° (upside down)</option>
            <option value="270">270°</option>
          </select>
        </div>

        <div class="field">
          <label for="f-auto_return_minutes">Auto-Return to Mode A (minutes)</label>
          <input type="number" id="f-auto_return_minutes" name="auto_return_minutes" min="0" step="1" required>
          <span class="hint">0 = stay on chosen mode.</span>
        </div>

        <div class="check-row">
          <input type="checkbox" id="f-smart_summer_uv" name="smart_summer_uv">
          <label for="f-smart_summer_uv">Swap Snow Depth to UV when 0</label>
        </div>

        <div class="check-row">
          <input type="checkbox" id="f-partial_mode_switch" name="partial_mode_switch">
          <label for="f-partial_mode_switch">Fast partial A↔B refresh</label>
        </div>

        <div class="check-row">
          <input type="checkbox" id="f-refresh_on_start" name="refresh_on_start">
          <label for="f-refresh_on_start">Force refresh on service start</label>
        </div>
      </div>

      <details>
        <summary>Display tuning &amp; advanced paths</summary>
        <div class="grid">
          <div class="field">
            <label for="f-stale_minutes">Stale Threshold (minutes)</label>
            <input type="number" id="f-stale_minutes" name="stale_minutes" min="1" step="1" required>
          </div>
          <div class="field">
            <label for="f-http_timeout_seconds">HTTP Timeout (seconds)</label>
            <input type="number" id="f-http_timeout_seconds" name="http_timeout_seconds" min="1" step="1" required>
          </div>
          <div class="field">
            <label for="f-saturation">Spectra 6 Saturation (0.0–1.0)</label>
            <input type="number" id="f-saturation" name="saturation" min="0" max="1" step="0.05" required>
          </div>
          <div class="field">
            <label for="f-art_color_boost">Art Color Boost</label>
            <input type="number" id="f-art_color_boost" name="art_color_boost" min="0" step="0.05" required>
          </div>
          <div class="field">
            <label for="f-art_contrast">Art Contrast</label>
            <input type="number" id="f-art_contrast" name="art_contrast" min="0" step="0.02" required>
          </div>
          <div class="field">
            <label for="f-art_night_shadow_lift">Night Shadow Lift (0.0–1.0)</label>
            <input type="number" id="f-art_night_shadow_lift" name="art_night_shadow_lift" min="0" max="1" step="0.05" required>
          </div>
          <div class="field full">
            <label for="f-strings_file">Custom Strings TOML (optional)</label>
            <input type="text" id="f-strings_file" name="strings_file" placeholder="Leave blank for built-in English">
          </div>
          <div class="field full">
            <label for="f-state_file">State File (optional override)</label>
            <input type="text" id="f-state_file" name="state_file" placeholder="~/.local/state/weather_inky/state.json">
          </div>
          <div class="field full">
            <label for="f-cache_file">Cache File (optional override)</label>
            <input type="text" id="f-cache_file" name="cache_file" placeholder="~/.local/state/weather_inky/weather_cache.json">
          </div>
        </div>
      </details>

      <div class="actions">
        <button type="submit" class="primary" id="save-btn">Save &amp; Restart Display</button>
        <button type="button" class="secondary" id="restart-btn">Restart Display Now</button>
      </div>
      <div id="form-msg" class="msg"></div>
    </form>
  </section>

  <footer id="config-path-footer"></footer>
</main>
<script>
(function () {
  "use strict";
  let previewMode = "A";

  const INT_FIELDS = ["poll_minutes", "forecast_days", "auto_return_minutes", "stale_minutes", "rotation", "http_timeout_seconds"];
  const FLOAT_FIELDS = ["saturation", "art_color_boost", "art_contrast", "art_night_shadow_lift"];
  const BOOL_FIELDS = ["smart_summer_uv", "partial_mode_switch", "refresh_on_start"];
  const TEXT_FIELDS = ["source", "default_mode", "units", "strings_file", "state_file", "cache_file"];

  function setMsg(id, kind, text) {
    const el = document.getElementById(id);
    el.className = text ? "msg " + kind : "msg";
    el.textContent = text || "";
  }

  function updatePreview() {
    const dither = document.getElementById("dither-toggle").checked ? "1" : "0";
    document.getElementById("preview-img").src =
      "./api/preview.png?mode=" + encodeURIComponent(previewMode) +
      "&dither=" + dither +
      "&t=" + Date.now();
  }

  async function loadStatus() {
    try {
      const res = await fetch("./api/status", { cache: "no-store" });
      const data = await res.json();
      const badge = document.getElementById("service-badge");
      if (data.service_status === "active") {
        badge.className = "badge ok";
        badge.textContent = "Service: active";
      } else if (data.service_status) {
        badge.className = "badge err";
        badge.textContent = "Service: " + data.service_status;
      } else {
        badge.className = "badge";
        badge.textContent = "Standalone";
      }

      document.getElementById("st-location").textContent = (data.snapshot && data.snapshot.location) || "—";
      const st = data.state || {};
      document.getElementById("st-mode").textContent =
        (st.mode || "—") + " / " + (st.units || "—");
      if (data.snapshot && data.snapshot.age_minutes !== null && data.snapshot.age_minutes !== undefined) {
        document.getElementById("st-age").textContent =
          data.snapshot.age_minutes + " min" + (data.snapshot.is_stale ? " (STALE)" : "");
      } else {
        document.getElementById("st-age").textContent = "—";
      }
      document.getElementById("st-rendered").textContent =
        st.last_generated_at_utc ? st.last_generated_at_utc.replace("T", " ").replace("+00:00", " UTC") : "—";
      document.getElementById("config-path-footer").textContent =
        "Config file: " + (data.config_path || "") + (data.config_exists ? "" : " (not created yet — using defaults)");

      if (data.config_error) {
        setMsg("status-msg", "err", "Config error: " + data.config_error);
      } else if (data.snapshot_error) {
        setMsg("status-msg", "warn", data.snapshot_error);
      } else if (data.offline) {
        setMsg("status-msg", "warn", "Using cached snapshot (offline).");
      } else {
        setMsg("status-msg", "", "");
      }
    } catch (err) {
      setMsg("status-msg", "err", "Failed to load status: " + err.message);
    }
  }

  async function loadConfigForm() {
    try {
      const res = await fetch("./api/config", { cache: "no-store" });
      const data = await res.json();
      if (!res.ok) {
        setMsg("form-msg", "err", data.error || "Failed to load config");
        return;
      }
      const cfg = data.config || {};
      for (const k of [...TEXT_FIELDS, ...INT_FIELDS, ...FLOAT_FIELDS]) {
        const el = document.getElementById("f-" + k);
        if (el && cfg[k] !== undefined && cfg[k] !== null) {
          el.value = String(cfg[k]);
        }
      }
      for (const k of BOOL_FIELDS) {
        const el = document.getElementById("f-" + k);
        if (el) el.checked = Boolean(cfg[k]);
      }
    } catch (err) {
      setMsg("form-msg", "err", "Failed to load config: " + err.message);
    }
  }

  function readFormPayload() {
    const payload = {};
    for (const k of TEXT_FIELDS) {
      payload[k] = document.getElementById("f-" + k).value;
    }
    for (const k of INT_FIELDS) {
      const raw = document.getElementById("f-" + k).value;
      payload[k] = raw === "" ? null : parseInt(raw, 10);
    }
    for (const k of FLOAT_FIELDS) {
      const raw = document.getElementById("f-" + k).value;
      payload[k] = raw === "" ? null : parseFloat(raw);
    }
    for (const k of BOOL_FIELDS) {
      payload[k] = document.getElementById("f-" + k).checked;
    }
    return payload;
  }

  document.getElementById("config-form").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    const btn = document.getElementById("save-btn");
    btn.disabled = true;
    setMsg("form-msg", "", "");
    try {
      const res = await fetch("./api/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(readFormPayload()),
      });
      const data = await res.json();
      if (!res.ok) {
        setMsg("form-msg", "err", data.error || "Save failed");
        return;
      }
      if (data.restarted) {
        setMsg("form-msg", "ok", "Saved and restarted display service.");
      } else if (data.restart_error) {
        setMsg("form-msg", "warn", "Saved config, but restart failed: " + data.restart_error);
      } else {
        setMsg("form-msg", "ok", "Saved configuration.");
      }
      loadStatus();
      updatePreview();
    } catch (err) {
      setMsg("form-msg", "err", "Save failed: " + err.message);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("restart-btn").addEventListener("click", async function () {
    const btn = this;
    btn.disabled = true;
    setMsg("form-msg", "", "");
    try {
      const res = await fetch("./api/restart", { method: "POST" });
      const data = await res.json();
      if (!res.ok) {
        setMsg("form-msg", "err", data.error || "Restart failed");
      } else {
        setMsg("form-msg", "ok", "Display service restarted.");
      }
      loadStatus();
    } catch (err) {
      setMsg("form-msg", "err", "Restart failed: " + err.message);
    } finally {
      btn.disabled = false;
    }
  });

  document.querySelectorAll("button.tab[data-mode]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      document.querySelectorAll("button.tab[data-mode]").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      previewMode = btn.getAttribute("data-mode");
      updatePreview();
    });
  });
  document.getElementById("dither-toggle").addEventListener("change", updatePreview);
  document.getElementById("refresh-preview").addEventListener("click", function () {
    loadStatus();
    updatePreview();
  });

  loadStatus();
  loadConfigForm();
  updatePreview();
})();
</script>
</body>
</html>
"""


def _make_handler(ctx: WebContext) -> type[BaseHTTPRequestHandler]:
    class WeatherInkyWebHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            logger.debug("web: " + format, *args)

        def _send_headers(self, status: int, content_type: str, length: int) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'",
            )
            self.end_headers()

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, indent=2).encode("utf-8")
            self._send_headers(status, "application/json; charset=utf-8", len(body))
            self.wfile.write(body)

        def _read_json_body(self) -> dict[str, Any]:
            raw_len = self.headers.get("Content-Length")
            if raw_len is None:
                raise ValueError("Missing Content-Length header.")
            try:
                length = int(raw_len)
            except ValueError as exc:
                raise ValueError("Invalid Content-Length header.") from exc
            if length < 0 or length > MAX_BODY_BYTES:
                raise ValueError(f"Request body exceeds {MAX_BODY_BYTES} bytes.")
            if length == 0:
                return {}
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError(f"Invalid JSON body: {exc}") from exc
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object.")
            return data

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            if path in ("/", "/index.html"):
                body = _INDEX_HTML.encode("utf-8")
                self._send_headers(HTTPStatus.OK, "text/html; charset=utf-8", len(body))
                self.wfile.write(body)
                return

            if path == "/api/status":
                self._send_json(HTTPStatus.OK, _build_status_payload(ctx))
                return

            if path == "/api/config":
                try:
                    values = read_config_values(ctx.config_path)
                except ConfigError as exc:
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "config": default_config_values(),
                            "error": str(exc),
                            "keys": list(CONFIG_KEYS),
                        },
                    )
                    return
                self._send_json(HTTPStatus.OK, {"config": values, "keys": list(CONFIG_KEYS)})
                return

            if path == "/api/preview.png":
                qs = parse_qs(parsed.query)
                mode = (qs.get("mode") or [None])[0]
                units = (qs.get("units") or [None])[0]
                dither_raw = (qs.get("dither") or ["0"])[0]
                dither = dither_raw in ("1", "true", "yes")
                png_bytes = _render_preview_png(ctx, mode=mode, units=units, dither=dither)
                self._send_headers(HTTPStatus.OK, "image/png", len(png_bytes))
                self.wfile.write(png_bytes)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/config":
                try:
                    payload = self._read_json_body()
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return

                try:
                    write_config_toml(ctx.config_path, payload)
                except ConfigError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                except OSError as exc:
                    logger.exception("Failed to write config file %s", ctx.config_path)
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Write failed: {exc}"})
                    return

                restarted = False
                restart_error = ""
                if ctx.service_name or ctx.restart_fn is not None:
                    restarted, restart_error = ctx.restart_service()
                saved = read_config_values(ctx.config_path)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "restarted": restarted,
                        "restart_error": restart_error or None,
                        "config": saved,
                    },
                )
                return

            if path == "/api/restart":
                if not ctx.service_name and ctx.restart_fn is None:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Service restart is disabled."})
                    return
                ok, err = ctx.restart_service()
                if not ok:
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": err or "Restart failed"})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    return WeatherInkyWebHandler


def create_server(
    host: str,
    port: int,
    ctx: WebContext,
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer for weather_inky settings."""
    return ThreadingHTTPServer((host, port), _make_handler(ctx))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="weather-inky-web",
        description="Lightweight configuration web UI for weather_inky.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"Path to TOML config file (default: {DEFAULT_CONFIG_PATH}).",
    )
    parser.add_argument(
        "--host",
        type=str,
        default=DEFAULT_HOST,
        help=f"Bind address (default: {DEFAULT_HOST}).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"Bind port (default: {DEFAULT_PORT}).",
    )
    parser.add_argument(
        "--service",
        type=str,
        default=DEFAULT_SERVICE_NAME,
        help=f"systemd service to restart on save (default: {DEFAULT_SERVICE_NAME}; empty to disable).",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    service_name = args.service.strip() or None
    ctx = WebContext(config_path=args.config.expanduser(), service_name=service_name)
    server = create_server(args.host, args.port, ctx)
    logger.info(
        "Serving weather_inky web UI on http://%s:%d (config=%s, service=%s)",
        args.host,
        args.port,
        ctx.config_path,
        service_name or "disabled",
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Shutting down web UI")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
