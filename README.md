# Enterprise Linux Server Management & Monitoring System

## Project overview

ELSM combines Linux administration procedures with a centralized Python monitoring service.
It collects Linux telemetry, stores validated observations in SQLite, and exposes an authenticated
API and dashboard for host health, incidents and backup status.

The repository includes a RHEL administration lab and a reusable monitoring subsystem.
The lab provides operator-controlled procedures for identity, storage, web services and security.
The monitoring service can run locally or accept authenticated telemetry from configured agents.

## Key engineering results

The following results refer to tested revision `17da7376cf480372b015696614c4e7c356cad63e`.
The monitoring implementation is unchanged since `314855c07b11c7d82c9a9359ee1fc512e5d348d4`. The [evidence index](reports/FINAL_EVIDENCE_INDEX.md)
links to the corresponding runs and artifacts.

| Measurement | Verified result | Evidence |
|---|---|---|
| Monitoring tests | 86 passed | [Coverage artifact](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448/artifacts/17085341832) |
| Statement coverage | 95.0594% (1,520 / 1,599) | [Coverage artifact](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448/artifacts/17085341832) |
| Branch coverage | 91.6667% (484 / 528) | [Coverage artifact](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448/artifacts/17085341832) |
| Portable CI | Six jobs passed on push and PR | [Push](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448) · [PR](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986107268) |
| Hosted soak | 8,679 / 8,679 pushes in 1,800 seconds | [Push job log](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448/job/154078641796) |
| Synthetic backup | 250 rows, integrity check ok | [Push backup artifact](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448/artifacts/17086683693) |

## Dashboard preview

![ELSM dashboard on a hosted Linux runner](docs/assets/screenshots/monitoring-dashboard.png)

Captured during [PR dashboard integration](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377537303/artifacts/16806216765)
on a GitHub-hosted Linux runner. The token is masked. CPU rates need a second reading,
and the empty incident and backup sections reflect the capture state.
The [screenshot manifest](docs/assets/screenshots/manifest.md) records provenance.

## System architecture

ELSM is a modular Python monolith with a SQLite store and background workers.
Agents submit observations to the API using node-scoped credentials.
Local collection can also write directly to the store.

```mermaid
flowchart LR
    H["Linux host"] --> C["Read-only collectors"]
    C --> L["Local collection"]
    C --> A["Agent CLI"]
    A -->|"Authenticated telemetry"| V["API validation"]
    V --> S[("SQLite")]
    L --> S
    S --> R["Availability reconciliation"]
    R --> I["Incident state and outbox"]
    S --> I
    I --> W["Webhook worker"]
    W --> E["Allowed webhook"]
    S --> API["Read API and metrics"]
    API --> D["Dashboard"]
    S --> B["Online backup and restore"]
```

The [architecture guide](docs/architecture.md) describes the ingestion and incident
lifecycles, backup boundaries and optional deployment topology.

## Core capabilities

### Linux administration

- Read-only preflight and health checks for the administration lab.
- Operator runbooks for local identity, permissions, LVM and XFS.
- Apache and optional NFS procedures with SELinux and firewalld validation.
- A safe planning CLI that writes reports and logs to operator-selected paths.

### Monitoring

- Linux CPU, memory, filesystem and network observations.
- Configured service state collection and persisted metric history.
- Authenticated ingestion with node-specific credentials and bounded payloads.
- Threshold alerts, incident history and periodic offline-node reconciliation.
- A read-only dashboard and Prometheus text exposition.

### Reliability and integrations

- Persistent webhook outbox with bounded retries and delivery leases.
- Scheduled SQLite backups, retention and failure reporting via systemd.
- Checksum and integrity validation before restore to a new destination.
- Optional Compose observability services and a focused Ansible role.

## Technology stack

