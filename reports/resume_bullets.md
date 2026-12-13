# Candidate portfolio notes

## 30-second explanation

ELSM is a single-server RHEL 9 administration lab that brings together read-only host preflight and health reporting, local identity and access management, LVM/XFS validation, Apache, optional NFS, firewall and SELinux review, and scheduled backup with restore checks. I improved the safe Python CLI so commands have a timeout, Linux paths validate in portable tests, and unavailable Bash is reported as blocked. The Python CLI suite passes 19 tests; RHEL acceptance remains outstanding.

## Two-minute technical explanation

The project uses Bash for host-level administration tasks and a Python standard-library CLI for orchestration, test discovery, reporting and planning. The config enumerates repository-owned scripts and plan steps. The CLI verifies configured paths stay inside the repository, writes private reports outside it, and has no automatic deploy path. Storage formatting and network security changes remain operator-reviewed, because a wrong disk or rule can cause data loss or lockout. Component tests use temporary fixtures and mocks for host utilities. In this execution environment, I added a 180-second subprocess timeout, explicit Bash runtime probing, and POSIX path validation so Linux configuration can be loaded on Windows. Nineteen Python CLI tests pass. Fourteen Bash files parse, but Linux shell behavior, RHEL services, and target deployment are not verified here.

## Ten-minute architecture walkthrough

1. **Boundary:** one private RHEL 9 server is the intended target; administration uses console or trusted SSH. No public service exposure or fleet manager is claimed.
2. **Preflight:** Part 01 collects OS, network, disk, mount, SELinux and service facts. It is read-only and establishes a plan before changes.
3. **Storage:** Part 03 verifies the expected LVM/XFS mount. Disk creation is an operator action on a positively identified data disk; there is no automatic `pvcreate` or format operation.
4. **Identity:** Part 02 provisions local users/groups, ownership, ACLs and a reviewed sudoers drop-in. Its dry-run and mount/precondition checks reduce accidental changes. It is not centralized identity.
5. **Services:** Part 05 serves a static Apache page. Part 04 is optional NFS with a reviewed private subnet. Neither is an API or live dashboard.
6. **Security:** Part 06 reports firewalld, SELinux and listener state. The workflow does not disable protections or automatically remediate policy.
7. **Backup:** Part 07 creates archives, checksums, retention candidates and a restore-to-temporary-path test. The baseline destination is local, so it is not off-host disaster recovery.
8. **Health:** Part 08 evaluates configurable thresholds and writes a local report; it does not restart or remediate services. There is no metrics history or alert routing.
9. **Orchestration:** `bin/elsm` runs safe checks, makes a plan and records statuses; deployment is deliberately blocked. Reports are private and written atomically.
10. **Evidence:** Python tests and code compilation passed on Windows; Bash scripts only passed parser syntax checks there. Run the supplied RHEL checklist before claiming host deployment.

## Recruiter-friendly summary

A practical RHEL 9 lab covering Linux identity, storage, service operations, security review, backups and monitoring, with Bash/Python automation and testable safety controls. Includes explicit runbooks and clear boundaries between verified portable checks and target-only acceptance.

## CTO-level summary

ELSM favors a small modular monolith and operator-reviewed host changes over an untested fleet control plane. It has a useful safety and verification baseline, but central observability, off-host recovery, high availability and production RHEL evidence would be prerequisites for an enterprise service.

## Five resume bullets (personal-project wording)

- Built a modular RHEL 9 administration lab spanning local identity and permissions, LVM/XFS verification, Apache, optional NFS, firewalld/SELinux review, backup and health reporting.
- Added Python CLI safeguards for a default 180-second subprocess timeout, repository-scoped configuration paths, and explicit blocked reporting when Bash cannot start.
- Added regression coverage for timeout handling, Linux absolute path validation, and missing Bash; verified 19 Python tests and Python compilation on Python 3.12.16.
- Added a read-only GitHub Actions workflow for Python, Bash syntax, and portable non-root shell tests; the hosted Ubuntu job passed, while RHEL acceptance remains pending.
- Documented a RHEL acceptance checklist and evidence boundary; no target deployment, production readiness, formal compliance, or performance gain is claimed.

## LinkedIn project description

ELSM is a personal RHEL 9 infrastructure lab for practicing safe Linux operations. It combines Bash administration modules, a standard-library Python CLI, operator-reviewed plans, local health thresholds, backup/restore workflows and runbooks. The project emphasizes least privilege, read-only verification, explicit destructive-operation boundaries and honest test status. Portable Python checks pass; target RHEL verification is still pending.

## GitHub repository description

RHEL 9 single-server administration lab with Bash/Python automation, storage/security runbooks, backups, health checks, and explicit safe-operation boundaries.

## Verified skills matrix

| Skill | Evidence | Confidence |
|---|---|---|
| Python CLI design/testing | `bin/elsm`, 19 passing unit tests, compilation | High for portable CLI behavior |
| Bash scripting | Component scripts and 14 successful syntax parses | Medium; Linux execution not performed here |
| Linux storage | LVM/XFS validation scripts and runbooks | Static inspection only; target verification required |
| Identity and permissions | Provisioning script, ACL/sudoers preconditions and tests | Static/fixture evidence; target verification required |
| Backup and recovery | Archive/checksum/retention script and fixture tests | Static/fixture evidence; actual RHEL restore not run |
| SELinux/firewalld | Read-only security audit and runbooks | Static inspection only |
| Testing and CI | Python suite, portable CI workflow | Local Python verified; GitHub workflow not yet observed |
| Observability | Threshold-based local health report | Limited; no history or central alerting |

## Module walkthrough

| Module | Inputs and outputs | Responsibility and control flow | Error handling and dependencies |
|---|---|---|---|
| `bin/elsm` | CLI args + JSON config → text/JSON report + exit status | Loads/validates config, dispatches subcommand, runs configured checks, aggregates status, writes private report/log. | Validates repo paths and output locations; timeout on subprocess; no host remediation. Python standard library. |
| `config/automation.json` | Relative repository paths, output locations, deployment metadata → CLI config | Declares test discovery and plan prerequisites. | Strict schema/path checks; values are data and are not executed. |
| Part 01 preflight | Host utilities → inventory text | Read-only machine discovery before planning. | Requires RHEL utilities; exit codes documented. |
| Part 02 identity | Reviewed config + current account/mount state → planned/applied local identity changes | Root-only lifecycle/permissions work; dry-run and preconditions first. | Stops on conflicting groups, mount and sudoers conditions; target required. |
| Part 03 storage | Block/LVM/mount inspection → validation report | Checks expected VG/LV/XFS mount and persistence. | Read-only; no provisioning command. |
| Part 06 security audit | firewalld/SELinux/listener queries → audit report | Observes controls and failed units. | No automatic policy change; requires target commands. |
| Part 07 backup | Strict config + mounted source → archive, checksum, log | Lock, create temp archive, verify, retain validated old archives. | Root, mounted source and destination prerequisites; restore is to a separate path. |
| Part 08 healthcheck | Threshold config + host measurements → report and exit code | Collects CPU/memory/disk/load/services and compares thresholds. | Read-only host state; root may be needed for private output. |
| Part 10 Ansible | Inventory + playbook vars → limited user/group tasks | Demonstrates a small identity extension. | Optional; not a whole-system deploy or verified idempotent fleet role. |

## Interview cautions

Be direct that the project is a lab, that the screenshots include illustrative mockups, that RHEL acceptance is pending, and that the plan benchmark was inconclusive. Do not describe it as professional employment, production deployment, a complete monitoring platform, or CIS compliant.
