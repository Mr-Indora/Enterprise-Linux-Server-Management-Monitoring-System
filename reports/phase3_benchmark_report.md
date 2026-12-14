# Phase 3 monitoring benchmark report

## Method

Run 31 (workflow run 49159515355) ran on GitHub-hosted Ubuntu, reported platform `Linux-7.0.0-1020-azure-x86_64-with-glibc2.43`, Python 3.12.16. The live local collector had three warm-up calls followed by 30 measured collections. Each synthetic inventory workload used 25 authenticated API requests (8 concurrent workers), five inserted samples per synthetic row, and 25 history queries. The six SQLite inventories were 1, 5, 10, 25, 50 and 100 rows. Temporary databases were used. No real remote nodes were contacted.

The raw per-iteration CSV, JSON summary and SVG chart are in the GitHub Actions artifact [run 31 benchmark bundle](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49159515355). Artifact name: `elsm-phase3-monitoring-benchmark`. The dashboard screenshot is a separate artifact in the same run.

## Live collector

- 30 measured iterations; median 5.957 ms; p95 6.365 ms; min 5.875 ms; max 6.555 ms.
- Process CPU during this short collection loop: 100.01%. This is CPU while actively collecting, not idle monitoring overhead.
- Maximum RSS: 27,556 KiB.
- No collector errors were returned.

## API and storage workloads

| Synthetic inventory rows | API p50 ms | p95 ms | p99 ms | Throughput req/s | Errors | Insert median ms | History p95 ms | DB bytes | Retention cleanup ms |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 6.771 | 8.441 | 9.026 | 1007.70 | 0/25 | 1.294 | 0.410 | 77,824 | 2.057 |
| 5 | 7.448 | 8.108 | 8.902 | 956.70 | 0/25 | 1.354 | 0.388 | 90,112 | 2.083 |
| 10 | 7.581 | 8.912 | 9.475 | 936.83 | 0/25 | 1.357 | 0.392 | 98,304 | 33.531 |
| 25 | 8.871 | 9.970 | 10.573 | 823.72 | 0/25 | 1.342 | 0.395 | 176,128 | 16.372 |
| 50 | 11.226 | 11.633 | 12.651 | 637.23 | 0/25 | 1.343 | 0.433 | 274,432 | 3.475 |
| 100 | 15.353 | 16.039 | 17.622 | 480.33 | 0/25 | 1.260 | 0.412 | 458,752 | 4.515 |

Five samples per synthetic row; database size includes SQLite sidecar files at measurement time. Retention cleanup timings vary with runner I/O and should not be treated as stable capacity estimates.

## Snapshot query observation

Run 27, before batching the latest-sample lookup, measured 100-row API p95 at 329.441 ms. Run 31, with a single SQLite snapshot query, measured 16.039 ms p95 under the same nominal request count and benchmark settings. This is a large observed difference and is consistent with removing per-host transactions. The runs were separate hosted-runner executions, however, and were not a paired randomized A/B test; report it as an encouraging observation, not a causal or guaranteed performance improvement. The 1-row p95s were 9.029 ms and 8.441 ms respectively.

The historical safe-plan benchmark is unrelated to monitoring performance: run 31 measured feature median 64.03 ms and p95 264.51 ms versus main median 64.02 ms and p95 64.37 ms. The median is effectively unchanged and the tail is noisy; no performance claim is made from this benchmark.

## Boundaries

This does not measure idle overhead, network polling across independent hosts, alert-detection or notification latency, backups/restores, saturation, multi-hour soak, or production SLOs. The synthetic rows are database/API workload fixtures, not containers, virtual machines or physical servers. Results are one hosted runner observation.

