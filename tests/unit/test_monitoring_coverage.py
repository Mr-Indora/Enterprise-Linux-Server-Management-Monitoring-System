"""Boundary and failure-path tests for the monitoring release coverage gate."""

import contextlib
import datetime as dt
import http.client
import io
import json
import os
from pathlib import Path
import socket
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock
import zipfile

import elsm.monitoring.api as api
import elsm.monitoring.backup as backup
import elsm.monitoring.cli as cli
import elsm.monitoring.collectors as collectors
import elsm.monitoring.store as store_module
from elsm.monitoring.alerts import metric_values
from elsm.monitoring.config import MonitoringConfig, Threshold, load_config
from elsm.monitoring.engine import MonitoringEngine
from elsm.monitoring.store import MetricsStore


class ConfigurationBoundaryTests(unittest.TestCase):
    def test_threshold_shape_and_boolean_boundaries(self):
        for value in ([], {"warning": 1}, {"warning": 1, "critical": 2, "extra": 3},
                      {"warning": True, "critical": 2}, {"warning": 1, "critical": float("inf")}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Threshold.parse("cpu_percent", value)
        with self.assertRaisesRegex(ValueError, "thresholds must be an object"):
            MonitoringConfig.from_dict({"thresholds": []})
        with self.assertRaisesRegex(ValueError, "invalid threshold metric"):
            MonitoringConfig.from_dict({"thresholds": {"CPU": {"warning": 1, "critical": 2}}})
        with self.assertRaisesRegex(ValueError, "unsupported threshold"):
            MonitoringConfig.from_dict({"thresholds": {"unknown": {"warning": 1, "critical": 2}}})

    def test_config_file_errors_and_non_object_json(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            for raw in ("{", "[]"):
                path.write_text(raw, encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_config(path)
            with self.assertRaisesRegex(ValueError, "cannot load monitoring config"):
                load_config(path / "missing")


class StoreBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "metrics.sqlite3"
        self.store = MetricsStore(str(self.path))
        self.sample = {"host_id": "edge-1", "hostname": "node", "platform": "linux",
                       "timestamp": "2026-01-02T03:04:05+00:00", "metrics": {"cpu_percent": 4.0},
                       "services": {}, "collector_errors": []}

    def tearDown(self):
        self.tmp.cleanup()

    def test_newer_schema_is_never_reinitialized(self):
        connection = sqlite3.connect(self.path)
        try:
            connection.execute("PRAGMA user_version=99")
        finally:
            connection.close()
        with self.assertRaisesRegex(RuntimeError, "newer than supported"):
            MetricsStore(str(self.path))

    def test_record_sample_rejects_identity_timestamp_shape_and_bounds(self):
        cases = [
            ({**self.sample, "host_id": "bad/id"}, "host_id"),
            ({**self.sample, "timestamp": "not-a-time"}, "ISO-8601"),
            ({**self.sample, "timestamp": "2026-01-02T03:04:05"}, "timezone"),
            ({**self.sample, "hostname": 3}, "hostname or platform"),
            ({**self.sample, "untrusted": True}, "unsupported fields"),
            ({**self.sample, "metrics": {"shell": "never"}}, "unsupported metric fields"),
            ({**self.sample, "services": {"svc": "running"}}, "service states"),
            ({**self.sample, "collector_errors": ["oops"]}, "collector errors"),
            ({**self.sample, "metrics": {"cpu_percent": True}}, "boolean"),
            ({**self.sample, "metrics": {"cpu_percent": float("nan")}}, "Out of range"),
            ({**self.sample, "metrics": {"disks": []}}, "filesystem metrics"),
            ({**self.sample, "metrics": {"cpu_percent": "x" * 600}}, "text values"),
            ({**self.sample, "metrics": {"cpu_percent": {"a": {"b": {"c": {"d": {"e": {"f": {"g": 1}}}}}}}}}, "nesting"),
        ]
        for sample, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.store.record_sample(sample)
        self.assertEqual(self.store.host_count(), 0)

    def test_remaining_sample_shape_limits_and_unattached_host_inventory(self):
        for value, message in (([], "sample must be an object"),
                               ({**self.sample, "timestamp": "x" * 65}, "timestamp is invalid"),
                               ({**self.sample, "metrics": []}, "must be objects"),
                               ({**self.sample, "services": {str(i): "active" for i in range(129)}}, "too many"),
                               ({**self.sample, "collector_errors": [{"collector": 4}]}, "collector error is invalid")):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.store.record_sample(value)
        with self.assertRaisesRegex(ValueError, "finite"):
            store_module._validate_metric_value(float("nan"))
        self.store.record_sample(self.sample)
        with mock.patch.object(store_module, "MAX_HOSTS", 0):
            with self.assertRaisesRegex(ValueError, "exceeds configured capacity"):
                self.store.metric_snapshot()

    def test_health_assumes_utc_for_legacy_naive_database_timestamp(self):
        self.store.record_sample(self.sample)
        with self.store.transaction() as db:
            db.execute("UPDATE collector_runs SET ts='2026-01-02T03:04:05'")
        result = self.store.health()
        self.assertIsInstance(result["age_seconds"], float)

    def test_metric_sanitization_and_payload_limits(self):
        sample = {**self.sample, "hostname": "token=secret-host", "collector_errors": [
            {"collector": "cpu\x00", "message": "Authorization: Bearer abcd123456 password=hunter2"}],
            "metrics": {"top_processes_by_rss": [{"name": "api_key=private", "rss": 20}]}}
        self.store.record_sample(sample)
        recorded = self.store.latest()
        self.assertIn("[REDACTED]", recorded["hostname"])
        self.assertNotIn("hunter2", json.dumps(recorded))
        self.assertEqual(recorded["collector_errors"][0]["collector"], "cpu ")
        self.assertIn("[REDACTED]", recorded["metrics"]["top_processes_by_rss"][0]["name"])
        over_limit = {**self.sample, "collector_errors": [
            {"collector": "cpu", "message": "x" * 3000} for _ in range(64)]}
        with self.assertRaisesRegex(ValueError, "storage limit"):
            self.store.record_sample(over_limit)

    def test_metric_validator_rejects_large_collections_and_unsafe_keys(self):
        bad_values = [{"x" * 513: 1}, {"bad\nkey": 1}, list(range(129)), {str(i): i for i in range(65)}, object()]
        for value in bad_values:
            with self.subTest(type=type(value).__name__), self.assertRaises(ValueError):
                store_module._validate_metric_value(value)
        with self.assertRaisesRegex(ValueError, "unsupported fields"):
            self.store.record_sample({**self.sample, "metrics": {"cpu_percent": 1}, "collector_errors": [{"collector": "cpu", "message": "x", "secret": 1}]})

    def test_read_transaction_rolls_back_and_closes_after_exception(self):
        with self.assertRaisesRegex(RuntimeError, "read failed"):
            with self.store.transaction(write=False) as connection:
                connection.execute("SELECT 1")
                raise RuntimeError("read failed")
        self.store.record_sample(self.sample)
        self.assertEqual(self.store.host_count(), 1)

    def test_health_missing_and_invalid_timestamp_and_alert_cooldown(self):
        self.assertEqual(self.store.health()["status"], "unavailable")
        self.store.record_sample(self.sample)
        with self.store.transaction() as db:
            db.execute("UPDATE collector_runs SET ts='invalid-time'")
        self.assertEqual(self.store.health()["status"], "stale")
        self.store.record_alert("edge-1", "cpu:warning", "cpu_percent", "warning", 80, 70,
                                "2026-01-02T03:04:05+00:00", 30)
        self.store.record_alert("edge-1", "cpu:warning", "cpu_percent", "warning", 81, 70,
                                "2026-01-02T03:04:06+00:00", 30)
        self.assertEqual(len(self.store.incidents()), 1)
        self.store.record_alert("edge-1", "cpu:warning", "cpu_percent", "warning", 82, 70,
                                "2026-01-02T03:05:00+00:00", 30)
        self.assertEqual(len(self.store.incidents()), 1)
        self.assertEqual(len(self.store.alerts()), 1)
        self.store.resolve_alert("edge-1", "does-not-exist", "2026-01-02T03:06:00+00:00")

    def test_backup_state_and_unknown_host_rejected(self):
        for state in ("other", "SUCCESS"):
            with self.assertRaisesRegex(ValueError, "backup state"):
                self.store.record_backup("edge-1", state, "", "2026-01-02T00:00:00+00:00")
        with self.assertRaisesRegex(ValueError, "unknown host"):
            self.store.record_backup("missing", "success", "", "2026-01-02T00:00:00+00:00")


class CollectorAndAlertBoundaries(unittest.TestCase):
    def test_process_reader_skips_racing_disappeared_process(self):
        with tempfile.TemporaryDirectory() as root:
            proc = Path(root)
            (proc / "123").mkdir()
            (proc / "123" / "status").write_text("Name:\tworker\nVmRSS:\t12 kB\n", encoding="ascii")
            (proc / "456").mkdir()
            count, found = collectors._processes(proc)
            self.assertEqual(count, 2)
            self.assertEqual(found[0]["rss_bytes"], 12 * 1024)

    def test_disk_inode_errors_are_isolated_from_other_metrics(self):
        with tempfile.TemporaryDirectory() as root:
            proc = Path(root)
            (proc / "stat").write_text("cpu 1 2 3 4\n", encoding="ascii")
            (proc / "meminfo").write_text("MemTotal: 10 kB\nMemAvailable: 4 kB\n", encoding="ascii")
            (proc / "loadavg").write_text("1 2 3", encoding="ascii")
            (proc / "uptime").write_text("42 0", encoding="ascii")
            (proc / "net").mkdir()
            (proc / "net" / "dev").write_text("header\nheader\n", encoding="ascii")
            with mock.patch.object(collectors.shutil, "disk_usage", return_value=mock.Mock(used=1, total=2, free=1)), \
                    mock.patch.object(collectors.os, "statvfs", side_effect=OSError("mount vanished"), create=True):
                sample = collectors.SystemCollector(str(proc), (root,)).collect()
            self.assertEqual(sample["metrics"]["memory_percent"], 60.0)
            label = root.strip("/").replace("/", "_") or "root"
            self.assertEqual(sample["metrics"]["disks"][label], {"used_bytes": 1, "total_bytes": 2, "percent": 50.0})
            self.assertTrue(any(item["collector"] == "disk:" + root for item in sample["collector_errors"]))

    def test_metric_values_ignore_unsafe_numbers_and_unknown_services(self):
        values = metric_values({"metrics": {"cpu_percent": True, "load_1m": float("inf"),
                            "disks": {"a": {"percent": 25}, "b": {"percent": float("nan")}},
                            "inodes": {"/": {"percent": 30}}},
                         "services": {"known": "active", "stopped": "inactive", "broken": "unknown"}})
        self.assertEqual(values, {"disk_percent": 25, "inode_percent": 30,
                                  "service:known": 1.0, "service:stopped": 0.0})


class ApiBoundaryTests(unittest.TestCase):
    TOKEN = "t" * 32

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = MetricsStore(str(Path(self.temp.name) / "api.sqlite3"))
        self.server = api.create_server("127.0.0.1", 0, self.store, self.TOKEN,
                                        agent_tokens={"node-a": "a" * 40})
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def request(self, method, path, *, body=None, token=True, agent=False, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        values = {"Authorization": "Bearer " + ("a" * 40 if agent else self.TOKEN)} if token else {}
        values.update(headers or {})
        connection.request(method, path, body=body, headers=values)
        response = connection.getresponse()
        payload = response.read()
        result = (response.status, response.getheaders(), payload)
        connection.close()
        return result

    def test_server_configuration_validation_boundaries(self):
        invalid_options = [
            {"token": "bad\n" + "x" * 32}, {"max_workers": True}, {"max_workers": 257},
            {"request_timeout": True}, {"request_timeout": 0}, {"freshness_seconds": True},
            {"agent_tokens": []}, {"agent_tokens": {"bad/id": "x" * 32}},
            {"agent_tokens": {"ok": "short"}}, {"agent_tokens": {"a": "x" * 32, "b": "x" * 32}},
            {"cooldown_seconds": True}, {"cooldown_seconds": 86401},
            {"thresholds": {"cpu": {"warning": 1, "critical": 2}}},
        ]
        for options in invalid_options:
            options = dict(options)
            token = options.pop("token", self.TOKEN)
            with self.subTest(options=options), self.assertRaises(ValueError):
                api.create_server("127.0.0.1", 0, self.store, token, **options)
        with self.assertRaisesRegex(ValueError, "together"):
            api.create_server("localhost", 0, self.store, self.TOKEN, tls_cert="cert")

    def test_prometheus_and_availability_timestamp_boundaries(self):
        now = dt.datetime(2026, 1, 2, tzinfo=dt.timezone.utc)
        snapshot = [
            {"host_id": "empty", "sample": None},
            {"host_id": "naive", "sample": {"timestamp": "2026-01-02T00:00:00", "metrics": {
                "cpu_percent": True, "disks": {"/root\"x": {"percent": 40}, "bad": {"percent": "4"}}}}},
            {"host_id": "broken", "sample": {"timestamp": None, "metrics": {}}},
        ]
        with mock.patch.object(self.store, "metric_snapshot", return_value=snapshot):
            rendered = api.prometheus_payload(self.store, now=now).decode()
        self.assertIn('host="naive"', rendered)
        self.assertIn("elsm_disk_percent", rendered)
        self.assertIn('host="broken"', rendered)
        with self.assertRaises(ValueError):
            api.prometheus_payload(self.store, freshness_seconds=True)
        self.assertEqual(api._availability("2026-01-02T00:00:00", now), ("stale", None))
        self.assertEqual(api._availability("not-a-time", now), ("stale", None))
        self.assertEqual(api._availability("2026-01-02T00:00:10+00:00", now)[0], "stale")

    def test_tls_setup_and_worker_semaphore_failure_paths_release_capacity(self):
        context = mock.Mock()
        context.wrap_socket.side_effect = lambda sock, **kwargs: sock
        with mock.patch.object(api.ssl, "SSLContext", return_value=context):
            secure = api.create_server("127.0.0.1", 0, self.store, self.TOKEN,
                                       tls_cert="cert.pem", tls_key="key.pem")
        context.load_cert_chain.assert_called_once_with("cert.pem", "key.pem")
        secure.server_close()

        held = 0
        while self.server._worker_limit.acquire(blocking=False):
            held += 1
        dropped = mock.Mock()
        try:
            self.server.process_request(dropped, ("127.0.0.1", 1))
        finally:
            for _ in range(held):
                self.server._worker_limit.release()
        dropped.close.assert_called_once_with()

        failed = mock.Mock()
        with mock.patch.object(api.ThreadingHTTPServer, "process_request", side_effect=RuntimeError("thread start failed")):
            with self.assertRaisesRegex(RuntimeError, "thread start failed"):
                self.server.process_request(failed, ("127.0.0.1", 1))
        self.assertTrue(self.server._worker_limit.acquire(blocking=False))
        self.server._worker_limit.release()

    def test_api_pagination_query_errors_and_size_limits(self):
        self.store.record_sample({"host_id": "node-a", "hostname": "node", "platform": "linux",
                                  "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
                                  "metrics": {"cpu_percent": 12}, "services": {}, "collector_errors": []})
        for path in ("/api/hosts?limit=no", "/api/hosts?limit=21", "/api/hosts?offset=-1",
                     "/api/hosts?host_id=x&host_id=y", "/api/hosts?host_id=bad%2Fid",
                     "/api/metrics/history", "/api/hosts?" + "&".join("x=%s" % i for i in range(17))):
            status, _, body = self.request("GET", path)
            self.assertEqual(status, 400, (path, body))
        with mock.patch.object(api, "_MAX_JSON_RESPONSE_BYTES", 1):
            status, _, body = self.request("GET", "/api/hosts")
        self.assertEqual(status, 413)
        self.assertIn(b"response_too_large", body)
        with mock.patch.object(api, "_MAX_PROMETHEUS_RESPONSE_BYTES", 1):
            status, _, body = self.request("GET", "/metrics")
        self.assertEqual(status, 503)
        self.assertIn(b"inventory_too_large", body)

    def test_post_target_and_missing_content_length_are_rejected(self):
        status, _, _ = self.request("POST", "/" + "x" * 8200, body="", agent=True)
        self.assertEqual(status, 414)
        raw = socket.create_connection(("127.0.0.1", self.port), timeout=3)
        try:
            raw.sendall(("POST /api/agent/metrics HTTP/1.1\r\nHost: localhost\r\n"
                         "Authorization: Bearer " + "a" * 40 + "\r\n"
                         "Content-Type: application/json\r\nConnection: close\r\n\r\n").encode("ascii"))
            response = raw.recv(4096)
        finally:
            raw.close()
        self.assertIn(b"411", response.split(b"\r\n", 1)[0])

    def test_api_unavailable_samples_store_errors_and_method_paths(self):
        for path in ("/api/metrics/current", "/api/monitoring/health", "/livez", "/readyz", "/healthz"):
            status, _, _ = self.request("GET", path)
            self.assertIn(status, (200, 404, 503))
        status, _, body = self.request("GET", "/api/metrics/history")
        self.assertIn(b"host_id_required", body)
        with mock.patch.object(self.store, "latest", side_effect=sqlite3.OperationalError("offline")):
            status, _, body = self.request("GET", "/api/metrics/current")
        self.assertEqual(status, 500)
        self.assertIn(b"internal_error", body)
        with mock.patch.object(self.store, "health", side_effect=RuntimeError("database unavailable")):
            status, _, body = self.request("GET", "/readyz")
            self.assertEqual((status, json.loads(body)["status"]), (503, "unavailable"))
        status, _, _ = self.request("POST", "/wrong")
        self.assertEqual(status, 405)
        status, _, _ = self.request("GET", "/" + "x" * 8200)
        self.assertEqual(status, 414)
        status, _, _ = self.request("GET", "/api/hosts", token=False)
        self.assertEqual(status, 401)
        status, _, _ = self.request("GET", "/api/alerts?host_id=node-a")
        self.assertEqual(status, 200)
        status, _, _ = self.request("GET", "/api/metrics/history?host_id=node-a")
        self.assertEqual(status, 200)
        with mock.patch.object(self.store, "history", side_effect=RuntimeError("history unavailable")):
            status, _, body = self.request("GET", "/api/metrics/history?host_id=node-a")
        self.assertEqual(status, 500)
        self.assertIn(b"internal_error", body)

    def test_agent_ingestion_validation_and_storage_failures(self):
        now = dt.datetime.now(dt.timezone.utc)
        def payload(timestamp=None):
            return json.dumps({"host_id": "node-a", "hostname": "node", "platform": "linux",
                               "timestamp": timestamp or now.isoformat(), "metrics": {}, "services": {},
                               "collector_errors": []})
        for headers, body, expected in [
            ({"Content-Type": "text/plain", "Content-Length": "2"}, "{}", 415),
            ({"Content-Type": "application/json", "Content-Length": "2"}, "{}", 400),
            ({"Content-Type": "application/json", "Content-Length": "1"}, "x", 400),
        ]:
            status, _, _ = self.request("POST", "/api/agent/metrics", body=body, agent=True, headers=headers)
            self.assertEqual(status, expected)
        invalid_bodies = ["[]", payload().replace("node-a", "different"),
                          payload("2026-01-01T00:00:00"),
                          payload((now + dt.timedelta(minutes=2)).isoformat()),
                          payload((now - dt.timedelta(days=2)).isoformat()),
                          '{"host_id":"node-a","host_id":"node-a"}',
                          '{"host_id":"node-a","metrics":{"cpu_percent":NaN}}']
        for body in invalid_bodies:
            status, _, _ = self.request("POST", "/api/agent/metrics", body=body, agent=True,
                                        headers={"Content-Type": "application/json", "Content-Length": str(len(body.encode()))})
            self.assertEqual(status, 400, body)
        too_big = " " * 131073
        status, _, _ = self.request("POST", "/api/agent/metrics", body=too_big, agent=True,
                                    headers={"Content-Type": "application/json", "Content-Length": str(len(too_big))})
        self.assertEqual(status, 413)
        valid = payload()
        with mock.patch.object(self.store, "record_sample", side_effect=sqlite3.OperationalError("disk full")):
            status, _, body = self.request("POST", "/api/agent/metrics", body=valid, agent=True,
                                           headers={"Content-Type": "application/json", "Content-Length": str(len(valid))})
        self.assertEqual(status, 500)
        self.assertIn(b"internal_error", body)
        status, headers, _ = self.request("POST", "/api/agent/metrics", body="{}", token=False)
        self.assertEqual(status, 401)
        self.assertEqual(dict(headers).get("WWW-Authenticate"), "Bearer")


class BackupBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "source.sqlite"
        MetricsStore(str(self.db))

    def tearDown(self):
        self.temp.cleanup()

    def test_backup_source_and_destination_boundaries(self):
        with self.assertRaisesRegex(ValueError, "in-memory"):
            backup.create_sqlite_backup(":memory:", self.root / "x.zip")
        with self.assertRaises(FileNotFoundError):
            backup.create_sqlite_backup(self.root / "missing", self.root / "x.zip")
        with self.assertRaises(FileExistsError):
            backup.create_sqlite_backup(self.db, self.db)
        with self.assertRaises(FileNotFoundError):
            backup.create_sqlite_backup(self.db, self.root / "missing" / "x.zip")
        with mock.patch.object(backup.shutil, "disk_usage", return_value=mock.Mock(free=0)):
            with self.assertRaises(OSError):
                backup.create_sqlite_backup(self.db, self.root / "nospace.zip")
        self.assertEqual(list(self.root.glob(".elsm-*")), [])

    def test_backup_temp_permissions_failure_cleans_temporary_file(self):
        with mock.patch.object(backup.os, "chmod", side_effect=PermissionError("chmod denied")):
            with self.assertRaises(PermissionError):
                backup._temporary_file(self.root, ".permission-")
        self.assertEqual(list(self.root.glob(".permission-*")), [])

    def test_backup_publication_chmod_failure_removes_reserved_target(self):
        temporary = self.root / "complete.tmp"
        target = self.root / "published.zip"
        temporary.write_bytes(b"verified archive")
        original_chmod = backup.os.chmod
        def fail_target(path, mode):
            if Path(path) == target:
                raise PermissionError("target permissions denied")
            return original_chmod(path, mode)
        with mock.patch.object(backup.os, "chmod", side_effect=fail_target):
            with self.assertRaisesRegex(PermissionError, "permissions denied"):
                backup._publish_no_replace(temporary, target)
        self.assertFalse(target.exists())
        self.assertTrue(temporary.exists())

    def test_restore_rejects_invalid_archive_and_bad_metadata_shapes(self):
        archive = self.root / "bad.zip"
        with zipfile.ZipFile(archive, "w") as target:
            target.writestr("monitoring.sqlite3", self.db.read_bytes())
            target.writestr("metadata.json", json.dumps({"format_version": 1, "database_bytes": True,
                                                         "database_sha256": "0" * 64}))
        with self.assertRaisesRegex(ValueError, "invalid database size or checksum"):
            backup.restore_sqlite_backup(archive, self.root / "restore.sqlite")
        with zipfile.ZipFile(archive, "w") as target:
            target.writestr("monitoring.sqlite3", self.db.read_bytes())
            target.writestr("metadata.json", "[]")
        with self.assertRaisesRegex(ValueError, "unsupported backup metadata"):
            backup.restore_sqlite_backup(archive, self.root / "restore2.sqlite")
        with self.assertRaises(FileNotFoundError):
            backup.restore_sqlite_backup(self.root / "not-found", self.root / "restore3.sqlite")


class CliCredentialBoundaryTests(unittest.TestCase):
    def test_token_sources_missing_files_and_invalid_agent_json(self):
        with mock.patch.dict(os.environ, {"ELSM_API_TOKEN": "", "ELSM_AGENT_TOKEN": "", "CREDENTIALS_DIRECTORY": ""}):
            self.assertEqual(cli._api_token(), "")
            self.assertEqual(cli._agent_tokens(), {})
            with self.assertRaisesRegex(ValueError, "at least 32"):
                cli._agent_token()
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": directory, "ELSM_API_TOKEN": "", "ELSM_AGENT_TOKEN": ""}):
            with self.assertRaisesRegex(ValueError, "API token credential"):
                cli._api_token()
            self.assertEqual(cli._agent_tokens(), {})
            (Path(directory) / "agent-tokens").write_text("not-json", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "valid JSON"):
                cli._agent_tokens()
            (Path(directory) / "agent-tokens").write_text('{"node":"x","node":"y"}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate"):
                cli._agent_tokens()
            (Path(directory) / "agent-tokens").write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "JSON object"):
                cli._agent_tokens()

    def test_agent_endpoint_and_acknowledgement_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.json"
            config.write_text('{"database": ":memory:"}', encoding="utf-8")
            for endpoint in ("ftp://localhost/api/agent/metrics", "http://example.org/api/agent/metrics",
                             "https://user:pass@example.org/api/agent/metrics", "https://example.org/wrong",
                             "https://example.org/api/agent/metrics?x=1"):
                with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                    cli._agent_push(endpoint, "node", config, "x" * 32)
            response = mock.MagicMock()
            response.status = 200
            response.__enter__.return_value = response
            with mock.patch.object(cli, "load_config", return_value=MonitoringConfig.from_dict({"database": ":memory:"})), \
                    mock.patch.object(cli.SystemCollector, "collect", return_value={"timestamp": "now"}), \
                    mock.patch.object(cli.urllib.request, "urlopen", return_value=response):
                with self.assertRaisesRegex(RuntimeError, "HTTP 200"):
                    cli._agent_push("https://example.org/api/agent/metrics", "node", config, "x" * 32)
            response.status = 202
            response.read.return_value = b'{"status":"accepted","host_id":"other"}'
            with mock.patch.object(cli, "load_config", return_value=MonitoringConfig.from_dict({"database": ":memory:"})), \
                    mock.patch.object(cli.SystemCollector, "collect", return_value={"timestamp": "now"}), \
                    mock.patch.object(cli.urllib.request, "urlopen", return_value=response):
                with self.assertRaisesRegex(RuntimeError, "invalid acknowledgement"):
                    cli._agent_push("https://example.org/api/agent/metrics", "node", config, "x" * 32)




class AutonomousAvailabilityTests(unittest.TestCase):
    def test_background_reconciler_notifies_offline_and_recovery_without_inventory_poll(self):
        temp = tempfile.TemporaryDirectory()
        try:
            metrics = MetricsStore(str(Path(temp.name) / "availability.sqlite3"))
            old = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=2000)).isoformat()
            metrics.record_sample({"host_id": "agent-1", "hostname": "agent-1", "platform": "linux",
                                  "timestamp": old, "metrics": {}, "services": {}, "collector_errors": []})
            stop = threading.Event()
            worker = cli._start_availability_worker(metrics, stop, freshness_seconds=2, interval_seconds=0.01)
            deadline = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=2)
            incidents = []
            try:
                while dt.datetime.now(dt.timezone.utc) < deadline:
                    incidents = metrics.incidents(host_id="agent-1")
                    if incidents and incidents[0]["status"] == "open":
                        break
                    stop.wait(0.01)
                self.assertTrue(incidents and incidents[0]["status"] == "open")
                self.assertEqual(metrics.notification_deliveries()[0]["event"], "firing")
                fresh = {"host_id": "agent-1", "hostname": "agent-1", "platform": "linux",
                         "timestamp": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(milliseconds=1)).isoformat(),
                         "metrics": {}, "services": {}, "collector_errors": []}
                metrics.record_sample(fresh)
                deadline = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=2)
                while dt.datetime.now(dt.timezone.utc) < deadline:
                    incidents = metrics.incidents(host_id="agent-1")
                    if incidents and incidents[0]["status"] == "resolved":
                        break
                    stop.wait(0.01)
                self.assertTrue(incidents and incidents[0]["status"] == "resolved")
                self.assertEqual(metrics.notification_deliveries()[0]["event"], "recovery")
            finally:
                stop.set()
                worker.join(timeout=2)
                self.assertFalse(worker.is_alive())
        finally:
            temp.cleanup()

class EngineRetryBoundaryTests(unittest.TestCase):
    def test_retry_wait_without_shutdown_retries_then_stops_after_success(self):
        temp = tempfile.TemporaryDirectory()
        try:
            metrics = MetricsStore(str(Path(temp.name) / "retry.sqlite"))
            sample = {"host_id": "retry", "hostname": "node", "platform": "linux",
                      "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(), "metrics": {},
                      "services": {}, "collector_errors": []}
            engine = MonitoringEngine(MonitoringConfig.from_dict({"database": ":memory:"}), metrics,
                                      mock.Mock(collect=mock.Mock(return_value=sample)))
            record = metrics.record_sample
            metrics.record_sample = mock.Mock(side_effect=[OSError("temporary storage outage"), None])
            event = mock.Mock()
            event.is_set.side_effect = [False, False, True]
            event.wait.side_effect = [False, True]
            engine.run_forever(event)
            self.assertEqual(metrics.record_sample.call_count, 2)
            self.assertEqual(event.wait.call_args_list[0].args, (1.0,))
            self.assertTrue(event.wait.call_args_list[1].args[0] >= 0)
            metrics.record_sample = record
        finally:
            temp.cleanup()


if __name__ == "__main__":
    unittest.main()

