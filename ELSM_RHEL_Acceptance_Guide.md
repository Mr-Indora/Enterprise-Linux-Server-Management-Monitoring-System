# ELSM RHEL 9 Owner Acceptance Guide

**Status: BLOCKED / NOT RUN.** No authorized disposable RHEL 9 VM was available for this evidence run. Ubuntu CI, a container, or the Jupyter runner is not RHEL acceptance.

Use only an owner-authorized disposable RHEL 9 VM with a recoverable snapshot and console access. Record the PR branch commit SHA. Keep SELinux enforcing and firewalld active. Never run storage changes against an unverified disk. Review `tests/manual/rhel9-monitoring-acceptance.sh` before execution.

## 1. Environment and interpreter

Record `cat /etc/redhat-release`, `uname -a`, `python3 --version`, `getenforce`, `systemctl is-active firewalld`, `lsblk -f`, `findmnt`, boot ID and disk/memory inventory. Confirm the selected supported interpreter and paths used by installer, CLI and systemd agree. Do not replace system Python or alter the host's default interpreter.

## 2. Install and pre-reboot acceptance

1. Take the VM snapshot; save the full branch SHA and sanitized command log.
2. Review and run the script help: `sudo bash tests/manual/rhel9-monitoring-acceptance.sh --help` (or its usage form shown by the checked-out revision).
3. Run `sudo bash tests/manual/rhel9-monitoring-acceptance.sh pre-reboot`.
4. Preserve the script's staged state and the pre-reboot report. Verify the dedicated service account, ownership/modes, credential permissions, API readiness/authentication, fresh sample, enabled units and selected Python executable.
5. Check `getenforce` remains `Enforcing`; inspect audit denials rather than disabling SELinux. Review firewalld rules and confirm the default API bind is loopback. For remote TLS, use a test certificate and verify certificate validation; do not expose an unauthenticated service.

The script must not reboot the VM automatically. The owner decides whether to reboot after reviewing the staged evidence.

## 3. Manual reboot and persistence

From the VM console, reboot manually only after pre-reboot evidence is saved. After startup, record boot ID and run:

```sh
sudo bash tests/manual/rhel9-monitoring-acceptance.sh post-reboot
systemctl --no-pager --full status elsm-monitoring.service
systemctl --no-pager --full status elsm-backup.timer
journalctl -u elsm-monitoring.service -b --no-pager
```

Verify boot ID changed, units are enabled/active as expected, database and config persist, API requires authentication and a fresh sample is written after boot. Keep `/var/tmp/elsm-rhel9-acceptance-report.json` or the exact report path emitted by the script, with secrets and personal/host identifiers sanitized.

## 4. Crash recovery

Perform this only in the disposable VM after snapshot and explicit operator review. Capture the currently running service PID immediately before the script's SIGKILL step. Verify the systemd restarted PID differs from that captured PID and the restarted service writes a fresh database sample. An unrelated manual restart or a PID captured before a previous restart is not crash-recovery evidence. Preserve timestamps, PID values, journal excerpt and sample timestamp.

## 5. Enterprise Linux lab acceptance

Run `python3 bin/elsm --help`, `python3 bin/elsm plan`, `python3 bin/elsm all --profile test`, `python3 bin/elsm validate`, `python3 bin/elsm status`, `bash tests/static/check-shell.sh`, and the relevant unit/smoke tests. Record each as PASS, FAIL, BLOCKED or NOT RUN.

- **LVM/XFS:** inspect `lsblk -f`, `pvs`, `vgs`, `lvs`, `findmnt`; only use an explicitly verified disposable data disk. Verify mount persistence without formatting an unknown device.
- **Apache:** install/configure only through the reviewed project procedure; check local HTTP response and approved lab-network reachability. Keep SELinux enforcing and inspect file contexts/AVCs.
- **NFS (optional):** use a second disposable VM; verify export/client behavior and root squashing. Do not open public access.
- **Backup and restore:** verify scheduled timer/service and logs, archive checksum, retention and restore into a new temporary path. Never overwrite active data.
- **Upgrade/rollback/uninstall:** follow the repository's reviewed installer procedure and verify only ELSM-owned paths, units, service account and test database change. Preserve evidence before cleanup; do not remove pre-existing host data.

## 6. Explicit cleanup and acceptance record

Run the script's cleanup stage only after preserving pre/post-reboot evidence and reviewing its exact target paths. Confirm ELSM test units, account, database, credentials and staged state are removed without affecting unrelated files. Recheck services and repository-owned changes afterward.

The final record must include UTC timestamp, RHEL release, kernel, full commit SHA, interpreter path/version, commands and exit codes, service account and permissions, service/timer state, boot IDs, before/after crash PIDs, fresh sample verification, SELinux/firewalld state, storage and optional Apache/NFS results, backup/restore result, cleanup and reviewer. Until this record comes from an actual RHEL VM, acceptance remains BLOCKED.
