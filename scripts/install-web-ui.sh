#!/usr/bin/env bash
set -euo pipefail

# Installs the weather_inky configuration web UI (127.0.0.1:8081) and wires it
# into a shared nginx portal on port 80 (/etc/nginx/weather-portal.d/*.conf)
# so other local services such as weather-feed can drop in their own paths later.

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT_DIR="${REPO_DIR}/scripts"
TARGET_USER="${SUDO_USER:-${USER}}"
PYTHON_BIN=""
PORT=8081
DISPLAY_SERVICE="weather-inky.service"
WEB_SERVICE="weather-inky-web.service"
CONFIGURE_NGINX=1

usage() {
    cat <<EOF
Usage: $(basename "$0") [options]

Options:
  --user USER              User to run the web UI service (default: ${TARGET_USER})
  --python PATH            Python interpreter path
                           (default: <user-home>/.virtualenvs/pimoroni/bin/python)
  --port PORT              Localhost port for the web UI backend (default: ${PORT})
  --display-service NAME   Display service to restart on config save
                           (default: ${DISPLAY_SERVICE})
  --no-nginx               Skip installing/configuring nginx (localhost only)
  -h, --help               Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --user)
            TARGET_USER="$2"
            shift 2
            ;;
        --python)
            PYTHON_BIN="$2"
            shift 2
            ;;
        --port)
            PORT="$2"
            shift 2
            ;;
        --display-service)
            DISPLAY_SERVICE="$2"
            shift 2
            ;;
        --no-nginx)
            CONFIGURE_NGINX=0
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

if ! id "${TARGET_USER}" >/dev/null 2>&1; then
    echo "User '${TARGET_USER}' does not exist." >&2
    exit 1
fi

TARGET_GROUP="$(id -gn "${TARGET_USER}")"
TARGET_HOME="$(getent passwd "${TARGET_USER}" | cut -d: -f6)"
if [[ -z "${TARGET_HOME}" ]]; then
    echo "Could not determine home directory for user '${TARGET_USER}'." >&2
    exit 1
fi

CONFIG_DIR="${TARGET_HOME}/.config/weather_inky"
CONFIG_FILE="${CONFIG_DIR}/config.toml"
if [[ -z "${PYTHON_BIN}" ]]; then
    PYTHON_BIN="${TARGET_HOME}/.virtualenvs/pimoroni/bin/python"
fi

if [[ ! -f "${CONFIG_FILE}" ]]; then
    if [[ "${EUID}" -eq 0 && "${TARGET_USER}" != "root" ]]; then
        install -d -o "${TARGET_USER}" -g "${TARGET_GROUP}" "${CONFIG_DIR}"
        install -m 0644 -o "${TARGET_USER}" -g "${TARGET_GROUP}" \
            "${REPO_DIR}/config.example.toml" "${CONFIG_FILE}"
    else
        mkdir -p "${CONFIG_DIR}"
        cp "${REPO_DIR}/config.example.toml" "${CONFIG_FILE}"
    fi
    echo "Created default config at ${CONFIG_FILE}"
fi

tmp_dir="$(mktemp -d /tmp/weather-inky-web.XXXXXX)"
trap 'rm -rf "${tmp_dir}"' EXIT

# Install systemd unit for the localhost web backend.
sed \
    -e "s|__USER__|${TARGET_USER}|g" \
    -e "s|__GROUP__|${TARGET_GROUP}|g" \
    -e "s|__REPO_DIR__|${REPO_DIR}|g" \
    -e "s|__PYTHON__|${PYTHON_BIN}|g" \
    -e "s|__CONFIG_FILE__|${CONFIG_FILE}|g" \
    -e "s|__PORT__|${PORT}|g" \
    -e "s|__DISPLAY_SERVICE__|${DISPLAY_SERVICE}|g" \
    "${REPO_DIR}/systemd/${WEB_SERVICE}" > "${tmp_dir}/${WEB_SERVICE}"

sudo install -m 0644 -o root -g root "${tmp_dir}/${WEB_SERVICE}" "/etc/systemd/system/${WEB_SERVICE}"

# Allow the web UI user to restart only the display service.
SYSTEMCTL_BIN="$(command -v systemctl)"
SUDOERS_FILE="/etc/sudoers.d/weather-inky-web"
printf '%s ALL=(root) NOPASSWD: %s restart %s\n' \
    "${TARGET_USER}" "${SYSTEMCTL_BIN}" "${DISPLAY_SERVICE}" > "${tmp_dir}/weather-inky-web.sudoers"
sudo visudo -cf "${tmp_dir}/weather-inky-web.sudoers" >/dev/null
sudo install -m 0440 -o root -g root "${tmp_dir}/weather-inky-web.sudoers" "${SUDOERS_FILE}"

sudo systemctl daemon-reload
sudo systemctl enable --now "${WEB_SERVICE}"
echo "Enabled ${WEB_SERVICE} on http://127.0.0.1:${PORT}"

if [[ "${CONFIGURE_NGINX}" -eq 1 ]]; then
    if ! command -v nginx >/dev/null 2>&1; then
        echo "Installing nginx..."
        sudo apt-get update
        sudo apt-get install -y nginx
    fi

    PORTAL_DIR="/etc/nginx/weather-portal.d"
    WWW_DIR="/var/www/weather-portal"
    PORTAL_HELPER="/usr/local/sbin/update-weather-portal-index"

    sudo install -d -m 0755 -o root -g root "${PORTAL_DIR}" "${WWW_DIR}"
    sudo install -m 0755 -o root -g root "${SCRIPT_DIR}/update-portal-index.sh" "${PORTAL_HELPER}"
    sudo install -m 0644 -o root -g root "${SCRIPT_DIR}/weather-portal-nginx.conf" \
        /etc/nginx/sites-available/weather-portal
    sudo ln -sfn /etc/nginx/sites-available/weather-portal /etc/nginx/sites-enabled/weather-portal
    sudo rm -f /etc/nginx/sites-enabled/default

    sed "s|__PORT__|${PORT}|g" "${SCRIPT_DIR}/weather-portal-inky.conf" > "${tmp_dir}/inky.conf"
    sudo install -m 0644 -o root -g root "${tmp_dir}/inky.conf" "${PORTAL_DIR}/inky.conf"

    sudo "${PORTAL_HELPER}" --portal-dir "${PORTAL_DIR}" --www-dir "${WWW_DIR}"
    sudo nginx -t
    sudo systemctl enable nginx
    sudo systemctl reload-or-restart nginx

    HOSTNAME_SHORT="$(hostname -s 2>/dev/null || echo weather)"
    echo "Web UI available at http://${HOSTNAME_SHORT}.local/ (and http://${HOSTNAME_SHORT}.local/inky/)"

    # Ensure wifi-connect (if already installed) uses the nginx-safe wrapper.
    if [[ -x /usr/local/sbin/wifi-connect ]] && [[ ! -x /usr/local/sbin/wifi-connect-wrapper ]]; then
        echo "Note: wifi-connect is installed without the nginx wrapper."
        echo "Re-run ${SCRIPT_DIR}/install-wifi-connect.sh --user ${TARGET_USER} so Button D pauses nginx cleanly."
    fi
fi

sudo systemctl status --no-pager "${WEB_SERVICE}"
