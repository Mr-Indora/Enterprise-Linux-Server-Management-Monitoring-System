#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
CHECKPOINT=/var/lib/elsm/rhel9-acceptance-checkpoint.json
REPORT=/var/tmp/elsm-rhel9-acceptance-report.json

blocked() { printf 'BLOCKED: %s\n' "$*" >&2; exit 77; }
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 1; }
require_target() {
    [[ -r /etc/redhat-release ]] || blocked "RHEL 9 only; no /etc/redhat-release."
    grep -Eq 'Red Hat Enterprise Linux.*release 9' /etc/redhat-release || blocked "this acceptance workflow requires RHEL 9."
    (( EUID == 0 )) || blocked "run only on a disposable RHEL 9 VM as root."
    command -v systemctl >/dev/null || fail "systemctl is required."
    command -v curl >/dev/null || fail "curl is required."
    command -v ss >/dev/null || fail "ss is required."
}
select_python() {
    PYTHON_BIN="${ELSM_PYTHON:-}"
    if [[ -z "$PYTHON_BIN" ]]; then
        for candidate in python3.12 python3.11 python3.10; do
            if command -v "$candidate" >/dev/null 2>&1; then PYTHON_BIN="$(command -v "$candidate")"; break; fi
        done
    fi
    if [[ -z "$PYTHON_BIN" ]]; then
        for candidate in python3 python3.12 python3.11 python3.10 python3.9; do
            if ! command -v "$candidate" >/dev/null 2>&1; then continue; fi
            resolved="$(command -v "$candidate")"
            if "$resolved" -c 'import sys,venv; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then
                PYTHON_BIN="$resolved"
                break
            fi
        done
    fi
    [[ -n "$PYTHON_BIN" ]] || fail "Python 3.9+ with venv support is required."
    command -v "$PYTHON_BIN" >/dev/null 2>&1 || [[ -x "$PYTHON_BIN" ]] || fail "ELSM_PYTHON is not executable."
    PYTHON_BIN="$(command -v "$PYTHON_BIN" 2>/dev/null || readlink -f "$PYTHON_BIN")"
    "$PYTHON_BIN" -c 'import sys,venv; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' ||
        fail "Python 3.9+ with venv support is required."
}
pre_reboot() {
    for path in /opt/elsm /etc/elsm /var/lib/elsm "$CHECKPOINT"; do
        [[ ! -e "$path" ]] || blocked "$path already exists; refusing to replace an ELSM installation or its data."
    done
    temporary="$(mktemp -d "${TMPDIR:-/tmp}/elsm-rhel9-accept.XXXXXX")"
    trap 'rm -rf -- "$temporary"' EXIT
    cd "$ROOT"
    "$PYTHON_BIN" -m unittest discover -s tests/unit -p 'test_monitoring.py' -v
    bash tests/static/check-shell.sh
    ELSM_PYTHON="$PYTHON_BIN" bash deploy/systemd/install.sh
    systemctl is-enabled --quiet elsm-monitor.service || fail "collector service is not enabled."
    systemctl is-enabled --quiet elsm-api.service || fail "API service is not enabled."
    systemctl is-active --quiet elsm-monitor.service || fail "collector service is not active."
    systemctl is-active --quiet elsm-api.service || fail "API service is not active."
    [[ "$(systemctl show -p User --value elsm-monitor.service)" == "elsm" ]] || fail "collector is not running as elsm."
    [[ "$(stat -c '%U:%G:%a' /var/lib/elsm)" == "elsm:elsm:750" ]] || fail "database directory owner/mode is incorrect."
    [[ "$(stat -c '%U:%G:%a' /etc/elsm/api-token)" == "root:root:600" ]] || fail "API credential owner/mode is incorrect."
    [[ -x /opt/elsm/venv/bin/python ]] || fail "selected venv interpreter is missing."
    listener="$(ss -lntH 'sport = :8765' | awk '{print $4}')"
    [[ "$listener" == "127.0.0.1:8765" ]] || fail "API listener is not loopback-only: $listener"
    token="$(cat /etc/elsm/api-token)"
    ready=0
    for _ in $(seq 1 30); do
        if curl --silent --show-error --fail --max-time 2 -H "Authorization: Bearer $token" \
            http://127.0.0.1:8765/api/health > "$temporary/health.json"; then ready=1; break; fi
        sleep 1
    done
    unset token
    [[ "$ready" == 1 ]] || fail "authenticated API did not become ready."
    "$PYTHON_BIN" - "$temporary/health.json" <<'PY'
import json, sys
health = json.loads(open(sys.argv[1], encoding="utf-8").read())
assert health.get("status") == "ok", health
assert health.get("current") is not None, health
PY
    before="$(/opt/elsm/venv/bin/python -c 'import sqlite3; print(sqlite3.connect("/var/lib/elsm/monitoring.sqlite3").execute("select count(*) from metric_samples").fetchone()[0])')"
    systemctl restart elsm-monitor.service
    systemctl is-active --quiet elsm-monitor.service || fail "collector failed after systemctl restart."
    for _ in $(seq 1 30); do
        after="$(/opt/elsm/venv/bin/python -c 'import sqlite3; print(sqlite3.connect("/var/lib/elsm/monitoring.sqlite3").execute("select count(*) from metric_samples").fetchone()[0])')"
        (( after > before )) && break
        sleep 1
    done
    (( after > before )) || fail "collector did not persist a sample after restart."

    killed_pid="$(systemctl show -p MainPID --value elsm-monitor.service)"
    [[ "$killed_pid" =~ ^[1-9][0-9]*$ ]] || fail "systemd returned an invalid collector PID: $killed_pid"
    killed_at="$(date +%s%N)"
    kill -KILL "$killed_pid"
    dead=0
    for _ in $(seq 1 20); do
        if ! kill -0 "$killed_pid" 2>/dev/null; then dead=1; break; fi
        sleep 0.25
    done
    [[ "$dead" == 1 ]] || fail "SIGKILL did not terminate the captured collector PID."
    recovered=0
    recovery_start="$killed_at"
    for _ in $(seq 1 120); do
        new_pid="$(systemctl show -p MainPID --value elsm-monitor.service)"
        if systemctl is-active --quiet elsm-monitor.service && [[ "$new_pid" =~ ^[1-9][0-9]*$ && "$new_pid" != "$killed_pid" ]]; then
            after_crash="$(/opt/elsm/venv/bin/python -c 'import sqlite3; print(sqlite3.connect("/var/lib/elsm/monitoring.sqlite3").execute("select count(*) from metric_samples").fetchone()[0])')"
            if (( after_crash > after )); then recovered=1; break; fi
        fi
        sleep 0.25
    done
    [[ "$recovered" == 1 ]] || fail "systemd did not replace the killed PID and persist a fresh sample within 30 seconds."
    recovery_end="$(date +%s%N)"
    recovery_ms="$(( (recovery_end - recovery_start) / 1000000 ))"
    pre_boot_id="$(cat /proc/sys/kernel/random/boot_id)"
    "$PYTHON_BIN" - "$CHECKPOINT" "$REPORT" "$killed_pid" "$new_pid" "$recovery_ms" "$after_crash" "$pre_boot_id" <<'PY'
import json, os, pathlib, sys, time
path = pathlib.Path(sys.argv[1])
data = {
    "phase": "pre-reboot",
    "created_epoch": int(time.time()),
    "boot_id": sys.argv[7],
    "monitor_pid_before_sigkill": int(sys.argv[3]),
    "monitor_pid_after_recovery": int(sys.argv[4]),
    "crash_recovery_ms": int(sys.argv[5]),
    "samples_after_recovery": int(sys.argv[6]),
    "database": "/var/lib/elsm/monitoring.sqlite3",
    "python": os.path.realpath("/opt/elsm/venv/bin/python"),
}
tmp = path.with_name(path.name + ".tmp")
tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
os.chmod(tmp, 0o600)
os.replace(tmp, path)
print(json.dumps({"status": "PASS", **data}))
PY
    printf '%s\n' "PRE-REBOOT ACCEPTANCE PASSED. Installation and database were intentionally retained."
    printf '%s\n' "Checkpoint: $CHECKPOINT"
    printf '%s\n' "Next, an authorized operator must reboot this disposable VM manually; then rerun with: post-reboot"
    printf '%s\n' "No reboot or automatic uninstall was performed."
}

