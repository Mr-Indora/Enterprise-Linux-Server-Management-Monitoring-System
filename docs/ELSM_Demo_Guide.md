# Five-minute technical demonstration

Use a disposable Linux environment with Python 3.9 or newer, Git and curl.
Follow the [quick start](../README.md#getting-started) to create a temporary
database and start the loopback API. Keep the token private.

## 0:00–1:00 — Scope and architecture

Open the [architecture guide](architecture.md). Explain the administration
lab, the Python monitoring process, local SQLite and authenticated agents.
The optional Compose stack has separate exporter targets.

## 1:00–2:00 — Live telemetry

Open `http://127.0.0.1:8765/` and enter the temporary token.
Show host inventory and resource metrics. CPU rates may need a second sample.
Use `/api/hosts` with the bearer token from the quick start.

## 2:00–3:00 — Incident lifecycle

Show the incident route and explain periodic offline reconciliation.
An empty incident list is valid for a healthy demonstration.
Use the [hosted soak log](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448/job/154078641796)
for recorded offline and recovery behavior. Three agent processes ran on
one hosted Ubuntu runner.

## 3:00–4:00 — Backup and restore

Create a local archive and restore to a new temporary path using the
[CLI examples](../README.md#api-and-cli-examples).
Explain checksum validation and overwrite protection. The [push benchmark](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448/artifacts/17086683693)
used 250 synthetic rows.

## 4:00–5:00 — Evidence and limits

Open the [evidence index](../reports/FINAL_EVIDENCE_INDEX.md) and
[security results](../reports/final_security_scan_results.json).
The portable workflow passed. The image security gate failed with 179 HIGH
instances across 12 CVEs. RHEL 9 and independent-host acceptance remain open.
Stop the background processes using the quick-start instructions.
