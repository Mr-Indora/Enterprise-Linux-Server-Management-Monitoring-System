#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
PYTHON="$(command -v python)"
DATABASE="$(mktemp "${RUNNER_TEMP:-/tmp}/elsm-backup-scheduler.XXXXXX.sqlite3")"
sudo install -d -o root -g root -m 0755 /var/lib/elsm
BACKUP_DIR="$(sudo mktemp -d /var/lib/elsm/elsm-ci-backup.XXXXXX)"
FAKE_BIN="$(mktemp -d "${RUNNER_TEMP:-/tmp}/elsm-rsync-fake.XXXXXX")"
cleanup() {
  rm -f -- "$DATABASE"
  rm -rf -- "$FAKE_BIN"
  case "$BACKUP_DIR" in
    /var/lib/elsm/elsm-ci-backup.*) sudo rm -rf -- "$BACKUP_DIR" ;;
    *) echo "FAIL: refusing cleanup outside isolated backup directory" >&2; return 1 ;;
  esac
}
trap cleanup EXIT
python - "$DATABASE" <<'PY'
import datetime as dt
import sys
from elsm.monitoring.store import MetricsStore
store=MetricsStore(sys.argv[1])
store.record_sample({"host_id":"backup-test","hostname":"backup-test","platform":"linux",
    "timestamp":dt.datetime.now(dt.timezone.utc).isoformat(),"metrics":{},"services":{},"collector_errors":[]})
PY
run_backup() {
  sudo env PATH="$PATH" PYTHONPATH="$ROOT" ELSM_BACKUP_PYTHON="$PYTHON" \
    ELSM_BACKUP_DATABASE="$DATABASE" ELSM_BACKUP_DIR="$BACKUP_DIR" \
    ELSM_BACKUP_HOST_ID=backup-test ELSM_BACKUP_RETENTION=2 \
    ELSM_BACKUP_RSYNC_TARGET="${ELSM_BACKUP_RSYNC_TARGET:-}" \
    bash "$ROOT/deploy/systemd/elsm-backup.sh"
}
run_backup
run_backup
run_backup
# Path traversal and symlink escapes must fail before creating archives.
set +e
sudo env PATH="$PATH" PYTHONPATH="$ROOT" ELSM_BACKUP_PYTHON="$PYTHON" \
  ELSM_BACKUP_DATABASE="$DATABASE" ELSM_BACKUP_DIR=/var/lib/elsm/../../tmp/elsm-escape \
  bash "$ROOT/deploy/systemd/elsm-backup.sh" >/dev/null 2>&1
traversal_status=$?
set -e
[[ "$traversal_status" -eq 2 ]] || { echo "FAIL: traversal path returned $traversal_status" >&2; exit 1; }
OUTSIDE="$(mktemp -d "${RUNNER_TEMP:-/tmp}/elsm-backup-outside.XXXXXX")"
LINK="/var/lib/elsm/elsm-ci-link.$"
sudo ln -s "$OUTSIDE" "$LINK"
set +e
sudo env PATH="$PATH" PYTHONPATH="$ROOT" ELSM_BACKUP_PYTHON="$PYTHON" \
  ELSM_BACKUP_DATABASE="$DATABASE" ELSM_BACKUP_DIR="$LINK" \
  bash "$ROOT/deploy/systemd/elsm-backup.sh" >/dev/null 2>&1
symlink_status=$?
set -e
sudo rm -f -- "$LINK"
rmdir "$OUTSIDE"
[[ "$symlink_status" -eq 2 ]] || { echo "FAIL: symlink path returned $symlink_status" >&2; exit 1; }
archive_count="$(sudo find "$BACKUP_DIR" -maxdepth 1 -type f -name 'elsm-*.zip' | wc -l)"
[[ "$archive_count" -eq 2 ]] || { echo "FAIL: retention left $archive_count archives, expected 2" >&2; exit 1; }
cat > "$FAKE_BIN/rsync" <<'SH'
#!/usr/bin/env bash
exit 1
SH
chmod 0755 "$FAKE_BIN/rsync"
set +e
sudo env PATH="$FAKE_BIN:$PATH" PYTHONPATH="$ROOT" ELSM_BACKUP_PYTHON="$PYTHON" \
  ELSM_BACKUP_DATABASE="$DATABASE" ELSM_BACKUP_DIR="$BACKUP_DIR" \
  ELSM_BACKUP_HOST_ID=backup-test ELSM_BACKUP_RETENTION=2 \
  ELSM_BACKUP_RSYNC_TARGET=backup@192.0.2.1:/archive \
  bash "$ROOT/deploy/systemd/elsm-backup.sh"
status=$?
set -e
[[ "$status" -eq 1 ]] || { echo "FAIL: simulated off-host failure returned $status" >&2; exit 1; }
python - "$DATABASE" <<'PY'
import sys
from elsm.monitoring.store import MetricsStore
store=MetricsStore(sys.argv[1])
assert store.backups("backup-test")[0]["state"] == "failed"
assert store.incidents(host_id="backup-test")[0]["status"] == "open"
event=store.notification_deliveries()[0]
assert event["event"] == "firing" and event["status"] == "pending"
print("PASS: scheduled backup success, retention rotation, and failure incident/outbox")
PY
