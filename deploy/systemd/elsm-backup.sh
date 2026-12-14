#!/usr/bin/env bash
set -Eeuo pipefail
PYTHON="${ELSM_BACKUP_PYTHON:-/opt/elsm/venv/bin/python}"
DATABASE="${ELSM_BACKUP_DATABASE:-/var/lib/elsm/monitoring.sqlite3}"
BACKUP_DIR="${ELSM_BACKUP_DIR:-/var/lib/elsm/backups}"
RETENTION="${ELSM_BACKUP_RETENTION:-14}"
HOST_ID="${ELSM_BACKUP_HOST_ID:-$("$PYTHON" -c 'import platform; print(platform.node().lower() or "unknown")')}"
RSYNC_TARGET="${ELSM_BACKUP_RSYNC_TARGET:-}"
case "$BACKUP_DIR" in /var/lib/elsm/*) ;; *) echo "FAIL: backup directory must be under /var/lib/elsm" >&2; exit 2;; esac
[[ ! -L "$BACKUP_DIR" ]] || { echo "FAIL: backup directory must not be a symlink" >&2; exit 2; }
if ! [[ "$RETENTION" =~ ^[1-9][0-9]*$ ]] || (( RETENTION > 365 )); then echo "FAIL: retention must be 1..365 archives" >&2; exit 2; fi
[[ -x "$PYTHON" ]] || { echo "FAIL: configured ELSM Python is not executable" >&2; exit 2; }
if [[ -n "$RSYNC_TARGET" && ! "$RSYNC_TARGET" =~ ^[A-Za-z0-9_.-]+@[A-Za-z0-9.-]+:/[A-Za-z0-9_./-]+$ ]]; then
  echo "FAIL: off-host target must be user@host:/absolute/path" >&2; exit 2
fi
install -d -m 0700 "$BACKUP_DIR"
[[ ! -L "$BACKUP_DIR" && -d "$BACKUP_DIR" ]] || { echo "FAIL: unsafe backup directory" >&2; exit 2; }
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
archive="$BACKUP_DIR/elsm-$stamp-$$.zip"
failure() {
  code=$?
  trap - ERR
  "$PYTHON" -m elsm.monitoring.cli record-backup --database "$DATABASE" --host-id "$HOST_ID" --state failed --detail "scheduled backup failed (exit $code)" || true
  exit "$code"
}
trap failure ERR
"$PYTHON" -m elsm.monitoring.cli backup --database "$DATABASE" --destination "$archive"
if [[ -n "$RSYNC_TARGET" ]]; then
  command -v rsync >/dev/null 2>&1 || { echo "FAIL: rsync is required for configured off-host copy" >&2; false; }
  rsync --archive --protect-args -- "$archive" "$RSYNC_TARGET"
fi
"$PYTHON" -m elsm.monitoring.cli record-backup --database "$DATABASE" --host-id "$HOST_ID" --state success --detail "$archive"
mapfile -t expired < <(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'elsm-*.zip' -printf '%T@ %p\n' | sort -rn | tail -n "+$((RETENTION + 1))" | cut -d' ' -f2-)
if (("${#expired[@]}")); then rm -f -- "${expired[@]}"; fi
trap - ERR
