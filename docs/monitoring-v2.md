# ELSM monitoring v2

The monitoring package uses Python's standard library. It reads Linux procfs and filesystem statistics, queries configured systemd units with fixed argument arrays, stores samples in versioned SQLite, and exposes a read-only bearer-authenticated API. The first CPU and network readings establish counters; rates become available on a later collection.

## Run the local collector and API

From the repository root on a Linux host with Python 3.10 or newer:

```sh
python3 -m elsm.monitoring.cli collect --config config/monitoring.json --database /var/lib/elsm/monitoring.sqlite3
python3 -m elsm.monitoring.cli run --config config/monitoring.json --database /var/lib/elsm/monitoring.sqlite3
```

Run the API in a second process. Loopback is the default. Generate a unique token and keep it out of source control:

```sh
export ELSM_API_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
python3 -m elsm.monitoring.cli serve --database /var/lib/elsm/monitoring.sqlite3 --host 127.0.0.1 --port 8765
```

Open `http://127.0.0.1:8765/`, enter the token, and connect. The API has no write or shell-execution endpoints. A non-loopback bind requires a TLS certificate and key; place a firewall in front of the service and use a unique token. `GET /openapi.json` documents the API, `/metrics` returns Prometheus exposition, `/livez` reports process liveness, and `/readyz` plus `/healthz` return readiness status (HTTP 503 if collection is unavailable, degraded, or older than three minutes).

The API uses at most 32 request workers by default, a 5-second connection/request timeout, a 64-connection listen backlog, 8 KiB request targets, 4 MiB JSON responses, and 8 MiB Prometheus responses. Page sizes are capped at 20. These defaults are bounded for a small single-process service; they are not a load-tested production capacity claim. Metrics expose `elsm_up`, `elsm_last_seen_timestamp_seconds`, and `elsm_metrics_age_seconds`. Samples are considered fresh for 180 seconds. The SQLite inventory accepts at most 1,000 unique host IDs; a larger legacy database causes a scrape error rather than a silently truncated exposition. Stored samples are limited to 128 KiB and validate host identity, timestamp, service state, and filesystem metric shapes before persistence.

## systemd installation on Enterprise Linux

On a disposable EL9 host with Python 3.10+ installed, run `sudo bash deploy/systemd/install.sh` from the checkout. The installer creates the dedicated `elsm` account, root-owned application files, `/etc/elsm` configuration and credential, `/var/lib/elsm` data, then enables the hardened collector and loopback-only API units. The API token is provisioned as a systemd credential and is not printed. The installer validates configuration and restores the previous application tree if activation fails. Use `sudo bash deploy/systemd/uninstall.sh` to remove services and code while retaining configuration and database; use `--purge-data` only on disposable data when deletion is intended. Upgrades rerun the installer, which preserves configuration and data and keeps an application rollback copy under `/opt`.

The EL9 acceptance script is intentionally gated and refuses to run if `/opt/elsm`, `/etc/elsm`, or `/var/lib/elsm` already exists. It requires a disposable RHEL 9 machine and root access; it installs and starts systemd units, checks service-account and file permissions, validates authenticated loopback API readiness, verifies SQLite persistence through restart, and tests systemd recovery after a controlled service kill. It records SELinux mode, filesystem/LVM and existing firewalld/httpd/NFS state without changing those services. Reboot persistence and remote TLS deployment remain explicit NOT RUN items. The same test can be run on Rocky/Alma separately, but that result does not establish RHEL certification. Ubuntu CI is not a substitute for EL9 acceptance.

`record-backup` records the outcome of an existing backup process; it does not perform or restore backups:

```sh
python3 -m elsm.monitoring.cli record-backup --database /var/lib/elsm/monitoring.sqlite3 --host-id "$(hostname -s | tr '[:upper:]' '[:lower:]')" --state success --detail "verified by backup job"
```

Set thresholds, collection interval, retention, disk paths, and systemd units in `config/monitoring.json`. Alert events and incident resolution are stored in SQLite; this release records notification events but does not send email or paging notifications.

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

The GitHub Actions Ubuntu job runs the unit and HTTP integration tests, collects real Linux metrics into temporary SQLite, starts the authenticated API and captures its dashboard in headless Chromium, starts the Docker Compose stack, queries live Node Exporter metrics through Prometheus, checks the Grafana dashboard and Alertmanager readiness, and reports Python coverage. The dashboard screenshot and benchmark JSON are uploaded as run artifacts. Remote node targets and RHEL 9 acceptance still require a separate host deployment. The file-based Prometheus targets demonstrate bounded configuration-driven multi-node scraping; the Python collector/API do not yet implement remote-agent orchestration or fleet-wide offline state.

Run `bash tests/manual/rhel9-monitoring-acceptance.sh` from a project checkout on the disposable RHEL 9 target. It gates itself on `/etc/redhat-release`, writes its database and JSON sample only in a temporary directory, then exercises the Python suite and live collector. Exit 77 means the host is not RHEL 9 and the acceptance was blocked; the script has not been run on RHEL in this work.

