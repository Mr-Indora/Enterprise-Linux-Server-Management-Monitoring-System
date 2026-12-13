# RHEL 9.6 acceptance checklist

Run only on an authorized disposable VM with a snapshot. Record actual output and status. Do not use these steps on production hosts.

- [ ] Record RHEL release, kernel, CPU/RAM/disk, privileges, systemd, and tool availability.
- [ ] Review the exact target disk identity and contents; storage provisioning is operator-confirmed and destructive.
- [ ] Run `python3 bin/elsm --help`, `python3 bin/elsm plan`, `python3 bin/elsm all --profile test`, `python3 bin/elsm validate`, and `python3 bin/elsm status` with private report paths.
- [ ] Run `bash tests/static/check-shell.sh` and all unit tests; distinguish PASS, FAIL, BLOCKED, NOT RUN, REVIEW REQUIRED.
- [ ] Verify LVM/XFS mount persistence across reboot; test identity/group/ACL behavior with harmless positive and negative access cases.
- [ ] Review Apache reachability from only the approved lab network; retain SELinux enforcing and inspect labels/AVCs.
- [ ] Review active firewalld zone/interface/rules and SSH policy; test from an authorized second host.
- [ ] Verify backup archive checksum, retention candidates, restore to a fresh temporary directory, and available destination capacity. Never overwrite source data during test restore.
- [ ] If NFS is enabled, verify the export and client behavior from a second disposable VM; confirm root squashing.
- [ ] Verify backup timer, service state, logs, and reboot persistence.
- [ ] Sanitize hostnames, user names, paths, addresses, process details, and logs before sharing evidence.

This checklist is an execution plan. Every item remains NOT RUN until an operator records real target results.
