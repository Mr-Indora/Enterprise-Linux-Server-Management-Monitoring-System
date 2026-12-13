# Phase 3 multi-node monitoring assessment

## Implemented

The local inventory now has a 1,000-host hard cap, freshness-aware states, last-seen timestamps and age gauges. Prometheus exposition reads one bounded inventory snapshot and does not silently stop at 200 rows. The dashboard reports online, stale, and offline based on sample age. The optional Prometheus file service discovery continues to support operator-managed Node Exporter targets.

## Not implemented

The Python ELSM API still collects the local machine only. There is no remote agent protocol, authenticated node registration, stable operator-managed enrollment, host identity credential, bounded remote polling, retry policy, centralized per-node service/incident state, or duplicate-registration workflow. Prometheus file discovery is separate from the Python SQLite host inventory.

## Evidence boundary

CI tests create 205 synthetic SQLite host rows to verify complete bounded exposition. The performance benchmark creates 1, 5, 10, 25, 50 and 100 synthetic host rows for API/SQLite load. These are not processes, containers, virtual machines or independent Linux hosts. The live Linux test and Node Exporter stack validate one hosted Ubuntu host. No three-node end-to-end demonstration or disconnection/reconnection test was performed.
