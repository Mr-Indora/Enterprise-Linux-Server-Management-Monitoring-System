"""Bounded local three-agent soak using real collectors and API telemetry.
Three client subprocesses and the central API share one Linux runner; this is not multi-host evidence.
"""
from __future__ import annotations
import argparse
import concurrent.futures
import json
import os
import resource
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from elsm.monitoring import api as api_module
from elsm.monitoring.api import create_server
from elsm.monitoring.store import MetricsStore
from elsm.monitoring.cli import _start_availability_worker


def percentile(values: list[float], fraction: float) -> float | None:
    if not values: return None
    ordered=sorted(values)
    return ordered[min(len(ordered)-1,int((len(ordered)-1)*fraction))]


def rss_kib() -> int | None:
    try:
        for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("VmRSS:"): return int(line.split()[1])
    except OSError:
        return None
    return None


def wait_for_recovery(store: MetricsStore, host_id: str, timeout_seconds: float = 3.0, poll_interval: float = 0.05) -> float | None:
    deadline = time.monotonic() + timeout_seconds
    while True:
        incidents = store.incidents(host_id=host_id)
        if incidents and incidents[0]["status"] == "resolved":
            return time.monotonic()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(poll_interval, remaining))


def run_soak(duration_seconds: int, output: Path) -> dict[str,Any]:
    if not 15 <= duration_seconds <= 3600: raise ValueError("duration must be between 15 and 3600 seconds")
    temp=tempfile.TemporaryDirectory(prefix="elsm-soak-")
    root=Path(temp.name)
    database=root/"monitoring.sqlite3"
    config=root/"agent.json"
    config.write_text(json.dumps({"database":":memory:","disk_paths":["/"]}),encoding="utf-8")
    store=MetricsStore(str(database))
    token="soak-dashboard-"+secrets.token_urlsafe(32)
    nodes={f"soak-node-{i}":secrets.token_urlsafe(32) for i in range(1,4)}
    server=create_server("127.0.0.1",0,store,token,freshness_seconds=1,agent_tokens=nodes)
    api_module._OFFLINE_SECONDS=2
    thread=threading.Thread(target=server.serve_forever,name="soak-api",daemon=True)
    thread.start()
    reconciliation_stop=threading.Event()
    reconciliation_worker=_start_availability_worker(store,reconciliation_stop,freshness_seconds=1,interval_seconds=0.1)
    endpoint="http://127.0.0.1:%d/api/agent/metrics"%server.server_address[1]
    environment=dict(os.environ,PYTHONPATH=str(ROOT))
    read_latencies=[]
    api_reads=0

    def push(node: str) -> tuple[bool,float]:
        env=dict(environment,ELSM_AGENT_TOKEN=nodes[node])
        begin=time.monotonic()
        result=subprocess.run(
            [sys.executable,"-m","elsm.monitoring.cli","agent-push","--config",str(config),
             "--node-id",node,"--endpoint",endpoint],
            cwd=ROOT,env=env,capture_output=True,text=True,timeout=10,
        )
        return result.returncode==0,(time.monotonic()-begin)*1000

    def inventory() -> dict[str,Any]:
        nonlocal api_reads
        begin=time.monotonic()
        request=urllib.request.Request(
            "http://127.0.0.1:%d/api/hosts?limit=20"%server.server_address[1],
            headers={"Authorization":"Bearer "+token})
        with urllib.request.urlopen(request,timeout=3) as response:
            result=json.loads(response.read(65537).decode("utf-8"))
        api_reads+=1
        read_latencies.append((time.monotonic()-begin)*1000)
        return result

    try:
        began_at=datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        start=time.monotonic()
        parent_cpu=time.process_time()
        children_cpu=resource.getrusage(resource.RUSAGE_CHILDREN).ru_utime+resource.getrusage(resource.RUSAGE_CHILDREN).ru_stime
        rss_start=rss_kib()
        db_start=sum(path.stat().st_size for path in (database,Path(str(database)+"-wal")) if path.exists())
        latencies=[]
        per_node={node:{"attempts":0,"successes":0} for node in nodes}
        attempted=succeeded=api_errors=cycles=0
        disconnected_at=offline_at=recovered_at=None
        offline_incident_opened=False
        offline_node="soak-node-3"
        reconnect=False
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            while time.monotonic()-start<duration_seconds:
                elapsed=time.monotonic()-start
                if disconnected_at is None and elapsed>=max(4,duration_seconds*0.35):
                    disconnected_at=time.monotonic()
                active=[node for node in nodes if not (node==offline_node and disconnected_at is not None and recovered_at is None)]
                results=list(pool.map(push,active))
                attempted+=len(results)
                succeeded+=sum(ok for ok,_ in results)
                api_errors+=sum(not ok for ok,_ in results)
                latencies.extend(ms for _,ms in results)
                for node,(ok,_latency) in zip(active,results):
                    per_node[node]["attempts"]+=1
                    per_node[node]["successes"]+=int(ok)
                cycles+=1
                try:
                    incident_rows=store.incidents(host_id=offline_node)
                    if disconnected_at is not None and incident_rows and incident_rows[0]["status"]=="open" and offline_at is None:
                        offline_at=time.monotonic()
                        offline_incident_opened=True
                        reconnect=True
                except Exception:
                    api_errors+=1
                if reconnect:
                    ok,latency=push(offline_node)
                    attempted+=1; succeeded+=int(ok); api_errors+=int(not ok); latencies.append(latency)
                    per_node[offline_node]["attempts"]+=1
                    per_node[offline_node]["successes"]+=int(ok)
                    reconnect=False
                    try:
                        if ok:
                            recovered_at=wait_for_recovery(store, offline_node)
                    except Exception:
                        api_errors+=1
                time.sleep(min(0.5,max(0.0,duration_seconds-(time.monotonic()-start))))
        ended_at=datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        wall=time.monotonic()-start
        process_cpu=time.process_time()-parent_cpu
        final_children=resource.getrusage(resource.RUSAGE_CHILDREN).ru_utime+resource.getrusage(resource.RUSAGE_CHILDREN).ru_stime
        cpu=100*(process_cpu+final_children-children_cpu)/max(wall,0.001)
        db_bytes=sum(path.stat().st_size for path in (database,Path(str(database)+"-wal")) if path.exists())
        rss_end=rss_kib()
        api_requests=attempted+api_reads
        report={
            "environment":"GitHub-hosted Ubuntu; one runner with local API and separate CLI agent child processes",
            "started_at":began_at,"finished_at":ended_at,"duration_seconds":round(wall,3),
            "actual_agent_processes":3,"physical_hosts":1,"synthetic_inventory_rows":0,"cycles":cycles,
            "collection_attempts":attempted,"collection_successes":succeeded,
            "collection_success_percent":round(100*succeeded/attempted,3) if attempted else 0,
            "per_node_collection":per_node,
            "api_reads":api_reads,
            "api_requests_total":api_requests,
            "api_requests_per_second":round(api_requests/max(wall,0.001),3),
            "api_error_rate_percent":round(100*api_errors/api_requests,4) if api_requests else 0,
            "api_errors":api_errors,
            "inventory_read_latency_ms":{"p50":round(percentile(read_latencies,.50) or 0,3),
                "p95":round(percentile(read_latencies,.95) or 0,3),"p99":round(percentile(read_latencies,.99) or 0,3),
                "sample_count":len(read_latencies)},
            "agent_push_latency_ms":{"p50":round(percentile(latencies,.50) or 0,3),
                "p95":round(percentile(latencies,.95) or 0,3),"p99":round(percentile(latencies,.99) or 0,3),
                "sample_count":len(latencies)},
            "cpu_percent_parent_plus_waited_children":round(cpu,3),
            "parent_process_rss_start_kib":rss_start,
            "parent_process_rss_end_kib":rss_end,
            "parent_process_rss_growth_kib":(rss_end-rss_start) if rss_end is not None and rss_start is not None else None,
            "database_and_wal_start_bytes":db_start,
            "database_and_wal_final_bytes":db_bytes,
            "database_and_wal_growth_bytes":db_bytes-db_start,
            "offline_detection_seconds":round(offline_at-disconnected_at,3) if offline_at and disconnected_at else None,
            "recovery_seconds_from_offline_detection":round(recovered_at-offline_at,3) if recovered_at and offline_at else None,
            "offline_threshold_override_seconds":2,
            "offline_incident_opened":offline_incident_opened}
        if succeeded!=attempted or api_errors or offline_at is None or recovered_at is None or not offline_incident_opened:
            raise RuntimeError("soak acceptance failed: "+json.dumps(report,sort_keys=True))
        output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n",encoding="utf-8")
        print(json.dumps(report,sort_keys=True))
        return report
    finally:
        reconciliation_stop.set()
        reconciliation_worker.join(timeout=3)
        server.shutdown(); server.server_close(); thread.join(timeout=3); temp.cleanup()


def main() -> int:
    parser=argparse.ArgumentParser()
    parser.add_argument("--duration-seconds",type=int,default=30)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    run_soak(args.duration_seconds,args.output)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
