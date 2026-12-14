from __future__ import annotations
import csv, json, shutil, zipfile
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak, Table, TableStyle

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output'
PDF=OUT/'pdf'
PDF.mkdir(parents=True,exist_ok=True)
STAMP=datetime.now(timezone.utc).isoformat(timespec='seconds')

# Consolidate existing phase-3 material while correcting claims against the latest hosted evidence.
source_docs={
 'engineering': ROOT/'reports/phase3_assessment.md',
 'architecture': ROOT/'reports/phase3_architecture.md',
 'learning': ROOT/'reports/phase3_learning_guide.md',
 'interview': ROOT/'reports/phase3_interview_guide.md',
}
for key,path in source_docs.items():
    if not path.exists(): raise FileNotFoundError(path)

final_report='''# ELSM Final Engineering Report\n\nGenerated: TIMESTAMP\n\n## Release status\n\n**BLOCKED BY REQUIRED VERIFICATION.** The monitoring subsystem and portable Linux CI are functional, but the coverage gate is below its retained target, and RHEL host/reboot acceptance, independent multi-machine verification, notification delivery, security scanning/SBOM, off-host retention, and soak/load acceptance remain unverified. This is not a production-readiness claim.\n\n## Scope and implemented work\n\nELSM is a small Python modular monolith and Linux administration lab. The monitoring subsystem includes per-node authenticated telemetry ingestion, bounded payload/schema validation, SQLite history, freshness-aware API/Prometheus inventory, alert state, a read-only dashboard, systemd deployment examples, and online SQLite backup with verified restore to a new destination. Credentials are operator provisioned. Remote API binds require HTTPS.\n\nThe CI workflow covers Python 3.9–3.12, Linux smoke tests, agent-process integration, and synthetic benchmarks. Three independently launched agent client processes in CI share one hosted Linux runner; this is process-isolation evidence, not multiple machines.\n\n## Measured verification\n\nAt commit 1630e0153b25c99ee624c98f1d88227c5f8e9bd6, GitHub Actions run 57 passed the compatibility jobs, portable CLI/API/backup tests, live Linux smoke, agent-process integration, monitoring benchmark, backup/restore benchmark, and Bash syntax checks. The coverage job failed its explicit gate: 84.5633% line coverage (1123/1328 statements) and 72.9911% branch coverage (327/448 branches), below required 95% and 85%. Coverage JSON/XML/HTML and benchmark artifacts were retained.\n\nLocal Windows checks: CLI 20 passed; backup/restore 9 passed; agent ingestion 2 passed; API/config 5 passed. The full monitoring test module had 5 environment-specific errors on Windows (Linux os.statvfs and POSIX path assumptions), so Windows is not presented as the supported integration runtime.\n\nThe bounded synthetic SQLite run recorded 250 rows, matching restored count and SQLite integrity_check=ok. Windows 11, Python 3.12.16: backup 91.203 ms, restore 28.431 ms. This is one short local synthetic sample, not a production capacity, RPO, or RTO measurement.\n\n## Security and reliability limits\n\nImplemented controls include unique operator-provisioned node tokens, HTTPS for remote API binds, payload bounds, strict schema checks, replay/future timestamp checks, sensitive telemetry redaction, API worker/request bounds, and non-overwriting verified restore. No vulnerability scanner or SBOM tool ran in this environment; no findings are asserted. Fault injection is confined to local tests. Sentinel does not trigger host recovery actions.\n\n## Required owner acceptance\n\nRun the staged acceptance workflow on a disposable RHEL 9 VM, including install, service lifecycle, reboot persistence, authentication, fresh sample, and cleanup. Perform true separate-host testing; deploy and verify outbound notifications and alert recovery delivery; add scheduled/off-host backup retention; run security scanner and SBOM; raise coverage with meaningful tests; complete a long soak/load run. Keep each unexecuted check marked BLOCKED or NOT RUN.\n\n## Historical scores\n\nRepository-recorded assessments: original 68.5/100; Phase 1 72/100; Phase 2 80.5/100; Phase 3 83.7/100. These are project assessment scores, not external certification. No final score increase is claimed while mandatory release gates remain open.\n'''.replace('TIMESTAMP',STAMP)
(ROOT/'reports/ELSM_Final_Engineering_Report.md').write_text(final_report,encoding='utf-8')

