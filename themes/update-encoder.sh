#!/usr/bin/env bash
# Long-press patch: only replace the display script and restart its service.
set -euo pipefail
[[ $EUID == 0 ]] || { echo "Run with sudo"; exit 1; }
target=/opt/raspisync-display/gc9a01_live_neon.py
backup=/var/backups/raspisync-encoder-longpress
service=raspisync-display.service
replace() {
    local tmp
    tmp=$(mktemp "${target}.XXXXXX")
    if ! install -m 644 "$1" "$tmp" || ! mv -f "$tmp" "$target"; then
        rm -f "$tmp"; return 1
    fi
}
restore() {
    [[ -f "$backup/display.py" ]] || { echo "No encoder patch backup"; return 1; }
    replace "$backup/display.py"
    systemctl restart "$service"
    echo "Previous display restored; theme settings unchanged."
}
case "${1:-install}" in
    rollback) restore; exit ;;
    install) ;;
    *) echo "Usage: $0 [install|rollback]"; exit 2 ;;
esac
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source="$root/diagnostics/gc9a01_live_neon.py"
[[ -f "$target" && -f /opt/raspisync-display/themes_fx.py ]] || { echo "Install Themes & FX first"; exit 1; }
systemctl cat "$service" >/dev/null
python3 - "$source" <<'PY'
import sys
with open(sys.argv[1], "rb") as f:
    compile(f.read(), sys.argv[1], "exec")
PY
mkdir -p -m 700 "$backup"
if [[ ! -f "$backup/display.py" ]]; then
    cp -a "$target" "$backup/display.py.tmp"
    mv -f "$backup/display.py.tmp" "$backup/display.py"
fi
trap 'echo "Update failed; restoring previous display"; restore || true' ERR
replace "$source"
systemctl restart "$service"
sleep 3
systemctl is-active "$service"
trap - ERR
echo "Encoder hold-to-go-back installed."
