#!/usr/bin/env bash
set -Eeuo pipefail
PYTHON="${ELSM_BACKUP_PYTHON:-/opt/elsm/venv/bin/python}"
DATABASE="${ELSM_BACKUP_DATABASE:-/var/lib/elsm/monitoring.sqlite3}"
BACKUP_DIR="${ELSM_BACKUP_DIR:-/var/lib/elsm/backups}"
RETENTION="${ELSM_BACKUP_RETENTION:-14}"
HOST_ID="${ELSM_BACKUP_HOST_ID:-$("$PYTHON" -c 'import platform; print(platform.node().lower() or "unknown")')}"
RSYNC_TARGET="${ELSM_BACKUP_RSYNC_TARGET:-}"
BACKUP_ROOT=/var/lib/elsm
case "$BACKUP_DIR" in "$BACKUP_ROOT"/*) ;; *) echo "FAIL: backup directory must be below $BACKUP_ROOT" >&2; exit 2;; esac
[[ "$BACKUP_DIR" != *"/../"* && "$BACKUP_DIR" != */.. ]] || { echo "FAIL: backup directory must not traverse parent paths" >&2; exit 2; }
[[ ! -L "$BACKUP_ROOT" ]] || { echo "FAIL: backup root must not be a symlink" >&2; exit 2; }
if ! [[ "$RETENTION" =~ ^[1-9][0-9]*$ ]] || (( RETENTION > 365 )); then echo "FAIL: retention must be 1..365 archives" >&2; exit 2; fi
[[ -x "$PYTHON" ]] || { echo "FAIL: configured ELSM Python is not executable" >&2; exit 2; }
[[ -f "$DATABASE" && ! -L "$DATABASE" ]] || { echo "FAIL: database must be a regular non-symlink file" >&2; exit 2; }
if [[ -n "$RSYNC_TARGET" && ! "$RSYNC_TARGET" =~ ^[A-Za-z0-9_.-]+@[A-Za-z0-9.-]+:/[A-Za-z0-9_./-]+$ ]]; then
  echo "FAIL: off-host target must be user@host:/absolute/path" >&2; exit 2
fi
root_real="$(realpath -e -- "$BACKUP_ROOT")"
target_real="$(realpath -m -- "$BACKUP_DIR")"
case "$target_real" in "$root_real"/*) ;; *) echo "FAIL: canonical backup directory escapes the backup root" >&2; exit 2;; esac
[[ "$target_real" != "$root_real" ]] || { echo "FAIL: backup directory must be a child of the backup root" >&2; exit 2; }
walk=""
IFS='/' read -r -a path_parts <<< "${BACKUP_DIR#/}"
for part in "${path_parts[@]}"; do
  [[ -n "$part" && "$part" != "." ]] || continue
  walk="$walk/$part"
  [[ ! -L "$walk" ]] || { echo "FAIL: backup path components must not be symlinks" >&2; exit 2; }
done
install -d -m 0700 -- "$BACKUP_DIR"
[[ ! -L "$BACKUP_DIR" && -d "$BACKUP_DIR" ]] || { echo "FAIL: unsafe backup directory" >&2; exit 2; }
[[ "$(realpath -e -- "$BACKUP_DIR")" == "$target_real" ]] || { echo "FAIL: backup directory changed during validation" >&2; exit 2; }
chmod 0700 -- "$BACKUP_DIR"
[[ -x "$(command -v timeout || true)" ]] || { echo "FAIL: GNU timeout is required" >&2; exit 2; }
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
archive="$target_real/elsm-$stamp-$$.zip"
failure() {
  code=$?
  trap - ERR
  "$PYTHON" -m elsm.monitoring.cli record-backup --database "$DATABASE" --host-id "$HOST_ID" --state failed --detail "scheduled backup failed (exit $code)" || true
  exit "$code"
}
trap failure ERR
timeout --foreground --signal=TERM --kill-after=10s 600s "$PYTHON" -m elsm.monitoring.cli backup --database "$DATABASE" --destination "$archive"
if [[ -n "$RSYNC_TARGET" ]]; then
  command -v rsync >/dev/null 2>&1 || { echo "FAIL: rsync is required for configured off-host copy" >&2; false; }
  ssh_options="ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10 -o ServerAliveInterval=5 -o ServerAliveCountMax=2"
  timeout --foreground --signal=TERM --kill-after=10s 600s rsync --archive --protect-args -e "$ssh_options" -- "$archive" "$RSYNC_TARGET"
fi
"$PYTHON" -m elsm.monitoring.cli record-backup --database "$DATABASE" --host-id "$HOST_ID" --state success --detail "$archive"
mapfile -d '' -t expired < <(find "$target_real" -mindepth 1 -maxdepth 1 -type f -name 'elsm-*.zip' -printf '%T@ %p\0' | sort -z -rnk1 | tail -z -n "+$((RETENTION + 1))" | cut -z -d' ' -f2-)
for old_archive in "${expired[@]}"; do
  [[ -f "$old_archive" && ! -L "$old_archive" ]] && rm -f -- "$old_archive"
done
trap - ERR
