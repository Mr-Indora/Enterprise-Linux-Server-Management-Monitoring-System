import http.client
import datetime as dt
import contextlib
import io
import json
import os
from pathlib import Path
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from elsm.monitoring.alerts import evaluate_alerts
from elsm.monitoring.api import _availability, create_server, prometheus_payload
from elsm.monitoring.collectors import SystemCollector
from elsm.monitoring.config import MonitoringConfig, Threshold
from elsm.monitoring.engine import MonitoringEngine
from elsm.monitoring.store import MetricsStore
from elsm.monitoring.cli import _agent_push, _api_token, main as monitoring_main


class MonitoringConfigTests(unittest.TestCase):
    def test_config_defaults_and_threshold_validation(self):
        config = MonitoringConfig.from_dict({"database": ":memory:",
                                             "thresholds": {"cpu_percent": {"warning": 70, "critical": 90}}})
        self.assertEqual(config.interval_seconds, 60)
        self.assertEqual(config.freshness_seconds, 180)
        self.assertEqual(config.thresholds["cpu_percent"], Threshold(70, 90))

    def test_freshness_defaults_follow_interval_and_explicit_window_is_bounded(self):
        self.assertEqual(MonitoringConfig.from_dict({"interval_seconds": 300}).freshness_seconds, 600)
        self.assertEqual(MonitoringConfig.from_dict({"interval_seconds": 60, "freshness_seconds": 120}).freshness_seconds, 120)
        for invalid in (
            {"interval_seconds": 60, "freshness_seconds": 59},
            {"interval_seconds": 60, "freshness_seconds": 86401},
            {"interval_seconds": 60, "freshness_seconds": True},
            {"interval_seconds": 3600, "freshness_seconds": 180},
        ):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "freshness_seconds"):
                MonitoringConfig.from_dict(invalid)

    def test_config_rejects_unknown_fields_bad_services_and_bad_threshold_order(self):
        with self.assertRaises(ValueError):
            MonitoringConfig.from_dict({"run_shell": True})
        with self.assertRaises(ValueError):
            MonitoringConfig.from_dict({"services": ["../../etc/passwd"]})
        with self.assertRaises(ValueError):
            MonitoringConfig.from_dict({"thresholds": {"cpu_percent": {"warning": 90, "critical": 80}}})
        with self.assertRaises(ValueError):
            MonitoringConfig.from_dict({"interval_seconds": True})
        with self.assertRaises(ValueError):
            MonitoringConfig.from_dict({"thresholds": {"cpu_percent": {"warning": float("nan"), "critical": 90}}})
        for invalid in (
            {"database": "relative.sqlite"},
            {"database": "/tmp/../var/monitoring.sqlite"},
            {"disk_paths": ["relative"]},
            {"services": ["../../bad.service"]},
            {"thresholds": {"typo_metric": {"warning": 1, "critical": 2}}},
            {"proc_root": "relative"},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                MonitoringConfig.from_dict(invalid)


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "net").mkdir()
        (self.root / "123").mkdir()
        (self.root / "123" / "status").write_text("Name:\tworker\nVmRSS:\t20 kB\n")
        self.write_proc(100, 30, 1000)
        self.collector = SystemCollector(str(self.root), (self.temp.name,), ("demo.service",))

    def tearDown(self):
        self.temp.cleanup()

    def write_proc(self, cpu_total, idle, rx):
        (self.root / "stat").write_text(f"cpu  {cpu_total-idle} 0 0 {idle} 0 0 0 0 0 0\n")
        (self.root / "meminfo").write_text("MemTotal: 1000 kB\nMemAvailable: 250 kB\n")
        (self.root / "loadavg").write_text("1.25 0.75 0.5 1/20 10\n")
        (self.root / "uptime").write_text("3601.5 0\n")
        (self.root / "net" / "dev").write_text(
            "Inter-| Receive | Transmit\n face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs drop fifo colls carrier compressed\n"
            f"  eth0: {rx} 0 0 0 0 0 0 0 {rx*2} 0 0 0 0 0 0 0\n"
            "    lo: 999 0 0 0 0 0 0 0 999 0 0 0 0 0 0 0\n")

    @mock.patch("elsm.monitoring.collectors.subprocess.run")
    def test_collects_system_metrics_and_service_status_independently(self, run):
        run.return_value.returncode = 0
        with mock.patch("elsm.monitoring.collectors.time.monotonic",
                        side_effect=[0.0, 0.1, 0.1, 1.9, 2.1, 2.1]):
            first = self.collector.collect()
            self.write_proc(200, 90, 1400)
            second = self.collector.collect()
        self.assertIsNone(first["metrics"]["cpu_percent"])
        self.assertEqual(first["metrics"]["memory_percent"], 75.0)
        self.assertEqual(first["metrics"]["load_1m"], 1.25)
        self.assertEqual(first["metrics"]["uptime_seconds"], 3601.5)
        self.assertEqual(first["metrics"]["process_count"], 1)
        self.assertEqual(first["metrics"]["top_processes_by_rss"][0]["name"], "worker")
        self.assertEqual(first["services"]["demo.service"], "active")
        self.assertGreater(second["metrics"]["cpu_percent"], 0)
        self.assertEqual(second["metrics"]["network_rx_bytes_per_second"], 200.0)
        self.assertEqual(second["metrics"]["network_tx_bytes_per_second"], 400.0)
        run.assert_called_with(["systemctl", "is-active", "--quiet", "demo.service"],
                               stdin=mock.ANY, stdout=mock.ANY, stderr=mock.ANY,
                               check=False, timeout=3)

    @mock.patch("elsm.monitoring.collectors.subprocess.run", side_effect=FileNotFoundError("systemctl missing"))
    def test_missing_systemctl_is_unknown_without_losing_other_metrics(self, _run):
        sample = self.collector.collect()
        self.assertEqual(sample["services"]["demo.service"], "unknown")
        self.assertTrue(any(error["collector"] == "service:demo.service" for error in sample["collector_errors"]))
        self.assertIsNotNone(sample["metrics"]["memory_percent"])

    def test_missing_proc_files_are_reported_per_collector(self):
        collector = SystemCollector(str(self.root / "missing"), (self.temp.name,), ())
        sample = collector.collect()
        self.assertIsNone(sample["metrics"]["cpu_percent"])
        self.assertTrue(any(error["collector"] == "cpu" for error in sample["collector_errors"]))


class StoreAndAlertTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = MetricsStore(str(Path(self.temp.name) / "metrics.sqlite3"))

    def tearDown(self):
        self.temp.cleanup()

    def sample(self, timestamp, cpu=50, errors=None):
        return {"timestamp": timestamp, "host_id": "node-a", "hostname": "node-a", "platform": "Linux test",
                "metrics": {"cpu_percent": cpu, "memory_percent": 40, "uptime_seconds": 100},
                "services": {"sshd.service": "active"}, "collector_errors": errors or [], "duration_ms": 4}

    def evaluate(self, sample, rules, cooldown=300):
        self.store.record_sample(sample)
        evaluate_alerts(self.store, sample, rules, cooldown)

    def test_schema_history_services_backup_and_retention(self):
        self.store.record_sample(self.sample("2026-01-01T00:00:00+00:00"))
        self.store.record_sample(self.sample("2026-01-01T00:01:00+00:00", 60))
        self.assertEqual(self.store.latest("node-a")["metrics"]["cpu_percent"], 60)
        self.assertEqual(len(self.store.history("node-a", 1)), 1)
        self.assertEqual(self.store.services("node-a")[0]["state"], "active")
        self.store.record_backup("node-a", "success", "checksum verified", "2026-01-01T00:02:00+00:00")
        self.assertEqual(self.store.backups("node-a")[0]["state"], "success")
        removed = self.store.purge_before("2026-01-01T00:00:30+00:00")
        self.assertEqual(removed["metric_samples"], 1)
        with self.store.transaction() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)

    def test_concurrent_writers_preserve_all_samples(self):
        def write(i):
            ts = f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}+00:00"
            self.store.record_sample(self.sample(ts, i % 100))
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(write, range(64)))
        self.assertEqual(len(self.store.history("node-a", limit=100)), 64)

    def test_host_inventory_capacity_is_explicit(self):
        sample = self.sample("2026-01-01T00:00:00+00:00")
        self.store.record_sample(sample)
        with mock.patch("elsm.monitoring.store.MAX_HOSTS", 1):
            other = dict(sample, host_id="node-b")
            with self.assertRaisesRegex(ValueError, "capacity reached"):
                self.store.record_sample(other)

    def test_sample_payload_and_identity_are_bounded_before_storage(self):
        sample = self.sample("2026-01-01T00:00:00+00:00")
        sample["host_id"] = "../foreign"
        with self.assertRaisesRegex(ValueError, "host_id"):
            self.store.record_sample(sample)
        sample["host_id"] = "node-a"
        sample["metrics"] = {"payload": "x" * 1_100_000}
        with self.assertRaisesRegex(ValueError, "storage limit"):
            self.store.record_sample(sample)
        self.assertEqual(self.store.host_count(), 0)

    def test_sample_validation_rejects_unknown_data_and_redacts_error_secrets(self):
        sample = self.sample("2026-01-01T00:00:00+00:00")
        sample["unexpected"] = "not part of the telemetry schema"
        with self.assertRaisesRegex(ValueError, "unsupported fields"):
            self.store.record_sample(sample)
        sample = self.sample("2026-01-01T00:00:00+00:00")
        sample["metrics"]["cpu_percent"] = True
        with self.assertRaisesRegex(ValueError, "boolean"):
            self.store.record_sample(sample)
        sample = self.sample("2026-01-01T00:00:00+00:00", errors=[
            {"collector": "agent", "message": "password=top-secret Authorization: Bearer abcdef1234567890"}])
        self.store.record_sample(sample)
        stored = self.store.latest("node-a")["collector_errors"][0]["message"]
        self.assertNotIn("top-secret", stored)
        self.assertNotIn("abcdef1234567890", stored)
        self.assertIn("[REDACTED]", stored)

    def test_interrupted_transaction_rolls_back_and_corrupt_database_is_not_replaced(self):
        with self.assertRaisesRegex(RuntimeError, "interrupt"):
            with self.store.transaction() as db:
                db.execute("INSERT INTO hosts VALUES(?,?,?,?,?)",
                           ("rollback-node", "rollback-node", "Linux", "2026-01-01T00:00:00+00:00",
                            "2026-01-01T00:00:00+00:00"))
                raise RuntimeError("interrupt transaction")
        self.assertEqual(self.store.host_count(), 0)
        corrupt_path = Path(self.temp.name) / "corrupt.sqlite3"
        corrupt_path.write_bytes(b"not a sqlite database")
        with self.assertRaises(sqlite3.DatabaseError):
            MetricsStore(str(corrupt_path))
        self.assertEqual(corrupt_path.read_bytes(), b"not a sqlite database")

    def test_warning_deduplication_escalation_recovery_and_notifications(self):
        rules = {"cpu_percent": Threshold(70, 90)}
        self.evaluate(self.sample("2026-01-01T00:00:00+00:00", 75), rules, 300)
        self.assertEqual(self.store.alerts("node-a")[0]["severity"], "warning")
        self.evaluate(self.sample("2026-01-01T00:01:00+00:00", 76), rules, 300)
        with self.store.transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM incidents").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM notification_events").fetchone()[0], 1)
        self.evaluate(self.sample("2026-01-01T00:02:00+00:00", 95), rules, 300)
        self.assertEqual(self.store.alerts("node-a")[0]["severity"], "critical")
        self.assertEqual({i["status"] for i in self.store.incidents()}, {"open", "resolved"})
        self.evaluate(self.sample("2026-01-01T00:03:00+00:00", 20), rules, 300)
        self.assertEqual(self.store.alerts("node-a"), [])
        self.assertEqual(self.store.incidents()[0]["status"], "resolved")
        with self.store.transaction() as db:
            events = [row[0] for row in db.execute("SELECT event FROM notification_events ORDER BY id")]
        self.assertIn("recovery", events)

    def test_missing_sample_metric_does_not_falsely_recover_alert(self):
        rules = {"cpu_percent": Threshold(70, 90)}
        self.evaluate(self.sample("2026-01-01T00:00:00+00:00", 80), rules, 300)
        sample = self.sample("2026-01-01T00:01:00+00:00", 0)
        sample["metrics"]["cpu_percent"] = None
        self.evaluate(sample, rules, 300)
        self.assertEqual(len(self.store.alerts("node-a")), 1)

    def test_service_failure_and_recovery_lifecycle(self):
        sample = self.sample("2026-01-01T00:00:00+00:00")
        sample["services"] = {"sshd.service": "inactive"}
        self.evaluate(sample, {}, 300)
        self.assertEqual(self.store.alerts("node-a")[0]["metric"], "service:sshd.service")
        sample["timestamp"] = "2026-01-01T00:01:00+00:00"
        sample["services"]["sshd.service"] = "active"
        self.evaluate(sample, {}, 300)
        self.assertEqual(self.store.alerts("node-a"), [])
        self.assertEqual(self.store.incidents()[0]["status"], "resolved")


class EngineAndApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = MetricsStore(str(Path(self.temp.name) / "api.sqlite3"))
        self.config = MonitoringConfig.from_dict({"disk_paths": ["/"], "database": ":memory:"})

    def tearDown(self):
        self.temp.cleanup()

    def test_configured_freshness_controls_api_and_prometheus_availability(self):
        now = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
        timestamp = (now - dt.timedelta(seconds=120)).isoformat()
        sample = {"timestamp": timestamp, "host_id": "node-a", "hostname": "node-a", "platform": "Linux",
                  "metrics": {"cpu_percent": 42}, "services": {}, "collector_errors": [], "duration_ms": 1}
        self.store.record_sample(sample)
        self.assertEqual(_availability(timestamp, now, 180)[0], "online")
        self.assertEqual(_availability(timestamp, now, 60)[0], "stale")
        self.assertIn(b'elsm_up{host="node-a"} 1', prometheus_payload(self.store, 180, now))
        self.assertIn(b'elsm_up{host="node-a"} 0', prometheus_payload(self.store, 60, now))
        for value in (True, 0, 86401, "60"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                _availability(timestamp, now, value)

    def test_engine_records_sample_and_survives_collector_exception(self):
        class Collector:
            def collect(inner_self):
                return {"timestamp": dt.datetime.now(dt.timezone.utc).isoformat(), "host_id": "node-a", "hostname": "node-a",
                        "platform": "Linux", "metrics": {"cpu_percent": 10}, "services": {},
                        "collector_errors": [], "duration_ms": 1}
        engine = MonitoringEngine(self.config, self.store, Collector())
        engine.collect_once()
        self.assertEqual(self.store.latest("node-a")["metrics"]["cpu_percent"], 10)
        class Broken:
            def collect(inner_self):
                raise RuntimeError("fixture collector error")
        failed = MonitoringEngine(self.config, self.store, Broken()).collect_once()
        self.assertEqual(failed["collector_errors"][0]["collector"], "engine")
        self.assertEqual(self.store.health()["status"], "degraded")

    def test_engine_run_forever_obeys_stop_event(self):
        class StopAfterOneWait:
            def __init__(self):
                self.waited = False
            def is_set(self):
                return False
            def wait(self, _delay):
                self.waited = True
                return True
        event = StopAfterOneWait()
        engine = MonitoringEngine(self.config, self.store, collector=type("C", (), {
            "collect": lambda _self: {"timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
                "host_id": "node-a", "hostname": "node-a", "platform": "Linux", "metrics": {},
                "services": {}, "collector_errors": [], "duration_ms": 1}})())
        engine.run_forever(event)
        self.assertTrue(event.waited)
        self.assertIsNotNone(self.store.latest("node-a"))

    def test_engine_skips_missed_deadlines_instead_of_catching_up(self):
        class StopAfterWait:
            def __init__(self): self.delays = []
            def is_set(self): return False
            def wait(self, delay): self.delays.append(delay); return True
        event = StopAfterWait()
        collector = type("C", (), {"collect": lambda _self: {
            "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(), "host_id": "node-a",
            "hostname": "node-a", "platform": "Linux", "metrics": {}, "services": {},
            "collector_errors": [], "duration_ms": 1}})()
        engine = MonitoringEngine(MonitoringConfig.from_dict({"interval_seconds": 2}), self.store, collector)
        with mock.patch("elsm.monitoring.engine.time.monotonic", side_effect=[10.0, 17.0]):
            engine.run_forever(event)
        self.assertEqual(event.delays, [1.0])

    def test_engine_retries_storage_iteration_failures_with_bounded_backoff(self):
        class StopOnSecondWait:
            def __init__(self): self.delays = []
            def is_set(self): return False
            def wait(self, delay): self.delays.append(delay); return len(self.delays) == 2
        event = StopOnSecondWait()
        engine = MonitoringEngine(self.config, self.store)
        with mock.patch.object(engine, "collect_once", side_effect=[OSError("storage offline"), None]) as collect:
            engine.run_forever(event)
        self.assertEqual(collect.call_count, 2)
        self.assertEqual(event.delays[0], 1.0)

    def test_prometheus_freshness_and_inventory_pagination(self):
        timestamp = dt.datetime.now(dt.timezone.utc).isoformat()
        for index in range(205):
            sample = {"timestamp": timestamp, "host_id": f"node-{index:03d}", "hostname": f"node-{index}",
                      "platform": "Linux", "metrics": {"cpu_percent": 42}, "services": {},
                      "collector_errors": [], "duration_ms": 1}
            self.store.record_sample(sample)
        payload = prometheus_payload(self.store).decode()
        self.assertEqual(payload.count("elsm_up{host="), 205)
        self.assertIn("elsm_last_seen_timestamp_seconds{host=\"node-000\"}", payload)
        self.assertIn("elsm_metrics_age_seconds{host=\"node-204\"}", payload)
        self.assertIn("elsm_up{host=\"node-204\"} 1", payload)
        with mock.patch.object(self.store, "metric_snapshot", side_effect=ValueError("host inventory exceeds configured capacity (100)")):
            with self.assertRaisesRegex(RuntimeError, "exceeds configured capacity"):
                prometheus_payload(self.store)

    def test_api_auth_validation_pagination_metrics_and_dashboard(self):
        sample = {"timestamp": "2026-01-01T00:00:00+00:00", "host_id": "node-a", "hostname": "node-a",
                  "platform": "Linux", "metrics": {"cpu_percent": 42, "memory_percent": 50, "uptime_seconds": 10,
                  "disks": {"root": {"percent": 20}}}, "services": {}, "collector_errors": [], "duration_ms": 1}
        self.store.record_sample(sample)
        token = "t" * 32
        server = create_server("127.0.0.1", 0, self.store, token)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        def request(path, auth=True, method="GET"):
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            headers = {"Authorization": f"Bearer {token}"} if auth else {}
            connection.request(method, path, headers=headers)
            response = connection.getresponse()
            body = response.read()
            status, content = response.status, response.getheader("Content-Type")
            connection.close()
            return status, content, body
        try:
            self.assertEqual(request("/api/hosts", auth=False)[0], 401)
            status, _, body = request("/api/metrics/current?host_id=node-a")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["metrics"]["cpu_percent"], 42)
            host_inventory = json.loads(request("/api/hosts")[2])["items"]
            self.assertEqual(host_inventory[0]["latest_sample"], sample["timestamp"])
            self.assertEqual(host_inventory[0]["availability"], "offline")
            self.assertEqual(self.store.incidents(host_id="node-a"), [])
            self.assertEqual(self.store.notification_deliveries(), [])
            from elsm.monitoring.api import reconcile_node_availability
            reconcile_node_availability(self.store)
            self.assertEqual(self.store.incidents(host_id="node-a")[0]["status"], "open")
            self.assertEqual(self.store.notification_deliveries()[0]["event"], "firing")
            self.assertEqual(request("/api/metrics/history?host_id=node-a&limit=999")[0], 400)
            status, content, body = request("/metrics")
            self.assertEqual(status, 200)
            self.assertIn("text/plain", content)
            self.assertIn(b'elsm_cpu_percent{host="node-a"} 42', body)
            self.assertIn(b'elsm_up{host="node-a"} 0', body)
            self.assertIn(b'elsm_last_seen_timestamp_seconds{host="node-a"}', body)
            current_status, _, current_body = request("/api/metrics/current?host_id=node-a")
            self.assertEqual(current_status, 200)
            self.assertEqual(json.loads(current_body)["availability"], "offline")
            status, _, page = request("/")
            self.assertEqual(status, 200)
            self.assertIn(b"Infrastructure Monitor", page)
            self.assertIn(b'nonce="', page)
            csp_connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            csp_connection.request("GET", "/")
            csp_response = csp_connection.getresponse()
            csp = csp_response.getheader("Content-Security-Policy", "")
            csp_response.read()
            csp_connection.close()
            self.assertIn("nonce-", csp)
            self.assertNotIn("unsafe-inline", csp)
            self.assertEqual(request("/openapi.json", auth=False)[0], 200)
            self.assertEqual(request("/api/hosts", method="POST")[0], 405)
            self.assertEqual(request("/%2e%2e/etc/passwd")[0], 404)
            self.assertEqual(request("/healthz", auth=False)[0], 503)
            self.assertEqual(request("/livez", auth=False)[0], 200)
            self.assertEqual(request("/readyz", auth=False)[0], 503)
            self.assertEqual(request("/api/health?host_id=node-a")[0], 503)
            self.assertEqual(request("/api/monitoring/health")[0], 503)
            self.assertEqual(request("/api/services?host_id=node-a&limit=1")[0], 200)
            self.assertEqual(request("/api/incidents?limit=1")[0], 200)
            self.assertEqual(request("/api/backups?limit=1")[0], 200)
            self.assertEqual(request("/api/metrics/history")[0], 400)
            self.assertEqual(request("/api/alerts?host_id=bad%2Fhost")[0], 400)
            self.assertEqual(request("/api/hosts?limit=1&limit=2")[0], 400)
            self.assertEqual(request("/api/hosts?limit=25")[0], 400)
            self.assertEqual(request("/" + "x" * 8200)[0], 414)
            self.assertEqual(request("/no-such-route")[0], 404)
            fresh_sample = dict(sample, timestamp=dt.datetime.now(dt.timezone.utc).isoformat())
            self.store.record_sample(fresh_sample)
            self.assertEqual(request("/api/hosts")[0], 200)
            self.assertEqual(self.store.incidents(host_id="node-a")[0]["status"], "open")
            self.assertEqual(self.store.notification_deliveries()[0]["event"], "firing")
            from elsm.monitoring.api import reconcile_node_availability
            reconcile_node_availability(self.store)
            self.assertEqual(self.store.incidents(host_id="node-a")[0]["status"], "resolved")
            self.assertEqual(self.store.notification_deliveries()[0]["event"], "recovery")
            self.assertEqual(request("/healthz", auth=False)[0], 200)
            self.assertEqual(request("/readyz", auth=False)[0], 200)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_api_refuses_weak_token_and_plaintext_remote_bind(self):
        with self.assertRaises(ValueError):
            create_server("127.0.0.1", 0, self.store, "short")
        with self.assertRaises(ValueError):
            create_server("0.0.0.0", 0, self.store, "x" * 32)
        with self.assertRaisesRegex(ValueError, "unique agent token"):
            create_server("127.0.0.1", 0, self.store, "x" * 32,
                          agent_tokens={"node-a": "a" * 32, "node-b": "a" * 32})

    def test_agent_ingestion_is_per_node_authenticated_bounded_and_alert_aware(self):
        credentials = {f"agent-{number}": f"secret-token-{number}-" + ("x" * 32) for number in range(3)}
        config = MonitoringConfig.from_dict({"database": ":memory:",
                                             "thresholds": {"cpu_percent": {"warning": 70, "critical": 90}}})
        server = create_server("127.0.0.1", 0, self.store, "a" * 32,
                               agent_tokens=credentials, thresholds=config.thresholds)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]

        def post(sample, credential):
            body = json.dumps(sample, allow_nan=False).encode("utf-8")
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            connection.request("POST", "/api/agent/metrics", body=body,
                               headers={"Authorization": f"Bearer {credential}",
                                        "Content-Type": "application/json"})
            response = connection.getresponse()
            result = response.status, response.read()
            connection.close()
            return result

        def sample(node, cpu, timestamp):
            return {"timestamp": timestamp, "host_id": node, "hostname": node,
                    "platform": "Linux", "metrics": {"cpu_percent": cpu},
                    "services": {}, "collector_errors": [], "duration_ms": 1}

        try:
            now = dt.datetime.now(dt.timezone.utc)
            posted = []
            for number, (node, credential) in enumerate(credentials.items()):
                payload = sample(node, 95 if number == 0 else 20,
                                 (now + dt.timedelta(milliseconds=number)).isoformat())
                status, body = post(payload, credential)
                self.assertEqual(status, 202, body)
                posted.append((payload, credential))
            self.assertEqual({host["host_id"] for host in self.store.hosts()}, set(credentials))
            self.assertEqual(self.store.history("agent-0")[0]["metrics"]["cpu_percent"], 95)
            self.assertEqual(self.store.alerts("agent-0")[0]["severity"], "critical")
            self.assertEqual(self.store.alerts("agent-1"), [])

            self.assertEqual(post(posted[0][0], posted[1][1])[0], 400)  # credential does not match node identity
            self.assertEqual(post(posted[0][0], "wrong-credential" + ("x" * 24))[0], 401)
            oversized = json.dumps(sample("agent-0", 10, (now + dt.timedelta(seconds=2)).isoformat())).encode() + b" " * 131073
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            connection.request("POST", "/api/agent/metrics", body=oversized,
                               headers={"Authorization": f"Bearer {credentials['agent-0']}",
                                        "Content-Type": "application/json"})
            response = connection.getresponse()
            self.assertEqual(response.status, 413)
            response.read()
            connection.close()

            recovered = sample("agent-0", 10, (now + dt.timedelta(seconds=3)).isoformat())
            status, body = post(recovered, credentials["agent-0"])
            self.assertEqual(status, 202, body)
            self.assertEqual(self.store.alerts("agent-0"), [])
            self.assertEqual(self.store.incidents(host_id="agent-0")[0]["status"], "resolved")
            self.assertEqual(post(recovered, credentials["agent-0"])[0], 400)  # replay rejected
            self.assertEqual(post(recovered, credentials["agent-0"],)[0], 400)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_api_bounds_workers_and_releases_timed_out_slow_client(self):
        server = create_server("127.0.0.1", 0, self.store, "t" * 32,
                               max_workers=1, request_timeout=0.2)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        slow = socket.create_connection(server.server_address, timeout=1)
        try:
            slow.sendall(b"GET /livez HTTP/1.1\r\nHost:")
            time.sleep(0.35)
            connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=2)
            connection.request("GET", "/livez")
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            response.read()
            connection.close()
        finally:
            slow.close()
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


class MonitoringCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config_path = self.root / "monitoring.json"
        self.database = self.root / "cli.sqlite3"
        self.config_path.write_text(json.dumps({"database": str(self.database), "disk_paths": ["/"]}),
                                    encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_systemd_credential_token_is_loaded_without_logging(self):
        token_file = self.root / "api-token"
        token_file.write_text("credential-token-value\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": str(self.root)}, clear=True):
            self.assertEqual(_api_token(), "credential-token-value")
        with mock.patch.dict(os.environ, {"ELSM_API_TOKEN": "environment-token"}, clear=True):
            self.assertEqual(_api_token(), "environment-token")

    def test_collect_once_and_record_backup_commands(self):
        sample = {"timestamp": dt.datetime.now(dt.timezone.utc).isoformat(), "host_id": "node-cli",
                  "hostname": "node-cli", "platform": "Linux", "metrics": {}, "services": {},
                  "collector_errors": [], "duration_ms": 1}
        fake_engine = mock.Mock()
        fake_engine.collect_once.return_value = sample
        with mock.patch("elsm.monitoring.cli.MonitoringEngine", return_value=fake_engine):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(monitoring_main(["collect", "--config", str(self.config_path), "--database", str(self.database)]), 0)
        self.assertEqual(json.loads(output.getvalue())["host_id"], "node-cli")
        fake_engine.collect_once.assert_called_once()
        store = MetricsStore(str(self.database))
        store.record_sample(sample)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(monitoring_main(["record-backup", "--database", str(self.database),
                "--host-id", "node-cli", "--state", "success", "--detail", "verified"]), 0)
        self.assertEqual(store.backups("node-cli")[0]["state"], "success")

    def test_run_once_and_continuous_loop_paths(self):
        fake_engine = mock.Mock()
        fake_engine.collect_once.return_value = {"status": "ok"}
        with mock.patch("elsm.monitoring.cli.MonitoringEngine", return_value=fake_engine):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(monitoring_main(["run", "--config", str(self.config_path), "--database", str(self.database), "--once"]), 0)
            fake_engine.collect_once.assert_called_once()
            fake_engine.reset_mock()
            fake_event = mock.Mock()
            fake_event.wait.return_value = None
            with mock.patch("elsm.monitoring.cli.threading.Event", return_value=fake_event), \
                 mock.patch("elsm.monitoring.cli.signal.signal"), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(monitoring_main(["run", "--config", str(self.config_path), "--database", str(self.database)]), 0)
            fake_engine.run_forever.assert_called_once_with(fake_event)

    def test_api_invalid_serve_and_backup_input_are_reported(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            monitoring_main(["serve", "--database", str(self.database), "--host", "0.0.0.0"])
        self.assertEqual(error.exception.code, 2)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            monitoring_main(["record-backup", "--database", str(self.database), "--host-id", "node-x",
                             "--state", "success", "--timestamp", "not-a-timestamp"])
        self.assertEqual(error.exception.code, 2)

    def test_agent_push_uses_node_identity_bounded_https_and_verified_ack(self):
        response = mock.MagicMock()
        response.status = 202
        response.read.return_value = json.dumps({"status": "accepted", "host_id": "stable-node"}).encode()
        response.__enter__.return_value = response
        sample = {"timestamp": dt.datetime.now(dt.timezone.utc).isoformat(), "host_id": "local-host",
                  "hostname": "local-host", "platform": "Linux", "metrics": {}, "services": {},
                  "collector_errors": [], "duration_ms": 1}
        with mock.patch("elsm.monitoring.cli.SystemCollector") as collector, \
             mock.patch("elsm.monitoring.cli.urllib.request.urlopen", return_value=response) as open_url:
            collector.return_value.collect.return_value = sample
            result = _agent_push("http://127.0.0.1:8765/api/agent/metrics", "stable-node",
                                 self.config_path, "z" * 32)
        self.assertEqual(result["status"], "accepted")
        request = open_url.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer " + "z" * 32)
        self.assertEqual(json.loads(request.data)["host_id"], "stable-node")
        self.assertEqual(open_url.call_args.kwargs["timeout"], 5)
        with mock.patch("elsm.monitoring.cli._agent_token", return_value="z" * 32), \
             mock.patch("elsm.monitoring.cli._agent_push", return_value={"status": "accepted", "host_id": "stable-node", "timestamp": "now"}), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(monitoring_main(["agent-push", "--config", str(self.config_path),
                                              "--node-id", "stable-node",
                                              "--endpoint", "https://monitor.example.invalid/api/agent/metrics"]), 0)
        with self.assertRaisesRegex(ValueError, "require HTTPS"):
            _agent_push("http://monitor.example.invalid/api/agent/metrics", "stable-node",
                        self.config_path, "z" * 32)


if __name__ == "__main__":
    unittest.main()
