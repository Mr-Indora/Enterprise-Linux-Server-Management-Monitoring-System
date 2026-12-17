# Architecture

ELSM combines a Linux administration lab with a Python monitoring modular monolith.
The monitoring process uses standard-library HTTP, threading and SQLite.
The lab remains a collection of operator-controlled procedures and validation scripts.

## System overview

```mermaid
flowchart LR
    H["Linux hosts"] --> C["Read-only collectors"]
    C --> L["Local engine"]
    C --> A["Agent CLI"]
    A -->|"Node bearer token"| P["API authentication and validation"]
    P --> S[("SQLite")]
    L --> S
    S --> R["Periodic availability reconciliation"]
    R --> I["Incident state"]
    L --> I
    P --> I
    I --> O["Persistent outbox"]
    O --> W["Webhook worker"]
    W --> E["Allowed destination"]
    S --> V["Read API and metrics"]
    V --> D["Dashboard"]
    S --> B["Backup and restore CLI"]
```

Collectors read procfs, filesystem statistics and configured service state.
Local collection writes to the store. Remote agents submit bounded observations
using node-specific tokens. The API validates identity, timestamps and payload shape.
The store persists samples and incident transitions in SQLite.

The API process runs availability reconciliation periodically.
Inventory reads do not create or resolve incidents.
The monitoring engine also evaluates configured thresholds during collection.
Webhook delivery uses a persistent outbox and a separately bounded worker.

## Ingestion sequence

```mermaid
sequenceDiagram
    participant A as Agent CLI
    participant P as API
    participant S as SQLite store
    participant I as Incident evaluation
    participant D as Dashboard
    A->>A: Collect Linux observations
    A->>P: POST telemetry with node token
    P->>P: Authenticate and validate identity and payload
    P->>S: Persist accepted sample
    P->>I: Evaluate thresholds and availability
    I->>S: Record incident transitions and outbox events
    P-->>A: Return response
    D->>P: Request authenticated history
    P->>S: Read stored observations
    P-->>D: Return JSON
```

The diagram describes logical responsibilities. They execute within the API process
and its store operations. The dashboard does not control incident transitions.

## Incident lifecycle

```mermaid
stateDiagram-v2
    [*] --> Healthy
    Healthy --> Firing: Threshold or offline condition
    Firing --> Queued: Persist incident and event
    Queued --> Delivered: Worker succeeds
    Queued --> Queued: Retry within bounds
    Queued --> Failed: Retry limit reached
    Delivered --> Resolved: Healthy observation
    Failed --> Resolved: Healthy observation
    Resolved --> Healthy: Record recovery and queue notification
```

Availability checks run without dashboard traffic. The worker checks allowed
webhook destinations at delivery time, pins resolved addresses and verifies TLS.
Delivery failures and leases persist across process restarts.

## Backup and recovery

```mermaid
sequenceDiagram
    participant T as systemd timer
    participant B as Backup script
    participant S as SQLite
    participant A as Archive directory
    participant R as Restore CLI
    T->>B: Start scheduled backup
    B->>S: Online backup
    B->>A: Publish verified archive
    B->>A: Apply scoped retention
    Note over B,A: Optional operator-configured SSH transfer
    R->>A: Read archive and validate checksum
    R->>S: Restore to a new database path
    R->>S: Check SQLite integrity
```

The backup CLI uses an online SQLite backup and creates a checksummed ZIP archive.
Restore refuses an existing destination. The administration lab also has a separate
filesystem backup runbook. Review the [backup runbook](backup-restore-runbook.md)
for the distinction and operator safeguards.

## Deployment topology

```mermaid
flowchart TB
    subgraph Lab["RHEL administration lab"]
        L["Operator runbooks and validation"]
    end
    subgraph Monitor["Monitoring host"]
        C["Collector and API systemd units"]
        S[("Local SQLite")]
        C --> S
        T["Backup timer"] --> S
    end
    subgraph Agents["Intended remote hosts"]
        A["Authenticated agent CLI"]
    end
    A -->|"HTTPS when remote"| C
    subgraph Optional["Optional Compose stack"]
        N["Node Exporter"] --> P["Prometheus"]
        P --> G["Grafana"]
        P --> M["Alertmanager"]
    end
    subgraph CI["Actual hosted CI topology"]
        R["One Ubuntu runner"]
        R --> X["Three client processes and local API"]
    end
```

The optional Compose stack scrapes configured exporter targets and Prometheus itself.
Grafana queries Prometheus, and Prometheus sends alerts to Alertmanager.
The default configuration does not scrape the ELSM API.
The intended remote topology remains an owner acceptance item.
CI used separate processes on one runner.

## Source map

| Component | Responsibility |
|---|---|
| [collectors.py](../elsm/monitoring/collectors.py) | Read Linux counters, filesystems and configured service state. |
| [config.py](../elsm/monitoring/config.py) | Validate settings, thresholds and paths. |
| [engine.py](../elsm/monitoring/engine.py) | Schedule collection and evaluate observations. |
| [store.py](../elsm/monitoring/store.py) | Persist samples, incidents, outbox and backup records. |
| [alerts.py](../elsm/monitoring/alerts.py) | Evaluate threshold severity and alert transitions. |
| [api.py](../elsm/monitoring/api.py) | Authenticate requests, validate ingestion and serve reads. |
| [webhooks.py](../elsm/monitoring/webhooks.py) | Restrict destinations and deliver queued notifications. |
| [backup.py](../elsm/monitoring/backup.py) | Create and validate archives and restore to a new path. |
| [cli.py](../elsm/monitoring/cli.py) | Start collection, API, agent and backup commands. |
| [Dashboard](../elsm/monitoring/dashboard/index.html) | Render authenticated API data in the browser. |
| [Administration CLI](../bin/elsm) | Run safe checks and produce deployment plans. |
| [Configuration](../config/monitoring.json) | Define collection intervals, limits and thresholds. |
| [Systemd](../deploy/systemd/) | Provide service units, timer and installation scripts. |
| [Observability](../deploy/observability/) | Configure optional Compose services. |
| [Ansible role](../ansible/roles/elsm_monitor/) | Install and configure monitoring on an authorized target. |
| [Benchmarks](../benchmarks/) | Run bounded synthetic and process-level measurements. |
| [Tests](../tests/) | Exercise unit, integration, static and manual acceptance paths. |

SQLite keeps state local and simplifies recovery for a small deployment.
The API bounds request sizes and concurrent workers. Per-node tokens limit
which identity an agent may submit. Operators control deployment and credentials.
See the [monitoring guide](monitoring-v2.md) for runtime configuration.
