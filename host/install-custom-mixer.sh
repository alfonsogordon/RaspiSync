#!/usr/bin/env bash
# Only after the candidate mixer has booted and been tested in isolation.
set -euo pipefail
live=/opt/hostpi/hostpi.py
backup="$live.pre-custom-mixer"
drop=/etc/systemd/system/hostpi.service.d/99-custom-mixer.conf
base_hash=adc9192a94331289f92f33084ef8246004e8e60f
previous_hash=4c9ca934211f10fbbd3da73e6692469cde485c5d
candidate_hash=3d3efc3eff73e4f64e3956932f6a75a0df5a871e
stage=$(mktemp)
conf=$(mktemp)
trap 'rm -f "$stage" "$conf"' EXIT
printf '[Service]\nEnvironment=HOSTPI_CUSTOM_MIXER=1\n' > "$conf"
sudo -v
replace_live() {
    local temp
    temp=$(sudo mktemp /opt/hostpi/.hostpi-custom-mixer.XXXXXX)
    if ! sudo cp -a "$live" "$temp" || ! sudo cp "$1" "$temp" || ! sudo mv -f "$temp" "$live"; then
        sudo rm -f "$temp"
        return 1
    fi
}
restart() {
    sudo systemctl daemon-reload && sudo systemctl restart hostpi &&
        sleep 3 && sudo systemctl is-active --quiet hostpi
}
if [[ ${1:-} == rollback ]]; then
    [[ $(sudo git hash-object "$backup") == "$base_hash" &&
       ( $(sudo git hash-object "$live") == "$candidate_hash" || $(sudo git hash-object "$live") == "$previous_hash" ) ]] ||
        { echo "Host or backup differs; no changes made."; exit 1; }
    sudo cmp -s "$drop" "$conf" ||
        { echo "Custom mixer override differs; no changes made."; exit 1; }
    replace_live "$backup"
    sudo rm "$drop"
    restart
    echo "Restored hardware-confirmed Shrub native LOCAL host."
    exit
fi
git show "${1:-FETCH_HEAD}:host/hostpi.py" > "$stage"
python3 - "$stage" <<'PY'
import sys
from pathlib import Path
compile(Path(sys.argv[1]).read_bytes(), sys.argv[1], 'exec')
PY
[[ $(git hash-object "$stage") == "$candidate_hash" ]] ||
    { echo "Candidate differs; no changes made."; exit 1; }
installed=$(sudo git hash-object "$live")
if [[ $installed == "$candidate_hash" ]] && sudo cmp -s "$drop" "$conf"; then
    echo "Already installed."; exit
fi
if [[ $installed == "$previous_hash" ]]; then
    sudo cmp -s "$drop" "$conf" && [[ $(sudo git hash-object "$backup") == "$base_hash" ]] ||
        { echo "Backup or override differs; no changes made."; exit 1; }
    if replace_live "$stage" && restart; then
        echo "Custom mixer detection updated."
    else
        echo "Update failed; restoring stock host."
        replace_live "$backup"
        sudo rm "$drop"
        restart
        exit 1
    fi
    exit
fi
[[ $installed == "$base_hash" ]] ||
    { echo "Installed HostPi differs: $installed. No changes made."; exit 1; }
if sudo test -e "$drop"; then echo "Override already exists; no changes made."; exit 1; fi
if sudo test -e "$backup"; then
    [[ $(sudo git hash-object "$backup") == "$base_hash" ]] ||
        { echo "Backup differs; no changes made."; exit 1; }
else
    sudo cp -a "$live" "$backup"
fi
sudo mkdir -p "$(dirname "$drop")"
if replace_live "$stage" && sudo install -m 644 "$conf" "$drop" && restart; then
    echo "Custom mixer host running. Backup: $backup"
else
    echo "Installation failed; restoring host."
    replace_live "$backup"
    if sudo cmp -s "$drop" "$conf"; then sudo rm "$drop"; fi
    restart
    exit 1
fi
