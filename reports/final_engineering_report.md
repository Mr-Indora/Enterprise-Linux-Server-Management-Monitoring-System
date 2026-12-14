# ELSM Final Engineering and Release Assessment

Evidence revision: `9c4a8e08dbfe40ed5ea5a93d33eb4774809b8d92`  
Evidence captured: 2026-12-14 UTC  
Release decision: **BLOCKED — do not claim production readiness.**  
PR #1 remains open and draft; no merge to `main`.

## Verified on the evidence revision

- Portable quality: all six jobs passed on [push](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49336483964) and [PR](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49336497116).
- Coverage: 77 tests; **95.0896% line (1,433/1,507)** and **91.6667% branch (462/504)**, retaining the exact >=95% and >=85% gates. Raw JSON, XML and HTML are in the linked [coverage artifact](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49336483964/artifacts). The compact module summary is `reports/coverage.json`.
- Durable webhook: local loopback integration covers firing and recovery, warning/critical severity, deduplication, bounded retries, timeout, persistent failed delivery, lease reclamation/restart recovery and destination restrictions. One measured local delivery was 3.212 ms. No external messages or credentials were used.
- Backup: In the exact candidate push/PR CI runs, CI executed the scheduled script three times, verified a two-archive retention limit, injected an rsync failure, and verified backup failure state, open incident and queued firing notification. A separate 250-row synthetic SQLite backup/restore benchmark recorded a 14,854-byte archive, 4.962 ms backup, 1.787 ms restore and `integrity_check=ok`.
- Agent lifecycle: 30.001-second hosted Ubuntu soak recorded 144/144 successful telemetry pushes from three local agent child processes, 0 API errors across 194 requests, node-3 incident detection in 1.863 seconds and recovery in 0.087 seconds. The node threshold was deliberately overridden to 2 seconds for the bounded test. All processes shared one physical runner; this is not three independent machines.
- Soak resource measurements: combined parent plus waited-child CPU 49.756%; parent RSS 28,412 to 31,760 KiB (+3,348 KiB); database plus WAL 94,208 to 270,336 bytes (+176,128 bytes).
- Ansible syntax check and offline lint passed. The target role was not applied; no idempotency claim is made.
- Final notebook executed via GitHub-hosted Linux Jupyter/nbconvert. This was not Google Colab or RHEL.
- The RHEL acceptance script now stages pre-reboot, persistent state, owner-controlled reboot, post-reboot verification, report and explicit cleanup. No disposable RHEL 9 VM was available, so target acceptance is **BLOCKED**.

## Security findings

The [push security workflow](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49336483978) and [PR security workflow](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49336497166) completed CodeQL analysis, Gitleaks, Bandit, pip-audit, SBOM generation, and source/configuration Trivy checks. The image Trivy job failed with **11 HIGH finding instances across six CVEs**:

- Grafana 13.4.0: CVE-2026-140044 (BusyBox), CVE-2026-107494 and CVE-2026-124709 (OpenSSL), CVE-2026-21728 and CVE-2026-28377 (bundled Tempo datasource).
- Alertmanager v0.35.1: CVE-2026-78661 (`golang.org/x/net` in `alertmanager` and `amtool`).

The findings were not suppressed or waived. On the evidence date, upstream release pages listed these image versions as latest; the package findings remain actionable. CodeQL alert count was not separately reviewed. See `reports/final_security_scan_results.json` and the uploaded Trivy reports/SBOMs.

## Important incomplete acceptance

1. Three separate network endpoints/machines were not available. The CI client processes and API ran on one runner.
2. No actual off-host SSH/rsync transfer was performed; only a controlled local failure was injected.
3. Ansible target application and idempotency were not run.
4. No alternating A/B/A same-runner performance comparison was run; no comparative improvement is claimed.
5. No RHEL 9 VM, reboot persistence, SELinux/firewalld, LVM/XFS, Apache/NFS or on-host crash-recovery acceptance is claimed.
6. Container scan remains a release blocker; the owner must review CodeQL alerts before release.
7. Jupyter execution is not Colab evidence.

## Score

Final score: **86.6/100** under the unchanged Phase 3 weighted rubric (first nine categories out of 10, final two out of 5). This is a conservative portfolio engineering assessment, not certification or deployment readiness. The score gives no credit for RHEL or separate-machine acceptance. Main deductions are unresolved HIGH image findings, absence of a real RHEL target, and incomplete multi-machine/off-host deployment evidence. Historical scores remain 68.5, 72.0, 80.5 and 83.7.

## Owner actions before release

- Upgrade to vendor-fixed Grafana and Alertmanager images/packages when available, then rerun the unsuppressed image scan.
- Review GitHub Code Scanning alerts.
- Use `ELSM_RHEL_Acceptance_Guide.md` on an authorized disposable RHEL 9 VM; reboot manually only after the pre-reboot record is saved.
- Run three independently addressed agent endpoints and a real isolated SSH backup destination.
- Apply the Ansible role twice on a disposable supported target and retain idempotency evidence.
- Keep the PR open until the owner reviews the remaining security and platform gates.
