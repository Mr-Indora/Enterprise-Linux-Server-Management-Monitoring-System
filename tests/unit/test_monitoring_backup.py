"""Regression tests for safe SQLite backup and restore operations."""

import contextlib
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock
import zipfile

import elsm.monitoring.backup as backup_module
from elsm.monitoring.backup import create_sqlite_backup, restore_sqlite_backup
from elsm.monitoring.cli import main as monitoring_main
from elsm.monitoring.store import MetricsStore


class SQLiteBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.database = self.root / "monitoring.sqlite3"
        self.store = MetricsStore(str(self.database))
        self.store.record_sample({
            "host_id": "backup-test", "hostname": "test-host", "platform": "linux",
            "timestamp": "2026-01-02T03:04:05+00:00",
            "metrics": {"cpu_percent": 12.5}, "services": {}, "collector_errors": [],
        })

    def tearDown(self):
        self.temp.cleanup()


    def test_record_backup_failure_opens_incident_and_success_resolves_it(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(monitoring_main(["record-backup", "--database", str(self.database),
                "--host-id", "backup-test", "--state", "failed", "--detail", "scheduled job failed"]), 0)
        self.assertEqual(self.store.backups("backup-test")[0]["state"], "failed")
        self.assertEqual(self.store.incidents(host_id="backup-test")[0]["status"], "open")
        self.assertEqual(self.store.notification_deliveries()[0]["event"], "firing")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(monitoring_main(["record-backup", "--database", str(self.database),
                "--host-id", "backup-test", "--state", "success"]), 0)
        self.assertEqual(self.store.incidents(host_id="backup-test")[0]["status"], "resolved")
        self.assertEqual(self.store.notification_deliveries()[0]["event"], "recovery")

    def test_cli_backup_and_restore_preserve_verified_data(self):
        archive = self.root / "backup.zip"
        restored = self.root / "restored.sqlite3"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(monitoring_main(["backup", "--database", str(self.database),
                                              "--destination", str(archive)]), 0)
            self.assertEqual(monitoring_main(["restore", "--archive", str(archive),
                                              "--destination", str(restored)]), 0)
        result = restore_sqlite_backup(archive, self.root / "verified.sqlite3")
        self.assertEqual(result["integrity_check"], "ok")
        db = sqlite3.connect(restored)
        try:
            self.assertEqual(db.execute("SELECT count(*) FROM metric_samples").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT host_id FROM hosts").fetchone()[0], "backup-test")
        finally:
            db.close()

    def test_backup_refuses_existing_destination_and_restore_never_overwrites(self):
        archive = self.root / "backup.zip"
        create_sqlite_backup(self.database, archive)
        with self.assertRaises(FileExistsError):
            create_sqlite_backup(self.database, archive)
        target = self.root / "existing.sqlite3"
        target.write_bytes(b"owner data")
        with self.assertRaises(FileExistsError):
            restore_sqlite_backup(archive, target)
        self.assertEqual(target.read_bytes(), b"owner data")

    def test_restore_rejects_corrupt_checksum_and_extra_archive_members(self):
        archive = self.root / "backup.zip"
        create_sqlite_backup(self.database, archive)
        corrupt = self.root / "corrupt.zip"
        with zipfile.ZipFile(archive) as source:
            metadata = json.loads(source.read("metadata.json"))
            metadata["database_sha256"] = "0" * 64
            with zipfile.ZipFile(corrupt, "w", compression=zipfile.ZIP_DEFLATED) as target:
                target.writestr("monitoring.sqlite3", source.read("monitoring.sqlite3"))
                target.writestr("metadata.json", json.dumps(metadata))
        with self.assertRaisesRegex(ValueError, "checksum or size"):
            restore_sqlite_backup(corrupt, self.root / "bad-restore.sqlite3")

        extra = self.root / "extra.zip"
        with zipfile.ZipFile(archive) as source, zipfile.ZipFile(extra, "w") as target:
            for name in ("monitoring.sqlite3", "metadata.json"):
                target.writestr(name, source.read(name))
            target.writestr("unexpected.txt", "not allowed")
        with self.assertRaisesRegex(zipfile.BadZipFile, "only the database and metadata"):
            restore_sqlite_backup(extra, self.root / "extra-restore.sqlite3")



    def test_oversized_metadata_is_rejected_before_read_and_cleans_temp(self):
        archive = self.root / "oversized-metadata.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as target:
            target.writestr("monitoring.sqlite3", self.database.read_bytes())
            target.writestr("metadata.json", b"x" * (backup_module._MAX_METADATA_BYTES + 1))
        with mock.patch.object(zipfile.ZipFile, "read", side_effect=AssertionError("metadata was read")) as read:
            with self.assertRaisesRegex(ValueError, "metadata exceeds"):
                restore_sqlite_backup(archive, self.root / "oversized.sqlite3")
        read.assert_not_called()
        self.assertEqual(list(self.root.glob(".elsm-restore-*")), [])

    def test_archive_size_and_insufficient_space_are_rejected(self):
        archive = self.root / "backup.zip"
        create_sqlite_backup(self.database, archive)
        with mock.patch.object(backup_module, "_MAX_ARCHIVE_BYTES", 1):
            with self.assertRaisesRegex(ValueError, "archive exceeds"):
                restore_sqlite_backup(archive, self.root / "too-large.sqlite3")
        usage = backup_module.shutil.disk_usage(self.root)
        no_space = type(usage)(usage.total, usage.used, 0)
        with mock.patch.object(backup_module.shutil, "disk_usage", return_value=no_space):
            with self.assertRaisesRegex(OSError, "insufficient free space"):
                create_sqlite_backup(self.database, self.root / "no-space.zip")
            with self.assertRaisesRegex(OSError, "insufficient free space"):
                restore_sqlite_backup(archive, self.root / "no-space.sqlite3")
        self.assertEqual(list(self.root.glob(".elsm-*")), [])

    def test_temporary_database_is_removed_if_second_temp_creation_fails(self):
        original = backup_module._temporary_file
        calls = 0
        def fail_second(parent, prefix):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("simulated temporary archive allocation failure")
            return original(parent, prefix)
        with mock.patch.object(backup_module, "_temporary_file", side_effect=fail_second):
            with self.assertRaisesRegex(OSError, "allocation failure"):
                create_sqlite_backup(self.database, self.root / "interrupted.zip")
        self.assertEqual(list(self.root.glob(".elsm-db-*")), [])

    def test_backup_deadline_stops_copy_and_cleans_resources(self):
        class FakeConnection:
            def __init__(self):
                self.closed = False
            def execute(self, sql):
                value = "ok" if sql == "PRAGMA integrity_check" else 0
                return type("Result", (), {"fetchone": lambda self: (value,)})()
            def backup(self, target, **kwargs):
                kwargs["progress"](0, 1, 1)
            def close(self):
                self.closed = True
        source, destination = FakeConnection(), FakeConnection()
        with mock.patch.object(backup_module.sqlite3, "connect", side_effect=[source, destination]), \
                mock.patch.object(backup_module.time, "monotonic", side_effect=[1.0, 62.0]):
            with self.assertRaisesRegex(TimeoutError, "60-second deadline"):
                create_sqlite_backup(self.database, self.root / "timeout.zip")
        self.assertTrue(source.closed)
        self.assertTrue(destination.closed)
        self.assertEqual(list(self.root.glob(".elsm-*")), [])

    def test_restore_rejects_database_with_valid_archive_checksum_but_bad_sqlite(self):
        archive = self.root / "bad-sqlite.zip"
        invalid_database = b"not a SQLite database"
        metadata = {"format_version": 1, "database_bytes": len(invalid_database),
                    "database_sha256": hashlib.sha256(invalid_database).hexdigest(), "schema_version": 0}
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as target:
            target.writestr("monitoring.sqlite3", invalid_database)
            target.writestr("metadata.json", json.dumps(metadata))
        with self.assertRaises(sqlite3.DatabaseError):
            restore_sqlite_backup(archive, self.root / "bad-db.sqlite3")
        self.assertFalse((self.root / "bad-db.sqlite3").exists())
        self.assertEqual(list(self.root.glob(".elsm-restore-*")), [])

    def test_backup_snapshot_remains_integral_during_concurrent_writes(self):
        started = threading.Event()
        failures = []
        def writer():
            try:
                started.set()
                for index in range(25):
                    self.store.record_sample({
                        "host_id": "backup-test", "hostname": "test-host", "platform": "linux",
                        "timestamp": f"2026-01-02T03:04:{index % 60:02d}+00:00",
                        "metrics": {"cpu_percent": float(index)}, "services": {}, "collector_errors": [],
                    })
            except Exception as exc:
                failures.append(exc)
        thread = threading.Thread(target=writer)
        thread.start()
        self.assertTrue(started.wait(2))
        archive = self.root / "concurrent.zip"
        create_sqlite_backup(self.database, archive)
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(failures, [])
        restored = self.root / "concurrent-restored.sqlite3"
        self.assertEqual(restore_sqlite_backup(archive, restored)["integrity_check"], "ok")
        db = sqlite3.connect(restored)
        try:
            count = db.execute("SELECT count(*) FROM metric_samples").fetchone()[0]
        finally:
            db.close()
        self.assertGreaterEqual(count, 1)
        self.assertLessEqual(count, 26)

if __name__ == "__main__":
    unittest.main()
