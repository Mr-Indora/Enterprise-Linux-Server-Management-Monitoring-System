# Final ELSM Evidence Index

This package separates verified evidence from missing target-environment evidence. Latest repository head: `7fb67a24e467e4077b17397266a5eb45424d8ae1`.

## Available in this repository

- `ELSM_Final_Validation.ipynb` — owner-runnable, non-privileged notebook; **not executed in Colab**.
- `ELSM_RHEL_Acceptance_Guide.md` and `tests/manual/rhel9-monitoring-acceptance.sh` — staged owner workflow; **RHEL target acceptance not run**.
- `ELSM_Resume_and_Portfolio.md`, final engineering report, 100 interview Q&A, acceptance/gap registers, scorecard, and machine-readable test/security/notification/multinode/backup/reliability/deployment summaries.
- PDF guides in `output/pdf/`.
- `reports/final_backup_restore_results.json` — one verified 250-row synthetic Windows run; not production performance or RPO/RTO evidence.

## Hosted evidence

GitHub Actions run 49: https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49213369073

The run passed Python compatibility (3.9–3.12), portable tests, live Linux smoke, agent-process integration, monitoring benchmark, and backup/restore benchmark. It uploaded `elsm-phase3-coverage-evidence`, `elsm-phase3-monitoring-benchmark`, and `elsm-phase3-backup-restore-benchmark`. The coverage gate failed at 85.4003% lines (1088/1274) and 72.0930% branches (310/430), below 95%/85%.

## Not present as fabricated evidence

No vulnerability scanner report or SBOM was generated. Outbound notification firing/recovery delivery was not verified. No independent multi-host result, RHEL reboot result, Colab execution, long soak/load report, authentic dashboard screenshot from this final run, or raw local coverage XML is claimed. Download the linked workflow artifacts for the raw hosted coverage and benchmark files.

