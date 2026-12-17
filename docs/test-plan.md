# Testing and CI

Evidence revision `314855c07b11c7d82c9a9359ee1fc512e5d348d4`.
The [portable push](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377519566)
and [portable PR](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377537303)
passed all six jobs. The security workflows have a failed image gate.

| Check | Status | Scope and evidence |
|---|---|---|
| Python unit tests | PASS | Python 3.9–3.12 compatibility and portable suite |
| Monitoring coverage | PASS | 86 tests, 95.0594% statements and 91.6667% branches; [raw artifact](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377519566/artifacts/16803395590) |
| Bash syntax | PASS | Portable workflow syntax checks |
| Linux runtime | PASS | Hosted Ubuntu smoke checks |
| Authenticated API | PASS | Local integration and validation tests |
| Multi-agent lifecycle | PARTIAL | Three client processes on one runner |
| Notification lifecycle | PASS | Isolated loopback firing, retry and recovery tests |
| Backup scheduler | PASS | Local rotation and injected failure checks |
| Backup and restore | PASS | Synthetic SQLite integrity benchmark |
| Compose and dashboard | PASS | Hosted integration and dashboard screenshot |
| Ansible syntax and lint | PASS | Syntax check and offline lint |
| Ansible target idempotency | BLOCKED | No disposable target applied twice |
| Security scans | PARTIAL | [Push](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377519327) and [PR](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377537345) failed Trivy image gate |
| Notebook | PASS | Linux Jupyter/nbconvert execution |
| RHEL 9 acceptance | BLOCKED | No authorized disposable VM |
| Google Colab | NOT RUN | Linux notebook execution does not establish Colab validation |

## Local checks

```sh
python3 -m unittest discover -s tests/unit -p 'test_monitoring*.py' -v
python3 -m unittest discover -s tests/unit -p 'test_automation_cli.py' -v
python3 -m unittest discover -s tests/integration -p 'linux_monitoring_smoke.py' -v
```

Run Linux-specific tests on Linux. The [portable workflow](../.github/workflows/ci.yml)
defines the coverage gates and integration steps. The
[security workflow](../.github/workflows/security.yml) defines scan policy.
See the [acceptance matrix](../reports/final_acceptance_matrix.csv) for limits.
