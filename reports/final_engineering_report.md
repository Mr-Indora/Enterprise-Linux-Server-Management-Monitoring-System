# ELSM final engineering and release assessment

Latest evidence revision `17da7376cf480372b015696614c4e7c356cad63e`, verified 2026-12-17 UTC.
Release decision **BLOCKED**. The internal weighted assessment remains 86.6/100.
See the [scorecard](final_scorecard.json) for the unchanged rubric and weights.

## Verification

The [portable push](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448) and [portable PR](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986107268)
passed all six jobs. Monitoring tests passed 86 cases. Coverage was 95.0594%
statements (1,520/1,599) and 91.6667% branches (484/528). Gates remain 95% and 85%.
The [raw coverage artifact](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448/artifacts/17085341832)
contains JSON, XML and HTML.

Linux Jupyter validation, Bash syntax, Ansible syntax and offline lint passed.
The [evidence index](FINAL_EVIDENCE_INDEX.md) links the workflow artifacts.
No Colab execution or Ansible target apply is claimed.

## Operational evidence

The [push soak log](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448/job/154078641796) records
1,800 seconds, 8,679/8,679 authenticated submissions and zero API errors.
CPU was 53.956% for the parent and waited children. Parent RSS increased from
28,976 to 30,896 KiB. DB plus WAL increased from 94,208 to 11,202,560 bytes.
Three CLI client processes and the API shared one Ubuntu runner.

Offline detection took 1.869s and recovery 0.139s with a two-second test
threshold and no inventory polling. These timings do not describe the default
freshness settings. The [multi-agent summary](final_multinode_results.json)
records per-node counts.

Loopback webhook tests cover firing, recovery, deduplication, bounded retries,
timeouts, restart leases, DNS/IP restrictions, proxy bypass, TLS verification
and redirect refusal. External delivery was not tested.

The scheduled backup test verified rotation and an injected local failure
incident. The [push backup benchmark](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448/artifacts/17086683693)
used 250 synthetic rows. Its 14,842-byte archive took 5.805ms to back up and
1.971ms to restore, with SQLite integrity check ok. No production RPO/RTO is implied.

## Security

The [push security](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100501) and [PR security](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986107208)
workflows failed at the Trivy image gate. CodeQL analysis, Gitleaks, Bandit,
pip-audit, SBOM generation and Trivy source/config checks passed.
CodeQL reported no new alerts in changed PR code. Existing branch alerts
require owner review.

The security scans at documentation revision `17da7376cf480372b015696614c4e7c356cad63e` reported 179 HIGH
instances across 12 CVEs. Grafana 13.4.0 accounted for 137, Alertmanager
v0.35.1 for 18, Prometheus v3.17.0 for 16 and Node Exporter v1.13.1 for 8.
New Go standard-library and golang.org/x/net findings increased the count
relative to the implementation-revision scan. The [scan summary](final_security_scan_results.json)
lists CVE counts and fixed versions. No exceptions or waivers were applied.

## Owner acceptance

Use the [gap register](final_gap_register.csv) and [acceptance matrix](final_acceptance_matrix.csv).
Resolve the image findings, review existing CodeQL alerts, and run the
[RHEL 9 acceptance guide](../ELSM_RHEL_Acceptance_Guide.md) on an authorized
disposable VM. Independent hosts, reboot and crash persistence, a real SSH
backup/restore, and two Ansible applies remain unverified.
An alternating A/B/A comparison and Colab execution have not run.
