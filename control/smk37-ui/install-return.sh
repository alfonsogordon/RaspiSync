#!/usr/bin/env bash
# Install only matching router/display/web versions, retaining existing config.
set -euo pipefail
[[ $EUID == 0 ]] || { echo "Run with sudo."; exit 1; }
backup=/var/backups/raspisync-smk37-return
replace() {
    local source=$1 target=$2 temp
    temp=$(mktemp "${target}.smk37-ui.XXXXXX")
    if ! cp -a "$target" "$temp" || ! cp "$source" "$temp" || ! mv -f "$temp" "$target"; then
        rm -f "$temp"; return 1
    fi
}
restore() {
    [[ -f "$backup/complete" ]] || { echo "No complete UI backup"; return 1; }
    local i=0 path service
    local services=()
    while IFS=$'\t' read -r path service; do
        replace "$backup/$i" "$path" || return 1
        services+=("$service")
        i=$((i+1))
    done < "$backup/manifest"
    systemctl restart "${services[@]}"
    for service in "${services[@]}"; do systemctl is-active --quiet "$service" || return 1; done
    echo "Restored previous HostPi, display and web; settings retained."
}
if [[ ${1:-install} == rollback ]]; then restore; exit; fi
[[ ${1:-install} == install ]] || { echo "Usage: install.sh [install|rollback]"; exit 2; }
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
ui="$root/control/smk37-ui"
paths=(/opt/hostpi/hostpi.py)
sources=("$root/host/hostpi.py")
services=(hostpi.service)
host_hash=$(git hash-object "${paths[0]}")
case "$host_hash" in
    2c0c38b2625aac98a840176d091e97725f260721|66e6b59a1aca710c07935b60521228cee23b2394) ;;
    *) echo "Unknown installed HostPi blob: $host_hash. Nothing changed."; exit 1 ;;
esac
bases=("$host_hash")

# Read active service path; do not switch a display to a different implementation.
display_exec=$(systemctl show -p ExecStart --value raspisync-display.service)
case "$display_exec" in
    *"/opt/raspisync-display/gc9a01_live_neon.py"*) display=/opt/raspisync-display/gc9a01_live_neon.py ;;
    *"/opt/raspisync-display/display.py"*) display=/opt/raspisync-display/display.py ;;
    *) echo "Unsupported display service path; nothing changed."; exit 1 ;;
esac
display_hash=$(git hash-object "$display")
case "$display_hash" in
    3ad1a7efc08cf45a0c97d4998433f7eb8ff12b45|89a49b5c2bbef34160e41f03690cfc175dda2efd) variant=themed ;;
    61aafbbf2a0e54646a5ba3c25d7f3cece13320b7) variant=crt ;;
    597707637962658f93f98a26728f2f25bb6d8b64) variant=basic ;;
    *) echo "Unknown installed display blob: $display_hash. Nothing changed."; exit 1 ;;
esac
paths+=("$display"); sources+=("$ui/display-$variant.py"); services+=(raspisync-display.service); bases+=("$display_hash")
# The themed AP dashboard is optional; the host control page is always updated.
if systemctl cat raspisync-web.service >/dev/null 2>&1; then
    web=/opt/raspisync-web/server.py
    web_exec=$(systemctl show -p ExecStart --value raspisync-web.service)
    [[ "$web_exec" == *"$web"* && -f "$web" ]] || { echo "Unknown web service path; nothing changed."; exit 1; }
    web_hash=$(git hash-object "$web")
    case "$web_hash" in
        8636614188826cfaf0824dc38d0002e8e019a13d|9a0607b2c4e54e6fb2667d40b928e4e4bc4173d3) variant=themed ;;
        178d70f9a90917a301a67d1a79cd39c5bb64a4c5) variant=basic ;;
        *) echo "Unknown installed web blob: $web_hash. Nothing changed."; exit 1 ;;
    esac
    paths+=("$web"); sources+=("$ui/web-$variant.py"); services+=(raspisync-web.service); bases+=("$web_hash")
fi
for i in "${!paths[@]}"; do
    actual=$(git hash-object "${paths[i]}")
    [[ "$actual" == "${bases[i]}" ]] || { echo "Installed blob differs for ${paths[i]}: $actual. Nothing changed."; exit 1; }
    systemctl cat "${services[i]}" >/dev/null
done
python3 - "${sources[@]}" <<'PY'
import sys
from pathlib import Path
for path in sys.argv[1:]:
    compile(Path(path).read_bytes(),path,'exec')
PY
if [[ -e "$backup" ]]; then
    [[ -f "$backup/complete" ]] || { echo "Incomplete UI backup; inspect before reinstalling."; exit 1; }
    expected_manifest=$(for i in "${!paths[@]}"; do printf '%s\t%s\n' "${paths[i]}" "${services[i]}"; done)
    [[ "$(cat "$backup/manifest")" == "$expected_manifest" ]] || { echo "Backup path mismatch; no changes made."; exit 1; }
    for i in "${!paths[@]}"; do
        [[ $(git hash-object "$backup/$i") == "${bases[i]}" ]] || { echo "Backup version mismatch; no changes made."; exit 1; }
    done
else
    mkdir -m 700 -p "$backup"
    for i in "${!paths[@]}"; do
        cp -a "${paths[i]}" "$backup/$i"
        printf '%s\t%s\n' "${paths[i]}" "${services[i]}" >> "$backup/manifest"
    done
    cp "$ui/install-return.sh" "$backup/rollback.sh"
    touch "$backup/complete"
fi
trap 'echo "Install failed; restoring backup"; restore || true' ERR
for i in "${!paths[@]}"; do replace "${sources[i]}" "${paths[i]}"; done
systemctl restart "${services[@]}"
sleep 3
for service in "${services[@]}"; do systemctl is-active --quiet "$service"; done
trap - ERR
echo "SMK37 return routing installed. Backup: $backup"
