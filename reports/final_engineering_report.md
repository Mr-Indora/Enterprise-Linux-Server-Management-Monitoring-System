# ELSM Final Engineering and Release Assessment

Evidence captured: 2026-12-14T14:59:07Z  
Code revision exercised: `f16db8951e3a153564118f40a6ec4d3c5a563577`  
Current decision: **BLOCKED — do not release as production-ready.**

## Verified

- Existing six-job portable CI: four Python compatibility jobs and monitoring coverage passed; portable regression job was running when this report was prepared. Final commit CI must be checked before release.
- Monitoring coverage: **96.1596% line (1,277/1,328)** and **92.6339% branch (415/448)** against unchanged gates of 95% and 85%; 67 monitoring tests passed.
- Linux Jupyter/nbconvert executed the final validation notebook on the exact evidence commit. It passed 20 CLI tests, 9 backup tests and a synthetic 250-row backup/restore benchmark with SQLite integrity_check=ok. This is an ephemeral hosted Linux result, not Colab or production evidence.
- CodeQL Python analysis uploaded successfully; Gitleaks full-history scan passed; Bandit found no MEDIUM/HIGH findings (one LOW constrained subprocess finding remains); pip-audit found no known vulnerabilities among declared runtime requirements.
- Trivy source and observability configuration scans reported no HIGH/CRITICAL findings. CycloneDX Python dependency SBOM and image SBOM artifacts were generated.
- Existing authenticated agent smoke test uses three client processes on one Linux runner. This does not represent three machines.
- Existing backup validation covers one-off SQLite backup/restore, not scheduled operations.

## Security findings and release block

Trivy reported **11 HIGH package findings across six distinct CVEs** in the current Compose images:

- Grafana 13.4.0: CVE-2026-140044 (BusyBox packages), CVE-2026-107494 and CVE-2026-124709 (OpenSSL packages), CVE-2026-21728 and CVE-2026-28377 (bundled Tempo datasource binary).
- Alertmanager v0.35.1: CVE-2026-78661 in both `alertmanager` and `amtool` via `golang.org/x/net`.

The current official upstream release pages still list Grafana 13.4.0 and Alertmanager 0.35.1 as latest observed releases, so no newer official release was available to apply at the time checked. These findings remain open; the scan is intentionally not waived. See [Grafana releases](https://github.com/grafana/grafana/releases) and [Alertmanager releases](https://github.com/prometheus/alertmanager/releases).

## Remaining release work

- Persistent webhook notification outbox and local receiver tests for firing, recovery, deduplication, retry, timeout and restart recovery are not implemented or verified.
- Continuous agent offline/reconnect/repeated telemetry and per-node incident verification are not demonstrated.
- Backup scheduling, retention, failure alerts and secure optional off-host copies are not demonstrated.
- Focused Ansible roles, syntax/lint and idempotency validation have not run.
- No bounded soak produced the requested CPU, memory, database growth, collection success, API error and recovery measurements.
- RHEL 9 install/reboot acceptance is blocked because no authorized disposable VM is available. Owner: create an isolated disposable RHEL 9 VM, take a snapshot, run `tests/manual/rhel9-monitoring-acceptance.sh`, capture package/install, service, reboot persistence, authentication, fresh telemetry and cleanup outputs, then destroy the VM.
- CodeQL job completed but its alert count and alert contents were not separately reviewed. Owner should review the repository Security/Code scanning page before release.

## Coverage detail

See [coverage.json](coverage.json) for module totals, exact uncovered lines/branches and the raw JSON/XML/HTML [coverage artifact](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49314839379/artifacts/16763804894). Highest remaining uncovered paths are `cli.py` (28 statements, 13 arcs), `backup.py` (18 statements, 12 arcs), API defensive request branches, engine shutdown waits and three store arcs. The exact strict gate currently passes; no exclusions or threshold reductions were made.

## Assessment score

The repository's existing conservative assessment of **83.7/100 (8.37/10)** is retained, not recalibrated: no formal calibrated scoring rubric exists. It is a project readiness score, not certification, and does not override the blocked release decision.

## Evidence links

- Push security workflow: [run 20](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49314839812)
- PR security workflow: [run 21](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49314860245)
- Push portable CI: [run 87](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49314839379)
- PR portable CI: [run 88](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49314860165)
- Linux Jupyter notebook evidence artifact: [run 21 artifact](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49314860245/artifacts/16765263036)

These links refer to evidence for code revision `f16db8951e3a153564118f40a6ec4d3c5a563577`. Final docs commit checks are still required. The pull request remains open and unmerged.
