# ELSM Module Learning Guide

This guide follows the implemented small Python modular monolith. Start with tests and the CI evidence; use disposable databases and local endpoints. Telemetry is untrusted input, so preserve size limits, validation, redaction, project/node scoping and authentication when changing code.

## Repository map

| Module | Responsibility | Read first |
|---|---|---|
| `config.py` | Configuration parsing, defaults and validation | `tests/unit/test_monitoring.py`, config tests |
| `collectors.py` | Read-only Linux CPU, memory, filesystem, network, process and service collection | collector unit tests and Linux smoke |
| `store.py` | SQLite schema, migrations, transactions, histories, incidents and webhook outbox | store/alert and webhook tests |
| `alerts.py` | Threshold transitions, deduplication, escalation and recovery | alert lifecycle tests |
| `engine.py` | Collection cadence, retries, shutdown and persistence orchestration | engine failure/retry tests |
| `api.py` | Authenticated API, remote node ingestion, request bounds, TLS, host list and offline incident evaluation | API auth, input-bound and per-node tests |
| `webhooks.py` | Outbox dispatch, allowlisted destination policy, bounded retries and delivery history | loopback receiver integration tests |
| `backup.py` | Online SQLite backup, archive metadata/checksum, integrity validation and safe restore | backup corruption and restore tests |
| `cli.py` | Operator commands, service startup, credentials, agent push and backup status | CLI tests and systemd units |
| `deploy/systemd` | Service hardening, scheduled backup and retention | `elsm-backup.sh`, timer/service units |
| `ansible/roles/ansible_monitor` | Focused reusable target deployment | role defaults/tasks/handlers/templates and lint job |
| `benchmarks/` | Reproducible point benchmarks and bounded three-process soak | JSON output, methodology and CI artifacts |

## Follow one telemetry event

1. `collectors.py` produces an observation; it does not perform remediation.
2. `cli.py` pushes the bounded sample using an operator-issued per-node credential.
3. `api.py` authenticates the node, validates the payload, scopes it to its enrolled identity and records it.
4. `store.py` persists the sample and alert/outbox transition in SQLite.
5. `alerts.py` represents firing/recovery transitions; the API host inventory path updates stale/offline incident state.
6. `webhooks.py` claims pending outbox rows using a lease, submits the allowlisted payload and records delivered/retry/failed state.
7. The dashboard queries API history and incidents. The integration soak runs three agent child processes on one hosted runner; it does not represent separate hosts.

Never parse or execute shell commands from telemetry fields. Preserve strict project/node authentication and output redaction.

## Follow a scheduled backup

- The systemd timer starts `deploy/systemd/elsm-backup.service` on its schedule.
- The script validates a scoped backup directory, retention range and optional `user@host:/absolute/path` destination.
- The CLI makes an online SQLite backup and records success; an error records a failure incident, which uses the notification outbox.
- Rotation keeps the configured newest archives. Restore validates metadata/checksum/database integrity and refuses overwrite.
- CI verifies local rotation and simulates rsync failure with a fake executable. It does not transfer to a real remote host.

For a safe experiment, use a temporary SQLite database and directory. Confirm archive checksum and run restore into a new empty path. Never restore over the active database.

## Reproduce verification

On Linux with Python 3.9–3.12:

```sh
python -m unittest discover -s tests/unit -p 'test_monitoring*.py' -v
python tests/integration/multinode_agent_smoke.py
python -m benchmarks.monitoring_soak --duration-seconds 30 --output /tmp/elsm-soak.json
bash tests/integration/backup_scheduler_smoke.sh
```

The strict monitoring thresholds are configured in `.github/workflows/ci.yml`: >=95% line and >=85% branch. Do not add exclusions to improve percentages. Inspect JSON/XML/HTML artifacts from the same CI revision.

Static Ansible verification runs `ansible-playbook --syntax-check` and `ansible-lint --offline`. These do not prove successful target deployment or idempotency.

## Debugging exercises

1. **Bad sample rejected:** inspect the matching API test, then follow authentication → payload bounds → schema validation → store. Add a test proving the rejected body does not create a row.
2. **Node marked offline:** inspect last-seen timestamp and configured stale threshold. Remember current availability processing is driven by authenticated inventory listing; do not assume an independent poller.
3. **Webhook stuck in retry:** inspect `webhook_deliveries` status, attempt count, retry timestamp and lease. Reproduce with the local receiver’s controlled 503 or timeout.
4. **Restore fails:** compare archive metadata, SHA-256 and SQLite `integrity_check`; use a fresh destination. Preserve the original archive and database.
5. **Backup job failed:** inspect journal and incident record. Test optional rsync only against an isolated owner-controlled receiver.
6. **Service does not recover:** record PID immediately before fault injection, inject only in disposable local test scope, and require a different PID plus a fresh persisted sample.
7. **Coverage regresses:** use module missing-line/arc output and add behavior assertions. Do not suppress source modules or fabricate expected outcomes.

## Change workflow

1. Write the failing test around a concrete boundary or failure.
2. Implement the smallest change in the responsible module.
3. Run focused tests, then the full coverage and portable suites.
4. Review security boundaries: authentication, project/node scope, payload size, secrets, destination policy and restore overwrite.
5. Record environment and limits accurately. A local receiver is not an external notification service; one hosted runner is not a fleet; Ubuntu CI is not RHEL acceptance.
6. Update the evidence report only after collecting the new run’s exact commit and job result.
