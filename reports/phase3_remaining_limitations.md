# Phase 3 remaining limitations

- RHEL 9/EL systemd installation, enforcing SELinux, firewalld, reboot, LVM/XFS, Apache and NFS checks remain NOT RUN. Ubuntu CI does not substitute for EL acceptance.
- The Python monitoring service remains single-host. No authenticated remote agent/registration or real multi-node demonstration was built.
- Alert and incident events remain database records; there is no outbound sender, delivery status, retry history, escalation policy or recovery webhook. Alertmanager has no active external receiver.
- Existing backup scripts remain separate. There is no SQLite online backup, safe restore workflow, corruption/rotation integration, or measured recovery time.
- Ansible roles were not refactored or applied; existing examples are not role-complete automation.
- Security analysis is source review and regressions, not penetration testing. There is no dependency/image vulnerability report, SBOM, per-user authorization, token rotation tool, or per-IP rate limit.
- The systemd credential and service restrictions have not been run on a Linux/systemd host.
- Performance measurements are short CI-runner tests. Synthetic inventory rows are not network-connected hosts. No multi-hour soak, CPU idle baseline, remote polling, notification latency, backup/restore timing or production capacity claim exists.
- No SLI/SLO error-budget calculator or meaningful long-window availability claim was added.
- CI retains a 90% package line-coverage gate; branch coverage is not measured and the requested 95% line target is not established.
- CI does not yet include Python lint/type analysis, full container/dependency scanning, notification and restore suites, Ansible lint/apply/idempotency, or EL integration.
- The Google Colab notebook is delivered but not executed; Colab evidence must come from an owner-run notebook session.
- No external notifications were sent, no main-branch change was made, and no merge was performed.
