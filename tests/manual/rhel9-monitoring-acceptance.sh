#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
if [[ ! -r /etc/redhat-release ]] || ! grep -Eq 'Red Hat Enterprise Linux.*release 9' /etc/redhat-release; then
    printf '%s\n' 'BLOCKED: this acceptance script requires a RHEL 9 host.' >&2
    exit 77
fi
if (( EUID != 0 )); then
    printf '%s\n' 'BLOCKED: run on a disposable RHEL 9 VM as root.' >&2
    exit 77
fi
python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' || {
    printf '%s\n' 'FAIL: Python 3.10 or newer is required (RHEL 9.0 default Python 3.9 is insufficient).' >&2
    exit 1
}
command -v systemctl >/dev/null || { echo 'FAIL: systemctl is required.' >&2; exit 1; }
command -v curl >/dev/null || { echo 'FAIL: curl is required for authenticated API acceptance.' >&2; exit 1; }
command -v ss >/dev/null || { echo 'FAIL: ss is required to verify loopback-only API exposure.' >&2; exit 1; }
for path in /opt/elsm /etc/elsm /var/lib/elsm; do
    if [[ -e "$path" ]]; then
        printf 'BLOCKED: %s already exists; refusing to overwrite or purge existing installation data.\n' "$path" >&2
        exit 77
    fi
done

temporary="$(mktemp -d "${TMPDIR:-/tmp}/elsm-rhel9-accept.XXXXXX")"
cleanup() {
    bash "$ROOT/deploy/systemd/uninstall.sh" --purge-data >/dev/null 2>&1 || true
    rm -rf -- "$temporary"
}
trap cleanup EXIT
cd "$ROOT"

python3 -m unittest discover -s tests/unit -p 'test_monitoring.py' -v
bash tests/static/check-shell.sh
python3 -m elsm.monitoring.cli collect --config config/monitoring.json \
    --database "$temporary/monitoring.sqlite3" > "$temporary/sample.json"
python3 - "$temporary/sample.json" <<'PY'
import json
import sys
with open(sys.argv[1], encoding="utf-8") as sample_file:
    sample = json.load(sample_file)
metrics = sample["metrics"]
checks = ["Linux platform", "memory", "uptime", "disk and inode usage", "process enumeration"]
assert sample["platform"].startswith("Linux"), "collector did not identify Linux"
assert isinstance(metrics["memory_percent"], (int, float)), "memory metric unavailable"
assert isinstance(metrics["uptime_seconds"], (int, float)), "uptime metric unavailable"
assert metrics["disks"], "filesystem metrics unavailable"
assert metrics["inodes"], "inode metrics unavailable"
assert metrics["process_count"] is not None, "process collector unavailable"
print(json.dumps({"status": "PASS", "checks": checks,
                  "collector_error_count": len(sample.get("collector_errors", []))}))
PY

bash "$ROOT/deploy/systemd/install.sh"
systemctl is-enabled --quiet elsm-monitor.service
systemctl is-enabled --quiet elsm-api.service
systemctl is-active --quiet elsm-monitor.service
systemctl is-active --quiet elsm-api.service
[[ "$(systemctl show -p User --value elsm-monitor.service)" == "elsm" ]]
[[ "$(stat -c '%U:%G:%a' /var/lib/elsm)" == "elsm:elsm:750" ]]
[[ "$(stat -c '%U:%G:%a' /etc/elsm/api-token)" == "root:root:600" ]]
listener="$(ss -lntH 'sport = :8765' | awk '{print $4}')"
[[ "$listener" == "127.0.0.1:8765" ]] || { echo "FAIL: API listener is not loopback-only: $listener" >&2; exit 1; }
python3 - <<'PY'
import json, sqlite3
from pathlib import Path
db = Path("/var/lib/elsm/monitoring.sqlite3")
assert db.is_file(), "collector did not create its persistent database"
assert db.stat().st_uid == __import__("pwd").getpwnam("elsm").pw_uid, "database is not owned by elsm"
with sqlite3.connect(db) as connection:
    assert connection.execute("select count(*) from metric_samples").fetchone()[0] > 0
    assert connection.execute("pragma integrity_check").fetchone()[0] == "ok"
PY

token="$(cat /etc/elsm/api-token)"
ready=0
for _ in $(seq 1 20); do
    if curl --silent --show-error --fail --max-time 2 -H "Authorization: Bearer $token" \
       http://127.0.0.1:8765/api/health > "$temporary/health.json"; then ready=1; break; fi
    sleep 1
done
unset token
[[ "$ready" == 1 ]]
python3 - "$temporary/health.json" <<'PY'
import json, sys
health = json.load(open(sys.argv[1], encoding="utf-8"))
assert health["status"] == "ok", health["status"]
assert health["current"] is not None
print("PASS: authenticated loopback API readiness")
PY

before="$(python3 -c 'import sqlite3; print(sqlite3.connect("/var/lib/elsm/monitoring.sqlite3").execute("select count(*) from metric_samples").fetchone()[0])')"
old_pid="$(systemctl show -p MainPID --value elsm-monitor.service)"
systemctl restart elsm-monitor.service
systemctl is-active --quiet elsm-monitor.service
for _ in $(seq 1 20); do
    after="$(python3 -c 'import sqlite3; print(sqlite3.connect("/var/lib/elsm/monitoring.sqlite3").execute("select count(*) from metric_samples").fetchone()[0])')"
    (( after > before )) && break
    sleep 1
done
(( after > before )) || { echo 'FAIL: collector did not resume after service restart.' >&2; exit 1; }
systemctl kill --signal=SIGKILL elsm-monitor.service
recovered=0
for _ in $(seq 1 20); do
    new_pid="$(systemctl show -p MainPID --value elsm-monitor.service)"
    if systemctl is-active --quiet elsm-monitor.service && [[ "$new_pid" != 0 && "$new_pid" != "$old_pid" ]]; then recovered=1; break; fi
    sleep 1
done
[[ "$recovered" == 1 ]] || { echo 'FAIL: systemd did not recover the killed collector.' >&2; exit 1; }

selinux="$(getenforce 2>/dev/null || echo unavailable)"
root_fs="$(findmnt -n -o FSTYPE / 2>/dev/null || echo unavailable)"
root_device="$(findmnt -n -o SOURCE / 2>/dev/null || echo unavailable)"
lvm="$(command -v lvs >/dev/null 2>&1 && lvs "$root_device" --noheadings -o lv_path 2>/dev/null | xargs || echo not-detected)"
firewalld="$(systemctl is-active firewalld 2>/dev/null || echo unavailable)"
apache="$(systemctl is-active httpd 2>/dev/null || echo not-installed)"
nfs="$(systemctl is-active nfs-server 2>/dev/null || echo not-installed)"
printf '{"status":"PASS","services":["enabled","active","restart","SIGKILL recovery"],"permissions":"PASS","database_persistence":"PASS","sqlite_integrity":"PASS","api_authentication":"PASS","api_bind":"%s","selinux_mode":"%s","root_filesystem":"%s","root_device":"%s","lvm_root":"%s","firewalld":"%s","httpd":"%s","nfs_server":"%s","reboot_persistence":"NOT RUN - reboot the disposable VM and re-run this script","tls_remote_bind":"NOT RUN - no remote listener or certificate provisioned"}\n' \
    "$listener" "$selinux" "$root_fs" "$root_device" "$lvm" "$firewalld" "$apache" "$nfs"

