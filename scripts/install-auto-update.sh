#!/usr/bin/env bash
set -euo pipefail

# Reusable installer for a systemd timer that runs scripts/auto-update.sh.
# Creates <unit>-auto-update.{service,timer} and a minimal sudoers entry
# allowing the repo owner to restart only the target service.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
AUTO_UPDATE_SCRIPT="${SCRIPT_DIR}/auto-update.sh"
SERVICE_NAME=""
TARGET_USER="${SUDO_USER:-${USER}}"
SCHEDULE="*-*-* 03:00:00"

usage() {
    cat <<EOF
Usage: $(basename "$0") --service NAME [options]

Options:
  --service NAME   Systemd service to restart after pulling (e.g. weather-inky.service)
  --repo-dir DIR   Path to the git repository (default: ${REPO_DIR})
  --user USER      User that owns the repository (default: ${TARGET_USER})
  --schedule EXPR  systemd OnCalendar schedule (default: "${SCHEDULE}")
  -h, --help       Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --service)
            SERVICE_NAME="$2"
            shift 2
            ;;
        --repo-dir)
            REPO_DIR="$2"
            shift 2
            ;;
        --user)
            TARGET_USER="$2"
            shift 2
            ;;
        --schedule)
            SCHEDULE="$2"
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

if [[ -z "${SERVICE_NAME}" ]]; then
    echo "Error: --service NAME is required." >&2
    usage >&2
    exit 2
fi

if [[ "${SERVICE_NAME}" != *.service ]]; then
    SERVICE_NAME="${SERVICE_NAME}.service"
fi

if [[ ! -x "${AUTO_UPDATE_SCRIPT}" ]]; then
    echo "Error: ${AUTO_UPDATE_SCRIPT} not found or not executable." >&2
    exit 1
fi

if ! id "${TARGET_USER}" >/dev/null 2>&1; then
    echo "User '${TARGET_USER}' does not exist." >&2
    exit 1
fi

UNIT_BASE="${SERVICE_NAME%.service}-auto-update"
SERVICE_DEST="/etc/systemd/system/${UNIT_BASE}.service"
TIMER_DEST="/etc/systemd/system/${UNIT_BASE}.timer"
SUDOERS_FILE="/etc/sudoers.d/${UNIT_BASE}"
SYSTEMCTL_BIN="$(command -v systemctl)"

tmp_dir="$(mktemp -d /tmp/auto-update-install.XXXXXX)"
trap 'rm -rf "${tmp_dir}"' EXIT

cat > "${tmp_dir}/${UNIT_BASE}.service" <<EOF
[Unit]
Description=Auto-update ${SERVICE_NAME} from git
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
User=${TARGET_USER}
ExecStart="${AUTO_UPDATE_SCRIPT}" --repo-dir "${REPO_DIR}" --service "${SERVICE_NAME}"
EOF

cat > "${tmp_dir}/${UNIT_BASE}.timer" <<EOF
[Unit]
Description=Scheduled auto-update for ${SERVICE_NAME}

[Timer]
OnCalendar=${SCHEDULE}
RandomizedDelaySec=15m
Persistent=true

[Install]
WantedBy=timers.target
EOF

printf '%s ALL=(root) NOPASSWD: %s restart %s\n' \
    "${TARGET_USER}" "${SYSTEMCTL_BIN}" "${SERVICE_NAME}" > "${tmp_dir}/${UNIT_BASE}.sudoers"

sudo visudo -cf "${tmp_dir}/${UNIT_BASE}.sudoers" >/dev/null
sudo install -m 0440 -o root -g root "${tmp_dir}/${UNIT_BASE}.sudoers" "${SUDOERS_FILE}"
sudo install -m 0644 -o root -g root "${tmp_dir}/${UNIT_BASE}.service" "${SERVICE_DEST}"
sudo install -m 0644 -o root -g root "${tmp_dir}/${UNIT_BASE}.timer" "${TIMER_DEST}"

sudo systemctl daemon-reload
sudo systemctl enable --now "${UNIT_BASE}.timer"
echo "Enabled ${UNIT_BASE}.timer (schedule: ${SCHEDULE})"
sudo systemctl list-timers --no-pager "${UNIT_BASE}.timer"
