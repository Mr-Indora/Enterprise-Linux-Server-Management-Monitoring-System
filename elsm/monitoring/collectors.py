"""Read-only Linux metric collectors with isolated failure handling."""

from __future__ import annotations

import datetime as dt
import os
import platform
import shutil
import subprocess  # nosec B404: only the fixed systemctl argv below is executed.
import time
from pathlib import Path
from typing import Any


def _read_cpu(proc_root: Path) -> tuple[int, ...]:
    fields = (proc_root / "stat").read_text(encoding="ascii").splitlines()[0].split()[1:]
    return tuple(int(value) for value in fields)


def _cpu_percent(previous: tuple[int, ...] | None, current: tuple[int, ...]) -> float | None:
    if previous is None:
        return None
    before_total, after_total = sum(previous), sum(current)
    before_idle = previous[3] + (previous[4] if len(previous) > 4 else 0)
    after_idle = current[3] + (current[4] if len(current) > 4 else 0)
    total_delta = after_total - before_total
    return round(100 * (total_delta - (after_idle - before_idle)) / total_delta, 2) if total_delta > 0 else 0.0


def _memory(proc_root: Path) -> tuple[float, int, int]:
    values = {}
    for line in (proc_root / "meminfo").read_text(encoding="ascii").splitlines():
        key, raw = line.split(":", 1)
        values[key] = int(raw.strip().split()[0]) * 1024
    total, available = values["MemTotal"], values.get("MemAvailable", values.get("MemFree", 0))
    used = max(0, total - available)
    return round(100 * used / total, 2) if total else 0.0, used, total


def _network(proc_root: Path) -> tuple[int, int]:
    rx_total = tx_total = 0
    for line in (proc_root / "net" / "dev").read_text(encoding="ascii").splitlines()[2:]:
        interface, raw = line.split(":", 1)
        if interface.strip() == "lo":
            continue
        counters = raw.split()
        rx_total += int(counters[0])
        tx_total += int(counters[8])
    return rx_total, tx_total


def _processes(proc_root: Path, limit: int = 5) -> tuple[int, list[dict[str, Any]]]:
    found = []
    count = 0
    for entry in os.scandir(proc_root):
        if not entry.name.isdigit():
            continue
        count += 1
        try:
            status = Path(entry.path, "status").read_text(encoding="ascii", errors="replace")
            name = next((line[6:] for line in status.splitlines() if line.startswith("Name:\t")), "unknown")
            rss_kib = int(next((line.split()[1] for line in status.splitlines() if line.startswith("VmRSS:")), "0"))
            found.append({"pid": int(entry.name), "name": name[:128], "rss_bytes": rss_kib * 1024})
        except (OSError, ValueError, StopIteration):
            continue
    return count, sorted(found, key=lambda item: item["rss_bytes"], reverse=True)[:limit]


class SystemCollector:
    def __init__(self, proc_root: str = "/proc", disk_paths: tuple[str, ...] = ("/",), services: tuple[str, ...] = ()):
        self.proc_root = Path(proc_root)
        self.disk_paths = disk_paths
        self.services = services
        self._cpu: tuple[int, ...] | None = None
        self._network: tuple[int, int] | None = None
        self._network_time: float | None = None

    def collect(self) -> dict[str, Any]:
        started = time.monotonic()
        errors: list[dict[str, str]] = []
        metrics: dict[str, Any] = {}
        services: dict[str, str] = {}
        try:
            current = _read_cpu(self.proc_root)
            metrics["cpu_percent"] = _cpu_percent(self._cpu, current)
            self._cpu = current
        except (OSError, ValueError, IndexError) as exc:
            metrics["cpu_percent"] = None
            errors.append({"collector": "cpu", "message": str(exc)[:256]})
        try:
            percent, used, total = _memory(self.proc_root)
            metrics.update(memory_percent=percent, memory_used_bytes=used, memory_total_bytes=total)
        except (OSError, ValueError, KeyError, IndexError) as exc:
            metrics["memory_percent"] = None
            errors.append({"collector": "memory", "message": str(exc)[:256]})
        disk = {}
        inodes = {}
        for path in self.disk_paths:
            label = path.strip("/").replace("/", "_") or "root"
            try:
                usage = shutil.disk_usage(path)
                disk[label] = {"used_bytes": usage.used, "total_bytes": usage.total,
                               "percent": round(100 * usage.used / usage.total, 2) if usage.total else 0.0}
                stat = os.statvfs(path)
                total_i = stat.f_files
                used_i = max(0, total_i - stat.f_ffree)
                inodes[label] = {"used": used_i, "total": total_i,
                                 "percent": round(100 * used_i / total_i, 2) if total_i else 0.0}
            except OSError as exc:
                errors.append({"collector": f"disk:{path}", "message": str(exc)[:256]})
        metrics["disks"] = disk
        metrics["inodes"] = inodes
        try:
            loads = tuple(float(item) for item in (self.proc_root / "loadavg").read_text(encoding="ascii").split()[:3])
            metrics.update(load_1m=loads[0], load_5m=loads[1], load_15m=loads[2])
        except (OSError, ValueError, IndexError) as exc:
            metrics["load_1m"] = None
            errors.append({"collector": "load", "message": str(exc)[:256]})
        try:
            uptime = float((self.proc_root / "uptime").read_text(encoding="ascii").split()[0])
            metrics["uptime_seconds"] = uptime
        except (OSError, ValueError, IndexError) as exc:
            metrics["uptime_seconds"] = None
            errors.append({"collector": "uptime", "message": str(exc)[:256]})
        try:
            network = _network(self.proc_root)
            now = time.monotonic()
            if self._network is None or self._network_time is None:
                metrics["network_rx_bytes_per_second"] = None
                metrics["network_tx_bytes_per_second"] = None
            else:
                elapsed = max(now - self._network_time, 1e-6)
                metrics["network_rx_bytes_per_second"] = round(max(0, network[0] - self._network[0]) / elapsed, 2)
                metrics["network_tx_bytes_per_second"] = round(max(0, network[1] - self._network[1]) / elapsed, 2)
            self._network, self._network_time = network, now
        except (OSError, ValueError, IndexError) as exc:
            metrics["network_rx_bytes_per_second"] = None
            errors.append({"collector": "network", "message": str(exc)[:256]})
        try:
            count, top = _processes(self.proc_root)
            metrics["process_count"] = count
            metrics["top_processes_by_rss"] = top
        except OSError as exc:
            metrics["process_count"] = None
            errors.append({"collector": "processes", "message": str(exc)[:256]})
        for service in self.services:
            try:
                # nosec B603,B607: binary and arguments are fixed; service is config-validated.
                result = subprocess.run(["systemctl", "is-active", "--quiet", service],
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, check=False, timeout=3)
                services[service] = "active" if result.returncode == 0 else "inactive"
            except (OSError, subprocess.TimeoutExpired) as exc:
                services[service] = "unknown"
                errors.append({"collector": f"service:{service}", "message": str(exc)[:256]})
        return {"timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds"),
                "host_id": platform.node().lower() or "unknown", "hostname": platform.node() or "unknown",
                "platform": platform.platform(), "metrics": metrics, "services": services,
                "collector_errors": errors, "duration_ms": round((time.monotonic() - started) * 1000, 2)}

