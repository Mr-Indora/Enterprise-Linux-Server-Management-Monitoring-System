# ELSM 100 interview questions and concise answers

Use these as prompts to explain the code you actually wrote and the evidence you actually have. State clearly that RHEL deployment, notification delivery, true multi-host verification and backup scheduling remain incomplete.

## Linux and monitoring fundamentals

1. **How does collection begin?** The CLI loads validated JSON, constructs a store/engine, and invokes one immediate collection before interval waits.
2. **Why parse `/proc`?** It is a low-dependency Linux interface for counters such as memory, uptime, CPU and network.
3. **Why is the first CPU reading unavailable?** Utilization is a delta over two counter snapshots; a single sample cannot produce a valid rate.
4. **How is network rate calculated?** Byte-counter deltas are divided by monotonic elapsed seconds; negative/reset deltas are clamped.
5. **How are configured services checked?** `systemctl is-active --quiet` is invoked with fixed argv and a timeout, never a shell command string.
6. **What does a collector error mean?** That measurement is degraded or missing; the engine keeps other collector results and records an error.
7. **Why is a missing metric not zero?** Zero is a measured value; missing is unknown and must not falsely clear an alert.
8. **How does filesystem collection work?** `disk_usage` provides byte values and `statvfs` provides inode counts on configured paths.
9. **What does the EL service account do?** It runs monitoring without root, reads host counters and writes only the service data directory; this is designed but not EL-runtime-verified.
10. **Why is the API loopback-only in the unit?** It avoids an unreviewed network exposure; external access needs separately configured TLS and firewall policy.
11. **What is `/livez`?** A process-level liveness answer independent of collection/storage readiness.
12. **What is `/readyz`?** A 200 only when the latest collection is successful and fresh; otherwise it returns 503.
13. **How is a host marked offline?** Its last collection timestamp is compared with freshness and offline-age thresholds; Prometheus `elsm_up` reports freshness.
14. **What does `elsm_last_seen_timestamp_seconds` mean?** The Unix timestamp of the most recent stored sample, useful even when that host becomes stale.
15. **Does the dashboard run host commands?** No. It fetches read-only JSON and renders values as text/DOM nodes.

## Python, API and SQLite

16. **Why a modular monolith?** The scope is small and local; modules separate boundaries without adding a broker or orchestration layer.
17. **Why standard library SQLite?** It provides transactional local history without an external database dependency for this single-process first release.
18. **Why WAL mode?** It allows readers alongside the writer more effectively than a single rollback journal, while still requiring bounded short transactions.
19. **How are SQL injection risks reduced?** Query values use placeholders; table/column choices in retention come from a fixed internal list.
20. **What does `BEGIN IMMEDIATE` do?** It acquires the SQLite write reservation at transaction start so concurrent writers serialize before mutation.
21. **What happens if a transaction fails?** The context manager rolls back if still in a transaction and always closes its connection.
22. **What happens with a corrupt database?** Startup raises a database error; code does not auto-delete or silently recreate the file.
23. **How are sample payloads bounded?** Host identity/time/shape checks run before persistence and serialized data is capped at 128 KiB.
24. **Why cap host count?** A hard cap of 1,000 prevents unbounded inventory growth; existing over-cap DBs error instead of truncating metrics.
25. **How is Prometheus inventory complete?** One read transaction returns all latest samples after checking capacity, instead of taking a fixed first page.
26. **Why cap API page sizes?** A 20-row maximum, response byte ceiling and request target limit constrain memory and response work.
27. **How does authentication work?** Data endpoints require a bearer token checked with constant-time comparison after length equality.
28. **How does systemd supply the API token?** `LoadCredential` places the root-provisioned token in a protected credential directory that the CLI reads without putting it on argv.
29. **What does the API expose unauthenticated?** Dashboard HTML, OpenAPI metadata and minimal liveness/readiness. Sensitive metrics and inventory require bearer auth.
30. **How does the dashboard reduce XSS risk?** Dynamic text is assigned via `textContent`, table nodes use `createElement`, SVG paths are created with the SVG API, and CSP uses a fresh nonce.

## Reliability, security and incident response

