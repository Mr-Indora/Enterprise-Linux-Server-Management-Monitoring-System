# ELSM portfolio notes

## Project summary

ELSM combines a Linux administration lab with a Python monitoring modular monolith.
The service collects Linux observations, accepts authenticated node telemetry,
and stores history, incidents and notification state in SQLite.
An optional systemd installation and Ansible role support operator-managed deployment.

## Engineering choices

The standard-library HTTP server and bounded workers keep the monitoring
runtime small. Per-node credentials restrict ingestion identity. Periodic
reconciliation detects offline nodes without dashboard requests.
A persistent outbox tracks webhook delivery attempts and recovery events.
Online SQLite backups are checked before restore to a fresh destination.

The optional Compose stack uses Node Exporter, Prometheus, Grafana and
Alertmanager. Its default targets do not include the ELSM API.

## Verified results

The [evidence index](reports/FINAL_EVIDENCE_INDEX.md) identifies tested revision
`17da7376cf480372b015696614c4e7c356cad63e`. The portable workflow passed all six jobs on push and PR.
The monitoring suite passed 86 tests with 95.0594% statement and 91.6667%
branch coverage. A 30-minute single-runner soak recorded 8,679 successful
submissions and zero API errors. The [push benchmark](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448/artifacts/17086683693)
restored 250 synthetic rows with an integrity check of ok.

## Reproduce locally

Follow the [disposable quick start](README.md#getting-started) and
[five-minute demonstration](docs/ELSM_Demo_Guide.md).
The [module guide](docs/ELSM_Module_Learning_Guide.md) connects source files to tests.

## Validation boundaries

Three client processes and the API shared one Ubuntu runner.
Container scanning failed on 179 HIGH instances across 12 CVEs.
RHEL 9 acceptance, independent machines, real off-host SSH restore and
Ansible target idempotency remain unverified. Linux Jupyter execution
does not establish Colab or RHEL acceptance.
The [release assessment](reports/final_engineering_report.md) remains blocked.
