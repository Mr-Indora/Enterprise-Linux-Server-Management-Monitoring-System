# Evidence-supported resume bullets

- Hardened a Python/SQLite Linux monitoring API with freshness-aware host availability, bounded 1,000-node inventory, request worker/time limits, payload caps, explicit readiness semantics, and regression tests.
- Added a least-privilege systemd deployment path with a dedicated service identity, systemd credential-based API token, restart behavior, and rollback/uninstall scripts; prepared but did not execute RHEL 9 acceptance.
- Built a reproducible Ubuntu benchmark that records live collector latency, API p50/p95/p99 and error rate, SQLite write/query timings, database growth, retention cleanup, and per-iteration CSV evidence across synthetic inventory sizes through 100 rows.
- Extended Linux CI to exercise monitoring integration tests, strict dashboard rendering, Compose validation/runtime, and portable shell checks; latest completed result and coverage are linked from the Phase 3 evidence report.
- Reviewed monitoring and Compose security boundaries, added bounded request/sample handling and read-only container defaults, and documented unverified EL deployment, remote-node, notification, and disaster-recovery requirements.

These bullets describe project work and CI evidence only. They do not claim customer production usage, employment experience, or business outcomes.
