#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_USER="${SUDO_USER:-$USER}"
TARGET_GROUP="$(id -gn "${TARGET_USER}")"
TARGET_HOME="$(eval echo "~${TARGET_USER}")"
CONFIG_DIR="${TARGET_HOME}/.config/weather_inky"
CONFIG_FILE="${CONFIG_DIR}/config.toml"
SERVICE_DEST="/etc/systemd/system/weather-inky.service"

mkdir -p "${CONFIG_DIR}"
if [[ ! -f "${CONFIG_FILE}" ]]; then
    cp "${REPO_DIR}/config.example.toml" "${CONFIG_FILE}"
    echo "Created default config at ${CONFIG_FILE}"
else
    echo "Keeping existing config at ${CONFIG_FILE}"
fi

TMP_UNIT="$(mktemp)"
trap 'rm -f "${TMP_UNIT}"' EXIT

sed \
    -e "s|__USER__|${TARGET_USER}|g" \
    -e "s|__GROUP__|${TARGET_GROUP}|g" \
    -e "s|__HOME__|${TARGET_HOME}|g" \
    -e "s|__REPO_DIR__|${REPO_DIR}|g" \
    "${REPO_DIR}/systemd/weather-inky.service" > "${TMP_UNIT}"

sudo cp "${TMP_UNIT}" "${SERVICE_DEST}"
sudo chmod 644 "${SERVICE_DEST}"
sudo systemctl daemon-reload
sudo systemctl enable --now weather-inky.service
sudo systemctl status --no-pager weather-inky.service