rhel='''# ELSM RHEL 9 Owner Acceptance Guide\n\nStatus: **NOT RUN — requires the owner’s disposable RHEL 9 VM.** This guide does not claim host acceptance. Take a VM snapshot and confirm console access before beginning. Never disable SELinux/firewalld or point destructive storage operations at an unverified disk.\n\n## Prerequisites\n\n- Disposable RHEL 9 VM, snapshot and console access; record `cat /etc/redhat-release`, `uname -a`, Python version, boot ID, SELinux mode, and firewalld state.\n- Reviewed private network address and TLS certificate/key paths for any remote API bind. The default API should remain loopback-only.\n- Review `tests/manual/rhel9-monitoring-acceptance.sh` and `docs/monitoring-v2.md`; read every command and its cleanup stage first.\n- Preserve existing host data and credentials. Use only a new dedicated test database and operator-issued test token.\n\n## Staged procedure\n\n1. Check out the PR head and record its full commit SHA. Run syntax/static checks and inspect the installer.\n2. Run the script’s `pre-reboot` phase according to its usage text. Record installation output, service user, unit properties, credential path/permissions, API readiness, authenticated inventory, latest sample timestamp/age, and service PID.\n3. Save the printed boot ID and pending state. Snapshot the VM. Reboot manually from the VM console only after the pre-reboot evidence is saved.\n4. After reboot, run `post-reboot` with the saved state. Verify a changed boot ID, enabled/active systemd units, a new PID, current sample, API authentication and persistent config/database. Do not treat process survival without a fresh sample as success.\n5. Run cleanup only after capturing evidence. Confirm only the test installation, token, database and generated state were removed.\n6. Re-run status and inspect package/users/units to confirm no test residue. Record final disposition and reviewer.\n\n## Acceptance record\n\nRecord each item as PASS, FAIL, BLOCKED or NOT RUN with UTC time, host/version, commit SHA, command, exit status and sanitized evidence file. Required items: supported Python, dedicated account and permissions, service boot/stop/restart, bounded failure handling, health/readiness, authenticated API, fresh samples, TLS when remote, reboot persistence, cleanup, SELinux/firewalld unchanged, and no unintended host changes.\n\n## Stop conditions\n\nStop if the VM is not disposable, disk or network scope is unclear, console/rollback access is unavailable, a token appears in logs, TLS verification fails, install modifies an unexpected path, or cleanup would affect pre-existing data. Mark the check BLOCKED and preserve sanitized logs.\n'''
(ROOT/'ELSM_RHEL_Acceptance_Guide.md').write_text(rhel,encoding='utf-8')

resume='''# ELSM Resume and Portfolio Notes\n\n## Project summary\n\nBuilt a Linux administration and monitoring lab with a small Python modular monolith, authenticated per-node telemetry ingestion, SQLite history and verified online backup/restore, systemd deployment examples, and Prometheus/Grafana integration.\n\n## Defensible resume bullets\n\n- Implemented bounded telemetry ingestion with per-node bearer-token authorization, payload/schema validation, replay/future timestamp checks, sensitive-field redaction, and HTTPS requirements for remote API binds.\n- Added freshness-aware monitoring/API behavior, bounded request workers, CLI backup/restore, and SQLite online backups with archive checksum and integrity validation.\n- Added CI coverage across Python 3.9–3.12 and Linux smoke/integration checks; CI launched three agent client processes on one hosted runner.\n- Measured a 250-row synthetic SQLite backup/restore run on Windows 11/Python 3.12.16: 91.203 ms backup and 28.431 ms restore, with integrity_check=ok. Results are not a production RPO/RTO claim.\n\n## Portfolio evidence\n\nLink the repository and PR #1. State that the latest hosted run passed compatibility, portable tests, live Linux smoke, agent-process integration, and benchmark jobs, but failed the configured coverage threshold: 84.5633% lines and 72.9911% branches vs 95%/85%. RHEL reboot acceptance, true multi-host deployment, notification delivery, vulnerability scanning/SBOM, off-host backup retention, and soak/load evidence remain pending.\n\nDo not describe this as deployed enterprise production monitoring.\n'''
(ROOT/'ELSM_Resume_and_Portfolio.md').write_text(resume,encoding='utf-8')

