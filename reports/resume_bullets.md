# ELSM — Resume Bullets

Use these as project bullets, not employment or customer-impact claims:

- Built a modular Python/Linux monitoring platform with authenticated per-node telemetry ingestion, bounded validation, sensitive-field redaction, SQLite history and incident lifecycle APIs.
- Added a durable SQLite webhook outbox with firing/recovery delivery, idempotency, retry/timeout handling, failed-delivery tracking and restart-safe leases; verified end-to-end with an isolated loopback receiver.
- Implemented online SQLite backup/restore validation, scheduled retention and backup-failure incidents; measured a 250-row synthetic restore benchmark with `integrity_check=ok`.
- Established Linux CI across Python 3.9–3.12 and a strict monitoring quality gate of 95.0896% line and 91.6667% branch coverage across 77 tests; added security scans, dependency auditing and CycloneDX SBOM generation.
- Measured a 30-second Ubuntu monitoring soak with 144/144 successful collections, 0 API errors, per-node offline/recovery timings, process RSS and database/WAL growth; explicitly limited the evidence to one hosted runner.

**Accuracy note:** The project is not RHEL-accepted or production-deployed. Trivy reports 11 HIGH findings in the pinned Grafana/Alertmanager images. Three agent client processes shared one host; no separate-machine or real off-host backup transfer is claimed.
