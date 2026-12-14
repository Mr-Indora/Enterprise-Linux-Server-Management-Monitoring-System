"""Strict configuration parsing for the monitoring engine."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SERVICE_NAME = re.compile(r"^[A-Za-z0-9_.@:-]{1,128}$")
METRIC_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
SUPPORTED_METRICS = {"cpu_percent", "memory_percent", "disk_percent", "inode_percent", "load_1m",
                     "load_5m", "load_15m", "uptime_seconds", "process_count",
                     "network_rx_bytes_per_second", "network_tx_bytes_per_second"}


@dataclass(frozen=True)
class Threshold:
    warning: float
    critical: float

    @classmethod
    def parse(cls, name: str, value: Any) -> "Threshold":
        if not isinstance(value, dict) or set(value) != {"warning", "critical"}:
            raise ValueError(f"thresholds.{name} must contain warning and critical")
        warning, critical = value["warning"], value["critical"]
        if (isinstance(warning, bool) or isinstance(critical, bool)
                or not isinstance(warning, (int, float)) or not isinstance(critical, (int, float))):
            raise ValueError(f"thresholds.{name} values must be numbers")
        if not math.isfinite(warning) or not math.isfinite(critical):
            raise ValueError(f"thresholds.{name} values must be finite")
        if warning < 0 or critical <= warning:
            raise ValueError(f"thresholds.{name} requires 0 <= warning < critical")
        return cls(float(warning), float(critical))


@dataclass(frozen=True)
class MonitoringConfig:
    interval_seconds: int = 60
    freshness_seconds: int = 180
    retention_days: int = 30
    cooldown_seconds: int = 300
    max_workers: int = 8
    disk_paths: tuple[str, ...] = ("/",)
    services: tuple[str, ...] = ()
    thresholds: dict[str, Threshold] = field(default_factory=dict)
    database: str = "/var/lib/elsm/monitoring.sqlite3"
    proc_root: str = "/proc"

    @classmethod
    def from_dict(cls, data: Any) -> "MonitoringConfig":
        if not isinstance(data, dict):
            raise ValueError("monitoring configuration must be a JSON object")
        allowed = {"interval_seconds", "freshness_seconds", "retention_days", "cooldown_seconds", "max_workers",
                   "disk_paths", "services", "thresholds", "database", "proc_root"}
        extra = set(data) - allowed
        if extra:
            raise ValueError(f"unsupported configuration keys: {', '.join(sorted(extra))}")
        values = {"interval_seconds": (1, 3600, 60), "retention_days": (1, 3650, 30),
                  "cooldown_seconds": (0, 86400, 300), "max_workers": (1, 64, 8)}
        parsed: dict[str, Any] = {}
        for name, (minimum, maximum, default) in values.items():
            value = data.get(name, default)
            if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
                raise ValueError(f"{name} must be an integer from {minimum} to {maximum}")
            parsed[name] = value
        freshness = data.get("freshness_seconds", max(180, parsed["interval_seconds"] * 2))
        if (isinstance(freshness, bool) or not isinstance(freshness, int)
                or not parsed["interval_seconds"] <= freshness <= 86400):
            raise ValueError("freshness_seconds must be an integer at least interval_seconds and no greater than 86400")
        parsed["freshness_seconds"] = freshness
        disks = data.get("disk_paths", ["/"])
        services = data.get("services", [])
        if (not isinstance(disks, list) or not 1 <= len(disks) <= 16
                or any(not isinstance(p, str) or not p.startswith("/") or len(p) > 512 or "\x00" in p for p in disks)):
            raise ValueError("disk_paths must be a non-empty array of absolute paths")
        if (not isinstance(services, list) or len(services) > 128
                or any(not isinstance(s, str) or not SERVICE_NAME.fullmatch(s) for s in services)):
            raise ValueError("services must contain valid systemd unit names")
        raw_thresholds = data.get("thresholds", {})
        if not isinstance(raw_thresholds, dict):
            raise ValueError("thresholds must be an object")
        thresholds = {}
        for name, value in raw_thresholds.items():
            if not isinstance(name, str) or not METRIC_NAME.fullmatch(name):
                raise ValueError(f"invalid threshold metric name: {name}")
            if name not in SUPPORTED_METRICS:
                raise ValueError(f"unsupported threshold metric: {name}")
            thresholds[name] = Threshold.parse(name, value)
        db = data.get("database", "/var/lib/elsm/monitoring.sqlite3")
        proc_root = data.get("proc_root", "/proc")
        if (not isinstance(db, str) or not db or (db != ":memory:" and not Path(db).is_absolute())
                or ".." in Path(db).parts or not isinstance(proc_root, str) or not proc_root.startswith("/")):
            raise ValueError("database must be an absolute path without traversal (or :memory:) and proc_root absolute")
        parsed.update(database=db, proc_root=proc_root, disk_paths=tuple(disks),
                      services=tuple(services), thresholds=thresholds)
        return cls(**parsed)


def load_config(path: Path) -> MonitoringConfig:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot load monitoring config {path}: {exc}") from exc
    return MonitoringConfig.from_dict(data)