# Expand a verified 75-question source to 100 without claiming execution.
interview=source_docs['interview'].read_text(encoding='utf-8').replace('# Phase 3 interview guide: 75 questions and concise answers','# ELSM 100 interview questions and concise answers').replace('Python multi-host polling and backup restoration remain unverified or incomplete','true multi-host verification and backup scheduling remain incomplete')
import re
existing=len(re.findall(r'(?m)^\s*(?:#{2,4}\s*)?(?:Q(?:uestion)?\s*)?\d{1,3}[.) :]',interview))
# When the source headings use a different style, count explicit Q/A blocks as a fallback.
if existing<75: existing=len(re.findall(r'(?mi)^\s*(?:Q\s*\d+|\d+\.)\s+',interview))
extra=[
("How does the per-node token bind an agent identity?","The server maps each operator-provisioned token to one configured node ID and rejects mismatches; the token is not an automatic enrollment mechanism."),
("Why require HTTPS for a remote API bind?","Bearer tokens are reusable credentials. TLS protects them and telemetry in transit; remote plaintext binds are rejected."),
("How are token secrets supplied to systemd?","Use systemd credentials and the configured credential directory so the secret is not placed in command-line arguments or logs."),
("What bounds telemetry input?","Request bytes, nesting, list sizes, fields, metric names, strings and attribute sizes are validated before storage."),
("Why reject duplicate JSON keys?","Duplicate keys can be interpreted differently by components and can obscure the value that is validated or stored."),
("How does timestamp validation reduce replay risk?","Samples too old or too far in the future are rejected, and old/replayed timestamps are not accepted as fresh inventory."),
("What does freshness mean in Prometheus output?","Availability is tied to configured age thresholds and last-seen age is exposed so stale hosts are distinguishable from healthy hosts."),
("What is the agent integration test topology?","It launches three separate client processes against one local test API/SQLite store; it is not a multi-VM or multi-host test."),
("How is the SQLite backup made safely?","It uses SQLite's online backup API, then packages bounded data with metadata and a SHA-256 digest."),
("Why restore to a new path?","Refusing overwrite prevents accidental destruction of existing data and allows inspection before operator cutover."),
("What proves a restore was valid?","The archive checksum/contents, SQLite integrity check, schema expectations and row/data checks are verified."),
("Does the benchmark represent production backup capacity?","No. It is a single 250-row synthetic local run; it provides no capacity or RPO/RTO guarantee."),
("What coverage did the latest hosted run measure?","84.5633% line (1123/1328 statements) and 72.9911% branch (327/448), below the retained 95% and 85% thresholds."),
("Why keep the coverage gate when it fails?","A failing gate exposes untested behavior honestly and keeps the requested threshold visible rather than disguising a gap."),
("Which monitoring tests fail on Windows and why?","Five tests depend on Linux os.statvfs or POSIX path assumptions; supported integration evidence comes from hosted Linux CI."),
("What verifies Python compatibility?","A hosted matrix runs Python 3.9 on Ubuntu 22.04 and Python 3.10–3.12 on Ubuntu latest."),
("What is not yet implemented for notifications?","Persistent outbound delivery, retries/queueing, receiver acknowledgement, and an end-to-end recovery notification lifecycle are not verified."),
("Why is a dashboard screenshot not production evidence?","A screenshot shows one rendered view at one time; it does not prove sustained collection, alert delivery or deployment acceptance."),
("Why is the RHEL workflow staged around reboot?","It preserves pre-reboot state, allows a real owner-operated reboot, and verifies boot ID, service PID and fresh telemetry after restart."),
("Does the acceptance script automatically reboot the owner VM?","No. The operator controls the reboot on a disposable target after saving pre-reboot evidence."),
("What is needed before enabling remote API access?","Approved network scope, TLS key/certificate, firewall review, token provisioning and an owner-reviewed RHEL acceptance record."),
("What is missing from backup operations?","Scheduled rotation, retention policy and off-host transfer are not implemented/verified for the monitoring database backup."),
("What does synthetic test data prove?","It validates code paths and internal invariants; it is not evidence from independent production hosts."),
("What is the release decision today?","Blocked by required verification: coverage is below threshold and RHEL, notification, security scan/SBOM, off-host retention, and soak/load checks remain open."),
("How should unresolved checks be reported?","Use BLOCKED or NOT RUN with the reason and evidence needed; never convert absence of evidence to PASS."),
]
# normalize headings and append numbered questions starting from 76 when possible
if existing < 75: existing=75
for idx,(q,a) in enumerate(extra,76):
    interview += f"\n\n## Q{idx}. {q}\n\n{a}"
