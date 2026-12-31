#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT_DIR="${REPO_DIR}/scripts"
SERVICE_NAME="weather-inky.service"
SERVICE_DEST="/etc/systemd/system/${SERVICE_NAME}"
TARGET_USER="${SUDO_USER:-${USER}}"
PYTHON_BIN=""

INSTALL_WIFI_CONNECT=""
INSTALL_AUTO_UPDATE=""
INSTALL_WEB_UI=""
UPDATE_SCHEDULE="*-*-* 03:00:00"

usage() {
    cat <<EOF
Usage: $(basename "$0") [options]

Options:
  --user USER              User to run the service and own config/updates
                           (default: ${TARGET_USER})
  --python PATH            Python interpreter path
                           (default: <user-home>/.virtualenvs/pimoroni/bin/python)
  --with-wifi-connect      Install balena-os/wifi-connect without prompting
  --without-wifi-connect   Skip balena-os/wifi-connect without prompting
  --with-auto-update       Enable scheduled git pull + restart without prompting
  --without-auto-update    Skip auto-update timer without prompting
  --with-web-ui            Install web configuration UI (nginx portal) without prompting
  --without-web-ui         Skip web configuration UI without prompting
  --update-schedule EXPR   systemd OnCalendar schedule (default: "${UPDATE_SCHEDULE}")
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
        --with-wifi-connect)
            INSTALL_WIFI_CONNECT="yes"
            shift
            ;;
        --without-wifi-connect)
            INSTALL_WIFI_CONNECT="no"
            shift
            ;;
        --with-auto-update)
            INSTALL_AUTO_UPDATE="yes"
            shift
            ;;
        --without-auto-update)
            INSTALL_AUTO_UPDATE="no"
            shift
            ;;
        --with-web-ui)
            INSTALL_WEB_UI="yes"
            shift
            ;;
        --without-web-ui)
            INSTALL_WEB_UI="no"
            shift
            ;;
        --update-schedule)
            UPDATE_SCHEDULE="$2"
            shift 2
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

prompt_yes_no() {
    local prompt="$1"
    local reply=""
    read -r -p "${prompt} [y/N] " reply
    [[ "${reply,,}" =~ ^(y|yes)$ ]]
}

if [[ -z "${INSTALL_WIFI_CONNECT}" ]]; then
    if [[ -t 0 ]]; then
        if prompt_yes_no "Install balena-os/wifi-connect for Wi-Fi setup (hold Button D for 3s)?"; then
            INSTALL_WIFI_CONNECT="yes"
        else
            INSTALL_WIFI_CONNECT="no"
        fi
    else
        INSTALL_WIFI_CONNECT="no"
        echo "Non-interactive shell: skipping wifi-connect prompt (pass --with-wifi-connect to enable)."
    fi
fi

if [[ -z "${INSTALL_AUTO_UPDATE}" ]]; then
    if [[ -t 0 ]]; then
        if prompt_yes_no "Enable automatic updates (daily git pull and service restart)?"; then
            INSTALL_AUTO_UPDATE="yes"
        else
            INSTALL_AUTO_UPDATE="no"
        fi
    else
        INSTALL_AUTO_UPDATE="no"
        echo "Non-interactive shell: skipping auto-update prompt (pass --with-auto-update to enable)."
    fi
fi

if [[ -z "${INSTALL_WEB_UI}" ]]; then
    if [[ -t 0 ]]; then
        if prompt_yes_no "Install web configuration UI (http://$(hostname -s 2>/dev/null || echo weather).local via nginx)?"; then
            INSTALL_WEB_UI="yes"
        else
            INSTALL_WEB_UI="no"
        fi
    else
        INSTALL_WEB_UI="no"
        echo "Non-interactive shell: skipping web UI prompt (pass --with-web-ui to enable)."
    fi
fi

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

if [[ "${EUID}" -eq 0 && "${TARGET_USER}" != "root" ]]; then
    install -d -o "${TARGET_USER}" -g "${TARGET_GROUP}" "${CONFIG_DIR}"
else
    mkdir -p "${CONFIG_DIR}"
fi

if [[ ! -f "${CONFIG_FILE}" ]]; then
    if [[ "${EUID}" -eq 0 && "${TARGET_USER}" != "root" ]]; then
        install -m 0644 -o "${TARGET_USER}" -g "${TARGET_GROUP}" \
            "${REPO_DIR}/config.example.toml" "${CONFIG_FILE}"
    else
        cp "${REPO_DIR}/config.example.toml" "${CONFIG_FILE}"
    fi
    echo "Created default config at ${CONFIG_FILE}"
else
    echo "Keeping existing config at ${CONFIG_FILE}"
fi

TMP_UNIT="$(mktemp /tmp/weather-inky.service.XXXXXX)"
trap 'rm -f "${TMP_UNIT}"' EXIT

sed \
    -e "s|__USER__|${TARGET_USER}|g" \
    -e "s|__GROUP__|${TARGET_GROUP}|g" \
    -e "s|__REPO_DIR__|${REPO_DIR}|g" \
    -e "s|__PYTHON__|${PYTHON_BIN}|g" \
    -e "s|__CONFIG_FILE__|${CONFIG_FILE}|g" \
    "${REPO_DIR}/systemd/${SERVICE_NAME}" > "${TMP_UNIT}"

sudo install -m 0644 -o root -g root "${TMP_UNIT}" "${SERVICE_DEST}"
sudo systemctl daemon-reload
sudo systemctl enable --now "${SERVICE_NAME}"

if [[ "${INSTALL_WIFI_CONNECT}" == "yes" ]]; then
    "${SCRIPT_DIR}/install-wifi-connect.sh" --user "${TARGET_USER}"
fi

if [[ "${INSTALL_AUTO_UPDATE}" == "yes" ]]; then
    "${SCRIPT_DIR}/install-auto-update.sh" \
        --service "${SERVICE_NAME}" \
        --repo-dir "${REPO_DIR}" \
        --user "${TARGET_USER}" \
        --schedule "${UPDATE_SCHEDULE}"
fi

if [[ "${INSTALL_WEB_UI}" == "yes" ]]; then
    "${SCRIPT_DIR}/install-web-ui.sh" \
        --user "${TARGET_USER}" \
        --python "${PYTHON_BIN}"
fi

sudo systemctl status --no-pager "${SERVICE_NAME}"
