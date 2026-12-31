"""Tests for weather_inky.wifi_setup and scripts/auto-update.sh."""

from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from weather_inky.wifi_setup import (
    WifiSetupCredentials,
    build_wifi_connect_command,
    create_credentials,
    default_ssid,
    find_wifi_connect,
    generate_passphrase,
    render_wifi_setup_screen,
    run_wifi_connect,
)


class WifiSetupTests(unittest.TestCase):
    def test_find_wifi_connect_prefers_path_and_checks_candidates(self) -> None:
        with mock.patch("weather_inky.wifi_setup.Path.is_file", return_value=False):
            with mock.patch("weather_inky.wifi_setup.shutil.which", return_value="/opt/bin/wifi-connect"):
                self.assertEqual(find_wifi_connect(), "/opt/bin/wifi-connect")

            with mock.patch("weather_inky.wifi_setup.shutil.which", return_value=None):
                self.assertIsNone(find_wifi_connect())

        with mock.patch("weather_inky.wifi_setup.shutil.which", return_value=None):
            with tempfile.TemporaryDirectory() as tmp:
                fake_bin = Path(tmp) / "wifi-connect"
                fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
                fake_bin.chmod(0o755)
                with mock.patch(
                    "weather_inky.wifi_setup.WIFI_CONNECT_BIN_CANDIDATES", (str(fake_bin),)
                ):
                    original_is_file = Path.is_file

                    def _fake_is_file(self_path: Path) -> bool:
                        if str(self_path) == "/usr/local/sbin/wifi-connect-wrapper":
                            return False
                        return original_is_file(self_path)

                    with mock.patch.object(Path, "is_file", _fake_is_file):
                        self.assertEqual(find_wifi_connect(), str(fake_bin))

        with mock.patch("weather_inky.wifi_setup.Path.is_file", return_value=True):
            with mock.patch("weather_inky.wifi_setup.os.access", return_value=True):
                self.assertEqual(find_wifi_connect(), "/usr/local/sbin/wifi-connect-wrapper")

    def test_credentials_generation_respects_wifi_limits(self) -> None:
        pw = generate_passphrase()
        self.assertGreaterEqual(len(pw), 8)
        self.assertEqual(pw.count("-"), 2)
        for ambiguous in ("0", "O", "1", "I", "l"):
            self.assertNotIn(ambiguous, pw)

        with mock.patch("weather_inky.wifi_setup.socket.gethostname", return_value="a" * 50 + ".local"):
            ssid = default_ssid("WeatherInky")
            self.assertTrue(ssid.startswith("WeatherInky-"))
            self.assertLessEqual(len(ssid.encode("utf-8")), 32)

        creds = create_credentials(ssid="My-Setup", passphrase="Password-12", timeout_seconds=180)
        self.assertEqual(creds.ssid, "My-Setup")
        self.assertEqual(creds.passphrase, "Password-12")
        self.assertEqual(creds.timeout_seconds, 180)

    def test_build_wifi_connect_command(self) -> None:
        creds = WifiSetupCredentials(ssid="Weather-Setup", passphrase="ABCD-EFGH-JKLM", timeout_seconds=300)
        cmd = build_wifi_connect_command(
            "/usr/local/sbin/wifi-connect",
            creds,
            ui_dir="/usr/local/share/wifi-connect/ui",
            use_sudo=True,
        )
        self.assertEqual(
            cmd,
            [
                "sudo",
                "-n",
                "/usr/local/sbin/wifi-connect",
                "--portal-ssid",
                "Weather-Setup",
                "--portal-passphrase",
                "ABCD-EFGH-JKLM",
                "--ui-directory",
                "/usr/local/share/wifi-connect/ui",
                "--activity-timeout",
                "300",
            ],
        )

        cmd_no_sudo = build_wifi_connect_command(
            "/usr/local/sbin/wifi-connect",
            WifiSetupCredentials(ssid="Weather", passphrase="ABCD-EFGH-JKLM", timeout_seconds=0),
            use_sudo=False,
        )
        self.assertEqual(cmd_no_sudo[0], "/usr/local/sbin/wifi-connect")
        self.assertNotIn("--activity-timeout", cmd_no_sudo)
        self.assertNotIn("--ui-directory", cmd_no_sudo)

    def test_render_wifi_setup_screen_landscape_and_portrait_crisp_bw(self) -> None:
        creds = WifiSetupCredentials(ssid="WeatherInky-Test-WiFi", passphrase="WXYZ-2345-MNPR")
        for size in ((800, 480), (480, 800)):
            img = render_wifi_setup_screen(size, creds)
            self.assertEqual(img.size, size)
            self.assertEqual(img.mode, "RGB")
            self.assertEqual(img.getpixel((size[0] // 2, 10)), (0, 0, 0))
            self.assertEqual(img.getpixel((10, size[1] - 10)), (255, 255, 255))
            # Verify halo-free binary black/white output for Spectra 6.
            self.assertLessEqual(set(img.getdata()), {(0, 0, 0), (255, 255, 255)})

    def test_run_wifi_connect_missing_success_failure_and_stop(self) -> None:
        creds = WifiSetupCredentials(ssid="Weather", passphrase="ABCD-EFGH-JKLM")
        with mock.patch("weather_inky.wifi_setup.find_wifi_connect", return_value=None):
            self.assertFalse(run_wifi_connect(creds))

        proc_ok = mock.Mock(returncode=0)
        proc_ok.communicate.return_value = ("", "")
        with mock.patch("weather_inky.wifi_setup.subprocess.Popen", return_value=proc_ok):
            self.assertTrue(run_wifi_connect(creds, binary="/usr/local/sbin/wifi-connect", use_sudo=False))

        proc_fail = mock.Mock(returncode=1)
        proc_fail.communicate.return_value = ("", "sudo: a password is required")
        with mock.patch("weather_inky.wifi_setup.subprocess.Popen", return_value=proc_fail):
            self.assertFalse(run_wifi_connect(creds, binary="/usr/local/sbin/wifi-connect", use_sudo=True))

        proc_stop = mock.Mock(returncode=-15)
        proc_stop.communicate.side_effect = [
            subprocess.TimeoutExpired(cmd="wifi-connect", timeout=0.25),
            ("", ""),
        ]
        stop_flag = True
        with mock.patch("weather_inky.wifi_setup.subprocess.Popen", return_value=proc_stop):
            self.assertFalse(
                run_wifi_connect(
                    creds,
                    binary="/usr/local/sbin/wifi-connect",
                    use_sudo=False,
                    should_stop=lambda: stop_flag,
                )
            )
        proc_stop.terminate.assert_called_once()


class AutoUpdateScriptTests(unittest.TestCase):
    def _script_path(self) -> Path:
        return Path(__file__).resolve().parent.parent / "scripts" / "auto-update.sh"

    def _run_git(self, cwd: Path, *args: str) -> str:
        res = subprocess.run(
            ["git", *args],
            cwd=cwd,
            check=True,
            capture_output=True,
            text=True,
        )
        return res.stdout.strip()

    def test_auto_update_pull_dry_run_and_dirty_guard(self) -> None:
        script = self._script_path()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            remote = root / "remote.git"
            work = root / "work"
            device = root / "device"

            self._run_git(root, "init", "--bare", "-b", "main", str(remote))
            self._run_git(root, "clone", str(remote), str(work))
            self._run_git(work, "config", "user.email", "test@example.com")
            self._run_git(work, "config", "user.name", "Test")
            (work / "file.txt").write_text("v1\n", encoding="utf-8")
            self._run_git(work, "add", "file.txt")
            self._run_git(work, "commit", "-m", "v1")
            self._run_git(work, "push", "-u", "origin", "main")

            self._run_git(root, "clone", str(remote), str(device))

            # Already up to date -> exit 0.
            res = subprocess.run(
                ["bash", str(script), "--repo-dir", str(device), "--no-restart"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("Already up to date", res.stdout)

            # Push a new commit to remote.
            (work / "file.txt").write_text("v2\n", encoding="utf-8")
            self._run_git(work, "commit", "-am", "v2")
            self._run_git(work, "push")

            # Dry-run sees update without modifying device repo.
            res = subprocess.run(
                ["bash", str(script), "--repo-dir", str(device), "--no-restart", "--dry-run"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("Update available", res.stdout)
            self.assertEqual((device / "file.txt").read_text(encoding="utf-8"), "v1\n")

            # Dirty working tree refuses to pull.
            (device / "file.txt").write_text("local edit\n", encoding="utf-8")
            res = subprocess.run(
                ["bash", str(script), "--repo-dir", str(device), "--no-restart"],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("uncommitted changes", res.stderr)
            self.assertEqual((device / "file.txt").read_text(encoding="utf-8"), "local edit\n")

            # Clean tree pulls fast-forward cleanly.
            self._run_git(device, "checkout", "--", "file.txt")
            res = subprocess.run(
                ["bash", str(script), "--repo-dir", str(device), "--no-restart"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("Updated to", res.stdout)
            self.assertEqual((device / "file.txt").read_text(encoding="utf-8"), "v2\n")

            # Missing --service without --no-restart exits 2.
            res = subprocess.run(
                ["bash", str(script), "--repo-dir", str(device)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 2)


class WifiConnectWrapperTests(unittest.TestCase):
    def _wrapper_path(self) -> Path:
        return Path(__file__).resolve().parent.parent / "scripts" / "wifi-connect-wrapper.sh"

    def _run_wrapper(self, *, nginx_active: bool, exit_code: int) -> tuple[int, list[str]]:
        wrapper = self._wrapper_path()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log_file = root / "events.log"
            fake_bin_dir = root / "bin"
            fake_bin_dir.mkdir()

            fake_systemctl = fake_bin_dir / "systemctl"
            fake_systemctl.write_text(
                "#!/usr/bin/env bash\n"
                f'echo "systemctl $*" >> "{log_file}"\n'
                'if [[ "$1" == "is-active" ]]; then\n'
                f'  exit {0 if nginx_active else 3}\n'
                "fi\n"
                "exit 0\n",
                encoding="utf-8",
            )
            fake_systemctl.chmod(0o755)

            fake_wifi = root / "wifi-connect"
            fake_wifi.write_text(
                "#!/usr/bin/env bash\n"
                f'echo "wifi-connect $*" >> "{log_file}"\n'
                f"exit {exit_code}\n",
                encoding="utf-8",
            )
            fake_wifi.chmod(0o755)

            env = {"PATH": f"{fake_bin_dir}:/usr/bin:/bin"}
            cmd = (
                f'source "{wrapper}"; '
                f'find_real_wifi_connect() {{ echo "{fake_wifi}"; }}; '
                "main --portal-ssid Test"
            )
            res = subprocess.run(
                ["bash", "-c", cmd],
                capture_output=True,
                text=True,
                env=env,
            )
            events = log_file.read_text(encoding="utf-8").splitlines() if log_file.exists() else []
            return res.returncode, events

    def test_pauses_and_restores_nginx_on_success_and_error(self) -> None:
        rc, events = self._run_wrapper(nginx_active=True, exit_code=0)
        self.assertEqual(rc, 0)
        self.assertEqual(
            events,
            [
                "systemctl is-active --quiet nginx",
                "systemctl stop nginx",
                "wifi-connect --portal-ssid Test",
                "systemctl start nginx",
            ],
        )

        rc_err, events_err = self._run_wrapper(nginx_active=True, exit_code=7)
        self.assertEqual(rc_err, 7)
        self.assertEqual(events_err[-1], "systemctl start nginx")

    def test_skips_nginx_when_inactive(self) -> None:
        rc, events = self._run_wrapper(nginx_active=False, exit_code=0)
        self.assertEqual(rc, 0)
        self.assertEqual(
            events,
            [
                "systemctl is-active --quiet nginx",
                "wifi-connect --portal-ssid Test",
            ],
        )


if __name__ == "__main__":
    unittest.main()
