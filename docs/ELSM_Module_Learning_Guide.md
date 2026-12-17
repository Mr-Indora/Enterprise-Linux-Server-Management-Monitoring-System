# ELSM module learning guide

Start with the [architecture diagrams](architecture.md) and follow one sample
from collection through persistence and incident evaluation.

| Source | Read to understand |
|---|---|
| [collectors.py](../elsm/monitoring/collectors.py) | Linux counters and service collection |
| [config.py](../elsm/monitoring/config.py) | Configuration validation and thresholds |
| [engine.py](../elsm/monitoring/engine.py) | Collection scheduling and evaluation |
| [store.py](../elsm/monitoring/store.py) | SQLite schema, history and state transitions |
| [alerts.py](../elsm/monitoring/alerts.py) | Threshold severity and alert evaluation |
| [api.py](../elsm/monitoring/api.py) | Authentication, bounded routes and ingestion |
| [webhooks.py](../elsm/monitoring/webhooks.py) | Destination validation and delivery |
| [backup.py](../elsm/monitoring/backup.py) | Online backup and safe restore |
| [cli.py](../elsm/monitoring/cli.py) | Process startup and command arguments |
| [Dashboard](../elsm/monitoring/dashboard/index.html) | Browser rendering and API requests |

## Follow the tests

Run `python3 -m unittest discover -s tests/unit -p 'test_monitoring*.py' -v`
from the repository root on Linux. Compare a validation test with the matching
source function. Use temporary SQLite databases for experiments.

## Operations and boundaries

[bin/elsm](../bin/elsm) orchestrates administration checks and plans.
[Systemd files](../deploy/systemd/) define service and timer behavior.
The [Ansible role](../ansible/roles/elsm_monitor/) prepares a managed target.
[Benchmarks](../benchmarks/) provide bounded measurements and a process soak.

The [evidence index](../reports/FINAL_EVIDENCE_INDEX.md) records which checks
ran on hosted Linux. Target deployment, reboot and independent-host checks
remain owner acceptance tasks.