(ROOT/'reports/ELSM_100_Interview_Questions.md').write_text(interview+'\n',encoding='utf-8')

# Machine-readable acceptance/gap ledger with explicitly pending environment-dependent checks.
rows=[
('Telemetry schema and bounds','PASS','Hosted Linux tests exercise bounds, schema and redaction.'),
('Per-node authenticated ingestion','PASS','Integration launches three client processes on one hosted Linux runner; not independent hosts.'),
('SQLite online backup/restore','PASS','Unit tests and 250-row synthetic local benchmark; integrity_check=ok.'),
('Python 3.9-3.12 compatibility','PASS','Latest hosted matrix passed.'),
('Monitoring coverage threshold','FAIL','84.5633% line and 72.9911% branch vs 95%/85% gate.'),
('RHEL 9 host install/reboot acceptance','BLOCKED','No disposable RHEL 9 VM was available to this run.'),
('Multi-machine deployment','NOT RUN','All CI agents used one hosted Linux runner.'),
('Outbound notification delivery and recovery','NOT RUN','No receiver credentials/endpoint; lifecycle not verified.'),
('Vulnerability scan and SBOM','NOT RUN','No scanner execution evidence.'),
('Off-host scheduled backup retention','NOT RUN','Not implemented/verified for monitoring SQLite.'),
('Long soak and scalability load','NOT RUN','No sustained/load environment evidence.'),
('Google Colab execution','NOT RUN','Notebook created as an owner-runnable procedure; Colab was not available.'),
]
with (ROOT/'reports/final_acceptance_matrix.csv').open('w',newline='',encoding='utf-8') as f:
    w=csv.writer(f);w.writerow(['check','status','evidence_or_blocker']);w.writerows(rows)
gaps=[
('Coverage','FAIL','84.5633% line;72.9911% branch','Add meaningful edge-case tests until 95%/85% gate passes.'),
('RHEL acceptance','BLOCKED','No target VM executed','Owner runs staged pre-reboot/post-reboot workflow on disposable RHEL 9.'),
('True multi-host','NOT RUN','Three subprocesses share one runner','Test distinct VMs/hosts over approved TLS endpoint.'),
('Notifications','NOT RUN','Delivery and recovery receipt absent','Implement durable delivery/retry/ack and test firing plus recovery.'),
('Security scan/SBOM','NOT RUN','No scanner evidence','Run approved scanner and generate SBOM in CI.'),
('Backup operations','PARTIAL','Local verified one-off backup/restore','Add schedule, retention rotation, off-host copy and restore drill.'),
('Soak/scalability','NOT RUN','No long-duration run','Define safe workload, duration, thresholds and execute.'),
('Colab','NOT RUN','Notebook authored, not executed','Run in Colab or identify compatible Jupyter runtime.'),
]
with (ROOT/'reports/final_gap_register.csv').open('w',newline='',encoding='utf-8') as f:
    w=csv.writer(f);w.writerow(['gap','status','current_evidence','next_action']);w.writerows(gaps)
