# ELSM Resume and Portfolio Notes

## Project summary

Built a Linux administration and monitoring lab with a small Python modular monolith, authenticated per-node telemetry ingestion, SQLite history and verified online backup/restore, systemd deployment examples, and Prometheus/Grafana integration.

## Defensible resume bullets

- Implemented bounded telemetry ingestion with per-node bearer-token authorization, payload/schema validation, replay/future timestamp checks, sensitive-field redaction, and HTTPS requirements for remote API binds.
- Added freshness-aware monitoring/API behavior, bounded request workers, CLI backup/restore, and SQLite online backups with archive checksum and integrity validation.
- Added CI coverage across Python 3.9–3.12 and Linux smoke/integration checks; CI launched three agent client processes on one hosted runner.
- Measured a 250-row synthetic SQLite backup/restore run on Windows 11/Python 3.12.16: 91.203 ms backup and 28.431 ms restore, with integrity_check=ok. Results are not a production RPO/RTO claim.

## Portfolio evidence

Link the repository and PR #1. State that the latest hosted run passed compatibility, portable tests, live Linux smoke, agent-process integration, and benchmark jobs, but failed the configured coverage threshold: 85.4003% lines and 72.0930% branches vs 95%/85%. RHEL reboot acceptance, true multi-host deployment, notification delivery, vulnerability scanning/SBOM, off-host backup retention, and soak/load evidence remain pending.

Do not describe this as deployed enterprise production monitoring.