31. **Why not catch exceptions around every database statement?** Transaction boundaries should roll back atomically; the engine catches a failed whole iteration and retries.
32. **What retry policy is used?** Failures back off 1, 2, 4… seconds to a 30-second ceiling; success resets the delay.
33. **How are missed intervals handled?** The loop advances over elapsed schedule slots and waits for the next future deadline instead of catch-up spinning.
34. **What limits HTTP thread growth?** A semaphore admits a fixed worker ceiling; connections beyond it are closed.
35. **How is a slow client constrained?** Each accepted request socket receives a timeout before request parsing; a regression checks slot recovery.
36. **Does this add a per-IP rate limit?** No. It bounds total concurrency and payloads but needs a reviewed proxy or per-client limiter before broad exposure.
37. **What TLS boundary is implemented?** Non-loopback binds require both certificate and key; installed units stay loopback-only and no public cert workflow is delivered.
38. **Why avoid logging HTTP headers?** Headers can contain bearer credentials; request logging is suppressed to avoid accidental token disclosure.
39. **What does `no-new-privileges` do in Compose?** Prevents processes from gaining privilege through exec transitions; all Linux capabilities are dropped for the service containers.
40. **Why read-only container roots?** It reduces writable filesystem surface; Prometheus/Grafana/Alertmanager data uses explicit volumes and temporary filesystems.
41. **Why does Node Exporter mount the host root?** It needs host filesystem visibility; the mount is read-only and not published on a host port.
42. **Are container versions immutable?** No. Images are version-tagged, not digest-pinned, and vulnerability scanning remains outstanding.
43. **What did the P0 audit confirm?** Stale samples reported up, only 200 hosts were exported, readiness was always 200, scheduling could spin after overruns, workers were unbounded, and storage failures escaped the loop.
44. **Were those proven exploitable vulnerabilities?** They were verified correctness/resource defects; no exploit or critical security issue was confirmed by this review.
45. **How do you avoid false recovery alerts?** The evaluator skips resolution when a metric is missing instead of treating it as zero.

## DevOps, deployment and testing

46. **How are service files installed?** A root-run installer validates Python/config, stages only the application package, creates service directories/account/token, installs units and starts services.
47. **How is rollback handled?** The previous `/opt/elsm` tree is retained; if config/startup validation fails, the installer restores it and restarts prior services.
48. **Does uninstall delete data?** Not by default; config and database are kept unless the operator explicitly supplies `--purge-data`.
49. **Has the installer run on RHEL 9?** No. The target runtime was unavailable; the gated acceptance script remains for a disposable VM.
50. **Why Python 3.10 minimum?** The source uses Python union type syntax introduced in Python 3.10; the earlier 3.9 documentation was incorrect.
51. **What does CI validate?** Source compilation, unit/API tests, live Ubuntu collection, coverage, benchmark, dashboard screenshot, Compose config/runtime, and Bash checks.
52. **What is the Phase 3 coverage gate?** The existing package line coverage threshold remains 90%; a recent successful pre-final run measured 90%, and branch coverage is not configured.
53. **Why did one CI run fail at Compose?** A YAML flow-list split the tmpfs mount options into bogus mount entries; quoting the option string fixed the identified cause.
54. **Why did another run fail at the benchmark?** Running the script by file path omitted repo root from Python import path; it is now executed as a package module.
55. **Why did another CI run fail at ShellCheck?** A CRLF carriage return in the acceptance script triggered SC1017; the GitHub blob is normalized to LF before the next run.
56. **Did the final CI pass?** State the final run number/commit only after verifying its conclusion; do not use earlier partial runs as final evidence.
57. **What is the RHEL acceptance script safety boundary?** It requires RHEL 9/root, refuses existing `/opt/elsm`, `/etc/elsm`, or `/var/lib/elsm` paths, and is designed for a disposable VM.
58. **Does the installer change firewalld or SELinux?** No. It does not change firewall rules, disable SELinux, format storage, or modify SSH.
59. **Is the systemd credential workflow tested?** Token file loading has a unit test; the systemd manager and LoadCredential execution need EL runtime verification.
60. **How does CI benchmark synthetic hosts?** It writes fixture rows to SQLite and exercises the API; those rows are not independent nodes.

## SRE, performance and system design

61. **What collector latency was measured?** Quote the final successful artifact, including runner and number of samples; do not generalize beyond that hosted Ubuntu process.
62. **What do API p50/p95/p99 represent?** Concurrent authenticated `/metrics` request latency for the benchmark's synthetic SQLite inventory sizes.
63. **What are the benchmark limits?** It is short, runner-specific, synthetic for host counts, and does not cover long soak, notification or backup restore.
64. **Was idle overhead measured?** No isolated idle-baseline experiment was completed; report process CPU sampled during collection instead.
65. **Was fleet capacity demonstrated?** No. 100 synthetic inventory rows are not 100 servers and do not measure network polling.
66. **Was an optimization proven?** The benchmark initially exposed per-host query overhead; after snapshot batching compare the next run on comparable hosted runners before making an optimization claim.
67. **How would you define collection SLI?** Successful fresh samples divided by expected collection opportunities over a stated window, excluding documented maintenance.
68. **What error budget should be used?** It should follow an owner-approved SLO and measured window; no 99.9% target is claimed from a short CI job.
69. **What is the detection latency?** Current metrics are sampled at the configured cadence; alert evaluation follows a successful sample. A measured distribution was not added.
70. **What happens during Prometheus exporter overflow?** The scraper gets a non-2xx error instead of a silently incomplete inventory.
71. **How would authenticated multi-host polling work?** Introduce stable node credentials and signed/TLS transport, scope each accepted record to an authorized ID, bound concurrency and timeout, and reject duplicates/unknown identity.
72. **How would notification delivery be tested?** Use a local receiver, assert firing payload and idempotency/cooldown, inject timeout/failure, then restore the metric and verify recovery delivery without sending externally.
73. **How would backup restore be kept safe?** Create a disposable SQLite online backup, verify checksum/archive metadata, extract to a fresh temporary path, compare files/rows and never overwrite the source automatically.
74. **How would you prepare EL acceptance?** Snapshot a disposable RHEL9 VM, install Python3.10+, run the gated script, record unit/user/mode, SELinux, firewall, XFS/LVM and reboot evidence, and label each check.
75. **What is the main honest limitation?** This is a well-tested Ubuntu-validated project implementation, not a verified RHEL production deployment or multi-host alerting/DR service.


