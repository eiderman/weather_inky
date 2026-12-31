"""Tests for weather_inky.web HTTP server and scripts/update-portal-index.sh."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from weather_inky.config import load_config
from weather_inky.web import MAX_BODY_BYTES, WebContext, create_server


class WebServerTests(unittest.TestCase):
    def _start_server(
        self,
        tmp_dir: Path,
        *,
        restart_calls: list[str] | None = None,
        restart_result: tuple[bool, str] = (True, ""),
    ):
        cfg_path = tmp_dir / "config.toml"
        restarts = restart_calls if restart_calls is not None else []

        def _restart() -> tuple[bool, str]:
            restarts.append("restart")
            return restart_result

        ctx = WebContext(
            config_path=cfg_path,
            service_name="weather-inky.service",
            restart_fn=_restart,
            service_status_fn=lambda: "active",
            now_fn=lambda: datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc),
        )
        server = create_server("127.0.0.1", 0, ctx)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, f"http://127.0.0.1:{port}", cfg_path, restarts

    def _get(self, url: str) -> tuple[int, str, bytes]:
        with urlopen(url, timeout=5) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()

    def _post_json(self, url: str, body: dict) -> tuple[int, dict]:
        data = json.dumps(body).encode("utf-8")
        req = Request(url, data=data, method="POST", headers={"Content-Type": "application/json"})
        try:
            with urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_index_status_preview_and_config_save(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            server, base, cfg_path, restarts = self._start_server(root)
            try:
                status, ctype, html = self._get(f"{base}/")
                self.assertEqual(status, 200)
                self.assertIn("text/html", ctype)
                # Relative API paths keep the app portable behind nginx /inky/.
                self.assertIn("./api/config", html.decode("utf-8"))
                self.assertNotIn('"/api/', html.decode("utf-8"))

                status, _, raw_status = self._get(f"{base}/api/status")
                self.assertEqual(status, 200)
                st_data = json.loads(raw_status.decode("utf-8"))
                self.assertEqual(st_data["service_status"], "active")
                self.assertFalse(st_data["config_exists"])

                # Save valid config pointing at a nonexistent local file (still valid config).
                missing_feed = str(root / "missing.json")
                code, res = self._post_json(
                    f"{base}/api/config",
                    {
                        "source": missing_feed,
                        "poll_minutes": 10,
                        "default_mode": "B",
                        "units": "metric",
                        "forecast_days": 5,
                        "smart_summer_uv": False,
                        "auto_return_minutes": 5,
                        "partial_mode_switch": True,
                        "stale_minutes": 60,
                        "saturation": 0.8,
                        "art_color_boost": 1.2,
                        "art_contrast": 1.1,
                        "art_night_shadow_lift": 0.1,
                        "rotation": 90,
                        "refresh_on_start": True,
                        "http_timeout_seconds": 20,
                        "state_file": str(root / "state.json"),
                        "cache_file": str(root / "cache.json"),
                        "strings_file": "",
                    },
                )
                self.assertEqual(code, 200)
                self.assertTrue(res["ok"])
                self.assertTrue(res["restarted"])
                self.assertEqual(restarts, ["restart"])

                cfg = load_config(cfg_path)
                self.assertEqual(cfg.source, missing_feed)
                self.assertEqual(cfg.default_mode, "B")
                self.assertEqual(cfg.units, "metric")
                self.assertEqual(cfg.rotation, 90)

                # Invalid config is rejected and leaves previous config intact.
                before = cfg_path.read_text(encoding="utf-8")
                bad_code, bad_res = self._post_json(f"{base}/api/config", {"poll_minutes": 0})
                self.assertEqual(bad_code, 400)
                self.assertIn("error", bad_res)
                self.assertEqual(cfg_path.read_text(encoding="utf-8"), before)
                self.assertEqual(len(restarts), 1)

                # Preview falls back cleanly to a PNG error screen when snapshot is missing.
                p_status, p_type, p_bytes = self._get(f"{base}/api/preview.png?mode=A&dither=1")
                self.assertEqual(p_status, 200)
                self.assertEqual(p_type, "image/png")
                self.assertTrue(p_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

                # Explicit restart endpoint works.
                r_code, r_res = self._post_json(f"{base}/api/restart", {})
                self.assertEqual(r_code, 200)
                self.assertTrue(r_res["ok"])
                self.assertEqual(len(restarts), 2)
            finally:
                server.shutdown()
                server.server_close()

    def test_oversized_body_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            server, base, _, _ = self._start_server(Path(tmp))
            try:
                code, res = self._post_json(
                    f"{base}/api/config",
                    {"source": "x" * (MAX_BODY_BYTES + 10)},
                )
                self.assertEqual(code, 400)
                self.assertIn("exceeds", res["error"])
            finally:
                server.shutdown()
                server.server_close()


class PortalIndexScriptTests(unittest.TestCase):
    def test_single_app_redirects_and_multiple_apps_render_index(self) -> None:
        script = Path(__file__).resolve().parent.parent / "scripts" / "update-portal-index.sh"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            portal_dir = root / "portal.d"
            www_dir = root / "www"
            portal_dir.mkdir()

            (portal_dir / "inky.conf").write_text(
                "# portal-title: weather_inky\n"
                "# portal-path: /inky/\n"
                "# portal-description: E-ink display\n",
                encoding="utf-8",
            )
            subprocess.run(
                ["bash", str(script), "--portal-dir", str(portal_dir), "--www-dir", str(www_dir)],
                check=True,
            )
            root_conf = (portal_dir / "00-root.conf").read_text(encoding="utf-8")
            self.assertIn("return 302 /inky/;", root_conf)

            # Adding a second app turns `/` into a shared portal page.
            (portal_dir / "feed.conf").write_text(
                "# portal-title: weather-feed <local>\n"
                "# portal-path: /feed/\n"
                "# portal-description: Feed & site config\n",
                encoding="utf-8",
            )
            subprocess.run(
                ["bash", str(script), "--portal-dir", str(portal_dir), "--www-dir", str(www_dir)],
                check=True,
            )
            root_conf = (portal_dir / "00-root.conf").read_text(encoding="utf-8")
            self.assertIn("try_files /index.html =404;", root_conf)
            index_html = (www_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn('href="/inky/"', index_html)
            self.assertIn('href="/feed/"', index_html)
            self.assertIn("weather-feed &lt;local&gt;", index_html)
            self.assertIn("Feed &amp; site config", index_html)


if __name__ == "__main__":
    unittest.main()
