# ELSM final engineering and release assessment

Evidence revision `314855c07b11c7d82c9a9359ee1fc512e5d348d4`, verified 2026-12-14 UTC.
Release decision **BLOCKED**. The internal weighted assessment remains 86.6/100.
See the [scorecard](final_scorecard.json) for the unchanged rubric and weights.

## Verification

The [portable push](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377519566) and [portable PR](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377537303)
passed all six jobs. Monitoring tests passed 86 cases. Coverage was 95.0594%
statements (1,520/1,599) and 91.6667% branches (484/528). Gates remain 95% and 85%.
The [raw coverage artifact](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377519566/artifacts/16803395590)
contains JSON, XML and HTML.

Linux Jupyter validation, Bash syntax, Ansible syntax and offline lint passed.
The [evidence index](FINAL_EVIDENCE_INDEX.md) links the workflow artifacts.
No Colab execution or Ansible target apply is claimed.

## Operational evidence

The [push soak log](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377519566/job/151967210112) records
1,800 seconds, 8,586/8,586 authenticated submissions and zero API errors.
CPU was 55.974% for the parent and waited children. Parent RSS increased from
28,876 to 31,120 KiB. DB plus WAL increased from 94,208 to 11,075,584 bytes.
Three CLI client processes and the API shared one Ubuntu runner.

Offline detection took 1.873s and recovery 0.141s with a two-second test
threshold and no inventory polling. These timings do not describe the default
freshness settings. The [multi-agent summary](final_multinode_results.json)
records per-node counts.

Loopback webhook tests cover firing, recovery, deduplication, bounded retries,
timeouts, restart leases, DNS/IP restrictions, proxy bypass, TLS verification
and redirect refusal. External delivery was not tested.

The scheduled backup test verified rotation and an injected local failure
incident. The [push backup benchmark](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377519566/artifacts/16804377865)
used 250 synthetic rows. Its 14,861-byte archive took 6.247ms to back up and
2.021ms to restore, with SQLite integrity check ok. No production RPO/RTO is implied.

## Security

The [push security](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377519327) and [PR security](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377537345)
workflows failed at the Trivy image gate. CodeQL analysis, Gitleaks, Bandit,
pip-audit, SBOM generation and Trivy source/config checks passed.
CodeQL reported no new alerts in changed PR code. Existing branch alerts
require owner review.

Trivy reported 11 HIGH instances across six CVEs. Grafana 13.4.0 contains
CVE-2026-140044, CVE-2026-107494, CVE-2026-124709, CVE-2026-21728 and
CVE-2026-28377. Alertmanager v0.35.1 contains CVE-2026-78661.
The [scan summary](final_security_scan_results.json) lists components and fixes.
No exceptions or waivers were applied.

## Owner acceptance

Use the [gap register](final_gap_register.csv) and [acceptance matrix](final_acceptance_matrix.csv).
Resolve the image findings, review existing CodeQL alerts, and run the
[RHEL 9 acceptance guide](../ELSM_RHEL_Acceptance_Guide.md) on an authorized
disposable VM. Independent hosts, reboot and crash persistence, a real SSH
backup/restore, and two Ansible applies remain unverified.
An alternating A/B/A comparison and Colab execution have not run.
