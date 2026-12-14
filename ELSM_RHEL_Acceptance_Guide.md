# ELSM RHEL 9 Owner Acceptance Guide

Status: **NOT RUN — requires the owner’s disposable RHEL 9 VM.** This guide does not claim host acceptance. Take a VM snapshot and confirm console access before beginning. Never disable SELinux/firewalld or point destructive storage operations at an unverified disk.

## Prerequisites

- Disposable RHEL 9 VM, snapshot and console access; record `cat /etc/redhat-release`, `uname -a`, Python version, boot ID, SELinux mode, and firewalld state.
- Reviewed private network address and TLS certificate/key paths for any remote API bind. The default API should remain loopback-only.
- Review `tests/manual/rhel9-monitoring-acceptance.sh` and `docs/monitoring-v2.md`; read every command and its cleanup stage first.
- Preserve existing host data and credentials. Use only a new dedicated test database and operator-issued test token.

## Staged procedure

1. Check out the PR head and record its full commit SHA. Run syntax/static checks and inspect the installer.
2. Run the script’s `pre-reboot` phase according to its usage text. Record installation output, service user, unit properties, credential path/permissions, API readiness, authenticated inventory, latest sample timestamp/age, and service PID.
3. Save the printed boot ID and pending state. Snapshot the VM. Reboot manually from the VM console only after the pre-reboot evidence is saved.
4. After reboot, run `post-reboot` with the saved state. Verify a changed boot ID, enabled/active systemd units, a new PID, current sample, API authentication and persistent config/database. Do not treat process survival without a fresh sample as success.
5. Run cleanup only after capturing evidence. Confirm only the test installation, token, database and generated state were removed.
6. Re-run status and inspect package/users/units to confirm no test residue. Record final disposition and reviewer.

## Acceptance record

Record each item as PASS, FAIL, BLOCKED or NOT RUN with UTC time, host/version, commit SHA, command, exit status and sanitized evidence file. Required items: supported Python, dedicated account and permissions, service boot/stop/restart, bounded failure handling, health/readiness, authenticated API, fresh samples, TLS when remote, reboot persistence, cleanup, SELinux/firewalld unchanged, and no unintended host changes.

## Stop conditions

Stop if the VM is not disposable, disk or network scope is unclear, console/rollback access is unavailable, a token appears in logs, TLS verification fails, install modifies an unexpected path, or cleanup would affect pre-existing data. Mark the check BLOCKED and preserve sanitized logs.

