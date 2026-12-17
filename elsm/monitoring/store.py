"""Versioned SQLite storage with short transactions and indexed history."""

from __future__ import annotations

import json
import math
import re
import re
import sqlite3
import threading
from datetime import datetime, timezone
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 2
MAX_HOSTS = 1000
MAX_SAMPLE_BYTES = 131_072
_HOST_ID = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
_METRIC_FIELDS = {"cpu_percent", "memory_percent", "memory_used_bytes", "memory_total_bytes",
                  "disks", "inodes", "load_1m", "load_5m", "load_15m", "uptime_seconds",
                  "network_rx_bytes_per_second", "network_tx_bytes_per_second", "process_count",
                  "top_processes_by_rss"}
_SENSITIVE_TEXT = re.compile(
    r"(?i)\b(token|secret|password|credential|authorization|api[_-]?key)\b"
    r"(\s*[:=]\s*)(?:Bearer\s+)?[^,\s;]+"
)
_BEARER_TEXT = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}")


def _validate_metric_value(value: Any, depth: int = 0) -> None:
    if depth > 6:
        raise ValueError("metric nesting exceeds the supported depth")
    if value is None:
        return
    if isinstance(value, bool):
        raise ValueError("metric values cannot be boolean")
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            raise ValueError("metric values must be finite")
        return
    if isinstance(value, str):
        if len(value) > 512 or "\x00" in value:
            raise ValueError("metric text values exceed the supported size")
        return
    if isinstance(value, dict):
        if len(value) > 64 or any(not isinstance(key, str) or len(key) > 512
                                   or any(ord(char) < 32 or ord(char) == 127 for char in key) for key in value):
            raise ValueError("metric objects have invalid or excessive keys")
        for child in value.values():
            _validate_metric_value(child, depth + 1)
        return
    if isinstance(value, list):
        if len(value) > 128:
            raise ValueError("metric lists exceed the supported size")
        for child in value:
            _validate_metric_value(child, depth + 1)
        return
    raise ValueError("metric values must be JSON scalars, objects, or lists")


def _redact_error_message(value: str) -> str:
    value = _SENSITIVE_TEXT.sub(r"\1\2[REDACTED]", value)
    value = _BEARER_TEXT.sub("Bearer [REDACTED]", value)
    return re.sub(r"[\x00-\x1f\x7f]", " ", value)[:256]


def _sanitize_metric(value: Any) -> Any:
    if isinstance(value, str):
        return _redact_error_message(value)
    if isinstance(value, dict):
        return {re.sub(r"[\x00-\x1f\x7f]", " ", key)[:512]: _sanitize_metric(item)
                for key, item in value.items()}
    if isinstance(value, list):
        return [_sanitize_metric(item) for item in value]
    return value


