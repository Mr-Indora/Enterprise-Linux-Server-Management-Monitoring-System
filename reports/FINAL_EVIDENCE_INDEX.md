# ELSM evidence index

## Evidence revision

The latest verified revision is `17da7376cf480372b015696614c4e7c356cad63e`.
The monitoring implementation is unchanged since `314855c07b11c7d82c9a9359ee1fc512e5d348d4`. Documentation commits may follow this revision. Run results below refer to the
listed revision and do not certify later changes.

| Workflow | Result | Evidence |
|---|---|---|
| Portable push | PASS, six jobs | [Run 49986100448](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448) |
| Portable PR | PASS, six jobs | [Run 49986107268](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986107268) |
| Security push | FAIL, image gate | [Run 49986100501](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100501) |
| Security PR | FAIL, image gate | [Run 49986107208](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986107208) |

The security runs above used documentation revision `17da7376cf480372b015696614c4e7c356cad63e`. The
portable runs used the same revision. The earlier
[security push](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377519327)
reported 11 HIGH instances across six CVEs. The newer scan reported 179 HIGH
instances across 12 CVEs as the vulnerability database changed.

The security jobs passed CodeQL analysis, Gitleaks, Python analysis and dependency
audit, SBOM generation and Linux notebook execution. Trivy image scanning failed.
CodeQL reported no new alerts in changed PR code. Existing branch alerts were not enumerated.

## Downloadable evidence

| Artifact | Run | Contents |
|---|---|---|
| [Coverage](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448/artifacts/17085341832) | Push | JSON, XML and HTML; 86 tests, 1,520/1,599 statements, 484/528 branches |
| [Monitoring benchmark](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448/artifacts/17087375172) | Push | Synthetic 1–100 host workload summary and raw CSV |
| [Backup benchmark](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448/artifacts/17086683693) | Push | 250 synthetic rows, 14,842 bytes, 5.805ms backup, 1.971ms restore, integrity ok |
| [Soak log](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986100448/job/154078641796) | Push | 1,800 seconds, 8,679 successful pushes, zero API errors |
| [Dashboard](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49377537303/artifacts/16806216765) | PR | Genuine dashboard screenshot |
| [PR coverage](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986107268/artifacts/17084786716) | PR | Separate coverage artifact |
| [PR monitoring benchmark](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986107268/artifacts/17085644873) | PR | Separate benchmark workload |
| [PR backup benchmark](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49986107268/artifacts/17086788284) | PR | 14,845 bytes, 7.962ms backup, 2.701ms restore |

The push soak ran three authenticated client processes and one API on one Ubuntu
runner. CPU included the parent and waited child processes. Parent RSS grew
1,920 KiB; DB plus WAL grew 11,108,352 bytes. Offline detection took 1.869s and
recovery 0.139s with a two-second test threshold. These timings do not represent
the default freshness settings or independent machines.

## Repository summaries

- [Engineering assessment](final_engineering_report.md)
- [Acceptance matrix](final_acceptance_matrix.csv) and [gap register](final_gap_register.csv)
- [Weighted scorecard](final_scorecard.json) — internal assessment, 86.6/100
- [Coverage summary](coverage.json) and [test results](final_test_results.json)
- [Security findings](final_security_scan_results.json)
- [Notification](final_notification_delivery_results.json), [multi-agent](final_multinode_results.json)
  and [backup](final_backup_restore_results.json) summaries
- [Reliability](final_reliability_test_results.json) and [deployment](final_deployment_acceptance_results.json) summaries
- [Screenshot manifest](../docs/assets/screenshots/manifest.md)

## Historical outputs and generation

Phase reports and existing PDF/ZIP packages retain their original results.
The legacy `generate_final_release_artifacts.py` generates historical material
and overwrites current-facing outputs. Do not run it over this checkout to refresh
the current assessment. Use the linked CI artifacts and summaries for current results.
No historical raw artifact was rewritten.

## Release boundary

Release remains blocked by image findings and missing target acceptance.
Linux Jupyter execution does not establish Colab or RHEL validation.
See the [owner acceptance guide](../ELSM_RHEL_Acceptance_Guide.md).
