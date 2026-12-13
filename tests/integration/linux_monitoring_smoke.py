"""Execute collectors, SQLite persistence and Prometheus export on a Linux host."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from elsm.monitoring.collectors import SystemCollector
from elsm.monitoring.config import MonitoringConfig
from elsm.monitoring.engine import MonitoringEngine
from elsm.monitoring.store import MetricsStore
from elsm.monitoring.api import prometheus_payload


class LinuxMonitoringSmoke(unittest.TestCase):
    def test_live_linux_collect_and_store(self):
        with tempfile.TemporaryDirectory() as temp:
            collector = SystemCollector("/proc", ("/",), ())
            store = MetricsStore(str(Path(temp) / "smoke.sqlite3"))
            engine = MonitoringEngine(MonitoringConfig.from_dict({"disk_paths": ["/"]}), store, collector)
            sample = engine.collect_once()
            self.assertTrue(sample["host_id"])
            self.assertIsInstance(sample["metrics"]["memory_percent"], float)
            self.assertIsInstance(sample["metrics"]["uptime_seconds"], float)
            self.assertIn("root", sample["metrics"]["disks"])
            self.assertIn("root", sample["metrics"]["inodes"])
            self.assertGreaterEqual(sample["metrics"]["process_count"], 1)
            self.assertEqual(store.latest(sample["host_id"])["timestamp"], sample["timestamp"])
            exposition = prometheus_payload(store).decode("utf-8")
            self.assertIn("elsm_up", exposition)
            self.assertIn("elsm_memory_percent", exposition)
            self.assertIn("elsm_disk_percent", exposition)
            # Keep CI evidence useful without printing host identifiers or full metrics.
            print(json.dumps({"platform_family": "Linux", "validated": ["procfs", "filesystem", "SQLite", "Prometheus"],
                              "collector_errors": len(sample["collector_errors"])}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
