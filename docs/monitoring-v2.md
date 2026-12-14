# ELSM monitoring v2

The monitoring package uses Python's standard library. It reads Linux procfs and filesystem statistics, queries configured systemd units with fixed argument arrays, stores samples in versioned SQLite, and exposes a read-only bearer-authenticated API. The first CPU and network readings establish counters; rates become available on a later collection.

## Run the local collector and API

From the repository root on a Linux host with Python 3.9 or newer:

```sh
python3 -m elsm.monitoring.cli collect --config config/monitoring.json --database /var/lib/elsm/monitoring.sqlite3
python3 -m elsm.monitoring.cli run --config config/monitoring.json --database /var/lib/elsm/monitoring.sqlite3
```

Run the API in a second process. Loopback is the default. Generate a unique token and keep it out of source control:

```sh
export ELSM_API_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
python3 -m elsm.monitoring.cli serve --config config/monitoring.json --database /var/lib/elsm/monitoring.sqlite3 --host 127.0.0.1 --port 8765
```

Open `http://127.0.0.1:8765/`, enter the token, and connect. The API has no shell-execution endpoints. A non-loopback bind requires a TLS certificate and key; place a firewall in front of the service and use a unique token. `GET /openapi.json` documents the API, `/metrics` returns Prometheus exposition, `/livez` reports process liveness, and `/readyz` plus `/healthz` return readiness status (HTTP 503 if collection is unavailable, degraded, or older than its configured freshness window).

The API uses at most 32 request workers by default, a 5-second connection/request timeout, a 64-connection listen backlog, 8 KiB request targets, 4 MiB JSON responses, and 8 MiB Prometheus responses. Page sizes are capped at 20. These defaults are bounded for a small single-process service; they are not a load-tested production capacity claim. Metrics expose `elsm_up`, `elsm_last_seen_timestamp_seconds`, and `elsm_metrics_age_seconds`. `freshness_seconds` is configurable, defaults to at least two collection intervals or 180 seconds, and cannot be set below the interval. The SQLite inventory accepts at most 1,000 unique host IDs; a larger legacy database causes a scrape error rather than a silently truncated exposition. Stored samples are limited to 128 KiB and validate host identity, timestamp, service state, and filesystem metric shapes before persistence.

## systemd installation on Enterprise Linux

On a disposable EL9 host with Python 3.9+ and `venv` support, run `sudo bash deploy/systemd/install.sh` from the checkout. The installer prefers the RHEL system `python3` interpreter when supported, creates `/opt/elsm/venv`, and uses that same interpreter for both systemd services. Override discovery explicitly with `ELSM_PYTHON=/path/to/python3.11` when needed. It creates the dedicated `elsm` account, root-owned application files, `/etc/elsm` configuration and credential, `/var/lib/elsm` data, then enables the hardened collector and loopback-only API units. The API token is provisioned as a systemd credential and is not printed. The installer validates configuration and restores the previous application tree if activation fails. Use `sudo bash deploy/systemd/uninstall.sh` to remove services and code while retaining configuration and database; use `--purge-data` only on disposable data when deletion is intended. Upgrades rerun the installer, which preserves configuration and data and keeps an application rollback copy under `/opt`.

The EL9 acceptance script is intentionally gated and refuses to run if `/opt/elsm`, `/etc/elsm`, or `/var/lib/elsm` already exists. Run `sudo bash tests/manual/rhel9-monitoring-acceptance.sh pre-reboot` only on a disposable RHEL 9 VM. This installs and starts the service, verifies permissions/API/SQLite, captures the active PID immediately before SIGKILL, waits for a different PID and fresh persisted sample, and writes a checkpoint. It never reboots or uninstalls automatically. After an operator-approved manual reboot, run `post-reboot` to compare boot IDs and validate service/database persistence; save `/var/tmp/elsm-rhel9-acceptance-report.json`. Run `cleanup` only after reviewing the evidence; append `--purge-data` only for disposable data. The script records SELinux mode, filesystem/LVM and existing firewalld/httpd/NFS state without changing those services. TLS remote deployment remains NOT RUN. Rocky/Alma results do not establish RHEL verification; Ubuntu CI is not a substitute for EL9 acceptance.

## Authenticated agent ingestion

The central API accepts samples at `POST /api/agent/metrics`. One ELSM database is one authorized project boundary; use a separate service instance and database per project. An operator enrolls each stable node ID by adding a unique random token of at least 32 characters to `/etc/elsm/agent-tokens` (a JSON object mapping node IDs to tokens), then restarts `elsm-api.service`; the file is root-owned mode `0600` and passed to the service as a systemd credential. Remove an entry and restart to revoke it; replace its token and restart to rotate it. The API accepts at most 1,000 enrolled nodes, 128 KiB per sample, validates timestamps and rejects replays, binds each token to one node ID, and evaluates configured alerts after persistence. It never executes event data. Keep the central listener loopback-only behind a TLS reverse proxy, or run an explicitly configured TLS listener with `--tls-cert` and `--tls-key`; plaintext remote binds are rejected.

