#!/usr/bin/env bash
set -euo pipefail

# Runs balena-os/wifi-connect while temporarily stopping nginx (if active) so
# port 80 is free for captive-portal detection on the setup AP. nginx is always
# restarted on exit, including errors and SIGTERM/SIGINT.

NGINX_UNIT="nginx"
NGINX_WAS_ACTIVE=0
CHILD_PID=""

find_real_wifi_connect() {
    for candidate in /usr/local/sbin/wifi-connect /usr/sbin/wifi-connect /usr/bin/wifi-connect; do
        if [[ -x "${candidate}" ]]; then
            echo "${candidate}"
            return 0
        fi
    done
    return 1
}

restore_nginx() {
    if [[ "${NGINX_WAS_ACTIVE}" -eq 1 ]]; then
        NGINX_WAS_ACTIVE=0
        systemctl start "${NGINX_UNIT}" || true
    fi
}

forward_signal() {
    local sig="$1"
    if [[ -n "${CHILD_PID}" ]]; then
        kill "-${sig}" "${CHILD_PID}" 2>/dev/null || true
        wait "${CHILD_PID}" 2>/dev/null || true
    fi
}

main() {
    local wifi_bin=""
    if ! wifi_bin="$(find_real_wifi_connect)"; then
        echo "wifi-connect binary not found." >&2
        return 1
    fi

    trap restore_nginx EXIT
    trap 'forward_signal TERM; exit 143' TERM
    trap 'forward_signal INT; exit 130' INT

    if command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet "${NGINX_UNIT}"; then
        echo "Temporarily stopping ${NGINX_UNIT} so wifi-connect can bind port 80." >&2
        systemctl stop "${NGINX_UNIT}"
        NGINX_WAS_ACTIVE=1
    fi

    "${wifi_bin}" "$@" &
    CHILD_PID=$!
    local rc=0
    wait "${CHILD_PID}" || rc=$?
    CHILD_PID=""
    return "${rc}"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
