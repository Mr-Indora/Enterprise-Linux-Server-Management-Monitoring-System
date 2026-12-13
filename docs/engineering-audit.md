# Engineering audit (repository snapshot)

## Scope and evidence

Audited the public repository at `125d8f22162f84a71eb5b3b66bf2378bc4ea7219` on 2026-12-13. The checkout contained 96 files totaling 15,192,011 bytes; GitHub reports 13,268 KiB of repository storage. The counted implementation candidates contain 20 files and 2,287 lines across Python, Bash, JSON, YAML, and systemd unit files. There are seven unit test files, two read-only integration checks, and one static shell-check entry point. The repository has no required third-party Python packages; Ansible, ShellCheck, and RHEL host utilities are optional/target dependencies.

The execution host is Windows 11 with Python 3.12.16 and Git for Windows' `sh.exe`. The Windows `bash.exe` resolves to a WSL launcher, but WSL service access is denied. Docker CLI is installed with no daemon. No RHEL VM, systemd, SELinux, firewalld, LVM, XFS, or Ansible runtime was available. This is portable-code evidence only; it is not RHEL deployment evidence.

## Module map and observed maturity

| Area | Implementation | Assessment |
|---|---|---|
| Central CLI | `bin/elsm`, `config/automation.json` | Implemented safe discovery, preflight, report, plan, target validation, and test orchestration. Deploy is deliberately plan-only and blocked. |
| Foundation | `parts/part-01-foundation/files/elsm-preflight` | Read-only host inventory script; target utilities required. |
| Identity/access | `parts/part-02-identity-access/files/provision-identities` | Root-only, operator-facing state changes with dry-run and precondition checks; host acceptance unavailable. |
| Storage | `parts/part-03-storage/files/validate-storage` and runbook | Read-only validation; creation is manual and requires positively identified data disk. |
| Security | `parts/part-06-security/files/security-audit`, security runbooks | Read-only review of SELinux, firewalld, listeners and failed units; no automatic remediation. |
| Backup | `parts/part-07-backup/files/elsm-backup`, service, timer | Implemented archive/checksum/retention workflow with fixture tests; target timer and actual restore unverified here. |
| Health | `parts/part-08-healthcheck/files/elsm-healthcheck` | Read-only threshold-based host report with fixture tests; target commands unavailable. |
| Web and NFS | Part 05 static page; Part 04 export example/runbook | Static portal and optional manual NFS setup, not a dynamic monitoring UI. |
| Integration | Part 09 documentation, `tests/integration/` | Read-only target checks; blocked outside RHEL. |
| Ansible | Part 10 example playbook | Limited identity example, not full configuration management; Ansible not installed. |
| Evidence/docs | `MASTER_SPEC.md`, `docs/`, `parts/*` | Extensive and unusually explicit about mockups, limitations, and target-only acceptance. Screenshots are not treated as runtime proof. |

## Baseline findings

The repository is a cautious single-server RHEL learning lab, not a production fleet-management platform. It includes substantial operational safeguards and component depth, but no HA, central identity, off-host disaster recovery, historical metrics service, API, or fleet coordinator. The static Apache page is not monitoring. Documentation itself correctly says deployment is not end-to-end and marks full target acceptance as unverified.

The initial portable run on Windows exposed two tooling/environment mismatches. First, `load_config` used native `Path.is_absolute()` for Linux `/var/...` configuration paths, preventing the Python unit suite from loading the repository config. Second, an installed WSL launcher made `shutil.which('bash')` appear successful even though WSL could not start; Bash tests then returned failures caused by host policy. These results were not treated as RHEL product failures.

## Weighted scorecards

| Category | Initial | Final | Basis |
|---|---:|---:|---|
| Functional correctness / 10 | 7.5 | 7.5 | Several local components and read-only workflows exist; no full-system execution on target. |
| Linux administration depth / 10 | 8.0 | 8.0 | Identity, LVM/XFS, NFS, Apache, SELinux, firewalld, systemd and backup modules/runbooks. |
| Architecture / 10 | 7.0 | 7.0 | Clear modular lab sequence and boundaries; intentionally single-host, no centralized/fleet architecture. |
| Code quality / 10 | 7.0 | 7.5 | Standard-library Python and focused scripts; added command timeout and portable Linux-path validation. |
| Automation / 10 | 7.0 | 7.5 | Safe CLI and limited Ansible; new portable CI workflow; deployment remains manual by design. |
| Security / 10 | 8.0 | 8.0 | Fail-safe defaults, least-privilege intent, guarded storage, no automatic security weakening; no live security acceptance. |
| Reliability / 10 | 6.5 | 7.5 | Backup/restore fixtures and safe reporting; added subprocess timeout; RHEL recovery not run. |
| Monitoring / 10 | 5.5 | 5.5 | Local threshold health report only; no history, alert routing, or central metrics platform. |
| Testing / 10 | 6.0 | 7.5 | 19 Python tests pass locally; hosted Ubuntu workflow run 2 passed all seven steps; RHEL acceptance remains unavailable. |
| Performance / 5 | 2.0 | 2.0 | A plan-only benchmark was attempted, but its variance and Windows-only workload make it inconclusive. |
| Documentation / 5 | 4.0 | 4.0 | Broad docs and limitation notes; audit adds execution boundary and verified results. |
| **Total / 100** | **68.5** | **72.0** | **Initial 6.85/10; final 7.2/10. Confidence: medium-low because RHEL and privileged workflows were unavailable.** |

