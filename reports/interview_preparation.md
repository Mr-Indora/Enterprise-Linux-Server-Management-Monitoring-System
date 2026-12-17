# Interview preparation: 50 questions and grounded answers

Use these as prompts to explain the repository. The answers distinguish code inspection and portable checks from target-host proof.

1. **What problem does ELSM address?** — It provides a repeatable learning lab for common administration tasks on one private RHEL 9 server, with checks and runbooks around identity, storage, services, security and backup.
2. **Is it an enterprise production platform?** — No. It is a single-server lab. It has no HA, centralized identity, fleet controller, metrics history, or verified production deployment.
3. **Why keep Bash?** — The host tasks use native Linux tools and Bash keeps the operational steps visible and inspectable.
4. **Why use Python for the central CLI?** — Python standard library provides argument parsing, subprocess capture, JSON reports, path checks and tests without adding runtime packages.
5. **Why a modular monolith?** — The scope is one host and a small number of scripts. A distributed service would add operational burden without a measured need.
6. **What is the CLI responsible for?** — Safe discovery, test orchestration, deployment planning, status aggregation and private reports. It does not apply the complete stack.
7. **What does `plan` do?** — It emits operator review steps from configuration; it does not run host commands or change state.
8. **Why is `deploy` blocked?** — No safe end-to-end apply interface exists. Storage, firewall and SELinux choices require host-specific operator review and rollback planning.
9. **How is configuration validated?** — JSON is parsed as data; schema shape and repository-relative paths are checked before dispatch. Paths must stay inside the checkout.
10. **How do you reduce command injection risk?** — Subprocesses receive argument lists, not shell-interpolated command strings. Script content is not derived from telemetry or event data.
11. **What timeout change was added?** — CLI subprocesses default to a 180-second timeout. A timeout is recorded as FAIL with conventional return code 124 and elapsed time.
12. **Does the timeout bound memory?** — No. `subprocess.run` still buffers complete stdout and stderr. Bounded streaming capture is a documented follow-up.
13. **How is an unusable Bash installation handled?** — The CLI runs a bounded `bash --version` probe. If the executable cannot start, shell checks are BLOCKED and Python tests continue.
14. **Why accept POSIX paths on Windows?** — The configuration describes Linux paths such as `/var/lib/elsm`; Windows `Path.is_absolute()` rejected them before portable tests could load configuration. Validation now accepts POSIX absolute syntax as config data.
15. **Does that make Windows a supported deployment target?** — No. It only makes path configuration validation portable. Host workflows still require Linux and target utilities.
16. **What statuses does the CLI use?** — PASS, FAIL, BLOCKED, NOT RUN and REVIEW REQUIRED. They separate executed failures from missing prerequisites and human acceptance work.
17. **What test evidence is verified?** — Python compilation and 19 Python CLI unit tests pass locally; 14 Bash scripts parse with Git for Windows `sh.exe -n`.
18. **Did all Bash tests run?** — No. WSL could not start under host policy. The runner records seven Bash checks BLOCKED in this environment.
19. **Were RHEL tests run?** — No. The test profile marks five target acceptance items NOT RUN; validate and status return BLOCKED without RHEL.
20. **Why are there mocks in tests?** — Fixtures let unit tests exercise validation and failure logic without changing real accounts, disks, firewall rules or services.
21. **Do mocks prove target behavior?** — No. They prove local code branches under controlled fixtures; target acceptance must run on a disposable RHEL VM.
22. **What does Part 01 collect?** — Read-only host and network facts, disks, mounts, SELinux and failed units, subject to target tools.
23. **How does the storage module avoid formatting the wrong disk?** — The automated path validates expected LVM/XFS state; creation remains a manual reviewed workflow requiring positive disk identification.
24. **What is the role of LVM and XFS here?** — The lab uses a logical volume and XFS mount for company data, then verifies type, identity and persistent mount configuration.
25. **How is identity managed?** — Part 02 provides local users/groups, permissions, ACL and sudoers procedures with dry-run/precondition checks. It is not directory-service integration.
26. **What is the NFS security boundary?** — NFS is optional, scoped to a reviewed private subnet, and sample exports retain root squashing. A second client VM is needed for real acceptance.
27. **How does the security module handle SELinux?** — It reports mode/context-related state and documents review. It does not disable enforcing mode or automatically alter policy.
28. **How is firewalld used?** — The audit reports active zones/rules/listeners. Operators review and apply only scoped changes with console access and rollback plans.
29. **Is Apache a monitoring dashboard?** — No. It serves a static project page; health data is produced by a separate local CLI report.
30. **How does health monitoring work?** — A Bash health script reads host measurements, compares configurable thresholds, writes a report and returns nonzero for critical results; it does not remediate.
31. **Why is there no Prometheus or Grafana?** — The current measured scope is a single-server learning lab. Historical metrics and alert routing would add services that have not been justified or tested.
32. **How does backup integrity get checked?** — The backup workflow creates an archive and checksum and has fixture tests for failures/restore. Actual RHEL timer execution and restore remain unverified here.
33. **What is the restore safety rule?** — Restore tests target a fresh temporary path, never automatically overwrite the original data tree.
34. **Does the project meet an enterprise RPO/RTO?** — No target is claimed or measured. Local-only backups also do not survive loss of the host.
35. **How are reports protected?** — The CLI writes atomically with restrictive permissions on Unix and restricts output locations. Reports may still contain host data and require sanitization before sharing.
36. **What are the main operational risks left?** — RHEL workflows are unverified, output capture is unbounded, backups are local-only, and there is no central alert/history layer.
37. **Why add a GitHub Actions workflow?** — To make portable Python checks and non-root shell checks repeatable on an Ubuntu runner without pretending to verify host-level RHEL behavior.
38. **Has CI passed on GitHub?** — Not yet in this turn. The workflow was added but the hosted job result is not available until GitHub runs it.
39. **Why test on Ubuntu if the target is RHEL?** — It covers portable Python and shell behavior. It is not a substitute for RHEL package, systemd, SELinux, firewalld, LVM or XFS tests.
40. **What did the benchmark measure?** — A plan-only CLI command that renders ten plan entries and writes reports/logs, repeated on the same Windows host and interpreter.
41. **Can you claim a performance improvement?** — No. The measurements were highly variable and showed a large unexplained gap, so they are recorded as inconclusive and require a controlled Linux rerun.
42. **What tools were unavailable?** — A Linux runtime, working WSL, Docker daemon, ShellCheck, Ansible, and RHEL host services/utilities.
43. **What changes were made in the improvement branch?** — POSIX config path validation, command timeouts, executable Bash probing and blocked classification, regression tests, portable CI, audit/report docs.
44. **What bug did the timeout test reproduce?** — A deliberately slow child exceeded a short configured timeout; the CLI records a failed timeout rather than waiting indefinitely.
45. **What did the Bash test reproduce?** — The PATH entry existed but did not start a usable runtime. The CLI now treats shell checks as blocked instead of failed.
46. **Why not implement a management API?** — It would require authentication, authorization, a threat model and a real multi-host use case. The static page and CLI are smaller and safer for this lab.
47. **How could it scale later?** — First define node identity, transport, credentials, polling bounds, offline state, alert deduplication and tenancy. Then evaluate an authenticated agent or SSH collector with isolated read-only capabilities.
48. **How would you improve disaster recovery?** — Add an authorized independent destination, verify its permissions/capacity, test restore in isolation, and record measured recovery time and retention.
49. **What is the next validation step?** — Run the full checklist on a snapshotted RHEL 9.6 VM and a second private VM if NFS is enabled; publish only sanitized real evidence.
50. **What should a hiring manager take away?** — The repository demonstrates practical Linux administration and careful automation boundaries, with honest test evidence. It does not claim enterprise production deployment or fleet operations.
