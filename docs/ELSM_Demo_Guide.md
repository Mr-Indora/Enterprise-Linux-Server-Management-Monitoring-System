# ELSM Demonstration Guide

Use the checked-out commit shown in the Actions run and keep test data disposable. The demo explains a portfolio project; it does not claim customer production use or RHEL host acceptance.

## Five-minute recruiter walkthrough

### 0:00–0:40 — Problem and scope
“ELSM is a Linux administration and monitoring lab that turns read-only host telemetry into authenticated, bounded API records, incident state and operator evidence. It is a small Python modular monolith with SQLite.”

Show the README and emphasize the private-lab/RHEL target scope.

### 0:40–1:30 — Architecture
Show the flow: Linux collector/agent → authenticated API → validation/redaction → SQLite history and incident/outbox → dashboard/Prometheus → optional webhook delivery. Show `docs/monitoring-v2.md` and `docs/architecture.md`.

### 1:30–2:30 — Reliability behavior
Show the notification lifecycle test evidence and scheduled backup script/service/timer. Explain that local loopback receiver tests verify firing, recovery, retries, timeout and restart recovery. Show the backup scheduler test showing retention and simulated rsync failure alerting.

### 2:30–3:30 — Measured results
Show [push run 133](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49337704407) and its coverage, soak and dashboard artifacts:
- 77 monitoring tests, 95.0896% line and 91.6667% branch coverage.
- 30-second hosted Linux soak; 144/144 collections; 0 API errors; RSS and SQLite growth recorded.
- Three local agent child processes shared one runner; they are not three machines.

### 3:30–4:20 — Secure engineering
Show API token scoping, request limits, TLS requirements, webhook destination policy, Gitleaks, CodeQL, Bandit, pip-audit and SBOM generation. State plainly that Trivy image scanning still finds 11 HIGH package findings and blocks release.

### 4:20–5:00 — Limits and next proof
Show `ELSM_RHEL_Acceptance_Guide.md`. No disposable RHEL 9 VM, separate-machine agent test or real off-host transfer was available. Ansible syntax/lint passed, but target apply/idempotency did not run. These are owner acceptance steps, not silently assumed passes.

## Detailed 15–20 minute technical walkthrough

1. **Configuration and collection (2 min):** inspect `config.py`, `collectors.py`; run one read-only collection using a temporary database.
2. **Authenticated ingestion (3 min):** inspect `api.py`, node token map and validation; run `python tests/integration/multinode_agent_smoke.py`. Describe the local single-host boundary.
3. **Persistence and alert state (2 min):** inspect `store.py` schema/migrations and `alerts.py` lifecycle tests. Show how identity-scoped state reaches the database.
4. **Durable webhooks (3 min):** inspect `webhooks.py` and `tests/unit/test_monitoring_webhooks.py`; run the focused test file. Point out loopback-only integration receiver, bounded payload/response, HTTPS allowlist, leases, retries and idempotency.
5. **Backup/restore (3 min):** inspect `backup.py` and `deploy/systemd/elsm-backup.sh`; run `bash tests/integration/backup_scheduler_smoke.sh` on Linux. Show the two-archive rotation and fake rsync failure incident; do not claim a real remote transfer.
6. **Soak and performance (2 min):** run `python -m benchmarks.monitoring_soak --duration-seconds 30 --output /tmp/elsm-soak.json`. Review raw output for durations, API errors, successful pushes, CPU, RSS/DB growth and node recovery. This bounded run is not the requested alternating A/B/A comparison.
7. **Quality/security (2 min):** show the final push and PR workflows, exact coverage JSON/XML/HTML, Ansible syntax/lint, notebook job and Trivy findings. Preserve unresolved findings.
8. **Deployment boundary (2 min):** walk through the staged RHEL owner procedure without running it on a non-disposable host. Explain manual reboot approval, post-reboot DB sample check, crash PID comparison and explicit cleanup.

## Safe setup

Run tests on Linux in a disposable workspace:

```sh
python -m unittest discover -s tests/unit -p 'test_monitoring*.py' -v
python tests/integration/multinode_agent_smoke.py
bash tests/integration/backup_scheduler_smoke.sh
python -m benchmarks.monitoring_soak --duration-seconds 30 --output /tmp/elsm-soak.json
```

The scheduler integration script uses `sudo` and an isolated path under `/var/lib/elsm/elsm-ci-backup.*`; only run it in the intended disposable test environment. Do not run fault injection or uninstall commands on the owner's active host.
