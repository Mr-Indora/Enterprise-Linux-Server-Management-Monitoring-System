# Phase 3 security review

## Scope and method

Source review covered the API, monitoring engine, collector, SQLite store, alert lifecycle, dashboard, Compose stack, CI, RHEL acceptance script, and newly added systemd deployment files. Regression tests exercise stale host reporting, inventory overflow, readiness responses, slow HTTP clients, oversized samples, transaction rollback, and corrupt database preservation. Ubuntu CI is an isolated test environment. No formal penetration test, external dependency scan, container vulnerability scan, RHEL runtime review, or certification was performed.

## Confirmed defects corrected

| Finding | Root cause | Correction | Evidence |
|---|---|---|---|
| Stale hosts remained healthy in Prometheus | `elsm_up` was constant 1 for any historical row | Freshness window and last-seen/age gauges; invalid or future timestamps report down | `tests/unit/test_monitoring.py` |
| Large inventories were silently omitted | Export requested the first 200 hosts only | Store enforces 1,000 unique IDs; one bounded inventory snapshot; over-cap legacy stores fail explicitly | 205-host and overflow regression |
| Readiness was always HTTP 200 | Health body was read but status ignored | Separate `/livez`, `/readyz`, `/healthz`; readiness returns 503 unless recent successful collection exists | API regression |
| Slow clients could consume unbounded worker threads | Standard `ThreadingHTTPServer` used without a concurrency ceiling or request timeout | Fixed worker semaphore, bounded backlog, per-connection timeout, bodyless overload close, bounded paths/responses and non-daemon graceful close | Slow-client regression |
| Slow cycles could trigger immediate catch-up | Scheduler advanced a fixed deadline once per cycle | Skips elapsed slots and waits for the next future interval | Mock-clock regression |
| Store/alert failures could terminate the monitoring loop | Only collector exceptions were isolated | Iteration error logging and exponential retry bounded at 30 seconds | Injected storage failure test |
| Sample data and response sizes were unbounded | Store serialized any valid JSON size and API accepted 200 rows | 128 KiB sample cap, host/service/filesystem shape checks, 20-row pages, 4 MiB JSON and 8 MiB metrics response limits | Oversize and pagination tests |
| Dashboard labeled known hosts online | UI inferred availability from selected host, not observation age | API and dashboard display online/stale/offline states using recorded sample time | API/dashboard integration |

## Remaining risk and exceptions

- API bearer auth is one shared token. There is no per-user identity, per-project authorization, token rotation endpoint, or per-IP rate limiter. The packaged API binds only to loopback; external exposure requires a separately reviewed TLS/reverse-proxy configuration.
- The service units use a dedicated account, systemd credentials, filesystem restrictions and no added capabilities. These policies have not been evaluated under SELinux enforcing mode on RHEL and may need a local policy adjustment.
- Prometheus, Grafana, Alertmanager and Node Exporter use version tags rather than immutable digests. Container image scanning and SBOM generation have not been run.
- Node Exporter shares host PID visibility and mounts `/proc`, `/sys`, and `/` read-only to inspect host metrics. This is a deliberate privileged-view exception; host port 9100 is not published by Compose.
- SQLite is protected by filesystem ownership and transactional writes but has no online backup/restore integration, encryption-at-rest feature, integrity monitor, or tested disk-full recovery.
- Unauthenticated liveness/readiness expose only generic status. `/metrics` and data endpoints require bearer auth.
- No notification destination is configured, and no real external notification was sent.

No critical exploitable issue was confirmed in the inspected code. That statement is limited to this source review and the described regression tests; it is not a security certification or proof of absence.
