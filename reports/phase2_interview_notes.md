# Phase 2 interview notes

## How is collection implemented?

The first release uses a standard-library Python modular monolith. Linux procfs provides CPU, memory, load, network counters, process information, and uptime; filesystem APIs provide space and inode metrics; configured systemd unit names are validated and passed as fixed subprocess arguments. Counter rates need two samples. Collector failures are recorded independently so one missing proc file or service does not discard the other metrics.

## Why SQLite and what are its limits?

SQLite keeps installation small and supports local history, indexes, WAL, short transactions, and schema versioning. It fits a single monitoring process or small host. It is not a distributed database or a high availability storage layer; deployment scale and contention need measurement before a different backend is justified.

## How are alerts represented?

Threshold evaluation creates an active alert and an incident, deduplicates repeated samples, records repeat notifications only after a cooldown, and records recovery/resolution when evidence returns to normal. Missing metrics and unknown service states do not falsely resolve an incident. Notification events are stored but no external delivery integration is configured.

## What prevents the API from becoming a remote shell?

The HTTP API exposes only GET routes. It authenticates data reads with a bearer token, binds to loopback by default, requires TLS for remote binds, validates host IDs and pagination, and returns structured errors. It has no request-triggered command or host mutation path. The dashboard's inline resources receive per-response CSP nonces.

## How does multi-host support work?

Prometheus file-based service discovery can list multiple authorized Node Exporter targets; Prometheus performs concurrent scraping and exposes target health. The supplied local stack was run against its local Node Exporter. The Python collector/API still collect a single local host, and remote fleet connectivity/offline reporting was not demonstrated.

## What was verified?

The latest Ubuntu 26.04.1/Python 3.12.16 GitHub Actions run passed 20 existing CLI tests, 17 monitoring/API/CLI tests, a live Linux collector-to-SQLite smoke test, 92% monitoring package line coverage, dashboard rendering through headless Chromium, Prometheus/Alertmanager config checks, and a live Compose scrape/query/Grafana dashboard check. The screenshot and benchmark are run artifacts. RHEL 9 remains unverified.

## What does the benchmark show?

Twenty-five randomized alternating runs of the same safe `elsm plan` workload measured 64.10 ms median on main and 64.06 ms on the feature branch. That does not reproduce the previous Windows gap. It is a plan-command microbenchmark; it says nothing about monitoring overhead, backup/restore speed, or fleet capacity.

## What remains before enterprise deployment?

Run the provided acceptance script on a disposable RHEL 9 host. Review systemd ownership, firewall/SELinux policy, TLS certificate lifecycle, secrets, database backup/restore, rate/connection limits, notification delivery, and external Node Exporter access. Add only after a measured need: multi-host orchestration in ELSM, fleet-level offline state, backup verification/restore metrics, and Ansible roles.

