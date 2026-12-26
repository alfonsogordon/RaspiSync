#!/usr/bin/env bash
# Run from ~/RaspiSync, after fetching the SMK37 test branch. No checkout.
set -euo pipefail
live=/opt/hostpi/hostpi.py
backup="$live.pre-smk37"
base_hash=b3679427a634f8a90bc0b5acf789ca106dd159d3
sudo -v

replace_live() {
    local src=$1
    local temp
    temp=$(sudo mktemp /opt/hostpi/.hostpi-smk37.XXXXXX)
    if ! sudo cp -a "$live" "$temp" || ! sudo cp "$src" "$temp" || ! sudo mv -f "$temp" "$live"; then
        sudo rm -f "$temp"
        return 1
    fi
}

if [[ ${1:-} == rollback ]]; then
    sudo test -f "$backup" || { echo "No SMK37 backup found"; exit 1; }
    replace_live "$backup"
    sudo systemctl restart hostpi
    sudo systemctl is-active hostpi
    exit
fi

rev=${1:-FETCH_HEAD}
stage=$(mktemp)
trap 'rm -f "$stage"' EXIT
git show "$rev:host/hostpi.py" > "$stage"
python3 - "$stage" <<'PY'
import sys
from pathlib import Path
compile(Path(sys.argv[1]).read_bytes(), sys.argv[1], 'exec')
PY
installed=$(sudo git hash-object "$live")
candidate=$(git hash-object "$stage")
if [[ $installed == "$candidate" ]]; then
    echo "SMK37 update already installed."
    exit 0
fi
if [[ $installed != "$base_hash" ]]; then
    echo "Installed HostPi differs from the captured baseline. No changes made."
    echo "Installed blob: $installed"
    exit 1
fi
if sudo test -e "$backup"; then
    [[ $(sudo git hash-object "$backup") == "$base_hash" ]] || {
        echo "Existing backup differs from the expected baseline; no changes made."; exit 1;
    }
else
    sudo cp -a "$live" "$backup"
fi
replace_live "$stage"
if sudo systemctl restart hostpi && sleep 3 && sudo systemctl is-active --quiet hostpi; then
    echo "SMK37 update running. Backup: $backup"
else
    echo "Service failed; restoring backup."
    replace_live "$backup"
    sudo systemctl restart hostpi
    exit 1
fi
