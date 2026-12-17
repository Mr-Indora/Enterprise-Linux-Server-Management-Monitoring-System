# Security review

## Verified controls

The API uses bearer authentication for monitoring reads and node-specific
credentials for ingestion. Non-loopback binds require TLS configuration.
Input validation bounds payloads, timestamps, request sizes and worker concurrency.
Sensitive telemetry attributes are redacted before persistence.

Webhook delivery checks destination policy and DNS at delivery time,
pins resolved addresses, verifies TLS and refuses redirects and proxies.
Retry and lease state persists in SQLite. Backup and restore validate paths,
checksums and SQLite integrity. Restore refuses to overwrite an existing file.

Systemd units restrict privileges. Container settings and the optional
Compose deployment require operator review on the target host.
These controls do not constitute a penetration test.

## Scan results

The [push security run](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100501) and [PR security run](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986107208)
at revision `17da7376cf480372b015696614c4e7c356cad63e` failed the Trivy image gate.
CodeQL analysis, Gitleaks, Bandit, pip-audit, SBOM generation and Trivy
source/configuration checks passed. CodeQL reported no new alerts in changed
PR code. Existing branch alerts were not enumerated and require owner review.

Trivy reported 179 HIGH instances across 12 CVEs. Grafana 13.4.0 accounts
for 137 instances, Alertmanager v0.35.1 for 18, Prometheus v3.17.0 for 16,
and Node Exporter v1.13.1 for 8. Findings include Go standard-library and
golang.org/x/net versions, plus the previously reported Grafana and
Alertmanager components. The vulnerability database can change between runs.

See the [scan summary](../reports/final_security_scan_results.json) for
CVE counts and the [push scan log](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100501) for individual paths and fixes.
No finding was suppressed and the gate was not waived.
The owner must verify supported fixed images and rerun the scan.
