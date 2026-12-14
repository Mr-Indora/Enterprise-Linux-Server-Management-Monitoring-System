# ELSM Final Engineering Report

Generated: 2026-12-14T05:43:26+00:00

## Release status

**BLOCKED BY REQUIRED VERIFICATION.** The monitoring subsystem and portable Linux CI are functional, but the coverage gate is below its retained target, and RHEL host/reboot acceptance, independent multi-machine verification, notification delivery, security scanning/SBOM, off-host retention, and soak/load acceptance remain unverified. This is not a production-readiness claim.

## Scope and implemented work

ELSM is a small Python modular monolith and Linux administration lab. The monitoring subsystem includes per-node authenticated telemetry ingestion, bounded payload/schema validation, SQLite history, freshness-aware API/Prometheus inventory, alert state, a read-only dashboard, systemd deployment examples, and online SQLite backup with verified restore to a new destination. Credentials are operator provisioned. Remote API binds require HTTPS.

The CI workflow covers Python 3.9–3.12, Linux smoke tests, agent-process integration, and synthetic benchmarks. Three independently launched agent client processes in CI share one hosted Linux runner; this is process-isolation evidence, not multiple machines.

## Measured verification

At commit 1630e0153b25c99ee624c98f1d88227c5f8e9bd6, GitHub Actions run 57 passed the compatibility jobs, portable CLI/API/backup tests, live Linux smoke, agent-process integration, monitoring benchmark, backup/restore benchmark, and Bash syntax checks. The coverage job failed its explicit gate: 84.5633% line coverage (1123/1328 statements) and 72.9911% branch coverage (327/448 branches), below required 95% and 85%. Coverage JSON/XML/HTML and benchmark artifacts were retained.

Local Windows checks: CLI 20 passed; backup/restore 9 passed; agent ingestion 2 passed; API/config 5 passed. The full monitoring test module had 5 environment-specific errors on Windows (Linux os.statvfs and POSIX path assumptions), so Windows is not presented as the supported integration runtime.

The bounded synthetic SQLite run recorded 250 rows, matching restored count and SQLite integrity_check=ok. Windows 11, Python 3.12.16: backup 91.203 ms, restore 28.431 ms. This is one short local synthetic sample, not a production capacity, RPO, or RTO measurement.

## Security and reliability limits

Implemented controls include unique operator-provisioned node tokens, HTTPS for remote API binds, payload bounds, strict schema checks, replay/future timestamp checks, sensitive telemetry redaction, API worker/request bounds, and non-overwriting verified restore. No vulnerability scanner or SBOM tool ran in this environment; no findings are asserted. Fault injection is confined to local tests. Sentinel does not trigger host recovery actions.

## Required owner acceptance

Run the staged acceptance workflow on a disposable RHEL 9 VM, including install, service lifecycle, reboot persistence, authentication, fresh sample, and cleanup. Perform true separate-host testing; deploy and verify outbound notifications and alert recovery delivery; add scheduled/off-host backup retention; run security scanner and SBOM; raise coverage with meaningful tests; complete a long soak/load run. Keep each unexecuted check marked BLOCKED or NOT RUN.

## Historical scores

Repository-recorded assessments: original 68.5/100; Phase 1 72/100; Phase 2 80.5/100; Phase 3 83.7/100. These are project assessment scores, not external certification. No final score increase is claimed while mandatory release gates remain open.
