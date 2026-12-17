"""Bounded, non-destructive monitoring core benchmark for Linux CI and owner runs."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import http.client
import json
from pathlib import Path
import resource
import statistics
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from elsm.monitoring.api import create_server
from elsm.monitoring.collectors import SystemCollector
from elsm.monitoring.store import MetricsStore


def percentile(values: list[float], percent: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, int((len(ordered) * percent + 0.999999) // 1) - 1))]


def sample(host_id: str, timestamp: str, sequence: int) -> dict:
    return {"timestamp": timestamp, "host_id": host_id, "hostname": host_id, "platform": "Linux benchmark",
            "metrics": {"cpu_percent": float(sequence % 100), "memory_percent": 40.0,
                        "uptime_seconds": 1000 + sequence, "disks": {"root": {"percent": 35.0}}},
            "services": {"sshd.service": "active"}, "collector_errors": [], "duration_ms": 1.0}


def timed_api_request(port: int, token: str, path: str) -> tuple[float, bool]:
    started = time.perf_counter()
    try:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        connection.request("GET", path, headers={"Authorization": f"Bearer {token}"})
        response = connection.getresponse()
        response.read()
        ok = response.status == 200
        connection.close()
        return (time.perf_counter() - started) * 1000, ok
    except (OSError, TimeoutError):
        return (time.perf_counter() - started) * 1000, False


def write_chart(path: Path, workloads: list[dict[str, object]]) -> None:
    width, height, left, right, top, bottom = 760, 360, 76, 24, 48, 64
    plot_width, plot_height = width-left-right, height-top-bottom
    values = [float(item["api_p95_ms"]) for item in workloads]
    maximum = max(values + [1.0])
    points = []
    for index, item in enumerate(workloads):
        x = left + plot_width * index / max(1, len(workloads)-1)
        y = top + plot_height * (1 - float(item["api_p95_ms"])/maximum)
        points.append((x, y))
    polyline = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    grid = []
    for tick in range(5):
        y = top + plot_height*tick/4
        label = maximum*(1-tick/4)
        grid.append(f'<line x1="{left}" y1="{y:.1f}" x2="{width-right}" y2="{y:.1f}" stroke="#dbe4ee"/>')
        grid.append(f'<text x="{left-10}" y="{y+4:.1f}" text-anchor="end" fill="#52657a" font-size="12">{label:.1f}</text>')
    circles = []
    for (x, y), item in zip(points, workloads):
        circles.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="#1769aa"/><text x="{x:.1f}" y="{height-bottom+24}" text-anchor="middle" fill="#52657a" font-size="12">{item["synthetic_hosts"]}</text>')
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
<rect width="100%" height="100%" fill="#fff"/><text x="{left}" y="26" fill="#182333" font-size="18" font-family="sans-serif" font-weight="700">ELSM API p95 latency under synthetic inventory load</text>
{''.join(grid)}<polyline points="{polyline}" fill="none" stroke="#1769aa" stroke-width="3"/>{''.join(circles)}
<text x="{left+plot_width/2}" y="{height-12}" text-anchor="middle" fill="#52657a" font-size="13">Synthetic inventory rows (not independent hosts)</text>
<text transform="translate(20 {top+plot_height/2}) rotate(-90)" text-anchor="middle" fill="#52657a" font-size="13">p95 request latency (ms)</text></svg>\n'''
    path.write_text(svg, encoding="utf-8")


def run(output: Path, requests: int, rounds_per_host: int) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    raw: list[dict[str, object]] = []
    summary: dict[str, object] = {"runtime": {"platform": __import__("platform").platform(),
             "python": __import__("platform").python_version(), "requests_per_workload": requests,
             "samples_per_host": rounds_per_host}, "workloads": [], "limitations": [
             "Synthetic host rows are database/API workload fixtures, not independent Linux machines.",
             "Notification delivery, backup/restore, fleet network polling, and long-duration soak were not measured."]}

    collector = SystemCollector("/proc", ("/",), ())
    for _ in range(3):
        collector.collect()
    collector_latencies = []
    cpu_before = resource.getrusage(resource.RUSAGE_SELF).ru_utime + resource.getrusage(resource.RUSAGE_SELF).ru_stime
    wall_before = time.perf_counter()
    for index in range(30):
        started = time.perf_counter()
        result = collector.collect()
        value = (time.perf_counter() - started) * 1000
        collector_latencies.append(value)
        raw.append({"metric": "collector_latency_ms", "workload": "live_local_linux", "iteration": index, "value": value})
        if result.get("collector_errors"):
            raise RuntimeError(f"live collector reported {len(result['collector_errors'])} errors")
    wall_elapsed = time.perf_counter() - wall_before
    cpu_after = resource.getrusage(resource.RUSAGE_SELF).ru_utime + resource.getrusage(resource.RUSAGE_SELF).ru_stime
    summary["collector"] = {"iterations": len(collector_latencies), "median_ms": statistics.median(collector_latencies),
                            "p95_ms": percentile(collector_latencies, .95), "min_ms": min(collector_latencies),
                            "max_ms": max(collector_latencies), "process_cpu_percent": 100 * (cpu_after-cpu_before) / wall_elapsed,
                            "max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}

    token = "b" * 32
    for host_count in (1, 5, 10, 25, 50, 100):
        with tempfile.TemporaryDirectory(prefix="elsm-monitor-bench-") as directory:
            db_path = Path(directory) / "bench.sqlite3"
            store = MetricsStore(str(db_path))
            insert_latencies = []
            for sequence in range(rounds_per_host):
                timestamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec="microseconds")
                for host_number in range(host_count):
                    host_id = f"synthetic-{host_number:03d}"
                    started = time.perf_counter()
                    store.record_sample(sample(host_id, timestamp, sequence))
                    elapsed = (time.perf_counter() - started) * 1000
                    insert_latencies.append(elapsed)
                    raw.append({"metric": "sqlite_insert_ms", "workload": host_count,
                                "iteration": len(insert_latencies)-1, "value": elapsed})
            query_latencies = []
            first_host = "synthetic-000"
            for iteration in range(requests):
                started = time.perf_counter()
                store.history(first_host, 20)
                elapsed = (time.perf_counter() - started) * 1000
                query_latencies.append(elapsed)
                raw.append({"metric": "sqlite_history_query_ms", "workload": host_count,
                            "iteration": iteration, "value": elapsed})

            server = create_server("127.0.0.1", 0, store, token, max_workers=16, request_timeout=5)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            api_path = "/metrics"
            try:
                warmup = timed_api_request(port, token, api_path)
                if not warmup[1]:
                    raise RuntimeError("API benchmark warm-up request failed")
                api_wall_start = time.perf_counter()
                with ThreadPoolExecutor(max_workers=min(8, requests)) as pool:
                    api_results = list(pool.map(lambda _n: timed_api_request(port, token, api_path), range(requests)))
                api_wall_seconds = time.perf_counter() - api_wall_start
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)
            api_latencies = [elapsed for elapsed, ok in api_results if ok]
            failures = len(api_results) - len(api_latencies)
            db_size = sum(path.stat().st_size for path in Path(directory).glob("bench.sqlite3*"))
            retention_started = time.perf_counter()
            store.purge_before("2100-01-01T00:00:00+00:00")
            retention_ms = (time.perf_counter() - retention_started) * 1000
            if failures:
                raise RuntimeError(f"API benchmark returned {failures}/{requests} failed requests at {host_count} hosts")
            item = {"synthetic_hosts": host_count, "inserted_samples": host_count*rounds_per_host,
                    "insert_median_ms": statistics.median(insert_latencies),
                    "insert_samples_per_second": 1000*len(insert_latencies)/sum(insert_latencies),
                    "history_query_p50_ms": percentile(query_latencies, .50),
                    "history_query_p95_ms": percentile(query_latencies, .95),
                    "api_requests": requests, "api_errors": failures,
                    "api_error_rate_percent": 100*failures/requests,
                    "api_throughput_requests_per_second": requests/api_wall_seconds,
                    "api_p50_ms": percentile(api_latencies, .50) if api_latencies else None,
                    "api_p95_ms": percentile(api_latencies, .95) if api_latencies else None,
                    "api_p99_ms": percentile(api_latencies, .99) if api_latencies else None,
                    "database_bytes": db_size,
                    "database_bytes_per_sample": db_size/(host_count*rounds_per_host),
                    "retention_cleanup_ms": retention_ms}
            summary["workloads"].append(item)
            for metric, value in (("api_latency_ms", api_latencies), ("insert_latency_ms", insert_latencies),
                                  ("history_query_latency_ms", query_latencies)):
                for iteration, measurement in enumerate(value):
                    raw.append({"metric": metric, "workload": host_count, "iteration": iteration, "value": measurement})

    with (output / "phase3_monitoring_raw.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=("metric", "workload", "iteration", "value"))
        writer.writeheader()
        writer.writerows(raw)
    (output / "phase3_monitoring_summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    write_chart(output / "phase3_monitoring_api_latency.svg", summary["workloads"])
    collector_summary = summary["collector"]
    lines = ["# Monitoring benchmark report", "", "This is a bounded Ubuntu CI benchmark. Synthetic inventory sizes are stored host rows, not independent Linux machines.", "",
             f"Runtime: {summary['runtime']['platform']}; Python {summary['runtime']['python']}; {requests} API requests per synthetic workload; {rounds_per_host} inserted samples per synthetic host.", "",
             "## Live local collector", "", f"- Iterations: {collector_summary['iterations']}", f"- Median latency: {collector_summary['median_ms']:.3f} ms",
             f"- p95 latency: {collector_summary['p95_ms']:.3f} ms", f"- Process CPU during collector sampling: {collector_summary['process_cpu_percent']:.2f}%",
             f"- Maximum resident set size: {collector_summary['max_rss_kib']} KiB", "", "## Synthetic SQLite/API workloads", "",
             "| Stored host rows | API p50 ms | API p95 ms | API p99 ms | Throughput req/s | Error rate | DB bytes/sample | Retention ms |",
             "|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for item in summary["workloads"]:
        lines.append(f"| {item['synthetic_hosts']} | {item['api_p50_ms']:.3f} | {item['api_p95_ms']:.3f} | {item['api_p99_ms']:.3f} | {item['api_throughput_requests_per_second']:.2f} | {item['api_error_rate_percent']:.2f}% | {item['database_bytes_per_sample']:.1f} | {item['retention_cleanup_ms']:.3f} |")
    lines += ["", "## Limits", "", "These values describe one hosted Ubuntu runner and short requests. They are not fleet-capacity, long-soak, notification, backup/restore, or production SLO evidence. No before/after monitoring baseline exists, so this report presents workload scaling only and makes no optimization claim.", "",
              "Raw per-iteration measurements are in `phase3_monitoring_raw.csv`; machine-readable summary is in `phase3_monitoring_summary.json`; chart is in `phase3_monitoring_api_latency.svg`."]
    (output / "phase3_benchmark_report.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--requests", type=int, default=50)
    parser.add_argument("--rounds-per-host", type=int, default=10)
    args = parser.parse_args()
    if not 1 <= args.requests <= 500 or not 1 <= args.rounds_per_host <= 100:
        parser.error("requests must be 1..500 and rounds-per-host must be 1..100")
    result = run(args.output, args.requests, args.rounds_per_host)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

