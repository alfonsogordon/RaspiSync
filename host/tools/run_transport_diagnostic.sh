#!/bin/sh
set -eu
if [ "$(id -u)" -ne 0 ]; then
  echo 'Run with sudo: sudo sh /opt/hostpi/tools/run_transport_diagnostic.sh --listen or --pulse' >&2
  exit 1
fi
if [ "${1:-}" != '--listen' ] && [ "${1:-}" != '--pulse' ]; then
  echo 'Usage: sudo sh /opt/hostpi/tools/run_transport_diagnostic.sh --listen [--seconds 30] | --pulse' >&2
  exit 2
fi
RESTORE=0
if systemctl is-active --quiet hostpi; then
  RESTORE=1
  systemctl stop hostpi
fi
cleanup() {
  if [ "$RESTORE" -eq 1 ]; then
    echo 'Restarting HostPi service...'
    systemctl start hostpi || echo 'WARNING: failed to restart HostPi; inspect systemctl status hostpi'
  fi
}
trap cleanup EXIT
python3 /opt/hostpi/tools/hostpi_transport_test.py "$@"
