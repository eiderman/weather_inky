#!/usr/bin/env bash
set -euo pipefail

# Reusable installer for balena-os/wifi-connect on Raspberry Pi OS / Debian.
# Downloads the latest release matching the host userspace architecture
# (avoiding balena's outdated raspbian-install.sh, which is pinned to an old
# 32-bit armhf release) and configures a minimal sudoers rule so a non-root
# service user can launch it without a password.

RELEASE_BASE_URL="https://github.com/balena-os/wifi-connect/releases/latest/download"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WRAPPER_SRC="${SCRIPT_DIR}/wifi-connect-wrapper.sh"
WRAPPER_DEST="/usr/local/sbin/wifi-connect-wrapper"
INSTALL_BIN="/usr/local/sbin/wifi-connect"
INSTALL_UI_DIR="/usr/local/share/wifi-connect/ui"
TARGET_USER="${SUDO_USER:-${USER}}"
CONFIGURE_SUDOERS=1
FORCE_REINSTALL=0

usage() {
    cat <<EOF
Usage: $(basename "$0") [options]

Options:
  --user USER      Service user granted passwordless sudo for wifi-connect
                   (default: ${TARGET_USER})
  --no-sudoers     Skip installing /etc/sudoers.d/wifi-connect
  --reinstall      Reinstall wifi-connect even if a working copy exists
  -h, --help       Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --user)
            TARGET_USER="$2"
            shift 2
            ;;
        --no-sudoers)
            CONFIGURE_SUDOERS=0
            shift
            ;;
        --reinstall)
            FORCE_REINSTALL=1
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

find_wifi_connect() {
    if command -v wifi-connect >/dev/null 2>&1; then
        command -v wifi-connect
        return 0
    fi
    for candidate in /usr/local/sbin/wifi-connect /usr/sbin/wifi-connect /usr/bin/wifi-connect; do
        if [[ -x "${candidate}" ]]; then
            echo "${candidate}"
            return 0
        fi
    done
    return 1
}

detect_target_triple() {
    local arch=""
    if command -v dpkg >/dev/null 2>&1; then
        arch="$(dpkg --print-architecture)"
    else
        arch="$(uname -m)"
    fi

    case "${arch}" in
        arm64|aarch64)
            echo "aarch64-unknown-linux-gnu"
            ;;
        armhf|armv7l|armv7)
            echo "armv7-unknown-linux-gnueabihf"
            ;;
        amd64|x86_64)
            echo "x86_64-unknown-linux-gnu"
            ;;
        i386|i686)
            echo "i686-unknown-linux-gnu"
            ;;
        *)
            echo "Unsupported architecture for wifi-connect: ${arch}" >&2
            return 1
            ;;
    esac
}

if ! id "${TARGET_USER}" >/dev/null 2>&1; then
    echo "User '${TARGET_USER}' does not exist." >&2
    exit 1
fi

WIFI_CONNECT_BIN="$(find_wifi_connect || true)"
NEEDS_INSTALL=0
if [[ "${FORCE_REINSTALL}" -eq 1 || -z "${WIFI_CONNECT_BIN}" ]]; then
    NEEDS_INSTALL=1
elif ! "${WIFI_CONNECT_BIN}" --version >/dev/null 2>&1; then
    echo "Existing wifi-connect at ${WIFI_CONNECT_BIN} failed to run (likely wrong architecture); reinstalling."
    NEEDS_INSTALL=1
elif [[ ! -d "${INSTALL_UI_DIR}" && ! -d "/usr/share/wifi-connect/ui" ]]; then
    echo "wifi-connect UI assets missing; reinstalling."
    NEEDS_INSTALL=1
fi

if [[ "${NEEDS_INSTALL}" -eq 0 ]]; then
    echo "wifi-connect is already installed at ${WIFI_CONNECT_BIN} ($("${WIFI_CONNECT_BIN}" --version))"
else
    if ! command -v nmcli >/dev/null 2>&1; then
        echo "Warning: NetworkManager (nmcli) was not detected. balena-os/wifi-connect requires NetworkManager." >&2
    fi

    TARGET_TRIPLE="$(detect_target_triple)"
    BIN_ARCHIVE="wifi-connect-${TARGET_TRIPLE}.tar.gz"
    UI_ARCHIVE="wifi-connect-ui.tar.gz"

    tmp_dir="$(mktemp -d /tmp/wifi-connect-install.XXXXXX)"
    trap 'rm -rf "${tmp_dir}"' EXIT

    echo "Downloading ${BIN_ARCHIVE}..."
    curl -fsSL "${RELEASE_BASE_URL}/${BIN_ARCHIVE}" -o "${tmp_dir}/bin.tar.gz"
    echo "Downloading ${UI_ARCHIVE}..."
    curl -fsSL "${RELEASE_BASE_URL}/${UI_ARCHIVE}" -o "${tmp_dir}/ui.tar.gz"

    mkdir -p "${tmp_dir}/bin"
    tar -xzf "${tmp_dir}/bin.tar.gz" -C "${tmp_dir}/bin"
    if [[ ! -f "${tmp_dir}/bin/wifi-connect" ]]; then
        echo "wifi-connect binary missing from ${BIN_ARCHIVE}." >&2
        exit 1
    fi

    sudo install -m 0755 -o root -g root "${tmp_dir}/bin/wifi-connect" "${INSTALL_BIN}"
    sudo rm -rf "${INSTALL_UI_DIR}"
    sudo install -d -m 0755 -o root -g root "${INSTALL_UI_DIR}"
    sudo tar -xzf "${tmp_dir}/ui.tar.gz" -C "${INSTALL_UI_DIR}"

    WIFI_CONNECT_BIN="${INSTALL_BIN}"
    echo "Installed $("${WIFI_CONNECT_BIN}" --version) at ${WIFI_CONNECT_BIN}"
fi

if [[ -f "${WRAPPER_SRC}" ]]; then
    sudo install -m 0755 -o root -g root "${WRAPPER_SRC}" "${WRAPPER_DEST}"
    SUDOERS_TARGET="${WRAPPER_DEST}"
    echo "Installed nginx-safe wrapper at ${WRAPPER_DEST}"
else
    SUDOERS_TARGET="${WIFI_CONNECT_BIN}"
fi

if [[ "${CONFIGURE_SUDOERS}" -eq 1 ]]; then
    SUDOERS_FILE="/etc/sudoers.d/wifi-connect"
    tmp_sudoers="$(mktemp /tmp/sudoers-wifi-connect.XXXXXX)"
    trap 'rm -rf "${tmp_dir:-}" "${tmp_sudoers}"' EXIT
    printf '%s ALL=(root) NOPASSWD: %s\n' "${TARGET_USER}" "${SUDOERS_TARGET}" > "${tmp_sudoers}"
    sudo visudo -cf "${tmp_sudoers}" >/dev/null
    sudo install -m 0440 -o root -g root "${tmp_sudoers}" "${SUDOERS_FILE}"
    echo "Configured passwordless sudo for ${TARGET_USER} -> ${SUDOERS_TARGET} (${SUDOERS_FILE})"
fi