## Q76. How does the per-node token bind an agent identity?

The server maps each operator-provisioned token to one configured node ID and rejects mismatches; the token is not an automatic enrollment mechanism.

## Q77. Why require HTTPS for a remote API bind?

Bearer tokens are reusable credentials. TLS protects them and telemetry in transit; remote plaintext binds are rejected.

## Q78. How are token secrets supplied to systemd?

Use systemd credentials and the configured credential directory so the secret is not placed in command-line arguments or logs.

## Q79. What bounds telemetry input?

Request bytes, nesting, list sizes, fields, metric names, strings and attribute sizes are validated before storage.

## Q80. Why reject duplicate JSON keys?

Duplicate keys can be interpreted differently by components and can obscure the value that is validated or stored.

## Q81. How does timestamp validation reduce replay risk?

Samples too old or too far in the future are rejected, and old/replayed timestamps are not accepted as fresh inventory.

## Q82. What does freshness mean in Prometheus output?

Availability is tied to configured age thresholds and last-seen age is exposed so stale hosts are distinguishable from healthy hosts.

## Q83. What is the agent integration test topology?

It launches three separate client processes against one local test API/SQLite store; it is not a multi-VM or multi-host test.

## Q84. How is the SQLite backup made safely?

It uses SQLite's online backup API, then packages bounded data with metadata and a SHA-256 digest.

## Q85. Why restore to a new path?

Refusing overwrite prevents accidental destruction of existing data and allows inspection before operator cutover.

## Q86. What proves a restore was valid?

The archive checksum/contents, SQLite integrity check, schema expectations and row/data checks are verified.

## Q87. Does the benchmark represent production backup capacity?

No. It is a single 250-row synthetic local run; it provides no capacity or RPO/RTO guarantee.

## Q88. What coverage did the latest hosted run measure?

85.4003% line (1088/1274 statements) and 72.0930% branch (310/430), below the retained 95% and 85% thresholds.

## Q89. Why keep the coverage gate when it fails?

A failing gate exposes untested behavior honestly and keeps the requested threshold visible rather than disguising a gap.

## Q90. Which monitoring tests fail on Windows and why?

Five tests depend on Linux os.statvfs or POSIX path assumptions; supported integration evidence comes from hosted Linux CI.

## Q91. What verifies Python compatibility?

A hosted matrix runs Python 3.9 on Ubuntu 22.04 and Python 3.10–3.12 on Ubuntu latest.

## Q92. What is not yet implemented for notifications?

Persistent outbound delivery, retries/queueing, receiver acknowledgement, and an end-to-end recovery notification lifecycle are not verified.

## Q93. Why is a dashboard screenshot not production evidence?

A screenshot shows one rendered view at one time; it does not prove sustained collection, alert delivery or deployment acceptance.

## Q94. Why is the RHEL workflow staged around reboot?

It preserves pre-reboot state, allows a real owner-operated reboot, and verifies boot ID, service PID and fresh telemetry after restart.

## Q95. Does the acceptance script automatically reboot the owner VM?

No. The operator controls the reboot on a disposable target after saving pre-reboot evidence.

## Q96. What is needed before enabling remote API access?

Approved network scope, TLS key/certificate, firewall review, token provisioning and an owner-reviewed RHEL acceptance record.

## Q97. What is missing from backup operations?

Scheduled rotation, retention policy and off-host transfer are not implemented/verified for the monitoring database backup.

## Q98. What does synthetic test data prove?

It validates code paths and internal invariants; it is not evidence from independent production hosts.

## Q99. What is the release decision today?

Blocked by required verification: coverage is below threshold and RHEL, notification, security scan/SBOM, off-host retention, and soak/load checks remain open.

## Q100. How should unresolved checks be reported?

Use BLOCKED or NOT RUN with the reason and evidence needed; never convert absence of evidence to PASS.

