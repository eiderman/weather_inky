#!/usr/bin/env bash
set -euo pipefail

# Regenerates the nginx root route (00-root.conf) and landing page from
# drop-in snippets in /etc/nginx/weather-portal.d/*.conf.
#
# Each app drop-in declares metadata comments:
#   # portal-title: My App
#   # portal-path: /myapp/
#   # portal-description: Short summary

PORTAL_DIR="/etc/nginx/weather-portal.d"
WWW_DIR="/var/www/weather-portal"
ROOT_CONF="${PORTAL_DIR}/00-root.conf"

usage() {
    cat <<EOF
Usage: $(basename "$0") [options]

Options:
  --portal-dir DIR  Directory containing app drop-in *.conf files
                    (default: ${PORTAL_DIR})
  --www-dir DIR     Directory to write index.html into
                    (default: ${WWW_DIR})
  -h, --help        Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --portal-dir)
            PORTAL_DIR="$2"
            ROOT_CONF="${PORTAL_DIR}/00-root.conf"
            shift 2
            ;;
        --www-dir)
            WWW_DIR="$2"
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

html_escape() {
    printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g' -e 's/"/\&quot;/g'
}

extract_meta() {
    local file="$1"
    local key="$2"
    sed -n "s/^#[[:space:]]*${key}:[[:space:]]*//p" "${file}" | head -n 1
}

mkdir -p "${PORTAL_DIR}" "${WWW_DIR}"

titles=()
paths=()
descs=()

shopt -s nullglob
for conf in "${PORTAL_DIR}"/*.conf; do
    base="$(basename "${conf}")"
    [[ "${base}" == "00-root.conf" ]] && continue
    p="$(extract_meta "${conf}" "portal-path")"
    [[ -z "${p}" ]] && continue
    t="$(extract_meta "${conf}" "portal-title")"
    d="$(extract_meta "${conf}" "portal-description")"
    titles+=("${t:-${base%.conf}}")
    paths+=("${p}")
    descs+=("${d}")
done
shopt -u nullglob

count="${#paths[@]}"
if [[ "${count}" -eq 1 ]]; then
    cat > "${ROOT_CONF}" <<EOF
location = / {
    return 302 ${paths[0]};
}
EOF
elif [[ "${count}" -ge 2 ]]; then
    cat > "${ROOT_CONF}" <<EOF
location = / {
    root ${WWW_DIR};
    try_files /index.html =404;
}
EOF
    {
        cat <<'EOF'
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Weather Portal</title>
<style>
  body { margin: 0; padding: 32px 16px; font-family: system-ui, -apple-system, sans-serif; background: #f4f2ec; color: #1a1f24; }
  main { max-width: 640px; margin: 0 auto; }
  h1 { margin: 0 0 18px; font-size: 1.5rem; }
  a.card { display: block; background: #fff; border: 1px solid #d8d3c8; border-radius: 10px; padding: 16px 18px; margin-bottom: 12px; color: inherit; text-decoration: none; }
  a.card:hover { border-color: #1d4e89; }
  .title { font-weight: 700; font-size: 1.05rem; color: #1d4e89; }
  .desc { margin-top: 4px; font-size: 0.92rem; color: #5a646e; }
</style>
</head>
<body>
<main>
  <h1>Weather Portal</h1>
EOF
        for i in "${!paths[@]}"; do
            esc_path="$(html_escape "${paths[$i]}")"
            esc_title="$(html_escape "${titles[$i]}")"
            esc_desc="$(html_escape "${descs[$i]}")"
            printf '  <a class="card" href="%s"><div class="title">%s</div>' "${esc_path}" "${esc_title}"
            if [[ -n "${esc_desc}" ]]; then
                printf '<div class="desc">%s</div>' "${esc_desc}"
            fi
            printf '</a>\n'
        done
        cat <<'EOF'
</main>
</body>
</html>
EOF
    } > "${WWW_DIR}/index.html"
else
    rm -f "${ROOT_CONF}"
fi
