# Monitoring operations and API

The monitoring subsystem runs as a Python modular monolith.
The collector reads Linux counters and configured service state.
SQLite stores samples, incidents, notification events and backup status.
The API serves a read-only dashboard and authenticated monitoring reads.
The agent ingestion route uses a separate token for each configured node.

## Local demonstration

Use the [disposable quick start](../README.md#getting-started) on Linux.
The examples write only to a temporary directory.
The first CPU and network samples establish counters for later rates.

## API routes

| Route | Access and behavior |
|---|---|
| `/` | Dashboard shell, with token entry for API reads |
| `/openapi.json` | Route summary |
| `/livez` | Process liveness |
| `/readyz` and `/healthz` | Readiness and collection health |
| `/api/hosts` | Authenticated paginated inventory |
| `/api/metrics/current` | Authenticated latest sample |
| `/api/metrics/history` | Authenticated history, requires `host_id` |
| `/api/alerts` and `/api/incidents` | Authenticated alert and incident state |
| `/api/services` and `/api/backups` | Authenticated service and backup records |
| `/api/monitoring/health` | Authenticated store health |
| `/metrics` | Authenticated Prometheus text exposition |
| `POST /api/agent/metrics` | Node-token authenticated ingestion |

Inventory reads do not change incident state.
The API's periodic availability worker reconciles stale nodes independently
of dashboard traffic. Accepted telemetry can resolve an offline incident.

## Credentials and remote access

Generate a temporary local read token with Python's `secrets` module.
For a managed installation, provision credentials through systemd credentials.
Node token mappings associate unique credentials with individual node IDs.
Agent clients use `ELSM_AGENT_TOKEN` for a one-shot push.
See [CLI source](../elsm/monitoring/cli.py) for credential loading and options.

Non-loopback API binds require a certificate and key.
Operators must review TLS trust, firewall access and credential permissions
before exposing a service beyond loopback. Do not paste tokens into logs.

## Configuration

[Example configuration](../config/monitoring.json) sets a 60-second collection
interval and a 180-second freshness window. It also defines retention,
thresholds, service selection and worker limits. The service list is empty
until an operator configures units to monitor.

The API bounds request sizes and concurrency. Requests can fail when limits
are reached. Missing telemetry is reported as unavailable or stale.
Use a new disposable database for local experiments.

## Notification delivery

The optional webhook worker reads `ELSM_WEBHOOK_URL` and
`ELSM_WEBHOOK_ALLOWED_HOSTS`. Supply the delivery credential through the
supported environment or systemd credential mechanism. Delivery rechecks
destination policy and DNS, pins the resolved IP, verifies TLS and refuses
redirects and environment proxies. Bounded retries and leases are persisted
in the SQLite outbox. See [webhook source](../elsm/monitoring/webhooks.py).

Local loopback tests cover firing, recovery, deduplication, timeout and restart
handling. An external receiver has not been accepted in the target environment.

## Managed deployment

Review [systemd units](../deploy/systemd/) and the
[RHEL acceptance guide](../ELSM_RHEL_Acceptance_Guide.md).
Installation changes host state and requires an authorized disposable target.
The [backup runbook](backup-restore-runbook.md) distinguishes monitoring
archives from the administration lab's filesystem backups.

## Optional observability stack

The [Compose configuration](../deploy/observability/compose.yml) runs
Prometheus, Node Exporter, Grafana and Alertmanager.
Prometheus scrapes configured exporter targets and itself.
Grafana queries Prometheus and Prometheus sends alerts to Alertmanager.
ELSM API scraping is not enabled by default. Configure authentication and
network access before adding a scrape target.

## Evidence

The [evidence index](../reports/FINAL_EVIDENCE_INDEX.md) links the latest
verified push and PR runs. The hosted integration uses three client processes
and one API on a single Ubuntu runner.