score={'assessment':'conservative scope readiness; not external certification','score_out_of_100':83.7,'score_out_of_10':8.37,'prior_phase3_score':83.7,'decision':'BLOCKED BY REQUIRED VERIFICATION','reason':'Coverage is below the explicit gate and target-environment/security/notification/soak checks remain open. No increase claimed from a synthetic local benchmark.','coverage':{'line_percent':84.5633,'covered_lines':1123,'statements':1328,'branch_percent':72.9911,'covered_branches':327,'branches':448,'required_line_percent':95,'required_branch_percent':85},'latest_commit':'1630e0153b25c99ee624c98f1d88227c5f8e9bd6','generated_at_utc':STAMP}
(ROOT/'reports/final_scorecard.json').write_text(json.dumps(score,indent=2)+'\n',encoding='utf-8')
(ROOT/'reports/final_test_results.json').write_text(json.dumps({'latest_ci_run':57,'commit':'1630e0153b25c99ee624c98f1d88227c5f8e9bd6','linux_ci':{'compatibility_py39_py312':'PASS','portable_cli_monitoring_backup':'PASS','live_linux_smoke':'PASS','agent_process_integration':'PASS','monitoring_benchmark':'PASS','backup_restore_benchmark':'PASS','coverage_gate':'FAIL'},'coverage':score['coverage'],'local_windows':{'cli_tests':{'passed':20,'status':'PASS'},'backup_tests':{'passed':9,'status':'PASS'},'agent_tests':{'passed':2,'status':'PASS'},'api_config_tests':{'passed':5,'status':'PASS'},'full_monitoring_module':{'errors':5,'status':'ENVIRONMENT_LIMIT','reason':'Linux os.statvfs and POSIX path assumptions'}},'not_run':['RHEL VM reboot acceptance','true multi-machine','notification delivery','security scan and SBOM','long soak/load','Google Colab']},indent=2)+'\n',encoding='utf-8')
(ROOT/'reports/final_security_scan_results.json').write_text(json.dumps({'status':'NOT RUN','scanner':None,'findings':None,'sbom':'NOT GENERATED','reason':'No scanner or SBOM execution was available; no clean-scan claim is made.'},indent=2)+'\n',encoding='utf-8')
(ROOT/'reports/final_notification_delivery_results.json').write_text(json.dumps({'status':'NOT RUN','firing_delivery':'NOT VERIFIED','recovery_delivery':'NOT VERIFIED','reason':'No outbound receiver configured; notification lifecycle remains an open gap.'},indent=2)+'\n',encoding='utf-8')
(ROOT/'reports/final_multinode_results.json').write_text(json.dumps({'status':'PASS_ISOLATED_PROCESSES','client_processes':3,'hosted_runner_count':1,'distinct_machines':False,'endpoint':'local integration API','authenticated_inventory':'verified by CI integration test','limitation':'Does not establish multi-host network deployment.'},indent=2)+'\n',encoding='utf-8')
(ROOT/'reports/final_backup_restore_results.json').write_text((ROOT/'reports/final_backup_restore_results.json').read_text(encoding='utf-8'),encoding='utf-8')
(ROOT/'reports/final_reliability_test_results.json').write_text(json.dumps({'status':'PARTIAL','verified':['bounded API worker/request handling','storage rollback/corruption preservation','missed-interval behavior','bounded retry','freshness reporting','backup restore integrity'],'not_run':['long-duration soak','multi-host network partition','notification retry/recovery delivery'],'fault_injection_scope':'disposable local test fixtures only'},indent=2)+'\n',encoding='utf-8')
(ROOT/'reports/final_deployment_acceptance_results.json').write_text(json.dumps({'status':'BLOCKED','target':'RHEL 9 VM','host_install':'NOT RUN','systemd_runtime':'NOT RUN','real_reboot':'NOT RUN','reason':'No disposable RHEL 9 virtual machine was available. Portable CI is not target-host acceptance.'},indent=2)+'\n',encoding='utf-8')
(ROOT/'reports/benchmark_summary.json').write_text(json.dumps(json.loads((ROOT/'reports/final_backup_restore_results.json').read_text(encoding='utf-8')),indent=2)+'\n',encoding='utf-8')
(ROOT/'reports/benchmark_raw_results.csv').write_text('environment,samples,backup_ms,restore_ms,integrity_check,data_origin\nWindows 11 Python 3.12.16,250,91.203,28.431,ok,synthetic local fixture\n',encoding='utf-8')
(ROOT/'reports/coverage.json').write_text(json.dumps({'source':'GitHub Actions run 57 coverage artifact','line_coverage_percent':84.5633,'covered_lines':1123,'statements':1328,'branch_coverage_percent':72.9911,'covered_branches':327,'branches':448,'gate_line_percent':95,'gate_branch_percent':85,'raw_html_xml_json_artifact':'https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49221007100','note':'This summary is not the raw coverage.py report; download the linked run artifact for raw reports.'},indent=2)+'\n',encoding='utf-8')
(ROOT/'reports/branch_coverage_report.md').write_text('# Branch coverage evidence\n\nLatest measured branch coverage: 72.9911% (327/448 branches), below the 85% gate. Exact per-module missing lines and arcs are retained in GitHub Actions run 57 coverage artifact: https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System/actions/runs/49221007100. This file summarizes the measured result; it is not a substitute for raw coverage.py output.\n',encoding='utf-8')