class MetricsStore:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True, mode=0o750)
            connection = sqlite3.connect(path, timeout=5)
            try:
                connection.execute("PRAGMA journal_mode=WAL")
            finally:
                connection.close()
        self._initialize()

    @contextmanager
    def transaction(self, write: bool = True) -> Iterator[sqlite3.Connection]:
        with self._lock:
            connection = sqlite3.connect(self.path, timeout=5, isolation_level=None)
            try:
                connection.row_factory = sqlite3.Row
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("PRAGMA busy_timeout=5000")
                connection.execute("PRAGMA synchronous=NORMAL")
                connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield connection
                connection.commit()
            except Exception:
                if connection.in_transaction:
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
            if version in (0, 1):
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE IF NOT EXISTS webhook_deliveries (
                        event_id INTEGER PRIMARY KEY REFERENCES notification_events(id) ON DELETE CASCADE,
                        status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
                        next_attempt_at TEXT, lease_until TEXT, last_error TEXT, delivered_at TEXT
                    );
                    CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_due
                        ON webhook_deliveries(status,next_attempt_at,lease_until);
                    PRAGMA user_version=2;
                    COMMIT;
                """)

    @staticmethod
    def _json(payload: Any) -> str:
        return json.dumps(payload, separators=(",", ":"), ensure_ascii=False, allow_nan=False)

    def record_sample(self, sample: dict[str, Any]) -> None:
        if not isinstance(sample, dict):
            raise ValueError("sample must be an object")
        host_id = sample["host_id"]
        ts = sample["timestamp"]
        if not isinstance(host_id, str) or not _HOST_ID.fullmatch(host_id):
            raise ValueError("sample host_id has an invalid format")
        if not isinstance(ts, str) or len(ts) > 64:
            raise ValueError("sample timestamp is invalid")
        try:
            parsed_ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("sample timestamp must be ISO-8601") from exc
        if parsed_ts.tzinfo is None:
            raise ValueError("sample timestamp must include a timezone")
        if (not isinstance(sample.get("hostname"), str) or len(sample["hostname"]) > 255
                or not isinstance(sample.get("platform"), str) or len(sample["platform"]) > 256):
            raise ValueError("sample hostname or platform is invalid")
        payload = self._json(sample)
        if len(payload.encode("utf-8")) > MAX_SAMPLE_BYTES:
            raise ValueError(f"sample exceeds the {MAX_SAMPLE_BYTES}-byte storage limit")
        allowed_sample_fields = {"host_id", "timestamp", "hostname", "platform", "metrics", "services",
                                 "collector_errors", "duration_ms"}
        if set(sample) - allowed_sample_fields:
            raise ValueError("sample contains unsupported fields")
        metrics, services = sample.get("metrics", {}), sample.get("services", {})
        errors = sample.get("collector_errors", [])
        if not isinstance(metrics, dict) or not isinstance(services, dict) or not isinstance(errors, list):
            raise ValueError("sample metrics and services must be objects")
        if set(metrics) - _METRIC_FIELDS:
            raise ValueError("sample contains unsupported metric fields")
        for metric in metrics.values():
            _validate_metric_value(metric)
        if len(services) > 128 or len(errors) > 64:
            raise ValueError("sample contains too many service or collector entries")
        if (any(not isinstance(name, str) or len(name) > 128 for name in services)
                or any(state not in {"active", "inactive", "failed", "unknown"} for state in services.values())):
            raise ValueError("sample service states are invalid")
        disks = metrics.get("disks", {})
        inodes = metrics.get("inodes", {})
        if (not isinstance(disks, dict) or not isinstance(inodes, dict) or len(disks) > 64 or len(inodes) > 64
                or any(not isinstance(item, dict) for item in (*disks.values(), *inodes.values()))):
            raise ValueError("sample filesystem metrics are invalid")
        if any(not isinstance(error, dict) for error in errors):
            raise ValueError("sample collector errors must be objects")
        sanitized_errors = []
        for error in errors:
            if set(error) - {"collector", "message"}:
                raise ValueError("sample collector error contains unsupported fields")
            collector = error.get("collector", "unknown")
            message = error.get("message", "")
            if not isinstance(collector, str) or len(collector) > 128 or not isinstance(message, str):
                raise ValueError("sample collector error is invalid")
            sanitized_errors.append({"collector": re.sub(r"[\x00-\x1f\x7f]", " ", collector),
                                     "message": _redact_error_message(message)})
        safe_sample = dict(sample, collector_errors=sanitized_errors)
        safe_sample["hostname"] = _redact_error_message(sample["hostname"])[:255]
        safe_sample["platform"] = _redact_error_message(sample["platform"])
        safe_sample["metrics"] = {name: _sanitize_metric(value) for name, value in metrics.items()}
        safe_payload = self._json(safe_sample)
        with self.transaction() as db:
            exists = db.execute("SELECT 1 FROM hosts WHERE host_id=?", (host_id,)).fetchone()
            if not exists and db.execute("SELECT count(*) FROM hosts").fetchone()[0] >= MAX_HOSTS:
                raise ValueError(f"host inventory capacity reached ({MAX_HOSTS})")
            db.execute("""INSERT INTO hosts(host_id,hostname,platform,first_seen,last_seen)
                VALUES(?,?,?,?,?) ON CONFLICT(host_id) DO UPDATE SET
                hostname=excluded.hostname,platform=excluded.platform,last_seen=excluded.last_seen""",
                (host_id, sample["hostname"], sample["platform"], ts, ts))
            db.execute("INSERT INTO metric_samples(host_id,ts,payload) VALUES(?,?,?)", (host_id, ts, safe_payload))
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

    def host_count(self) -> int:
        with self.transaction(write=False) as db:
            return int(db.execute("SELECT count(*) FROM hosts").fetchone()[0])

    def metric_snapshot(self) -> list[dict[str, Any]]:
        with self.transaction(write=False) as db:
            count = int(db.execute("SELECT count(*) FROM hosts").fetchone()[0])
            if count > MAX_HOSTS:
                raise ValueError(f"host inventory exceeds configured capacity ({MAX_HOSTS})")
            rows = db.execute("""SELECT h.host_id,m.payload FROM hosts h
                LEFT JOIN metric_samples m ON m.id=(SELECT latest.id FROM metric_samples latest
                    WHERE latest.host_id=h.host_id ORDER BY latest.ts DESC,latest.id DESC LIMIT 1)
                ORDER BY h.host_id""").fetchall()
            return [{"host_id": row["host_id"], "sample": json.loads(row["payload"]) if row["payload"] else None}
                    for row in rows]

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

    def health(self, freshness_seconds: int = 180) -> dict[str, Any]:
        with self.transaction(write=False) as db:
            row = db.execute("SELECT host_id,ts,status,duration_ms,error_count FROM collector_runs ORDER BY ts DESC,id DESC LIMIT 1").fetchone()
            if not row:
                return {"status": "unavailable", "error_count": 0, "age_seconds": None}
            result = dict(row)
            try:
                observed = datetime.fromisoformat(result["ts"].replace("Z", "+00:00"))
                if observed.tzinfo is None:
                    observed = observed.replace(tzinfo=timezone.utc)
                age = (datetime.now(timezone.utc) - observed.astimezone(timezone.utc)).total_seconds()
            except (TypeError, ValueError):
                age = None
            result["age_seconds"] = age
            if age is None or age < 0 or age > freshness_seconds:
                result["status"] = "stale"
            return result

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
                    event = db.execute("INSERT INTO notification_events(host_id,alert_key,incident_id,event,severity,value,created_at) VALUES(?,?,?,?,?,?,?)",
                                       (host_id, alert_key, row["incident_id"], "firing", severity, value, timestamp))
                    db.execute("INSERT INTO webhook_deliveries(event_id) VALUES(?)", (event.lastrowid,))
                return
            cur = db.execute("INSERT INTO incidents(host_id,alert_key,title,severity,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                             (host_id, alert_key, f"{metric} {severity} threshold exceeded", severity, "open", timestamp, timestamp))
            incident_id = cur.lastrowid
            db.execute("""INSERT INTO alerts(host_id,alert_key,metric,severity,state,value,threshold,first_seen,last_seen,last_notified,incident_id)
                VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(host_id,alert_key) DO UPDATE SET
                severity=excluded.severity,state='firing',value=excluded.value,threshold=excluded.threshold,
                first_seen=excluded.first_seen,last_seen=excluded.last_seen,last_notified=excluded.last_notified,incident_id=excluded.incident_id""",
                (host_id, alert_key, metric, severity, "firing", value, threshold, timestamp, timestamp, timestamp, incident_id))
            event = db.execute("INSERT INTO notification_events(host_id,alert_key,incident_id,event,severity,value,created_at) VALUES(?,?,?,?,?,?,?)",
                               (host_id, alert_key, incident_id, "firing", severity, value, timestamp))
            db.execute("INSERT INTO webhook_deliveries(event_id) VALUES(?)", (event.lastrowid,))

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
            event = db.execute("INSERT INTO notification_events(host_id,alert_key,incident_id,event,severity,value,created_at) VALUES(?,?,?,?,?,?,?)",
                               (host_id, alert_key, row["incident_id"], "recovery", row["severity"], row["value"], timestamp))
            db.execute("INSERT INTO webhook_deliveries(event_id) VALUES(?)", (event.lastrowid,))


    def claim_notification_event(self, now: str, lease_until: str) -> dict[str, Any] | None:
        with self.transaction() as db:
            row = db.execute("""SELECT e.*,d.attempts FROM notification_events e
                JOIN webhook_deliveries d ON d.event_id=e.id
                WHERE (d.status IN ('pending','retry') AND
                       (d.next_attempt_at IS NULL OR d.next_attempt_at<=?))
                   OR (d.status='inflight' AND d.lease_until<=?)
                ORDER BY e.id LIMIT 1""", (now, now)).fetchone()
            if row is None:
                return None
            db.execute("""UPDATE webhook_deliveries SET status='inflight',attempts=attempts+1,
                lease_until=?,next_attempt_at=NULL WHERE event_id=?""", (lease_until, row["id"]))
            result = dict(row)
            result["attempts"] += 1
            return result

    def mark_notification_delivered(self, event_id: int, timestamp: str) -> None:
        with self.transaction() as db:
            db.execute("""UPDATE webhook_deliveries SET status='delivered',delivered_at=?,
                lease_until=NULL,last_error=NULL WHERE event_id=? AND status='inflight'""",
                (timestamp, event_id))

    def mark_notification_failure(self, event_id: int, error: str, retry_at: str | None,
                                  max_attempts: int) -> None:
        error = _redact_error_message(error)
        with self.transaction() as db:
            if retry_at is not None:
                db.execute("""UPDATE webhook_deliveries SET status='retry',next_attempt_at=?,
                    lease_until=NULL,last_error=? WHERE event_id=? AND status='inflight' AND attempts < ?""",
                    (retry_at, error, event_id, max_attempts))
            db.execute("""UPDATE webhook_deliveries SET status='failed',next_attempt_at=NULL,
                lease_until=NULL,last_error=? WHERE event_id=? AND status='inflight' AND attempts >= ?""",
                (error, event_id, max_attempts))

    def notification_delivery(self, event_id: int) -> dict[str, Any] | None:
        with self.transaction(write=False) as db:
            row = db.execute("""SELECT e.id,e.host_id,e.alert_key,e.incident_id,e.event,e.severity,
                e.value,e.created_at,d.status,d.attempts,d.next_attempt_at,d.lease_until,
                d.last_error,d.delivered_at FROM notification_events e
                JOIN webhook_deliveries d ON d.event_id=e.id WHERE e.id=?""", (event_id,)).fetchone()
            return dict(row) if row else None

    def notification_deliveries(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.transaction(write=False) as db:
            rows = db.execute("""SELECT e.id,e.host_id,e.alert_key,e.incident_id,e.event,e.severity,
                e.value,e.created_at,d.status,d.attempts,d.last_error,d.delivered_at
                FROM notification_events e JOIN webhook_deliveries d ON d.event_id=e.id
                ORDER BY e.id DESC LIMIT ?""", (limit,)).fetchall()
            return [dict(row) for row in rows]

    def purge_before(self, timestamp: str) -> dict[str, int]:
        removed = {}
        with self.transaction() as db:
            for table, field in (("metric_samples", "ts"), ("service_samples", "ts"),
                                 ("backup_samples", "ts"), ("collector_runs", "ts")):
                removed[table] = db.execute(f"DELETE FROM {table} WHERE {field} < ?", (timestamp,)).rowcount  # nosec B608: table and field come from the fixed tuple directly above.
            removed["notification_events"] = db.execute("""DELETE FROM notification_events
                WHERE created_at < ? AND id NOT IN
                (SELECT event_id FROM webhook_deliveries WHERE status IN ('pending','retry','inflight'))""",
                (timestamp,)).rowcount
            removed["alerts"] = db.execute("DELETE FROM alerts WHERE state='resolved' AND last_seen < ?", (timestamp,)).rowcount
            removed["incidents"] = db.execute("DELETE FROM incidents WHERE status='resolved' AND resolved_at < ?", (timestamp,)).rowcount
        return removed


def _seconds_between(start: str, end: str) -> float:
    from datetime import datetime
    return max(0.0, (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds())

