"""Collection orchestration with isolated failures and graceful shutdown."""

from __future__ import annotations

import datetime as dt
import platform
import threading
import time
from typing import Any

from .alerts import evaluate_alerts
from .collectors import SystemCollector
from .config import MonitoringConfig
from .store import MetricsStore


class MonitoringEngine:
    def __init__(self, config: MonitoringConfig, store: MetricsStore,
                 collector: Any | None = None):
        self.config = config
        self.store = store
        self.collector = collector or SystemCollector(config.proc_root, config.disk_paths, config.services)

    def collect_once(self) -> dict[str, Any]:
        try:
            sample = self.collector.collect()
        except Exception as exc:  # collector failures are data, not a daemon crash
            now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")
            sample = {"timestamp": now, "host_id": platform.node().lower() or "unknown",
                      "hostname": platform.node() or "unknown", "platform": platform.platform(),
                      "metrics": {}, "services": {}, "collector_errors": [
                          {"collector": "engine", "message": str(exc)[:256]}], "duration_ms": 0.0}
        self.store.record_sample(sample)
        evaluate_alerts(self.store, sample, self.config.thresholds, self.config.cooldown_seconds)
        cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=self.config.retention_days)
        self.store.purge_before(cutoff.isoformat(timespec="milliseconds"))
        return sample

    def run_forever(self, stop_event: threading.Event) -> None:
        deadline = time.monotonic()
        while not stop_event.is_set():
            self.collect_once()
            deadline += self.config.interval_seconds
            wait_for = max(0.0, deadline - time.monotonic())
            if stop_event.wait(wait_for):
                break

