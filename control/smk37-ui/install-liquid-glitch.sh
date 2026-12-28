#!/usr/bin/env bash
# Only the display process/file is touched; never restart the MIDI host.
set -euo pipefail
display=/opt/raspisync-display/gc9a01_live_neon.py
mod=/opt/raspisync-display/themes_fx.py
previous=d62950accbef3d3c5508fffa33afe7ea27c406c1
wheel=fa9f08aa18ed9bd982639e289f6cdbdaedf845d6
cleanup=eb9c5b5ce9ff00b6caa283b04bf42b31f61ab886
earlier=6d0ec60f42baf192b32f15b1367f5cd915e25df6
liquid=f9882d17058cf7e0c2bf54858ffdf1ba74593646
fast=1c66467096f8a5d5dd9ba013254fece8c5666580
smooth=8561a97ae21d17fac7be709a03c9c0bf21bf270f
rest=2442e5ec30f784866556bc290cfc46303320ca9f
candidate=cd3173886b52e446b0b46ae8f334824f75842791
mod_hash=cb32429ad1b48a45afb71f127e31ec6e987cb7c7
backup="$display.pre-liquid-glitch"
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
sudo -v
hash() { sudo git hash-object "$1"; }
fail() { echo "$*; no changes made."; exit 1; }
known() { [[ $1 == "$previous" || $1 == "$earlier" || $1 == "$wheel" || $1 == "$cleanup" || $1 == "$liquid" || $1 == "$fast" || $1 == "$smooth" || $1 == "$rest" ]]; }
replace() {
    local src=$1 temp
    temp=$(sudo mktemp "$display.liquid-glitch.XXXXXX") || return 1
    if ! sudo cp -a "$display" "$temp" || ! sudo cp "$src" "$temp" || ! sudo mv -f "$temp" "$display"; then
        sudo rm -f "$temp"; return 1
    fi
}
restart() {
    sudo systemctl restart raspisync-display && sleep 3 &&
        sudo systemctl is-active --quiet raspisync-display
}
[[ $(systemctl show -p ExecStart --value raspisync-display) == *"$display"* ]] || fail "Unexpected display service path"
[[ $(hash "$mod") == "$mod_hash" ]] || fail "Unknown themes module"
current=$(hash "$display")
if [[ ${1:-} == rollback ]]; then
    [[ $current == "$candidate" ]] || fail "Installed display differs ($current)"
    sudo test -f "$backup" && known "$(hash "$backup")" || fail "Backup missing or differs"
    sudo cp "$display" "$stage/current.py"
    if replace "$backup" && restart; then
        echo "Previous display restored; MIDI host untouched."
    else
        echo "Rollback failed; restoring Liquid Glitch."
        replace "$stage/current.py"
        restart
        exit 1
    fi
    exit
fi
if [[ $current == "$candidate" ]]; then echo "Liquid Glitch already installed."; exit; fi
known "$current" || fail "Installed display ($current) differs"
git show "${1:-FETCH_HEAD}:control/smk37-ui/display-themed.py" > "$stage/display.py"
[[ $(git hash-object "$stage/display.py") == "$candidate" ]] || fail "Candidate differs"
python3 -m py_compile "$stage/display.py"
if sudo test -e "$backup"; then
    [[ $(hash "$backup") == "$current" ]] || fail "Existing backup differs"
else
    sudo cp -a "$display" "$backup"
fi
if replace "$stage/display.py" && restart; then
    echo "Liquid Glitch installed; MIDI host untouched."
else
    echo "Update failed; restoring previous display."
    replace "$backup"
    restart
    exit 1
fi