post_reboot() {
    [[ -f "$CHECKPOINT" ]] || blocked "pre-reboot checkpoint is missing; run pre-reboot first."
    phase="$("$PYTHON_BIN" -c 'import json,sys; print(json.load(open(sys.argv[1]))["phase"])' "$CHECKPOINT")"
    [[ "$phase" == "pre-reboot" ]] || blocked "checkpoint phase is $phase, expected pre-reboot."
    current_boot="$(cat /proc/sys/kernel/random/boot_id)"
    previous_boot="$("$PYTHON_BIN" -c 'import json,sys; print(json.load(open(sys.argv[1]))["boot_id"])' "$CHECKPOINT")"
    [[ "$current_boot" != "$previous_boot" ]] || fail "boot ID did not change; reboot persistence is not verified."
    systemctl is-enabled --quiet elsm-monitor.service || fail "collector service is not enabled after reboot."
    systemctl is-enabled --quiet elsm-api.service || fail "API service is not enabled after reboot."
    systemctl is-active --quiet elsm-monitor.service || fail "collector service is not active after reboot."
    systemctl is-active --quiet elsm-api.service || fail "API service is not active after reboot."
    pid="$(systemctl show -p MainPID --value elsm-monitor.service)"
    [[ "$pid" =~ ^[1-9][0-9]*$ ]] || fail "collector has no valid post-reboot PID."
    previous_count="$("$PYTHON_BIN" - "$CHECKPOINT" <<'PY'
import json, sqlite3, sys
checkpoint = json.load(open(sys.argv[1], encoding="utf-8"))
with sqlite3.connect(checkpoint["database"]) as db:
    count = db.execute("select count(*) from metric_samples").fetchone()[0]
print(count)
PY
)
    current_count="$(/opt/elsm/venv/bin/python -c 'import sqlite3; print(sqlite3.connect("/var/lib/elsm/monitoring.sqlite3").execute("select count(*) from metric_samples").fetchone()[0])')"
    (( current_count > previous_count )) || fail "database did not persist and accept a new sample after reboot."
    health_file="$(mktemp /var/tmp/elsm-rhel9-post-reboot-health.XXXXXX)"
    token="$(cat /etc/elsm/api-token)"
    api_ready=0
    for _ in $(seq 1 30); do
        if curl --silent --show-error --fail --max-time 2 -H "Authorization: Bearer $token" \
            http://127.0.0.1:8765/api/health > "$health_file"; then api_ready=1; break; fi
        sleep 1
    done
    unset token
    [[ "$api_ready" == 1 ]] || fail "authenticated API did not return a healthy response after reboot."
    "$PYTHON_BIN" - "$health_file" <<'PY'
