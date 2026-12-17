#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
if (( EUID != 0 )); then echo "FAIL: run install.sh as root." >&2; exit 1; fi
PYTHON="${ELSM_PYTHON:-}"
if [[ -z "$PYTHON" ]]; then
  for candidate in python3 python3.12 python3.11 python3.10 python3.9; do
    if ! command -v "$candidate" >/dev/null 2>&1; then continue; fi
    resolved="$(command -v "$candidate")"
    if "$resolved" -c 'import sys,venv; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then
      PYTHON="$resolved"
      break
    fi
  done
fi
[[ -n "$PYTHON" ]] || { echo "FAIL: Python 3.9+ with venv support is required, or set ELSM_PYTHON." >&2; exit 1; }
command -v "$PYTHON" >/dev/null 2>&1 || [[ -x "$PYTHON" ]] || { echo "FAIL: ELSM_PYTHON is not executable: $PYTHON" >&2; exit 1; }
PYTHON="$(command -v "$PYTHON" 2>/dev/null || readlink -f "$PYTHON")"
"$PYTHON" -c 'import sys,venv; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' || {
  echo "FAIL: selected Python must be 3.9+ with venv support: $PYTHON" >&2; exit 1;
}

if ! getent group elsm >/dev/null; then groupadd --system elsm; fi
if ! id elsm >/dev/null 2>&1; then useradd --system --gid elsm --home-dir /var/lib/elsm --no-create-home --shell /sbin/nologin elsm; fi
install -d -o root -g root -m 0755 /opt
for path in /opt/elsm /etc/elsm /var/lib/elsm; do
  if [[ -L "$path" ]]; then echo "FAIL: refusing symlinked service path: $path" >&2; exit 1; fi
done
install -d -o root -g elsm -m 0750 /etc/elsm /var/lib/elsm
install -d -o root -g root -m 0755 /usr/lib/systemd/system /usr/local/libexec

stage="$(mktemp -d /opt/elsm.stage.XXXXXX)"
backup=""
cleanup() { [[ -z "$stage" ]] || rm -rf -- "$stage"; }
trap cleanup EXIT
cp -a "$ROOT/elsm" "$stage/elsm"
chown -R root:root "$stage"
chmod -R u=rwX,go=rX "$stage"
chmod -R go-w "$stage"
"$PYTHON" -m venv "$stage/venv" || { echo "FAIL: selected interpreter lacks venv support: $PYTHON" >&2; exit 1; }
"$stage/venv/bin/python" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)'
"$stage/venv/bin/python" -m compileall -q "$stage/elsm"

if [[ -d /opt/elsm ]]; then
  backup="/opt/elsm.rollback.$(date -u +%Y%m%dT%H%M%SZ).$$"
  mv /opt/elsm "$backup"
fi
mv "$stage" /opt/elsm
stage=""

if [[ ! -e /etc/elsm/monitoring.json ]]; then
  install -o root -g elsm -m 0640 "$ROOT/config/monitoring.json" /etc/elsm/monitoring.json
fi
if [[ ! -e /etc/elsm/api-token ]]; then
  umask 077
  "$PYTHON" -c 'import secrets; print(secrets.token_urlsafe(48))' > /etc/elsm/api-token
  chown root:root /etc/elsm/api-token
  chmod 0600 /etc/elsm/api-token
fi
if [[ ! -e /etc/elsm/agent-tokens ]]; then
  install -o root -g root -m 0600 /dev/null /etc/elsm/agent-tokens
  printf '{}\n' > /etc/elsm/agent-tokens
fi
chown root:root /etc/elsm/agent-tokens
chmod 0600 /etc/elsm/agent-tokens
chown root:root /etc/elsm/api-token
chmod 0600 /etc/elsm/api-token
install -o root -g root -m 0644 "$ROOT/deploy/systemd/elsm-monitor.service" /usr/lib/systemd/system/elsm-monitor.service
install -o root -g root -m 0644 "$ROOT/deploy/systemd/elsm-api.service" /usr/lib/systemd/system/elsm-api.service
install -o root -g root -m 0644 "$ROOT/deploy/systemd/elsm-backup.service" /usr/lib/systemd/system/elsm-backup.service
install -o root -g root -m 0644 "$ROOT/deploy/systemd/elsm-backup.timer" /usr/lib/systemd/system/elsm-backup.timer
install -o root -g root -m 0755 "$ROOT/deploy/systemd/elsm-backup.sh" /usr/local/libexec/elsm-backup.sh
if [[ ! -e /etc/elsm/backup.env ]]; then install -o root -g root -m 0600 /dev/null /etc/elsm/backup.env; fi
chown root:elsm /etc/elsm/monitoring.json
chmod 0640 /etc/elsm/monitoring.json
chown -R elsm:elsm /var/lib/elsm
if command -v restorecon >/dev/null 2>&1; then restorecon -RF /opt/elsm /etc/elsm /var/lib/elsm; fi

rollback() {
  systemctl stop elsm-backup.timer elsm-backup.service elsm-api.service elsm-monitor.service 2>/dev/null || true
  systemctl disable elsm-backup.timer 2>/dev/null || true
  rm -rf -- /opt/elsm
  if [[ -n "$backup" ]]; then mv "$backup" /opt/elsm; else systemctl disable elsm-api.service elsm-monitor.service 2>/dev/null || true; fi
  systemctl daemon-reload
  if [[ -d /opt/elsm ]]; then systemctl start elsm-monitor.service elsm-api.service || true; fi
}
if ! (cd / && PYTHONPATH=/opt/elsm /opt/elsm/venv/bin/python -c 'from pathlib import Path; from elsm.monitoring.config import load_config; load_config(Path("/etc/elsm/monitoring.json"))'); then
  rollback
  echo "FAIL: invalid configuration; previous application checkout restored." >&2
  exit 1
fi
systemctl daemon-reload
if ! systemctl enable --now elsm-monitor.service elsm-api.service elsm-backup.timer; then
  rollback
  echo "FAIL: service startup failed; previous application checkout restored." >&2
  exit 1
fi
mapfile -t old_backups < <(find /opt -mindepth 1 -maxdepth 1 -type d -name 'elsm.rollback.*' -printf '%T@ %p\n' | sort -rn | awk 'NR > 3 {sub(/^[^ ]+ /, ""); print}')
if ((${#old_backups[@]})); then rm -rf -- "${old_backups[@]}"; fi
printf 'PASS: installed and started ELSM services. Prior application backup: %s\n' "${backup:-none}"
