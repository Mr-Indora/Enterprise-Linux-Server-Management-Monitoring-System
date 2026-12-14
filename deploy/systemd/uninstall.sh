#!/usr/bin/env bash
set -euo pipefail
if (( EUID != 0 )); then echo "FAIL: run uninstall.sh as root." >&2; exit 1; fi
purge=0
if [[ "${1:-}" == "--purge-data" ]]; then purge=1; elif (( $# )); then echo "Usage: $0 [--purge-data]" >&2; exit 2; fi
systemctl disable --now elsm-backup.timer elsm-backup.service elsm-api.service elsm-monitor.service 2>/dev/null || true
rm -f /usr/lib/systemd/system/elsm-api.service /usr/lib/systemd/system/elsm-monitor.service /usr/lib/systemd/system/elsm-backup.service /usr/lib/systemd/system/elsm-backup.timer /usr/local/libexec/elsm-backup.sh
rm -rf /opt/elsm
systemctl daemon-reload
if (( purge )); then
  rm -rf /etc/elsm /var/lib/elsm
  echo "PASS: services, configuration, credentials, database and history removed by explicit purge request."
else
  echo "PASS: services and application removed; /etc/elsm and /var/lib/elsm retained."
fi
