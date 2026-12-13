"""Collection orchestration with isolated failures and graceful shutdown."""

from __future__ import annotations

import datetime as dt
import logging
import platform
import threading
import time
from typing import Any

from .alerts import evaluate_alerts
from .collectors import SystemCollector
from .config import MonitoringConfig
from .store import MetricsStore

_LOG = logging.getLogger(__name__)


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
        retry_delay = 1.0
        while not stop_event.is_set():
            try:
                self.collect_once()
            except Exception as exc:
                # Persistence, alert evaluation and retention failures must not silently
                # kill the service; the API readiness check will report stale data.
                _LOG.error("Monitoring iteration failed (%s)", type(exc).__name__)
                if stop_event.wait(retry_delay):
                    break
                retry_delay = min(retry_delay * 2, 30.0)
                deadline = time.monotonic() + self.config.interval_seconds
                continue
            retry_delay = 1.0
            deadline += self.config.interval_seconds
            now = time.monotonic()
            if deadline <= now:
                missed = int((now - deadline) // self.config.interval_seconds) + 1
                deadline += missed * self.config.interval_seconds
            wait_for = max(0.0, deadline - now)
            if stop_event.wait(wait_for):
                break


