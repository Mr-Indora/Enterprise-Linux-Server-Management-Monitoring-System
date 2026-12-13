# Phase 2 engineering assessment

## Result

The Phase 2 branch adds an executable Python monitoring engine, SQLite history and incident lifecycle, a read-only authenticated API, a live-data dashboard, a pinned Prometheus/Grafana/Alertmanager/Node Exporter stack, and Linux CI coverage. The Ubuntu runner collected live Linux metrics, ran the API integration tests, started the observability stack, scraped Node Exporter, queried a real host metric, and verified the provisioned Grafana dashboard. This is repository and Ubuntu-runner evidence; it does not certify a RHEL deployment.

The same weighted rubric used for Phase 1 yields **80.5/100 (8.05/10, rounded to 8.1/10)** for Phase 2, compared with **72.0/100 (7.2/10)** for Phase 1 and **68.5/100 (6.85/10)** for the original main branch. The 9.5/10 portfolio target was not reached.

| Category | Weight | Original main | Phase 1 | Phase 2 | Basis for Phase 2 |
|---|---:|---:|---:|---:|---|
| Functional correctness | 10 | 7.5 | 7.5 | 8.0 | Collectors, API and incident lifecycle execute on Ubuntu; RHEL acceptance remains outstanding. |
| Linux administration depth | 10 | 8.0 | 8.0 | 8.0 | Existing RHCSA-oriented lab scope; no new RHEL host deployment was verified. |
| Architecture | 10 | 7.0 | 7.0 | 8.0 | Standard-library modular monolith plus optional Prometheus-based scraping. |
| Code quality | 10 | 7.0 | 7.5 | 8.0 | Bounded subprocess capture, validated configuration, parameterized SQLite queries, thread-safe transactions. |
| Automation | 10 | 7.0 | 7.5 | 7.5 | Linux CI, Compose stack, and reproducible acceptance script; Ansible role expansion remains incomplete. |
| Security | 10 | 8.0 | 8.0 | 8.0 | Bearer auth, TLS requirement for remote API binds, strict dashboard CSP, fixed service commands, read-only HTTP routes. |
| Reliability | 10 | 6.5 | 7.5 | 8.0 | Collector isolation, graceful stop, SQLite WAL, retention and lifecycle tests. |
| Monitoring | 10 | 5.5 | 5.5 | 8.5 | System metrics, service checks, persistence, alerting, Prometheus endpoint and working dashboard. |
| Testing | 10 | 6.0 | 7.5 | 9.0 | Ubuntu unit/API/integration tests, live collector and Docker stack smoke checks, 92% measured package coverage. |
| Performance | 5 | 2.0 | 2.0 | 3.0 | Comparable repeated Linux plan-command benchmark; monitor overhead and backup/fleet benchmarks not measured. |
| Documentation | 5 | 4.0 | 4.0 | 4.5 | Deployment guide, test boundaries, RHEL acceptance script, and benchmark methodology/results. |
| **Total** | **100** | **68.5** | **72.0** | **80.5** | **Engineering assessment, not production certification.** |

Separate judgments: industry relevance **8.0/10**, verified deployment readiness **4.5/10**, and portfolio impact **8.2/10**. Confidence is high for the checks below and medium for overall readiness because no RHEL target or external notification integration was available.

## Implemented

- Linux collectors for CPU, memory, disk, inode, load, network rate, process count/top RSS, configured systemd services, and uptime. Counter-based CPU/network rates become available after a subsequent sample.
- Strict JSON configuration, independent collector error reporting, adjustable cadence/threshold/cooldown, and retention.
- Versioned SQLite schema with indexed host, metric, service, backup, alert, incident, and collection history; WAL and short transactions.
- Warning/critical thresholds, service-down alerts, cooldown deduplication, severity transitions, recovery events, and incident resolution.
- Read-only JSON API, OpenAPI endpoint, bearer authentication, loopback default, TLS requirement for remote binds, bounded query parameters and pagination.
- Responsive dashboard that reads the API, keeps the bearer token in memory, renders current metrics/history/hosts/alerts/incidents/services/backups, and uses a per-response CSP nonce.
- Pinned Docker Compose observability stack with Prometheus rules, Alertmanager configuration, Node Exporter, provisioned Grafana data source and dashboard. The supplied Alertmanager has no outbound receiver.
- `record-backup` stores an external backup job's status. It does not create, verify, or restore backups.
- Subprocess output and runtime limits for the existing ELSM CLI.
- RHEL 9 acceptance script that only writes test data under a temporary directory and refuses to run its host acceptance flow on non-RHEL-9 systems.

