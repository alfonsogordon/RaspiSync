#!/usr/bin/env bash
# Install or restore display/web only. Run as root via sudo.
set -euo pipefail
[[ $EUID == 0 ]] || { echo "Run with sudo"; exit 1; }
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
backup=/var/backups/raspisync-themes-fx-v1
paths=(/opt/raspisync-display/gc9a01_live_neon.py /opt/raspisync-display/themes_fx.py /opt/raspisync-web/server.py /opt/raspisync-web/themes_fx.py)
sources=("$root/diagnostics/gc9a01_live_neon.py" "$root/themes/themes_fx.py" "$root/webconfig/server.py" "$root/themes/themes_fx.py")
services=(raspisync-display.service raspisync-web.service)
restore() {
  [[ -f "$backup/complete" ]] || { echo "No complete backup at $backup"; return 1; }
  for i in "${!paths[@]}"; do
    if [[ -f "$backup/$i.absent" ]]; then rm -f "${paths[i]}"; else cp -a "$backup/$i" "${paths[i]}"; fi
  done
  systemctl restart "${services[@]}"
  echo "Original display/web restored. Theme settings retained."
}
case "${1:-install}" in
rollback) restore; exit ;;
install) ;;
*) echo "Usage: $0 [install|rollback]"; exit 2 ;;
esac
for s in "${services[@]}"; do systemctl cat "$s" >/dev/null; done
for i in 0 2; do [[ -f "${paths[i]}" ]] || { echo "Missing installed script: ${paths[i]}"; exit 1; }; done
python3 - "${sources[@]}" <<'PY'
import sys
for path in sys.argv[1:]:
    with open(path,'rb') as f: compile(f.read(),path,'exec')
import PIL, numpy
PY
if [[ ! -f "$backup/complete" ]]; then
  [[ ! -e "$backup" ]] || { echo "Incomplete backup exists: $backup (inspect before retrying)"; exit 1; }
  mkdir -p -m 700 "$backup"
  for i in "${!paths[@]}"; do
    if [[ -e "${paths[i]}" ]]; then cp -a "${paths[i]}" "$backup/$i"; else touch "$backup/$i.absent"; fi
  done
  touch "$backup/complete"
fi
trap 'echo "Installation failed; restoring backup"; restore || true' ERR
# Copy individually using an atomic rename; only restart display/web.
for i in "${!paths[@]}"; do
  tmp="${paths[i]}.themes-new"
  install -m 644 "${sources[i]}" "$tmp"
  mv -f "$tmp" "${paths[i]}"
done
systemctl restart "${services[@]}"
sleep 3
systemctl is-active "${services[@]}"
trap - ERR
echo "Themes & FX installed. Backup: $backup"