import json, sys
health = json.load(open(sys.argv[1], encoding="utf-8"))
assert health.get("status") == "ok" and health.get("current"), health
PY
    rm -f -- "$health_file"
    selinux="$(getenforce 2>/dev/null || echo unavailable)"
    root_fs="$(findmnt -n -o FSTYPE / 2>/dev/null || echo unavailable)"
    root_device="$(findmnt -n -o SOURCE / 2>/dev/null || echo unavailable)"
    firewalld="$(systemctl is-active firewalld 2>/dev/null || echo unavailable)"
    apache="$(systemctl is-active httpd 2>/dev/null || echo not-installed)"
    nfs="$(systemctl is-active nfs-server 2>/dev/null || echo not-installed)"
    ELSM_POST_BOOT="$current_boot" ELSM_POST_PID="$pid" ELSM_POST_COUNT="$current_count" \
    ELSM_SELINUX="$selinux" ELSM_ROOT_FS="$root_fs" ELSM_ROOT_DEVICE="$root_device" \
    ELSM_FIREWALLD="$firewalld" ELSM_HTTPD="$apache" ELSM_NFS="$nfs" \
    "$PYTHON_BIN" - "$CHECKPOINT" "$REPORT" <<'PY'
import json, os, pathlib, sys, time
path, report = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
data = json.loads(path.read_text(encoding="utf-8"))
data.update({
    "phase": "post-reboot",
    "post_boot_id": os.environ["ELSM_POST_BOOT"],
    "post_monitor_pid": int(os.environ["ELSM_POST_PID"]),
    "pre_reboot_pid": int(data["monitor_pid_after_recovery"]),
    "samples_after_reboot": int(os.environ["ELSM_POST_COUNT"]),
    "selinux_mode": os.environ["ELSM_SELINUX"],
    "root_filesystem": os.environ["ELSM_ROOT_FS"],
    "root_device": os.environ["ELSM_ROOT_DEVICE"],
    "firewalld": os.environ["ELSM_FIREWALLD"],
    "httpd": os.environ["ELSM_HTTPD"],
    "nfs_server": os.environ["ELSM_NFS"],
    "reboot_persistence": "VERIFIED",
    "tls_remote_bind": "NOT RUN; service remains loopback-only",
    "updated_epoch": int(time.time()),
})
for target in (path, report):
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, target)
print(json.dumps({"status": "PASS", **data}))
PY
    printf '%s\n' "POST-REBOOT ACCEPTANCE PASSED. Evidence: $REPORT"
    printf '%s\n' "Run cleanup only after saving the report and confirming this is disposable test data."
}

cleanup() {
    [[ -f "$CHECKPOINT" ]] || blocked "checkpoint is missing; refusing staged cleanup."
    phase="$("$PYTHON_BIN" -c 'import json,sys; print(json.load(open(sys.argv[1]))["phase"])' "$CHECKPOINT")"
    [[ "$phase" == "post-reboot" ]] || blocked "cleanup requires a post-reboot checkpoint; current phase is $phase."
    if [[ "${2:-}" == "--purge-data" ]]; then
        bash "$ROOT/deploy/systemd/uninstall.sh" --purge-data
    elif [[ $# -eq 1 ]]; then
        bash "$ROOT/deploy/systemd/uninstall.sh"
    else
        echo "Usage: $0 cleanup [--purge-data]" >&2
        exit 2
    fi
    printf '%s\n' "Acceptance evidence retained at $REPORT"
}

require_target
select_python
mode="${1:-}"
case "$mode" in
    pre-reboot) [[ $# -eq 1 ]] || { echo "Usage: $0 pre-reboot" >&2; exit 2; }; pre_reboot ;;
    post-reboot) [[ $# -eq 1 ]] || { echo "Usage: $0 post-reboot" >&2; exit 2; }; post_reboot ;;
    cleanup) cleanup "$@" ;;
    *) echo "Usage: $0 {pre-reboot|post-reboot|cleanup [--purge-data]}" >&2; exit 2 ;;
esac
