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

The [push security run](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377519327)
and [PR security run](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377537345)
failed the Trivy image gate. CodeQL analysis, Gitleaks, Bandit, pip-audit,
SBOM generation and Trivy source/configuration checks passed.
CodeQL reported no new alerts in changed PR code. Existing branch alerts
were not enumerated and require owner review.

The image scan reported 11 HIGH instances across six CVEs.
Grafana 13.4.0 accounts for nine instances involving BusyBox, OpenSSL and
its bundled Tempo datasource. Alertmanager v0.35.1 accounts for two
instances of CVE-2026-78661 in golang.org/x/net.
See the [scan summary](../reports/final_security_scan_results.json) for
individual CVEs and fixed package versions.

No finding was suppressed and the gate was not waived.
The owner must verify supported fixed images and rerun the scan.
