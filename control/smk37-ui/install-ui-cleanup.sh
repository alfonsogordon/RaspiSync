#!/usr/bin/env bash
# Update only the two installed Python files; keep all configuration and services.
set -euo pipefail
host=/opt/hostpi/hostpi.py
display=/opt/raspisync-display/gc9a01_live_neon.py
mod=/opt/raspisync-display/themes_fx.py
old_h=3d3efc3eff73e4f64e3956932f6a75a0df5a871e
new_h=668622b02f55ff90df570cda3d1d4a851bf0ff01
old_d=6d0ec60f42baf192b32f15b1367f5cd915e25df6
new_d=eb9c5b5ce9ff00b6caa283b04bf42b31f61ab886
mod_hash=cb32429ad1b48a45afb71f127e31ec6e987cb7c7
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
sudo -v
hash() { sudo git hash-object "$1"; }
fail() { echo "$*; no changes made."; exit 1; }
replace() {
    local src=$1 dest=$2 temp
    temp=$(sudo mktemp "$dest.ui-cleanup.XXXXXX") || return 1
    if ! sudo cp -a "$dest" "$temp" || ! sudo cp "$src" "$temp" || ! sudo mv -f "$temp" "$dest"; then
        sudo rm -f "$temp"; return 1
    fi
}
restart() {
    sudo systemctl restart hostpi raspisync-display &&
        sleep 3 && sudo systemctl is-active --quiet hostpi &&
        sudo systemctl is-active --quiet raspisync-display
}
backup() {
    if sudo test -e "$1.pre-ui-cleanup"; then
        [[ $(hash "$1.pre-ui-cleanup") == "$2" ]] || fail "Backup mismatch: $1"
    else
        sudo cp -a "$1" "$1.pre-ui-cleanup"
    fi
}
[[ $(systemctl show -p ExecStart --value hostpi) == *"$host"* ]] || fail "Unexpected host service path"
[[ $(systemctl show -p ExecStart --value raspisync-display) == *"$display"* ]] || fail "Unexpected display service path"
[[ $(hash "$mod") == "$mod_hash" ]] || fail "Unknown themes module"
h=$(hash "$host"); d=$(hash "$display")
if [[ ${1:-} == rollback ]]; then
    [[ $h == "$new_h" && $d == "$new_d" ]] || fail "Installed version differs"
    [[ $(hash "$host.pre-ui-cleanup") == "$old_h" && $(hash "$display.pre-ui-cleanup") == "$old_d" ]] || fail "Backup differs"
    replace "$host.pre-ui-cleanup" "$host"
    replace "$display.pre-ui-cleanup" "$display"
    restart
    echo "Previous working mixer host and display restored."
    exit
fi
if [[ $h == "$new_h" && $d == "$new_d" ]]; then echo "UI cleanup already installed."; exit; fi
[[ $h == "$old_h" && $d == "$old_d" ]] || fail "Installed host ($h) or display ($d) differs"
git show "${1:-FETCH_HEAD}:host/hostpi.py" > "$stage/host.py"
git show "${1:-FETCH_HEAD}:control/smk37-ui/display-themed.py" > "$stage/display.py"
[[ $(git hash-object "$stage/host.py") == "$new_h" && $(git hash-object "$stage/display.py") == "$new_d" ]] || fail "Candidate differs"
python3 -m py_compile "$stage/host.py" "$stage/display.py"
backup "$host" "$old_h"
backup "$display" "$old_d"
if replace "$stage/host.py" "$host" && replace "$stage/display.py" "$display" && restart; then
    echo "Circular menus and mixer pickup cleanup installed."
else
    echo "Update failed; restoring both previous files."
    replace "$host.pre-ui-cleanup" "$host"
    replace "$display.pre-ui-cleanup" "$display"
    restart
    exit 1
fi
