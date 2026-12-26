#!/usr/bin/env bash
# Restore the original Chaos display on the confirmed Pi baseline. Display only.
set -euo pipefail
live=/opt/raspisync-display/gc9a01_live_neon.py
module=/opt/raspisync-display/themes_fx.py
old=56d327929d8e0d45f414231f9beffb959a085370
new=6d0ec60f42baf192b32f15b1367f5cd915e25df6
modhash=cb32429ad1b48a45afb71f127e31ec6e987cb7c7
backup="$live.pre-themed-restore"
sudo -v
[[ "$(systemctl show -p ExecStart --value raspisync-display.service)" == *"$live"* ]] || { echo "Unexpected display path; unchanged."; exit 1; }
replace_live() {
    local src=$1 temp
    temp=$(sudo mktemp "${live}.restore.XXXXXX")
    if ! sudo cp -a "$live" "$temp" || ! sudo cp "$src" "$temp" || ! sudo mv -f "$temp" "$live"; then
        sudo rm -f "$temp"; return 1
    fi
}
installed=$(sudo git hash-object "$live")
if [[ ${1:-} == rollback ]]; then
    [[ "$installed" == "$new" && "$(sudo git hash-object "$backup")" == "$old" ]] || { echo "Unexpected installed or backup version; unchanged."; exit 1; }
    replace_live "$backup"
    sudo systemctl restart raspisync-display
    sudo systemctl is-active raspisync-display
    exit
fi
if [[ "$installed" == "$new" ]]; then
    echo "Themed display already installed."; exit 0
fi
[[ "$installed" == "$old" && "$(sudo git hash-object "$module")" == "$modhash" ]] || { echo "Unknown display/module version; unchanged."; exit 1; }
stage=$(mktemp)
trap 'rm -f "$stage"' EXIT
git show "${1:-FETCH_HEAD}:control/smk37-ui/display-themed.py" > "$stage"
[[ "$(git hash-object "$stage")" == "$new" ]] || { echo "Unexpected candidate hash."; exit 1; }
python3 - "$stage" <<'PY'
import sys
from pathlib import Path
compile(Path(sys.argv[1]).read_bytes(), sys.argv[1], 'exec')
PY
if sudo test -e "$backup"; then
    [[ "$(sudo git hash-object "$backup")" == "$old" ]] || { echo "Unexpected backup; unchanged."; exit 1; }
else
    sudo cp -a "$live" "$backup"
fi
replace_live "$stage"
if sudo systemctl restart raspisync-display && sleep 3 && sudo systemctl is-active --quiet raspisync-display; then
    echo "Original themed display restored. Theme settings retained."
else
    echo "Display failed to start; restoring previous display."
    replace_live "$backup"
    sudo systemctl restart raspisync-display
    exit 1
fi