| Component | Role |
|---|---|
| Python standard library | Monitoring API, collectors, workers and CLI |
| SQLite | Local samples, incidents, notification state and backup records |
| Bash | Linux administration and scheduled backup scripts |
| systemd | Optional service and timer management |
| Prometheus and Node Exporter | Optional scraping of configured host exporter targets |
| Grafana | Optional visualization through the Prometheus datasource |
| Alertmanager | Optional routing for Prometheus alerts |
| Ansible | Reusable monitoring installation role |
| GitHub Actions | Compatibility, integration, security and notebook checks |

The Compose configuration does not automatically scrape the ELSM API.
Configure and review an authenticated scrape path before adding one.

## Getting started

Use a Linux shell with Python 3.9 or newer and Git.
The following commands use a temporary directory and loopback access.
Run them from the repository root after cloning.

```sh
git clone https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System.git
cd Enterprise-Linux-Server-Management-Monitoring-System
git switch feature/enterprise-grade-v2
python3 --version
python3 bin/elsm --help
python3 -m elsm.monitoring.cli --help
```

Create an isolated workspace for reports and the database.

```sh
demo=$(mktemp -d)
python3 bin/elsm plan --report-dir "$demo/reports" --log-file "$demo/automation.log"
python3 bin/elsm all --profile test --report-dir "$demo/reports" --log-file "$demo/automation.log"
python3 -m elsm.monitoring.cli collect --config config/monitoring.json --database "$demo/monitoring.sqlite3"
```

The plan does not provision storage or change host services.
The test profile may report unavailable Linux tools on a minimal host.
Start continuous local collection and the API in the background.

```sh
export ELSM_API_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
python3 -m elsm.monitoring.cli run --config config/monitoring.json --database "$demo/monitoring.sqlite3" >"$demo/collector.log" 2>&1 &
collector_pid=$!
python3 -m elsm.monitoring.cli serve --config config/monitoring.json --database "$demo/monitoring.sqlite3" --host 127.0.0.1 --port 8765 >"$demo/api.log" 2>&1 &
api_pid=$!
```

Open `http://127.0.0.1:8765/` and enter the temporary token when prompted.
Keep the token out of logs and source control. If the port is already in use,
choose another port and update the URLs below.

Keep the temporary directory while inspecting results or running the next examples.
Remove it when it is no longer needed.

## API and CLI examples

While the API is running, query the actual read endpoints.

```sh
curl --fail --silent --show-error http://127.0.0.1:8765/readyz
curl --fail --silent --show-error -H "Authorization: Bearer $ELSM_API_TOKEN" http://127.0.0.1:8765/api/hosts
curl --fail --silent --show-error -H "Authorization: Bearer $ELSM_API_TOKEN" http://127.0.0.1:8765/api/incidents
curl --fail --silent --show-error -H "Authorization: Bearer $ELSM_API_TOKEN" http://127.0.0.1:8765/api/metrics/current
```

The dashboard serves at `/` and the route summary at `/openapi.json`.
`/metrics` exposes Prometheus text. Agent ingestion uses `POST /api/agent/metrics`
with an operator-provisioned node token. See the [monitoring guide](docs/monitoring-v2.md).

Create a verified local archive and restore it to a new path.

```sh
python3 -m elsm.monitoring.cli backup --database "$demo/monitoring.sqlite3" --destination "$demo/backup.zip"
python3 -m elsm.monitoring.cli restore --archive "$demo/backup.tar.gz" --destination "$demo/restored.sqlite3"
```

Run focused tests and a short bounded soak in a disposable environment.

```sh
python3 -m unittest discover -s tests/unit -p 'test_monitoring*.py' -v
python3 -m benchmarks.monitoring_soak --duration-seconds 30 --output "$demo/soak.json"
```

The short soak is a demonstration. It does not reproduce the hosted 30-minute result.

Stop both background processes after the examples.

```sh
kill "$api_pid" "$collector_pid"
wait "$api_pid" "$collector_pid" 2>/dev/null || true
unset ELSM_API_TOKEN
```

Keep the temporary directory while inspecting results. Remove it when no longer needed.

## Performance and reliability results

