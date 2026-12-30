#!/usr/bin/env bash
set -euo pipefail

# Reusable git auto-updater for systemd-managed services.
# Fetches upstream, fast-forwards only when clean and behind, and restarts
# the target systemd service only if HEAD actually moved.

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE_NAME=""
RESTART_SERVICE=1
DRY_RUN=0

usage() {
    cat <<EOF
Usage: $(basename "$0") [options]

Options:
  --repo-dir DIR   Path to the git repository (default: parent of this script)
  --service NAME   Systemd service to restart when updates are pulled
  --no-restart     Pull updates without restarting any service
  --dry-run        Check for updates without pulling or restarting
  -h, --help       Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --repo-dir)
            REPO_DIR="$2"
            shift 2
            ;;
        --service)
            SERVICE_NAME="$2"
            shift 2
            ;;
        --no-restart)
            RESTART_SERVICE=0
            shift
            ;;
        --dry-run)
            DRY_RUN=1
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

if [[ "${RESTART_SERVICE}" -eq 1 && -z "${SERVICE_NAME}" ]]; then
    echo "Error: --service NAME is required unless --no-restart is specified." >&2
    exit 2
fi

if [[ ! -d "${REPO_DIR}/.git" ]]; then
    echo "Error: ${REPO_DIR} is not a git repository." >&2
    exit 1
fi

cd "${REPO_DIR}"

if ! git rev-parse --abbrev-ref --symbolic-full-name '@{u}' >/dev/null 2>&1; then
    echo "Error: current branch in ${REPO_DIR} has no upstream tracking branch." >&2
    exit 1
fi

if ! git fetch --quiet; then
    echo "Network/fetch unavailable for ${REPO_DIR}; skipping auto-update."
    exit 0
fi

OLD_HEAD="$(git rev-parse HEAD)"
UPSTREAM_HEAD="$(git rev-parse '@{u}')"

if [[ "${OLD_HEAD}" == "${UPSTREAM_HEAD}" ]]; then
    echo "Already up to date (${OLD_HEAD:0:7})."
    exit 0
fi

if ! git diff --quiet || ! git diff --cached --quiet; then
    echo "Working tree in ${REPO_DIR} has uncommitted changes; skipping auto-update." >&2
    exit 1
fi

if [[ "${DRY_RUN}" -eq 1 ]]; then
    echo "Update available: ${OLD_HEAD:0:7} -> ${UPSTREAM_HEAD:0:7} (dry-run)."
    exit 0
fi

echo "Updating ${REPO_DIR}: ${OLD_HEAD:0:7} -> ${UPSTREAM_HEAD:0:7}"
git pull --ff-only --quiet

NEW_HEAD="$(git rev-parse HEAD)"
if [[ "${NEW_HEAD}" == "${OLD_HEAD}" ]]; then
    echo "No changes applied."
    exit 0
fi

echo "Updated to ${NEW_HEAD:0:7}."

if [[ "${RESTART_SERVICE}" -eq 1 ]]; then
    echo "Restarting ${SERVICE_NAME}..."
    if [[ "${EUID}" -eq 0 ]]; then
        systemctl restart "${SERVICE_NAME}"
    else
        sudo -n "$(command -v systemctl)" restart "${SERVICE_NAME}"
    fi
fi
