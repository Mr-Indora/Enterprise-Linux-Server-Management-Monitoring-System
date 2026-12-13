"""Versioned SQLite storage with short transactions and indexed history."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 1


class MetricsStore:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True, mode=0o750)
            with sqlite3.connect(path, timeout=5) as connection:
                connection.execute("PRAGMA journal_mode=WAL")
        self._initialize()

    @contextmanager
    def transaction(self, write: bool = True) -> Iterator[sqlite3.Connection]:
        with self._lock:
            connection = sqlite3.connect(self.path, timeout=5, isolation_level=None)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=5000")
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield connection
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                connection.close()

    def _initialize(self) -> None:
        with self.transaction() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise RuntimeError(f"database schema {version} is newer than supported {SCHEMA_VERSION}")
            if version == 0:
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE hosts (
                        host_id TEXT PRIMARY KEY, hostname TEXT NOT NULL, platform TEXT NOT NULL,
                        first_seen TEXT NOT NULL, last_seen TEXT NOT NULL
                    );
                    CREATE TABLE metric_samples (
                        id INTEGER PRIMARY KEY, host_id TEXT NOT NULL REFERENCES hosts(host_id),
                        ts TEXT NOT NULL, payload TEXT NOT NULL
                    );
                    CREATE INDEX idx_metric_samples_host_ts ON metric_samples(host_id, ts DESC);
                    CREATE TABLE service_samples (
                        id INTEGER PRIMARY KEY, host_id TEXT NOT NULL REFERENCES hosts(host_id),
                        ts TEXT NOT NULL, service TEXT NOT NULL, state TEXT NOT NULL
                    );
                    CREATE INDEX idx_service_samples_host_service_ts ON service_samples(host_id, service, ts DESC);
                    CREATE TABLE backup_samples (
                        id INTEGER PRIMARY KEY, host_id TEXT NOT NULL REFERENCES hosts(host_id),
                        ts TEXT NOT NULL, state TEXT NOT NULL, detail TEXT NOT NULL
                    );
                    CREATE INDEX idx_backup_samples_host_ts ON backup_samples(host_id, ts DESC);
                    CREATE TABLE incidents (
                        id INTEGER PRIMARY KEY, host_id TEXT NOT NULL REFERENCES hosts(host_id),
                        alert_key TEXT NOT NULL, title TEXT NOT NULL, severity TEXT NOT NULL,
                        status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                        resolved_at TEXT, UNIQUE(host_id, alert_key, created_at)
                    );
                    CREATE INDEX idx_incidents_status_created ON incidents(status, created_at DESC);
                    CREATE TABLE alerts (
                        host_id TEXT NOT NULL REFERENCES hosts(host_id), alert_key TEXT NOT NULL,
                        metric TEXT NOT NULL, severity TEXT NOT NULL, state TEXT NOT NULL,
                        value REAL NOT NULL, threshold REAL NOT NULL, first_seen TEXT NOT NULL,
                        last_seen TEXT NOT NULL, last_notified TEXT NOT NULL,
                        incident_id INTEGER NOT NULL REFERENCES incidents(id),
                        PRIMARY KEY(host_id, alert_key)
                    );
                    CREATE INDEX idx_alerts_state_host ON alerts(state, host_id);
                    CREATE TABLE notification_events (
                        id INTEGER PRIMARY KEY, host_id TEXT NOT NULL, alert_key TEXT NOT NULL,
                        incident_id INTEGER NOT NULL, event TEXT NOT NULL, severity TEXT NOT NULL,
                        value REAL NOT NULL, created_at TEXT NOT NULL
                    );
                    CREATE INDEX idx_notification_events_created ON notification_events(created_at DESC);
                    CREATE TABLE collector_runs (
                        id INTEGER PRIMARY KEY, host_id TEXT NOT NULL REFERENCES hosts(host_id),
                        ts TEXT NOT NULL, status TEXT NOT NULL, duration_ms REAL NOT NULL,
                        error_count INTEGER NOT NULL
                    );
                    CREATE INDEX idx_collector_runs_host_ts ON collector_runs(host_id, ts DESC);
                    PRAGMA user_version=1;
                    COMMIT;
                """)

    @staticmethod
    def _json(payload: Any) -> str:
        return json.dumps(payload, separators=(",", ":"), ensure_ascii=False, allow_nan=False)

    def record_sample(self, sample: dict[str, Any]) -> None:
        host_id = sample["host_id"]
        ts = sample["timestamp"]
        payload = self._json(sample)
        errors = sample.get("collector_errors", [])
        with self.transaction() as db:
            db.execute("""INSERT INTO hosts(host_id,hostname,platform,first_seen,last_seen)
                VALUES(?,?,?,?,?) ON CONFLICT(host_id) DO UPDATE SET
                hostname=excluded.hostname,platform=excluded.platform,last_seen=excluded.last_seen""",
                (host_id, sample["hostname"], sample["platform"], ts, ts))
            db.execute("INSERT INTO metric_samples(host_id,ts,payload) VALUES(?,?,?)", (host_id, ts, payload))
            db.executemany("INSERT INTO service_samples(host_id,ts,service,state) VALUES(?,?,?,?)",
                           [(host_id, ts, service, state) for service, state in sample.get("services", {}).items()])
            db.execute("INSERT INTO collector_runs(host_id,ts,status,duration_ms,error_count) VALUES(?,?,?,?,?)",
                       (host_id, ts, "degraded" if errors else "ok", float(sample.get("duration_ms", 0)), len(errors)))

    def record_backup(self, host_id: str, state: str, detail: str, timestamp: str) -> None:
        if state not in {"success", "failed", "unknown"}:
            raise ValueError("backup state must be success, failed, or unknown")
        with self.transaction() as db:
            if not db.execute("SELECT 1 FROM hosts WHERE host_id=?", (host_id,)).fetchone():
                raise ValueError("unknown host")
            db.execute("INSERT INTO backup_samples(host_id,ts,state,detail) VALUES(?,?,?,?)",
                       (host_id, timestamp, state, detail[:512]))

    def latest(self, host_id: str | None = None) -> dict[str, Any] | None:
        with self.transaction(write=False) as db:
            row = (db.execute("SELECT payload FROM metric_samples ORDER BY ts DESC,id DESC LIMIT 1").fetchone()
                   if host_id is None else db.execute(
                       "SELECT payload FROM metric_samples WHERE host_id=? ORDER BY ts DESC,id DESC LIMIT 1", (host_id,)).fetchone())
            return json.loads(row[0]) if row else None

    def history(self, host_id: str, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        with self.transaction(write=False) as db:
            rows = db.execute("SELECT payload FROM metric_samples WHERE host_id=? ORDER BY ts DESC,id DESC LIMIT ? OFFSET ?",
                              (host_id, limit, offset)).fetchall()
            return [json.loads(row[0]) for row in rows]

    def hosts(self, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        with self.transaction(write=False) as db:
            return [dict(row) for row in db.execute("SELECT * FROM hosts ORDER BY host_id LIMIT ? OFFSET ?",
                                                    (limit, offset)).fetchall()]

    def alerts(self, host_id: str | None = None, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        with self.transaction(write=False) as db:
            query = "SELECT * FROM alerts WHERE state='firing'"
            args: tuple[Any, ...] = ()
            if host_id:
                query += " AND host_id=?"
                args = (host_id,)
            query += " ORDER BY CASE severity WHEN 'critical' THEN 0 ELSE 1 END,last_seen DESC LIMIT ? OFFSET ?"
            return [dict(row) for row in db.execute(query, (*args, limit, offset)).fetchall()]

    def incidents(self, limit: int = 100, offset: int = 0, host_id: str | None = None) -> list[dict[str, Any]]:
        with self.transaction(write=False) as db:
            query, args = "SELECT * FROM incidents", []
            if host_id:
                query += " WHERE host_id=?"
                args.append(host_id)
            query += " ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?"
            args.extend((limit, offset))
            return [dict(row) for row in db.execute(query, args).fetchall()]

    def services(self, host_id: str | None = None, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        with self.transaction(write=False) as db:
            query = """SELECT s.host_id,s.service,s.state,s.ts AS timestamp FROM service_samples s
                JOIN (SELECT host_id,service,MAX(id) AS id FROM service_samples GROUP BY host_id,service) latest
                ON latest.id=s.id"""
            args: tuple[Any, ...] = ()
            if host_id:
                query += " WHERE s.host_id=?"
                args = (host_id,)
            query += " ORDER BY s.host_id,s.service LIMIT ? OFFSET ?"
            return [dict(row) for row in db.execute(query, (*args, limit, offset)).fetchall()]

    def backups(self, host_id: str | None = None, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        with self.transaction(write=False) as db:
            query, args = "SELECT * FROM backup_samples", []
            if host_id:
                query += " WHERE host_id=?"
                args.append(host_id)
            query += " ORDER BY ts DESC,id DESC LIMIT ? OFFSET ?"
            args.extend((limit, offset))
            return [dict(row) for row in db.execute(query, args).fetchall()]

    def health(self) -> dict[str, Any]:
        with self.transaction(write=False) as db:
            row = db.execute("SELECT host_id,ts,status,duration_ms,error_count FROM collector_runs ORDER BY ts DESC,id DESC LIMIT 1").fetchone()
            return dict(row) if row else {"status": "unavailable", "error_count": 0}

    def record_alert(self, host_id: str, alert_key: str, metric: str, severity: str,
                     value: float, threshold: float, timestamp: str, cooldown_seconds: int) -> None:
        with self.transaction() as db:
            row = db.execute("SELECT * FROM alerts WHERE host_id=? AND alert_key=?", (host_id, alert_key)).fetchone()
            if row and row["state"] == "firing":
                last_notified = row["last_notified"]
                elapsed = _seconds_between(last_notified, timestamp)
                db.execute("UPDATE alerts SET value=?,last_seen=? WHERE host_id=? AND alert_key=?",
                           (value, timestamp, host_id, alert_key))
                if elapsed >= cooldown_seconds:
                    db.execute("UPDATE alerts SET last_notified=? WHERE host_id=? AND alert_key=?",
                               (timestamp, host_id, alert_key))
                    db.execute("INSERT INTO notification_events(host_id,alert_key,incident_id,event,severity,value,created_at) VALUES(?,?,?,?,?,?,?)",
                               (host_id, alert_key, row["incident_id"], "firing", severity, value, timestamp))
                return
            cur = db.execute("INSERT INTO incidents(host_id,alert_key,title,severity,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                             (host_id, alert_key, f"{metric} {severity} threshold exceeded", severity, "open", timestamp, timestamp))
            incident_id = cur.lastrowid
            db.execute("""INSERT INTO alerts(host_id,alert_key,metric,severity,state,value,threshold,first_seen,last_seen,last_notified,incident_id)
                VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(host_id,alert_key) DO UPDATE SET
                severity=excluded.severity,state='firing',value=excluded.value,threshold=excluded.threshold,
                first_seen=excluded.first_seen,last_seen=excluded.last_seen,last_notified=excluded.last_notified,incident_id=excluded.incident_id""",
                (host_id, alert_key, metric, severity, "firing", value, threshold, timestamp, timestamp, timestamp, incident_id))
            db.execute("INSERT INTO notification_events(host_id,alert_key,incident_id,event,severity,value,created_at) VALUES(?,?,?,?,?,?,?)",
                       (host_id, alert_key, incident_id, "firing", severity, value, timestamp))

    def resolve_alert(self, host_id: str, alert_key: str, timestamp: str) -> None:
        with self.transaction() as db:
            row = db.execute("SELECT * FROM alerts WHERE host_id=? AND alert_key=? AND state='firing'",
                             (host_id, alert_key)).fetchone()
            if not row:
                return
            db.execute("UPDATE alerts SET state='resolved',last_seen=? WHERE host_id=? AND alert_key=?",
                       (timestamp, host_id, alert_key))
            db.execute("UPDATE incidents SET status='resolved',updated_at=?,resolved_at=? WHERE id=?",
                       (timestamp, timestamp, row["incident_id"]))
            db.execute("INSERT INTO notification_events(host_id,alert_key,incident_id,event,severity,value,created_at) VALUES(?,?,?,?,?,?,?)",
                       (host_id, alert_key, row["incident_id"], "recovery", row["severity"], row["value"], timestamp))

    def purge_before(self, timestamp: str) -> dict[str, int]:
        removed = {}
        with self.transaction() as db:
            for table, field in (("metric_samples", "ts"), ("service_samples", "ts"),
                                 ("backup_samples", "ts"), ("collector_runs", "ts"),
                                 ("notification_events", "created_at")):
                removed[table] = db.execute(f"DELETE FROM {table} WHERE {field} < ?", (timestamp,)).rowcount
            removed["alerts"] = db.execute("DELETE FROM alerts WHERE state='resolved' AND last_seen < ?", (timestamp,)).rowcount
            removed["incidents"] = db.execute("DELETE FROM incidents WHERE status='resolved' AND resolved_at < ?", (timestamp,)).rowcount
        return removed


def _seconds_between(start: str, end: str) -> float:
    from datetime import datetime
    return max(0.0, (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds())

