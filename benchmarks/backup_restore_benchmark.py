"""Measure backup and restore for a bounded synthetic SQLite workload."""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import platform
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

from elsm.monitoring.backup import create_sqlite_backup, restore_sqlite_backup
from elsm.monitoring.store import MetricsStore


def run(samples: int) -> dict[str, object]:
    if isinstance(samples, bool) or not 1 <= samples <= 10000:
        raise ValueError("samples must be an integer from 1 to 10000")
    with tempfile.TemporaryDirectory(prefix="elsm-backup-benchmark-") as temporary:
        root = Path(temporary)
        source = root / "source.sqlite3"
        archive = root / "backup.zip"
        restored = root / "restored.sqlite3"
        store = MetricsStore(str(source))
        start = datetime.now(timezone.utc) - timedelta(milliseconds=samples)
        setup_started = time.perf_counter()
        for index in range(samples):
            timestamp = (start + timedelta(milliseconds=index + 1)).isoformat(timespec="milliseconds")
            store.record_sample({
                "timestamp": timestamp,
                "host_id": "synthetic-benchmark-node",
                "hostname": "synthetic-benchmark-node",
                "platform": "synthetic fixture; not an independently monitored host",
                "metrics": {
                    "cpu_percent": float(index % 100),
                    "memory_percent": float((index * 3) % 100),
                    "uptime_seconds": float(index + 100),
                    "top_processes_by_rss": [{"pid": index + 1, "name": "fixture", "rss_bytes": index * 4096}],
                },
                "services": {},
                "collector_errors": [],
                "duration_ms": 1.0,
            })
        setup_ms = (time.perf_counter() - setup_started) * 1000
        backup_started = time.perf_counter()
        backup = create_sqlite_backup(source, archive)
        backup_ms = (time.perf_counter() - backup_started) * 1000
        restore_started = time.perf_counter()
        result = restore_sqlite_backup(archive, restored)
        restore_ms = (time.perf_counter() - restore_started) * 1000
        with closing(sqlite3.connect(source)) as db:
            source_rows = int(db.execute("SELECT count(*) FROM metric_samples").fetchone()[0])
        with closing(sqlite3.connect(restored)) as db:
            restored_rows = int(db.execute("SELECT count(*) FROM metric_samples").fetchone()[0])
        return {
            "status": "verified" if source_rows == restored_rows == samples and result["integrity_check"] == "ok" else "failed",
            "data_origin": "synthetic local fixture records; not real hosts",
            "sample_count": samples,
            "source_rows": source_rows,
            "restored_rows": restored_rows,
            "integrity_check": result["integrity_check"],
            "database_bytes": backup["database_bytes"],
            "archive_bytes": backup["archive_bytes"],
            "compression_ratio_archive_to_db": backup["compression_ratio"],
            "archive_sha256": backup["archive_sha256"],
            "setup_ms": round(setup_ms, 3),
            "backup_ms": round(backup_ms, 3),
            "restore_ms": round(restore_ms, 3),
            "runtime": {"python": platform.python_version(), "os": platform.platform()},
            "rpo_rto_claim": "none; short synthetic local measurement only",
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=250)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        result = run(args.samples)
    except (OSError, ValueError, sqlite3.Error, RuntimeError) as exc:
        parser.exit(2, f"backup benchmark: {exc}\n")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["status"] == "verified" else 1


if __name__ == "__main__":
    raise SystemExit(main())