These are repository-scope engineering judgments, not production certification. The improvement is modest and tied to verifiable code, tests, and CI changes; unsupported infrastructure features were not scored as implemented.

## Changes made

- Configuration validation now accepts both native absolute paths and POSIX absolute paths used by the RHEL configuration. This lets portable tests load Linux configuration on Windows without changing the target paths.
- `run_command` now terminates a command at 180 seconds by default, records a failed timeout with exit code 124 and elapsed time, and accepts a shorter explicit timeout for tests.
- Bash prerequisite discovery executes `bash --version` with a five-second timeout instead of treating a found executable path as proof of a usable runtime. When Bash cannot start, shell checks become `BLOCKED`; Python tests still run.
- Added unit tests for Linux absolute-path handling, timeout reporting, and unavailable Bash classification.
- Added a GitHub Actions workflow for Python compilation, CLI unit tests, Bash static syntax, and non-root portable shell tests.

## Verified results

| Check | Result | Notes |
|---|---|---|
| Python compilation | PASS | `bin/elsm` and `tests/unit/test_automation_cli.py`, Python 3.12.16. |
| Python CLI unit tests | PASS | 19 tests, 3.060 s in the latest final standalone run. |
| Bash syntax | PASS | 14/14 Bash scripts parsed by Git for Windows `sh.exe -n`; this is syntax evidence, not execution of their Linux behavior. |
| `elsm plan` | PASS | 10 review-required plan entries; no host commands or changes. |
| `elsm all --profile test` | BLOCKED / NOT RUN | Exit 3: 1 Python test passed, 7 Bash checks blocked because WSL cannot start, 7 optional/target checks not run, 0 failures. |
| GitHub Actions portable workflow | PASS | Run 2 on PR #1, head `528728c`; all seven job steps succeeded. [Run details](https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-System/actions/runs/49135289582). |
| `elsm validate` / `status` | BLOCKED | Correctly requires the RHEL 9 target. |
| ShellCheck / Ansible | NOT RUN | Not installed. |
| Target VM acceptance | NOT RUN | No RHEL VM, second host, or systemd/firewalld/SELinux/LVM/XFS test target available. |

The 3.060 s Python test duration is a single test-run observation, not a benchmark. No before/after performance claim is made. No coverage percentage is claimed because a coverage tool was unavailable. The hosted CI run verifies only the portable checks listed in the workflow.

## Remaining high-priority work

1. Run the full suite on RHEL 9.6 or Ubuntu CI, including root-only tests in an isolated disposable runner; retain actual JUnit/coverage outputs.
2. Complete the documented RHEL acceptance checklist: mounts/reboot, identity positive/negative access, Apache scope, SELinux/firewalld review, backup integrity and restore, and optional second-VM NFS.
3. Consider bounding captured subprocess output. The timeout now bounds wall-clock duration, but `subprocess.run` still buffers complete output in memory.
4. Keep the single-host lab scope explicit. Add central metrics/history or multi-node support only with a measured use case.
5. Add measured repeatable benchmarks before making performance or operational-impact claims.

## Hiring and industry assessment

This is relevant to junior Linux, infrastructure, DevOps, and operations roles because it demonstrates host discovery, identity/access, LVM/XFS, services, systemd scheduling, backup/restore, shell/Python automation, safe defaults, and operational documentation. It is not evidence of production fleet operations, enterprise HA, cloud infrastructure, or formal CIS compliance. A hiring manager can review concrete scripts and test contracts; target-host claims remain to be demonstrated.




Separate assessments: engineering implementation quality **7.2/10**, verified deployment readiness **3.5/10**, industry relevance **7.5/10**, and portfolio/hiring impact **7.5/10**. Independent reviewer perspectives are Linux system administrator **8.0**, DevOps **7.5**, SRE **6.5**, cloud infrastructure **4.5**, senior software engineer **6.0**, CTO/founder **6.5**, and technical recruiter **7.5** (all out of 10). The main reduction is the absence of verified RHEL deployment and the intentionally limited single-host scope.
