# Phase 3 architecture and trust boundaries

The platform remains a small Python modular monolith. Prometheus/Grafana/Alertmanager/Node Exporter are an optional Compose observability stack. They are not substitutes for authenticated Python agent registration, a delivery integration, or RHEL host validation.

## Local data flow

```mermaid
flowchart LR
  OS[Linux procfs and service state] --> C[SystemCollector]
  C --> E[MonitoringEngine]
  E --> A[Threshold evaluation]
  E --> S[(SQLite MetricsStore)]
  A --> S
  S --> API[Authenticated bounded API]
  API --> UI[Dashboard]
  API --> P[Prometheus exposition]
  P --> PROM[Prometheus]
  PROM --> G[Grafana]
  PROM --> AM[Alertmanager configuration]
```

The Python collector samples the local machine. The API reads the local SQLite store, applies token authentication and response bounds, and exposes health, history, incident and metrics routes. The Prometheus endpoint exports the bounded registered inventory and each host's latest snapshot. In the current Python service, that inventory is local; it does not poll remote machines.

## Deployment and security boundary

```mermaid
flowchart TB
  OP[Operator] -->|root install/upgrade| INST[deploy/systemd installer]
  INST -->|systemd credentials| API[elsm-api.service, loopback]
  INST --> MON[elsm-monitor.service]
  API -->|read/write limited| DB[( /var/lib/elsm SQLite )]
  MON --> DB
  API -->|read-only host metrics| PROC[/proc and service state/]
  OP -->|local bearer token| API
  PROM[Prometheus stack] -->|scrape with configured token| API
```

The service design uses a dedicated account and systemd restrictions; the API service binds loopback by default. The installer does not configure a firewall or TLS proxy. A shared bearer token is loaded from the systemd credential directory. Token rotation, per-user authorization, external TLS termination and SELinux policy compatibility require local operational work and have not been validated on RHEL.

## Failure handling

```mermaid
sequenceDiagram
  participant Scheduler
  participant Collector
  participant Store as SQLite store
  participant Alert as Alert evaluator
  Scheduler->>Collector: collect with bounded interval
  Collector-->>Scheduler: sample plus isolated collector errors
  Scheduler->>Store: persist sample transaction
  alt storage or alert failure
    Store-->>Scheduler: exception
    Scheduler->>Scheduler: log and retry with bounded backoff
  else sample persisted
    Scheduler->>Alert: evaluate thresholds
    Alert->>Store: record/update/resolve incident
  end
```

Notification delivery is not shown because it is not implemented. Records called notification events in SQLite represent lifecycle events; they do not prove external delivery.