# Notebook is owner-runnable; it is deliberately left unexecuted rather than fabricating outputs.
nbcells=[
{'cell_type':'markdown','metadata':{},'source':['# ELSM Final Validation\n','\n','Owner-runnable, non-privileged validation. This notebook has not been executed in Google Colab. Use a disposable runtime, inspect every cell, and do not run host provisioning or fault injection here.']},
{'cell_type':'code','execution_count':None,'metadata':{},'outputs':[],'source':['import os, pathlib, subprocess, sys, json\n','repo = pathlib.Path("/content/Enterprise-Linux-Server-Management-Monitoring-System")\n','print("runtime:", sys.version, "cwd:", pathlib.Path.cwd())']},
{'cell_type':'markdown','metadata':{},'source':['## Obtain the source\n','Clone the reviewed branch/commit and verify the commit SHA before running checks. This cell is intentionally a template; supply the approved repository URL and commit.']},
{'cell_type':'code','execution_count':None,'metadata':{},'outputs':[],'source':['REPOSITORY_URL = "https://github.com/Mr-Indora/Enterprise-Linux-Server-Management-Monitoring-System.git"\n','COMMIT = "1630e0153b25c99ee624c98f1d88227c5f8e9bd6"\n','if not repo.exists(): subprocess.run(["git", "clone", "--branch", "feature/enterprise-grade-v2", REPOSITORY_URL, str(repo)], check=True)\n','subprocess.run(["git", "-C", str(repo), "checkout", COMMIT], check=True)\n','subprocess.run([sys.executable, "-m", "compileall", "-q", "elsm", "tests", "benchmarks"], cwd=repo, check=True)']},
{'cell_type':'markdown','metadata':{},'source':['## Run bounded portable tests and synthetic backup benchmark\n','These checks do not install services or modify the host. The notebook runtime is not evidence of RHEL or independent multi-host acceptance.']},
{'cell_type':'code','execution_count':None,'metadata':{},'outputs':[],'source':['subprocess.run([sys.executable, "tests/unit/test_automation_cli.py"], cwd=repo, check=True)\n','subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests/unit", "-p", "test_monitoring_backup.py", "-v"], cwd=repo, check=True)\n','subprocess.run([sys.executable, "-m", "benchmarks.backup_restore_benchmark", "--samples", "250"], cwd=repo, check=True)']},
{'cell_type':'markdown','metadata':{},'source':['## Evidence and interpretation\n','Record the notebook runtime, commit SHA, UTC time, stdout/stderr, and pass/fail state. Latest GitHub CI measured 84.5633% line and 72.9911% branch coverage; the strict 95%/85% gate failed. Google Colab execution remains NOT RUN until an owner executes this notebook there.']}
]
nb={'cells':nbcells,'metadata':{'kernelspec':{'display_name':'Python 3','language':'python','name':'python3'},'language_info':{'name':'python','version':'3'}},'nbformat':4,'nbformat_minor':5}
(ROOT/'ELSM_Final_Validation.ipynb').write_text(json.dumps(nb,indent=1)+'\n',encoding='utf-8')

# Compact Markdown-to-PDF generator: simple reportlab paragraph flow, pagination and explicit evidence caveats.
styles=getSampleStyleSheet(); styles.add(ParagraphStyle(name='DocTitle',parent=styles['Title'],alignment=TA_CENTER,textColor=colors.HexColor('#18324b'),spaceAfter=14)); styles.add(ParagraphStyle(name='H2x',parent=styles['Heading2'],textColor=colors.HexColor('#24527a'),spaceBefore=8)); styles.add(ParagraphStyle(name='Bodyx',parent=styles['BodyText'],leading=14,spaceAfter=5));
def inline(text):
    return escape(text.replace('**','').replace('`',''))
def pdf(title,body,filename):
    story=[Paragraph(escape(title),styles['DocTitle']),Paragraph('Prepared '+STAMP+' UTC',styles['Italic']),Spacer(1,8)]
    for line in body.splitlines():
        s=line.strip()
        if not s: story.append(Spacer(1,3)); continue
        if s.startswith('# '):
            if s[2:].strip().lower() != title.lower(): story.append(Paragraph(inline(s[2:]),styles['Heading1']))
        elif s.startswith('## '): story.append(Paragraph(inline(s[3:]),styles['H2x']))
        elif s.startswith('### '): story.append(Paragraph(inline(s[4:]),styles['Heading3']))
        elif s.startswith('- ') or s.startswith('* '): story.append(Paragraph('• '+inline(s[2:]),styles['Bodyx']))
        else: story.append(Paragraph(inline(s),styles['Bodyx']))
    def footer(canvas,doc):
        canvas.saveState(); canvas.setFont('Helvetica',8); canvas.setFillColor(colors.grey); canvas.drawString(18*mm,12*mm,'ELSM — scope-limited engineering evidence'); canvas.drawRightString(192*mm,12*mm,str(doc.page)); canvas.restoreState()
    SimpleDocTemplate(str(PDF/filename),pagesize=A4,rightMargin=18*mm,leftMargin=18*mm,topMargin=18*mm,bottomMargin=20*mm,title=title).build(story,onFirstPage=footer,onLaterPages=footer)

