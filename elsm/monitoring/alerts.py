"""Threshold evaluation, deduplicated incident lifecycle and recovery events."""

from __future__ import annotations

import math
from typing import Any

from .config import Threshold
from .store import MetricsStore


def metric_values(sample: dict[str, Any]) -> dict[str, float]:
    metrics = sample.get("metrics", {})
    result = {key: value for key, value in metrics.items()
              if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)}
    for name in ("disks", "inodes"):
        values = [entry.get("percent") for entry in metrics.get(name, {}).values()
                  if isinstance(entry.get("percent"), (int, float)) and math.isfinite(entry["percent"])]
        if values:
            result["disk_percent" if name == "disks" else "inode_percent"] = max(values)
    for service, state in sample.get("services", {}).items():
        if state in {"active", "inactive"}:
            result[f"service:{service}"] = 1.0 if state == "active" else 0.0
    return result


def evaluate_alerts(store: MetricsStore, sample: dict[str, Any],
                    thresholds: dict[str, Threshold], cooldown_seconds: int) -> None:
    values = metric_values(sample)
    host_id, timestamp = sample["host_id"], sample["timestamp"]
    desired: dict[str, tuple[str, float, float]] = {}
    for metric, threshold in thresholds.items():
        if metric not in values:
            continue
        value = values[metric]
        if value >= threshold.critical:
            desired[metric] = ("critical", value, threshold.critical)
        elif value >= threshold.warning:
            desired[metric] = ("warning", value, threshold.warning)
    for service, state in sample.get("services", {}).items():
        if state == "inactive":
            desired[f"service:{service}"] = ("critical", 0.0, 1.0)
    active = store.alerts(host_id)
    active_by_metric = {alert["metric"]: alert for alert in active}
    for metric, alert in active_by_metric.items():
        # Missing measurements are unknown, not evidence that the alert recovered.
        if metric not in values:
            continue
        wanted = desired.get(metric)
        if wanted is None or wanted[0] != alert["severity"]:
            store.resolve_alert(host_id, alert["alert_key"], timestamp)
    for metric, (severity, value, threshold) in desired.items():
        existing = active_by_metric.get(metric)
        key = f"{metric}:{severity}"
        store.record_alert(host_id, key, metric, severity, value, threshold, timestamp, cooldown_seconds)

