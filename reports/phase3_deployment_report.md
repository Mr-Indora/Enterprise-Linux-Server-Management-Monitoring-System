# Phase 3 deployment report

## Delivery

Added `deploy/systemd/elsm-monitor.service` and `elsm-api.service`, an installer with a dedicated `elsm` system account, config/database paths, systemd credential token provisioning, least-privilege filesystem settings, restart-on-failure, and rollback to the prior application checkout on activation failure. The API unit listens on loopback. `uninstall.sh` retains configuration and history by default; deleting those paths requires explicit `--purge-data`. Application rollback copies are bounded to the three newest versions.

The installer validates Python >=3.10 and the configuration, copies only the `elsm` package into `/opt/elsm`, and preserves existing configuration, token and database on upgrade. Systemd restrictions are designed to retain required read access to procfs and service-state checks while allowing database writes under `/var/lib/elsm`.

## Runtime validation

Ubuntu CI verifies Python source and shell syntax, not these EL systemd units. This Windows environment has no Python, Bash, Docker or Linux systemd runtime. No RHEL 9, Rocky or Alma machine was available. The expanded acceptance script is gated to RHEL 9, requires root, refuses pre-existing ELSM service paths, and is intended only for a disposable VM.

| Check | Status |
|---|---|
| Installer/uninstaller source review | STATICALLY REVIEWED |
| EL systemd unit execution | NOT RUN |
| Dedicated account and actual file permissions | NOT RUN |
| Restart and SIGKILL recovery on EL | NOT RUN |
| Reboot persistence | NOT RUN |
| SELinux enforcing compatibility | NOT RUN |
| Firewalld change/remote-access validation | NOT RUN; installer does not alter firewall |
| TLS certificate service configuration | NOT RUN; installed API is loopback-only |
| Apache/NFS interaction | NOT RUN |
| LVM/XFS acceptance | NOT RUN |

The installer and scripts do not format disks, change an active firewall, disable SELinux, or alter SSH configuration. These deployment results must not be described as a successful RHEL deployment.
