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
python3 -m elsm.monitoring.cli serve --database /var/lib/elsm/monitoring.sqlite3 --host 127.0.0.1 --port 8765
```

Open `http://127.0.0.1:8765/`, enter the token, and connect. The API has no write or shell-execution endpoints. A non-loopback bind requires a TLS certificate and key; place a firewall in front of the service and use a unique token. `GET /openapi.json` documents the API, `/metrics` returns Prometheus exposition, and `/healthz` returns only a minimal unauthenticated liveness state.

`record-backup` records the outcome of an existing backup process; it does not perform or restore backups:

```sh
python3 -m elsm.monitoring.cli record-backup --database /var/lib/elsm/monitoring.sqlite3 --host-id "$(hostname -s | tr '[:upper:]' '[:lower:]')" --state success --detail "verified by backup job"
```

Set thresholds, collection interval, retention, disk paths, and systemd units in `config/monitoring.json`. Alert events and incident resolution are stored in SQLite; this release records notification events but does not send email or paging notifications.

## Prometheus, Grafana, Node Exporter

The optional Docker Compose stack runs pinned Prometheus, Grafana, Alertmanager, and Node Exporter images. On a disposable Linux or managed Docker host:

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