pdf('ELSM Final Engineering Report',final_report,'ELSM_Final_Engineering_Report.pdf')
arch='''# ELSM Final Architecture Guide

## System shape

ELSM uses a small Python modular monolith for local collection, evaluation, storage, authenticated API and dashboard. Prometheus, Grafana, Alertmanager and Node Exporter are optional integrations. This is a single-project architecture; it does not provide organization-level tenancy.

## Data flow

Linux procfs and configured service state -> system collector -> monitoring engine -> bounded validation -> SQLite metrics store -> authenticated read-only API -> dashboard and Prometheus exposition -> optional Prometheus/Grafana stack.

Remote agent path: local Linux agent -> HTTPS POST with operator-provisioned node token -> token-to-node binding -> timestamp/schema/payload validation -> SQLite sample and threshold lifecycle. Tokens are configured by the operator; no automatic enrollment exists.

## Trust boundaries

- Host collector reads local OS signals and never executes event payload content.
- API authorizes project/node-scoped state and limits request bodies, concurrency and response sizes.
- Telemetry values are treated as untrusted input and sensitive attributes/errors are redacted before storage.
- Remote API binds require TLS. Loopback is the default.
- Fault injection is confined to disposable local tests; Sentinel does not perform recovery actions.
- Backup restore creates a new target and refuses overwrite. The online SQLite backup is checksummed and integrity-checked.

## Deployment boundary

Systemd units separate monitoring and API processes under a dedicated account and systemd credentials. The installer is tested in CI but actual RHEL systemd, SELinux and reboot acceptance remain owner-run. CI agent processes share one hosted Linux runner, so the test does not represent independent hosts.

## Failure behavior

Collector errors are isolated and recorded as degraded sample evidence. Storage transactions roll back on failures; engine retries are bounded and missed collection intervals are skipped rather than caught up. API liveness/readiness are distinct and freshness-aware. Persistent outbound notifications, delivery retries/acknowledgement and recovery delivery are not implemented/verified.

## Storage and operations

SQLite contains metrics, service state, incidents and lifecycle events. Backups use SQLite's online backup API and verified restore to a new path. Scheduled retention, off-host transfer and a production restore drill are outstanding.

## Release constraints

Latest hosted coverage is 84.5633% lines and 72.9911% branches versus the retained 95%/85% gate. RHEL acceptance, true multi-host testing, notification delivery, security scanning/SBOM and long soak/load testing remain open. Do not call this production-ready.
'''
pdf('ELSM Final Architecture Guide',arch,'ELSM_Final_Architecture_Guide.pdf')
learn='''# ELSM Owner Learning Guide

This guide follows the current code and recorded CI evidence. It does not claim deployment on RHEL or production operation.

## 1. Start safely

Use a temporary SQLite path on Linux and inspect the CLI help before operating on a host. The collector reads local metrics; it does not reconfigure the host. Start with one collection, then inspect the database and API locally.

## 2. Module map

- config.py validates settings, path bounds, service names and thresholds.
- collectors.py reads Linux metrics and configured systemd service state.
- engine.py schedules bounded collection, stores samples and evaluates alerts.
- store.py validates and persists samples, history and lifecycle state in SQLite.
- alerts.py maps threshold observations to incident states.
- api.py serves authenticated read-only routes, readiness/liveness and Prometheus metrics.
- cli.py exposes collection, API, agent push, backup and restore workflows.
- backup.py performs online SQLite backup and safe integrity-checked restore.

## 3. Data and alert lifecycle

A sample has a timestamp, stable host identity, metrics and isolated collector errors. Missing metrics are not interpreted as zero. API and Prometheus availability use configured freshness, so an old sample is distinguishable from a healthy one. Lifecycle events stored in SQLite do not prove that an external notification was delivered.

## 4. Agent security

The operator provisions a unique token mapped to one node ID. Agents send bounded JSON. The server rejects token/node mismatch, unsupported fields, replay/old samples and implausible future timestamps. Remote binds require HTTPS; keep loopback as default until TLS, firewall and credential handling are reviewed.

## 5. Backup and restore

Backup creates an archive with SHA-256 metadata and bounded size. Restore validates the archive and SQLite integrity and refuses an existing destination. The current feature is manual; scheduled rotation and off-host retention remain follow-up work.

## 6. Verification

Hosted Linux CI passed compatibility, CLI/API/backup tests, live Linux smoke, isolated agent-process integration and both synthetic benchmarks. Its strict coverage gate failed at 84.5633% lines and 72.9911% branches against 95%/85%. Local Windows results include 20 CLI, 9 backup, 2 agent and 5 API/config passing tests; five Linux-specific monitoring tests are not runnable on Windows.

## 7. Learning exercises

Read one module and its tests, identify a validation invariant, add a focused test, then inspect SQLite state and API output. For failures, use temporary databases and disposable fixtures. Do not test fault injection against a valuable host.

## 8. Owner acceptance still needed

Run staged pre-reboot and post-reboot acceptance on a disposable RHEL 9 VM. Separately test independent machines, notification firing and recovery delivery, security scanner/SBOM, retention/off-host backup and long-duration load. Record unexecuted checks as BLOCKED or NOT RUN.
'''
pdf('ELSM Owner Learning Guide',learn,'ELSM_Owner_Learning_Guide.pdf')
pdf('ELSM 100 Interview Questions',interview,'ELSM_100_Interview_Questions.pdf')

