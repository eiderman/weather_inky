# Raspberry Pi Setup Guide

Step-by-step setup for running `weather_inky` on a fresh **Raspberry Pi OS Lite** install (tested on Raspberry Pi Zero 2 W with a Pimoroni Inky Impression 7.3" Spectra 6).

For design background and hardware quirks, see [design.md](../design.md) and [working_with_inky.md](../working_with_inky.md).

## 1. Flash Raspberry Pi OS Lite

Flash **Raspberry Pi OS Lite (64-bit recommended)** with Raspberry Pi Imager. Using the Imager's OS customisation dialog lets you pre-configure hostname (e.g. `weather` so the Pi answers as `weather.local`), username, Wi-Fi credentials, SSH, and timezone before first boot.

Wait to attach power until the Inky HAT is firmly seated on the 40-pin GPIO header (with standoffs installed so it doesn't flex).

## 2. Update Packages and Install Prerequisites

Raspberry Pi OS Lite omits `git`, and the optional Wi-Fi setup installer uses `curl`:

```bash
sudo apt update
sudo apt install -y git curl
```

## 3. Configure Interfaces and System Settings (`raspi-config`)

```bash
sudo raspi-config
```

Configure the following:
- **System Options → Wireless LAN**: set Wi-Fi country, SSID, and password (if not pre-configured).
- **System Options → Hostname**: optional, e.g. `weather` (`weather.local` via mDNS).
- **Interface Options → SSH**: enable (recommended for headless setup and maintenance).
- **Interface Options → I2C**: enable (used to read the Inky HAT EEPROM).
- **Interface Options → SPI**: enable (used to drive the e-ink panel).
  *(There is no separate GPIO toggle in `raspi-config`; GPIO access is handled by `libgpiod` and group membership below.)*
- **Localisation Options → Timezone**: set your local timezone so logs and auto-update schedules match local time.

## 4. Add `dtoverlay=spi0-0cs` to `/boot/firmware/config.txt`

On current Raspberry Pi Zero 2 W / Bookworm+ builds, the kernel SPI driver claims CS0 (GPIO 8) unless disabled, which conflicts with the Inky driver claiming GPIO 8 directly.

Edit `/boot/firmware/config.txt`:

```bash
sudo nano /boot/firmware/config.txt
```

Under the `[all]` section at the end of the file, add:

```ini
dtoverlay=spi0-0cs
```

*(Older OS releases prior to Bookworm used `/boot/config.txt` instead.)*

Reboot so SPI, I2C, and the overlay take effect:

```bash
sudo reboot
```

After reboot, you can confirm SPI and I2C devices exist:

```bash
ls -l /dev/spidev0.* /dev/i2c-1
```

## 5. Enable Automatic OS Updates

Recommended for an always-on appliance so security patches install unattended:

```bash
sudo apt install -y unattended-upgrades apt-listchanges
sudo dpkg-reconfigure -plow unattended-upgrades
```

Choose **Yes** when prompted to enable automatic downloads and upgrades.

## 6. Install Pimoroni Inky (Creates `~/.virtualenvs/pimoroni`)

`weather_inky` runs out of Pimoroni's virtual environment at `~/.virtualenvs/pimoroni/`:

```bash
git clone https://github.com/pimoroni/inky.git ~/inky
cd ~/inky
./install.sh
```

The installer sets up `~/.virtualenvs/pimoroni` with `inky`, `gpiod`, `gpiodevice`, and `pillow`. Ensure your user can access hardware interactively:

```bash
sudo usermod -aG gpio,spi,i2c "$USER"
```

Log out and back in if you added new groups (the `systemd` unit also sets `SupplementaryGroups=gpio spi i2c` automatically).

> **Note:** On Raspberry Pi OS Lite, double-check that `timedatectl status` reports `System clock synchronized: yes`—the Zero 2 W has no battery-backed RTC, and accurate UTC time is required for `stale_minutes` checks and TLS certificate validation.

## 7. Optional: Install Local `weather-feed`

If you want the Pi to fetch and build `weather.json` locally instead of pulling from a remote URL, clone and install [`weather-feed`](https://github.com/eiderman/weather-feed):

```bash
git clone https://github.com/eiderman/weather-feed.git ~/weather-feed
cd ~/weather-feed

./deploy/install.sh \
  --local-only \
  --config sites/seattle.json \
  --user-agent "(my-inky-pi, you@example.com)"
```

Replace `sites/seattle.json` with your own site config. See [`weather-feed`'s Raspberry Pi guide](https://github.com/eiderman/weather-feed/blob/main/deploy/RASPBERRY_PI.md) for custom sites, SNOTEL backfills, and multi-site (`--config-dir`) installs.

## 8. Clone `weather_inky` and Run the Installer

```bash
git clone https://github.com/eiderman/weather_inky.git ~/weather_inky
cd ~/weather_inky
./scripts/install-service.sh
```

What `install-service.sh` does:
1. Creates `~/.config/weather_inky/config.toml` from [config.example.toml](../config.example.toml) if it doesn't exist yet.
2. Installs, enables, and starts `/etc/systemd/system/weather-inky.service`.
3. In an interactive shell, asks whether to:
   - Install [`balena-os/wifi-connect`](https://github.com/balena-os/wifi-connect) (hold **Button D for 3 seconds** to reconfigure Wi-Fi from a phone). Requires NetworkManager (`nmcli`, default on Bookworm+).
   - Enable daily automatic updates (`weather-inky-auto-update.timer` at `03:00` local time, fast-forwarding only when the checkout is clean).
   - Install the web configuration UI (`http://weather.local/` via `nginx`, forwarding `/inky/` to `weather-inky-web.service` on `127.0.0.1:8081` so `weather-feed` can later add `/feed/` under `/etc/nginx/weather-portal.d/`).

You can also pass `--with-wifi-connect`, `--with-auto-update`, or `--with-web-ui` (or `--without-*`) for non-interactive runs.

## 9. Configure and Verify

If you use a remote `weather.json` URL or a multi-site local file, edit `~/.config/weather_inky/config.toml` and restart:

```bash
~/.virtualenvs/pimoroni/bin/python -m weather_inky --check-config
sudo systemctl restart weather-inky.service
```

Check logs and service health:

```bash
sudo systemctl status weather-inky.service
journalctl -u weather-inky.service -f
```

To test the display manually (stop the service first so both processes don't fight over SPI/GPIO):

```bash
sudo systemctl stop weather-inky.service
cd ~/weather_inky
~/.virtualenvs/pimoroni/bin/python -m weather_inky --once -v
sudo systemctl start weather-inky.service
```

## Quick Checklist of Common Gotchas

- **Forgot `dtoverlay=spi0-0cs` or didn't reboot** → GPIO/SPI busy error claiming pin 8.
- **Clock not synced yet** → TLS errors on HTTPS sources or bogus `STALE` banners.
- **No `avahi-daemon`** → `weather.local` won't resolve; Raspberry Pi OS includes it by default (`sudo apt install -y avahi-daemon` if stripped).
- **NetworkManager missing** → `wifi-connect` needs `nmcli` (standard on Raspberry Pi OS Bookworm and later).
- **Power supply** → use a reliable 5V supply; brownouts mid-refresh can stall SPI or corrupt un-synced writes (state/config writes in `weather_inky` use atomic `fsync` + `os.replace`).