On each enrolled Linux node, provide its token through a protected environment or systemd credential and send one collected sample:

```sh
export ELSM_AGENT_TOKEN="$(cat /etc/elsm/agent-token)"
python3 -m elsm.monitoring.cli agent-push \
  --config /etc/elsm/monitoring.json \
  --node-id "$(hostname -s | tr '[:upper:]' '[:lower:]')" \
  --endpoint https://monitor.example.invalid/api/agent/metrics
unset ELSM_AGENT_TOKEN
```

The agent uses the platform TLS trust store, a five-second connection timeout, sends one bounded sample, and prints only the acknowledgement. A packaged long-running agent unit, automatic enrollment, token rotation service, offline incident state machine, and multi-VM acceptance result are not implemented. The three-node API test uses synthetic local sample payloads against one local server process; it is not evidence from independent physical hosts.

## SQLite backup and restore

Create a consistent online SQLite backup using the SQLite backup API, ZIP CRC validation, SHA-256 metadata, and atomic no-overwrite publication:

```sh
python3 -m elsm.monitoring.cli backup \
  --database /var/lib/elsm/monitoring.sqlite3 \
  --destination /var/backups/elsm/monitoring-$(date -u +%Y%m%dT%H%M%SZ).zip
```

Restore only to a new, empty destination; the command verifies archive members, checksum, schema and `PRAGMA integrity_check` before publishing:

```sh
python3 -m elsm.monitoring.cli restore \
  --archive /var/backups/elsm/monitoring-20260101T000000Z.zip \
  --destination /var/tmp/elsm-restore/monitoring.sqlite3
```

The archive limit is 2 GiB. These commands do not schedule backups, rotate retention, copy off-host, or establish a measured RPO/RTO. `record-backup` records the outcome of an existing backup process; it does not perform or restore backups:

```sh
python3 -m elsm.monitoring.cli record-backup --database /var/lib/elsm/monitoring.sqlite3 --host-id "$(hostname -s | tr '[:upper:]' '[:lower:]')" --state success --detail "verified by backup job"
```

Set thresholds, collection interval, retention, disk paths, and systemd units in `config/monitoring.json`. Alert events and incident resolution are stored in SQLite. Current event rows are not a durable delivery queue; email, Slack, webhook delivery, retries and recovery notifications remain unimplemented.

## Prometheus, Grafana, Node Exporter

The optional Docker Compose stack runs version-tagged Prometheus, Grafana, Alertmanager, and Node Exporter images. Services drop all Linux capabilities, set `no-new-privileges`, and use read-only container root filesystems with explicit data volumes and bounded temporary filesystems. Host-facing Prometheus, Grafana, and Alertmanager ports bind to loopback. Node Exporter has host PID visibility and read-only `/proc`, `/sys`, and root filesystem mounts; it is not published to the host. Tags are version-pinned but not digest-pinned, and this environment has not run a vulnerability scanner against the images. On a disposable Linux or managed Docker host:

```sh
cd deploy/observability
cp .env.example .env
# Edit .env and set a unique long Grafana password.
docker compose -f compose.yml config
docker compose -f compose.yml up -d
```

Prometheus, Grafana, and Alertmanager bind to loopback ports 9090, 3000, and 9093. Node Exporter is only exposed on the Compose network. Its read-only host mounts are required for host metrics. Add authorized nodes as additional JSON target files under `prometheus/targets/`; each node must run a Node Exporter reachable from the Compose network. Restrict port 9100 at the host firewall to approved collectors.

Grafana provisions the Prometheus source and the **ELSM Node Health** dashboard automatically. Prometheus includes host-down, high-memory, and high-filesystem-use rules. Alertmanager groups alerts, but the supplied configuration has no outbound receiver; add an operator-approved notification integration before relying on delivery.

## Verification boundaries

The GitHub Actions Ubuntu job runs unit and HTTP integration tests, collects real Linux metrics into temporary SQLite, starts the authenticated API and captures its dashboard in headless Chromium, starts the Docker Compose stack, queries live Node Exporter metrics through Prometheus, checks the Grafana dashboard and Alertmanager readiness, and reports Python coverage. The dashboard screenshot and benchmark JSON are uploaded as run artifacts. The Python API supports per-node authenticated sample ingestion, and a separate CI smoke test launches three independent local agent client processes against one central API; all agents share one hosted Linux machine, so this is isolated process-level evidence rather than multi-host verification. A separate multi-VM deployment, persistent agent service, and RHEL 9 acceptance still require real host environments.

The current RHEL workflow has separate `pre-reboot`, `post-reboot`, and `cleanup` modes. Run it only after reviewing the disposable-VM requirement above. Exit 77 means the host is not RHEL 9 or a precondition blocks safe execution. This workflow has not been run on RHEL in this work.
