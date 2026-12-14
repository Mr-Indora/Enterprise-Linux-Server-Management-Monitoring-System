# ELSM Final Engineering and Release Assessment

Evidence revision: `d9957a7cee5c01cb1f6017b3fa221479e8b4a864`  
Evidence captured: 2026-12-14 UTC  
Release decision: **BLOCKED — do not claim production readiness.**  
PR #1 remains open and draft; no merge to `main`.

## Exact-revision verification

- All six portable-quality jobs passed on [push](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49369508659) and [PR](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49369527323).
- Monitoring coverage: **86 tests; 95.0594% line (1,520/1,599) and 91.6667% branch (484/528)**. Gates remain >=95% line and >=85% branch. Raw JSON/XML/HTML are in the [coverage artifact](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49369508659/artifacts/16796944418); `reports/coverage.json` records per-module counts and uncovered paths.
- The final validation notebook passed using GitHub-hosted Linux Jupyter/nbconvert, not Google Colab.

## Verified operational behavior

- Offline-node checks now run in the periodic reconciler. Inventory GET is read-only. The 30-minute hosted Linux soak detected the offline incident in **1.884s** and recovery in **0.137s**, without inventory API reads.
- Push soak: **1,800 seconds**, **8,679/8,679 successful authenticated telemetry pushes**, **0 API errors**, **52.951% CPU** for parent plus waited children, parent RSS **28,980 to 31,220 KiB (+2,240 KiB)**, and DB+WAL **94,208 to 11,186,176 bytes (+11,091,968 bytes)**. It ran three CLI child processes against a local API on one GitHub-hosted Ubuntu machine. PR soak also passed at 1,800.147s. These are single-host process/node tests, not three independent machines.
- Persistent loopback notification tests cover firing/recovery, deduplication, retry and timeout handling, restart/lease recovery, DNS rebinding checks, resolved-IP pinning, proxy bypass, TLS verification, redirect refusal and bounded DNS deadlines. No external receiver or credentials were used.
- Backup tests reject traversal and symlink escape, constrain retention to regular top-level archives and configure bounded execution/strict SSH behavior. CI created three successful local archives, enforced two-archive retention, then injected one local rsync failure and verified its record, incident and queued notification. The 250-row synthetic SQLite restore benchmark produced a **14,845-byte archive**, **6.886ms backup**, **2.637ms restore**, and `integrity_check=ok`. No real off-host SSH transfer was performed.
- Ansible syntax check and offline lint passed. No target apply or idempotency test was run.
- No authorized RHEL 9 VM was available; RHEL install/reboot, crash recovery, SELinux, firewalld, TLS and storage acceptance remain blocked.

## Security results

The [push security workflow](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49369508661) and [PR security workflow](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49369527256) passed CodeQL analysis, Gitleaks, Bandit, pip-audit, SBOM generation, notebook execution and Trivy source/configuration checks. CodeQL reported **no new alerts in PR changed code**. The connected diagnostics did not enumerate existing branch alerts; the repository owner should review GitHub Security before release.

The Trivy image gate remains failed with **11 HIGH finding instances across six CVEs**:

- Grafana 13.4.0: CVE-2026-140044 (BusyBox), CVE-2026-107494 and CVE-2026-124709 (OpenSSL), CVE-2026-21728 and CVE-2026-28377 (bundled Tempo datasource).
- Alertmanager v0.35.1: CVE-2026-78661 (`golang.org/x/net` in `alertmanager` and `amtool`).

No findings were suppressed or waived. On 2026-12-14, official [Grafana](https://github.com/grafana/grafana/releases) and [Alertmanager](https://github.com/prometheus/alertmanager/releases) pages listed the pinned tags as latest. Tempo's [2.10.3 changelog](https://github.com/grafana/tempo/blob/main/CHANGELOG.md) records a fix for CVE-2026-28377, but it does not replace the older bundled datasource binary in the Grafana image. No compatible fixed vendor image was verified.

## Remaining owner acceptance

1. Resolve the vendor-image CVEs with supported fixed images/packages and rerun the unsuppressed Trivy gate.
2. Review existing branch CodeQL alerts in GitHub Security.
3. Run three independently addressed agents on separate hosts/VMs.
4. Provide an isolated SSH backup target; transfer an archive, compare `sha256sum`, restore to a new DB and run SQLite integrity validation.
5. Apply the Ansible role twice on a disposable supported Linux target and record idempotency, service startup and persistent database checks.
6. Follow `ELSM_RHEL_Acceptance_Guide.md` on an authorized disposable RHEL 9 VM, including reboot persistence, crash recovery, SELinux, firewalld, TLS and storage.
7. Do not claim comparative performance gains without an alternating same-runner A/B/A test.

## Score

**86.6/100** under the unchanged Phase 3 weighted rubric. This is a conservative portfolio engineering score, not certification or deployment readiness. Release remains **BLOCKED** by the image scan and the environment-dependent acceptance items. No merge is authorized.
