# ELSM owner learning guide

This guide follows the actual repository implementation. It does not imply that the system has been deployed to RHEL or used for production workloads.

## 1. Start, collect, serve and stop

The Python CLI in `elsm/monitoring/cli.py` loads `config/monitoring.json`, creates a `MetricsStore`, then creates `MonitoringEngine`. `collect` writes one sample and exits. `run` collects immediately, then waits until the next scheduled interval; if a collection overruns, it skips missed intervals. `serve` creates the read-only HTTP API. SIGTERM/SIGINT trigger a graceful shutdown. The systemd units split collector and API into separate processes sharing the protected SQLite file.

To explore without touching a host database, point the commands to a temporary path:

```sh
tmpdir="$(mktemp -d)"
python3 -m elsm.monitoring.cli collect --config config/monitoring.json --database "$tmpdir/demo.sqlite3"
```

On the current code line, use Python 3.10 or newer.

## 2. Module map

- `config.py`: validates JSON keys, numeric bounds, filesystem paths, systemd service names and metric thresholds. It does not execute config strings.
- `collectors.py`: reads Linux procfs, filesystem counters and process information; invokes `systemctl` with a fixed argv list and a timeout. Collector errors are data in a degraded sample.
- `engine.py`: orchestrates collect, persistence, alert evaluation, retention, timing and bounded retry after iteration-level failures.
- `store.py`: owns the SQLite schema, WAL, explicit read/write transactions, sample validation/size bounds, indexed reads, alert state and retention.
- `alerts.py`: maps threshold/service observations into warning/critical firing and recovery decisions.
- `api.py`: serves a bearer-authenticated read-only API, liveness/readiness, CSP dashboard and Prometheus text exposition with bounded workers and payload sizes.
- `dashboard/index.html`: sends authenticated fetches and builds DOM nodes with `textContent`, `createElement` and SVG APIs. Dynamic values are not inserted with `innerHTML`.
- `cli.py`: connects config, engine, store, API lifecycle and systemd credential loading.

## 3. Write a collector safely

Use a dedicated function for one source of evidence. Validate/parses fields into expected numeric or string types; keep a failed measurement `None` and append a bounded error rather than inventing a healthy value. Avoid shell strings: use an argv list, a strict timeout, `stdin=DEVNULL`, and bounded output. Do not execute telemetry, alert text, host labels or event payloads. Add a test with a valid fixture and a malformed/missing fixture before wiring the collector into the engine.

## 4. Follow the data path

1. The collector returns a timestamp, host ID, hostname/platform, metrics, services, errors and duration.
2. The store checks host ID, timezone-aware ISO timestamp, field shapes and a 128 KiB serialized size cap.
3. A SQLite transaction upserts inventory, writes JSON metrics, service observations and collector status together.
4. Alert evaluation derives numeric observations. Missing metrics are unknown and do not resolve a firing alert.
5. The API reads current or paginated rows. Prometheus uses one bounded latest-sample inventory snapshot and calculates age against UTC.
6. The browser selects a host, requests current/history/status, and renders text-safe DOM. It holds the API token in page memory only.

## 5. Alert lifecycle

Thresholds are validated as finite numbers where `0 <= warning < critical`. The evaluator emits warning or critical states from current measurements. Store records incidents and notification-event rows and resolves them when a later valid reading recovers. A missing reading does not mean recovery. These rows are not actual webhook delivery: no external notification sender, retry status, receiver or recovery message delivery has been completed.

## 6. Multi-host and Prometheus boundary

Prometheus file discovery can scrape separately configured Node Exporter endpoints. The Python service does not yet poll/register remote ELSM nodes. Its SQLite host inventory cap (1,000) is a storage/export safety bound, not evidence of 1,000-node capacity. A future agent protocol must authenticate node identity, scope each update, bound concurrency and timeout, and reject duplicate or unauthorized identities without remote shell execution.

## 7. Data protection and service boundaries

The sample cap and schema checks bound local storage. SQLite uses parameterized statements and rollback on transaction failure. Corrupt DB startup fails rather than replacing data. The systemd credential directory supplies the API token without writing it to command arguments. The installed API binds to loopback; public exposure is not configured. Compose binds dashboards to loopback and mounts Node Exporter host paths read-only. Images are version-tagged, not digest-pinned or vulnerability-scanned.

## 8. Diagnose failures

- `GET /livez` answers whether the API process is serving.
- `GET /readyz` and `/healthz` return 503 unless the newest collection is fresh and successful.
- If ready state degrades, inspect `journalctl -u elsm-monitor.service`, `systemctl status`, SQLite ownership/space, and `/api/monitoring/health` with a token.
- If host state says stale, compare the timestamp and `elsm_metrics_age_seconds`; check collector cadence and process status.
- For a firing incident, inspect the alert row, matching incident ID and state transition in SQLite. Do not interpret notification events as delivered messages.
- For an API overload, check request response times and active connections. Worker count is capped; rejected overload clients are closed.
- For DB errors, preserve the DB and WAL files, stop both services before any offline copy, and do not delete a corrupt DB as an automatic repair.

## 9. Reproduce the performance measurements

On Linux with Python 3.10+: run `python -m benchmarks.monitoring_benchmark --output /tmp/elsm-benchmark --requests 25 --rounds-per-host 5`. It warms collectors, measures 30 live local collections, creates SQLite fixture inventories of 1/5/10/25/50/100 synthetic host rows, runs history queries and concurrent `/metrics` calls, and writes raw CSV, JSON summary, SVG chart and Markdown report. The benchmark excludes independent machines, long soaks, remote polling, notification delivery and backup/restore. Compare only similar OS, runner type, Python and CI conditions.

## 10. Extend independently

For a new metric: define its unit and missing-data meaning; implement a bounded collector; add fixtures and malformed-input tests; add a validated store/query path; expose it in API/Prometheus; render it with safe text APIs; then add an integration assertion and update documentation. For a deployment change: update the systemd unit/installer, run shell syntax and unit validation, then execute the acceptance script only on a disposable supported EL host. Do not change active firewalls, SELinux, storage layout or SSH settings through a monitoring event.