The hosted push soak used three authenticated CLI client processes and a central API
on one Ubuntu runner. It did not exercise independent machines.
CPU averaged 53.956% for the parent and waited child processes.
Parent RSS grew by 1,920 KiB and SQLite plus WAL grew by 11,108,352 bytes.
The test used a two-second offline threshold and recorded 1.869s detection
and 0.139s recovery without inventory polling.

The push backup benchmark took 5.805ms to back up and 1.971ms to restore
a 14,842-byte archive containing 250 synthetic rows.
These short local measurements do not establish production capacity or recovery objectives.
See the [benchmark evidence](reports/FINAL_EVIDENCE_INDEX.md).

## Testing and CI/CD

Portable jobs cover Python 3.9 through 3.12 and Linux integration.
Coverage gates remain at least 95% statements and 85% branches.
The [test and security status](docs/test-plan.md) separates executed checks from target acceptance.

The [security push](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100501)
and [security PR](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986107208)
runs failed the container image gate. Other security checks passed.
No overall security pass is claimed.

## Security controls

- Bearer authentication protects monitoring reads and node credentials scope ingestion.
- Non-loopback API binds require TLS certificate and key configuration.
- Payload, timestamp, request and worker limits bound input handling.
- Webhook delivery checks allowed destinations, rechecks DNS and pins resolved addresses.
- Transport verifies TLS, refuses redirects and bypasses environment proxies.
- Backup handling checks path containment, archive checksums and SQLite integrity.
- Restore refuses an existing destination. Systemd units restrict service privileges.

The [latest Trivy scan](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100501) reported 179 HIGH instances across 12 CVEs
in Grafana, Alertmanager, Prometheus and Node Exporter images. The scan ran on
documentation revision `17da7376cf480372b015696614c4e7c356cad63e`.
Existing CodeQL branch alerts require owner review.
See the [security review](docs/security-review.md) and [scan results](reports/final_security_scan_results.json).

## Repository structure

```text
elsm/monitoring/          Python monitoring modules and dashboard
bin/elsm                  Administration planning CLI
config/                   Example configuration
parts/                    Linux administration lab components
deploy/systemd/           Service, timer and installation files
deploy/observability/      Optional Compose stack and configuration
ansible/roles/             Monitoring role
benchmarks/                Local benchmark and soak entry points
tests/                     Unit, integration, static and manual checks
docs/                      Architecture and operational guides
reports/                   Assessment and evidence summaries
```

## Deployment and operations

Local execution is the default demonstration path.
Systemd installation and Ansible application change host state and require an authorized
disposable target. Review the [operations runbook](docs/operations-runbook.md),
[backup runbook](docs/backup-restore-runbook.md) and
[RHEL acceptance guide](ELSM_RHEL_Acceptance_Guide.md) before deploying.

The administration CLI keeps deployment planning operator controlled.
Optional Compose services need their own configuration and image security review.

## Technical documentation

- [Architecture and data flows](docs/architecture.md)
- [Monitoring operations and API](docs/monitoring-v2.md)
- [Administration and operations](docs/operations-runbook.md)
- [Backup and recovery](docs/backup-restore-runbook.md)
- [Testing and CI](docs/test-plan.md)
- [Security review](docs/security-review.md)
- [Engineering assessment](reports/final_engineering_report.md)
- [Evidence index](reports/FINAL_EVIDENCE_INDEX.md)
- [Five-minute demonstration](docs/ELSM_Demo_Guide.md)
- [Module learning guide](docs/ELSM_Module_Learning_Guide.md)
- [Portfolio notes](ELSM_Resume_and_Portfolio.md)

## Known limitations and release status

**Release decision — BLOCKED.** Container findings remain open and existing CodeQL alerts
need review. RHEL 9 reboot and host acceptance, independent machines, real off-host SSH
restore and Ansible target idempotency remain unverified.
Linux Jupyter validation does not establish Colab or RHEL acceptance.
A controlled A/B/A performance comparison has not run.
See the [gap register](reports/final_gap_register.csv) for owner actions.

## License

[LICENSE](LICENSE) states that no license has been selected. Separate written authorization is required for redistribution or modification.