## Verification evidence

Latest complete run for this branch: [GitHub Actions run 19](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49146080055). It checks Python 3.12.16 on hosted Ubuntu 26.04.1, runs the existing CLI suite, 17 monitoring/API/CLI tests, a live Linux collector-to-SQLite smoke test, the safe plan benchmark, dashboard screenshot capture, Prometheus and Alertmanager config checks, a live Compose stack, Bash syntax, and portable shell tests. The dashboard screenshot and benchmark JSON are downloadable from that Actions run's artifacts.

Measured Python line coverage across `elsm.monitoring` was **92%** (696 statements, 54 missed) in the preceding all-green Ubuntu run. CI now fails the coverage step below 90%.

The live collector smoke test had zero collector errors and verified procfs, filesystem/inode readings, SQLite storage, and Prometheus exposition. The Docker run confirmed Prometheus' Node Exporter target was `up`, returned `node_memory_MemTotal_bytes`, reached Alertmanager readiness, and loaded the provisioned Grafana dashboard. These were disposable GitHub-hosted Ubuntu services.

### Linux recheck of the earlier Windows benchmark

The benchmark used 25 randomized alternating runs per revision on the same GitHub-hosted Ubuntu 26.04.1 runner and Python 3.12.16. Each `elsm plan` run produced ten static plan entries and wrote its reports/logs to an isolated temporary directory.

| Revision | Median | p95 | Range |
|---|---:|---:|---:|
| `main` (`125d8f2`) | 64.10 ms | 64.27 ms | 63.94–64.27 ms |
| Feature (`243ce1b`) | 64.06 ms | 64.19 ms | 63.94–64.35 ms |

The medians differ by 0.04 ms and the p95 values by 0.08 ms. This run does not reproduce the earlier Windows 153.56 ms vs 1,834.65 ms median gap. The original cause remains unknown; the Linux result shows no material plan-command performance difference. It does not measure monitoring overhead or establish production capacity.

## Remaining work and deployment barriers

- RHEL 9 collection, service checks, filesystem behavior, API TLS certificates, service installation, reboot persistence, SELinux/firewalld policy and target acceptance are **not run**. Use `tests/manual/rhel9-monitoring-acceptance.sh` on the disposable RHEL 9 VM.
- Python collection is single-host. Multi-host scraping is available through operator-managed Prometheus file discovery and Node Exporter; only the local runner node was exercised. Remote-node authorization, connectivity, offline inventory and fleet capacity were not demonstrated.
- Notification events are persisted, but email/PagerDuty/webhook delivery is not configured. Alertmanager's sample receiver is intentionally a no-op until an operator selects a destination.
- Existing backup/restore scripts remain separate. Backup result ingestion exists, but new integrity, retention, restore-time and off-host backup behavior was not implemented or benchmarked.
- Reusable Ansible roles for common setup, users/groups, Apache, backup scheduling and security validation were not added in this phase.
- A dedicated audit log sink, production API hardening review, secret provisioning, TLS certificate rotation, database backup plan, and API rate/connection limits remain necessary for external deployment.
- Monitoring collection latency, API latency/load, CPU/RSS overhead, SQLite throughput, alert detection delay, concurrent remote-node capacity, and backup/restore timing have no measured benchmark results.

The Phase 2 implementation improves portfolio completeness; it does not support claims of RHEL acceptance, production deployment, tested disaster recovery, fleet operations, or a 9.5/10 engineering score.

