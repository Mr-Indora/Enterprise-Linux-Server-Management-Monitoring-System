# Phase 3 reliability and failure review

## Corrections and tested scenarios

- A collector cycle that overruns its configured period now skips missed time slots instead of immediately running repeated catch-up cycles. The mocked-clock regression verifies a future wait is scheduled.
- Collector exceptions still become degraded samples. SQLite, alert-evaluation, or retention failures are caught at the loop boundary; retry delays grow from one second to a 30-second ceiling. An injected store failure regression verifies a later cycle runs.
- SQLite setup and `BEGIN` now live inside the transaction cleanup scope. An interrupted transaction rolls back. A corrupt database raises an error and its bytes remain unchanged rather than being replaced.
- The Linux integration test performs real local collection and persistence. The CI benchmark exercises bounded synthetic database/API inventories from 1 to 100 rows.
- API worker count and sockets have a configured limit. A partial-header slow client is allowed to time out and does not prevent the next request from succeeding.

## Fault scenarios not run

Database disk-full, filesystem permission loss after startup, power loss, SQLite WAL corruption under active load, CPU/memory pressure, API TLS handshake saturation, notification receiver failure, backup archive corruption, monitoring service reboot recovery on EL, and multi-node disconnection/reconnection were not executed. They remain outstanding failure campaigns.

## Operational behavior

Readiness returns HTTP 503 when no successful collection exists, the newest sample is stale, the collection is degraded, or storage cannot be queried. Liveness remains available while the API process is serving. If the monitoring process cannot write to SQLite, it remains alive and retries with bounded backoff; readiness eventually degrades as the last successful sample ages.

Systemd uses `Restart=on-failure` and persistent enablement. This is a source-level deployment design only until run on a supported EL host. A manual acceptance script includes controlled SIGKILL recovery and restart persistence, but actual reboot persistence is explicitly NOT RUN.
