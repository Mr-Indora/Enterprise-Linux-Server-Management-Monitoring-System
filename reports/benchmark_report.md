# Benchmark report

Workload: `elsm plan`, which renders ten static plan entries and persists private text/JSON reports plus a summary log. This workload is safe and does not configure a host. Both revisions used the same Windows 11 host and Python 3.12.16. The initial sequential pilot used 25 runs per revision; an alternating rerun used 12 runs per revision to reduce order effects. Raw summaries are in [`benchmark_results.csv`](benchmark_results.csv).

The alternating rerun measured a main-branch median of 153.56 ms (approximate p95 535.92 ms, range 81.50–707.70 ms) and a feature-branch median of 1,834.65 ms (approximate p95 3,089.35 ms, range 669.20–3,360.30 ms). The large spread and apparent gap are not explained by the code path, which does not use the new timeout or Bash probe. The cause was not isolated, and this Windows filesystem/process-launch result is not a representative RHEL benchmark. It is recorded as an inconclusive observation, not a performance improvement or a confirmed regression. Repeat on Linux with controlled runtime and report-storage conditions before drawing conclusions.

No CPU, memory, monitoring, backup, restore, concurrency, or fleet-load benchmark was performed. No business impact is claimed.
