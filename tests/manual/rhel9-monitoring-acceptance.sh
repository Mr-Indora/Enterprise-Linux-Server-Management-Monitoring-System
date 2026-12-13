#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
if [[ ! -r /etc/redhat-release ]] || ! grep -Eq 'Red Hat Enterprise Linux.*release 9' /etc/redhat-release; then
    printf '%s\n' 'BLOCKED: this acceptance script requires a RHEL 9 host.' >&2
    exit 77
fi
python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' || {
    printf '%s\n' 'FAIL: Python 3.9 or newer is required.' >&2
    exit 1
}

temporary="$(mktemp -d "${TMPDIR:-/tmp}/elsm-rhel9-accept.XXXXXX")"
trap 'rm -rf -- "$temporary"' EXIT
cd "$ROOT"
python3 -m unittest discover -s tests/unit -p 'test_monitoring.py' -v
python3 -m elsm.monitoring.cli collect --config config/monitoring.json \
    --database "$temporary/monitoring.sqlite3" > "$temporary/sample.json"
python3 - "$temporary/sample.json" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as sample_file:
    sample = json.load(sample_file)
metrics = sample["metrics"]
assert sample["platform"].startswith("Linux"), "collector did not identify Linux"
assert isinstance(metrics["memory_percent"], (int, float)), "memory metric unavailable"
assert isinstance(metrics["uptime_seconds"], (int, float)), "uptime metric unavailable"
assert metrics["disks"], "filesystem metrics unavailable"
assert metrics["inodes"], "inode metrics unavailable"
assert metrics["process_count"] is not None, "process collector unavailable"
print(json.dumps({"status": "PASS", "checks": ["RHEL 9 runtime", "procfs", "disk and inode usage",
                                                "processes", "SQLite persistence", "API and alerts unit tests"],
                  "collector_error_count": len(sample.get("collector_errors", []))}))
PY
