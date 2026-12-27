#!/usr/bin/env bash
# Display and AP web UI only. Never restart hostpi or touch network settings.
set -euo pipefail
mode=${1:-install}
ref=${2:-FETCH_HEAD}
case "$mode" in install|rollback|display|web|rollback-display|rollback-web) ;; *) echo "Usage: install-overhaul.sh [install|rollback|display|web|rollback-display|rollback-web] [ref]"; exit 2;; esac
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
sudo -v
hash() { sudo git hash-object "$1"; }
fail() { echo "$*; no changes made."; exit 1; }
paths=(); services=(); sources=(); hashes=(); known_hashes=()
add() {
    paths+=("$1"); services+=("$2"); sources+=("$3"); hashes+=("$4"); known_hashes+=("$5")
}
if [[ $mode != web && $mode != rollback-web ]]; then
    add /opt/raspisync-display/gc9a01_live_neon.py raspisync-display.service control/smk37-ui/display-themed.py d62950accbef3d3c5508fffa33afe7ea27c406c1 'fa9f08aa18ed9bd982639e289f6cdbdaedf845d6 eb9c5b5ce9ff00b6caa283b04bf42b31f61ab886 6d0ec60f42baf192b32f15b1367f5cd915e25df6'
fi
if [[ $mode != display && $mode != rollback-display ]]; then
    if systemctl cat raspisync-web.service >/dev/null 2>&1; then
        add /opt/raspisync-web/server.py raspisync-web.service control/smk37-ui/web-themed.py c34fbda2384a467d32199d421d045385b74661a6 'dcbb73ef750d5babe0f87b627a6d8d882382a6e2 70296e21b9b78c7375f5aa50bb0d56fce34a4f7c'
    elif [[ $mode == web || $mode == rollback-web ]]; then
        fail "No AP web service"
    else
        echo "AP web service not installed; display only."
    fi
fi
replace() {
    local src=$1 dst=$2 tmp
    tmp=$(sudo mktemp "$dst.overhaul.XXXXXX") || return 1
    if ! sudo cp -a "$dst" "$tmp" || ! sudo cp "$src" "$tmp" || ! sudo mv -f "$tmp" "$dst"; then
        sudo rm -f "$tmp"; return 1
    fi
}
known() { [[ " ${known_hashes[$1]} " == *" $2 "* ]]; }
changed=()
for i in "${!paths[@]}"; do
    path=${paths[i]}
    [[ $(systemctl show -p ExecStart --value "${services[i]}") == *"$path"* ]] || fail "Unexpected service path"
    [[ $(hash "$(dirname "$path")/themes_fx.py") == cb32429ad1b48a45afb71f127e31ec6e987cb7c7 ]] || fail "Unknown theme module for $path"
    current=$(hash "$path")
    backup="$path.pre-overhaul"
    if [[ $mode == rollback* ]]; then
        if known "$i" "$current"; then continue; fi
        [[ $current == "${hashes[i]}" ]] || fail "Unknown installed version $path ($current)"
        sudo test -f "$backup" && known "$i" "$(hash "$backup")" || fail "Backup differs: $path"
        sudo cp "$backup" "$stage/$i.next"
    else
        if [[ $current == "${hashes[i]}" ]]; then continue; fi
        known "$i" "$current" || fail "Unknown installed version $path ($current)"
        git show "$ref:${sources[i]}" > "$stage/$i.next"
        [[ $(git hash-object "$stage/$i.next") == "${hashes[i]}" ]] || fail "Candidate differs: $path"
        if sudo test -e "$backup"; then
            [[ $(hash "$backup") == "$current" ]] || fail "Existing backup differs: $path"
        fi
    fi
    sudo cp "$path" "$stage/$i.old"
    python3 -m py_compile "$stage/$i.next"
    changed+=("$i")
done
if (( ${#changed[@]} == 0 )); then echo "Requested UI version already installed."; exit; fi
if [[ $mode != rollback* ]]; then
    for i in "${changed[@]}"; do
        path=${paths[i]}
        if ! sudo test -e "$path.pre-overhaul"; then sudo cp -a "$path" "$path.pre-overhaul"; fi
    done
fi
restart() {
    local service
    for i in "${changed[@]}"; do sudo systemctl restart "${services[i]}" || return 1; done
    sleep 3
    for i in "${changed[@]}"; do sudo systemctl is-active --quiet "${services[i]}" || return 1; done
}
ok=true
for i in "${changed[@]}"; do replace "$stage/$i.next" "${paths[i]}" || { ok=false; break; }; done
if $ok && restart; then
    echo "UI $mode complete; HostPi, MIDI clock and hotspot untouched."
else
    echo "UI update failed; restoring previous files."
    for i in "${changed[@]}"; do replace "$stage/$i.old" "${paths[i]}"; done
    restart
    exit 1
fi