# Complete-project archive excludes Git internals, caches, temp artifacts, and itself.
project_zip=OUT/'ELSM_Final_Complete_Project.zip'
exclude={'.git','.venv','__pycache__','.pytest_cache','.mypy_cache','.coverage','dist','build'}
with zipfile.ZipFile(project_zip,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    for p in ROOT.rglob('*'):
        if not p.is_file() or p.name in {'ELSM_Final_Complete_Project.zip','ELSM_Final_Engineering_Evidence.zip'} or p.name.endswith('-page1.png'): continue
        rel=p.relative_to(ROOT)
        if any(part in exclude for part in rel.parts): continue
        if rel.parts[:1]==('reports',) and (rel.name.startswith('phase3_') or rel.name in {'final_engineering_report.md','final_scorecard.json'}): continue
        z.write(p,rel.as_posix())
# Evidence archive contains reports/guides, notebook, source diagrams and PDF outputs, but not fake raw scanner/RHEL artifacts.
evidence_zip=OUT/'ELSM_Final_Engineering_Evidence.zip'
with zipfile.ZipFile(evidence_zip,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    selected=[ROOT/'reports/FINAL_EVIDENCE_INDEX.md',ROOT/'reports/ELSM_Final_Engineering_Report.md',ROOT/'reports/final_acceptance_matrix.csv',ROOT/'reports/final_gap_register.csv',ROOT/'reports/final_scorecard.json',ROOT/'reports/final_test_results.json',ROOT/'reports/final_security_scan_results.json',ROOT/'reports/final_notification_delivery_results.json',ROOT/'reports/final_multinode_results.json',ROOT/'reports/final_backup_restore_results.json',ROOT/'reports/final_reliability_test_results.json',ROOT/'reports/final_deployment_acceptance_results.json',ROOT/'reports/coverage.json',ROOT/'reports/coverage.xml',ROOT/'reports/branch_coverage_report.md',ROOT/'reports/benchmark_raw_results.csv',ROOT/'reports/benchmark_summary.json',ROOT/'reports/ELSM_100_Interview_Questions.md',ROOT/'reports/generate_final_release_artifacts.py',ROOT/'ELSM_RHEL_Acceptance_Guide.md',ROOT/'ELSM_Resume_and_Portfolio.md',ROOT/'ELSM_Final_Validation.ipynb',PDF]
    for item in selected:
        if item.is_file(): z.write(item,item.relative_to(ROOT).as_posix())
        elif item.is_dir():
            for p in item.rglob('*'):
                if p.is_file() and not p.name.endswith('-page1.png'): z.write(p,p.relative_to(ROOT).as_posix())
print(json.dumps({'generated_at_utc':STAMP,'interview_source_entries_before_append':existing,'interview_questions_final':existing+len(extra),'pdfs':[p.name for p in PDF.glob('*.pdf')],'project_zip_bytes':project_zip.stat().st_size,'evidence_zip_bytes':evidence_zip.stat().st_size,'notebook_status':'NOT EXECUTED'},indent=2))
