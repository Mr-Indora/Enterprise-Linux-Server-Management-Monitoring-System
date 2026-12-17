"""Local collector and read-only management API entry point."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import signal
import sqlite3
import threading
import ssl
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .api import create_server, reconcile_node_availability
from .backup import create_sqlite_backup, restore_sqlite_backup
from .config import load_config
from .collectors import SystemCollector
from .engine import MonitoringEngine
from .store import MetricsStore
from .webhooks import WebhookDispatcher

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "config" / "monitoring.json"


def _api_token() -> str:
    token = os.environ.get("ELSM_API_TOKEN", "")
    credential_dir = os.environ.get("CREDENTIALS_DIRECTORY")
    if not token and credential_dir:
        try:
            token = (Path(credential_dir) / "api-token").read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise ValueError("API token credential is unavailable") from exc
    return token


def _agent_tokens() -> dict[str, str]:
    credential_dir = os.environ.get("CREDENTIALS_DIRECTORY")
    if not credential_dir:
        return {}
    path = Path(credential_dir) / "agent-tokens"
    try:
        content = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise ValueError("agent token credential is unavailable") from exc
    if len(content.encode("utf-8")) > 65536:
        raise ValueError("agent token credential exceeds 65536 bytes")
    try:
        def unique_keys(pairs):
            result = {}
            for key, item in pairs:
                if key in result:
                    raise ValueError("duplicate agent node ID")
                result[key] = item
            return result
        value = json.loads(content, object_pairs_hook=unique_keys)
    except json.JSONDecodeError as exc:
        raise ValueError("agent token credential must be valid JSON") from exc
    if not isinstance(value, dict):
        raise ValueError("agent token credential must be a JSON object")
    return value


def _agent_token() -> str:
    token = os.environ.get("ELSM_AGENT_TOKEN", "")
    credential_dir = os.environ.get("CREDENTIALS_DIRECTORY")
    if not token and credential_dir:
        try:
            token = (Path(credential_dir) / "agent-token").read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise ValueError("agent token credential is unavailable") from exc
    if len(token) < 32:
        raise ValueError("set ELSM_AGENT_TOKEN or provide a systemd agent-token credential of at least 32 characters")
    return token


def _agent_push(endpoint: str, node_id: str, config_path: Path, token: str) -> dict[str, str]:
    parsed = urllib.parse.urlsplit(endpoint)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("agent endpoint must be an HTTP(S) URL without user information")
    if parsed.path != "/api/agent/metrics" or parsed.query or parsed.fragment:
        raise ValueError("agent endpoint path must be exactly /api/agent/metrics")
    if parsed.scheme != "https" and parsed.hostname not in {"127.0.0.1", "::1", "localhost"}:
        raise ValueError("remote agent endpoints require HTTPS")
    config = load_config(config_path)
    collector = SystemCollector(config.proc_root, config.disk_paths, config.services)
    sample = collector.collect()
    sample["host_id"] = node_id
    body = json.dumps(sample, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(body) > 131072:
        raise ValueError("collected sample exceeds the 131072-byte request limit")
    request = urllib.request.Request(endpoint, data=body, method="POST", headers={
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json",
        "Accept": "application/json",
    })
    try:
        with urllib.request.urlopen(request, timeout=5, context=ssl.create_default_context()) as response:  # nosec B310: endpoint scheme is restricted to loopback HTTP or HTTPS above.
            if response.status != 202:
                raise RuntimeError(f"agent ingestion returned HTTP {response.status}")
            response_body = response.read(4097)
            if len(response_body) > 4096:
                raise RuntimeError("agent ingestion acknowledgement exceeded 4096 bytes")
            result = json.loads(response_body.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"agent ingestion rejected the sample (HTTP {exc.code})") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"agent ingestion connection failed: {exc.reason}") from None
    if not isinstance(result, dict) or result.get("status") != "accepted" or result.get("host_id") != node_id:
        raise RuntimeError("agent ingestion returned an invalid acknowledgement")
    return {"status": "accepted", "host_id": node_id, "timestamp": str(result.get("timestamp", ""))}





def _start_availability_worker(store: MetricsStore, stop: threading.Event, *,
                              freshness_seconds: int = 180, interval_seconds: float = 30.0) -> threading.Thread:
    def reconcile_loop() -> None:
        while not stop.is_set():
            try:
                reconcile_node_availability(store, freshness_seconds=freshness_seconds)
            except Exception:
                import logging
                logging.getLogger(__name__).exception("node availability reconciliation failed")
            if stop.wait(interval_seconds):
                break
    worker = threading.Thread(target=reconcile_loop, name="elsm-availability-reconciler", daemon=True)
    worker.start()
    return worker

def _start_webhook_worker(store: MetricsStore, stop: threading.Event) -> threading.Thread | None:
    destination = os.environ.get("ELSM_WEBHOOK_URL", "").strip()
    if not destination:
        return None
    allowed_hosts = [part.strip() for part in os.environ.get("ELSM_WEBHOOK_ALLOWED_HOSTS", "").split(",") if part.strip()]
    token = os.environ.get("ELSM_WEBHOOK_TOKEN", "")
    credential_dir = os.environ.get("CREDENTIALS_DIRECTORY")
    if not token and credential_dir:
        try:
            token = (Path(credential_dir) / "webhook-token").read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            token = ""
        except OSError as exc:
            raise ValueError("webhook token credential is unavailable") from exc
    dispatcher = WebhookDispatcher(store, destination, allowed_hosts=allowed_hosts, bearer_token=token)
    worker = threading.Thread(target=dispatcher.run, args=(stop,), name="elsm-webhook", daemon=True)
    worker.start()
    return worker


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="elsm-monitor")
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("collect", "run"):
        item = sub.add_parser(command)
        item.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
        item.add_argument("--database", type=Path, default=None)
        item.add_argument("--once", action="store_true", help="collect one sample and exit")
    backup = sub.add_parser("record-backup", help="record the result of an external backup job")
    backup.add_argument("--database", type=Path, default=Path("/var/lib/elsm/monitoring.sqlite3"))
    backup.add_argument("--host-id", required=True)
    backup.add_argument("--state", choices=("success", "failed", "unknown"), required=True)
    backup.add_argument("--detail", default="")
    backup.add_argument("--timestamp", default=None, help="ISO-8601 timestamp; defaults to current UTC")
    create_backup = sub.add_parser("backup", help="create and verify an online SQLite backup archive")
    create_backup.add_argument("--database", type=Path, default=Path("/var/lib/elsm/monitoring.sqlite3"))
    create_backup.add_argument("--destination", type=Path, required=True)
    restore_backup = sub.add_parser("restore", help="verify and restore a backup to a new database path")
    restore_backup.add_argument("--archive", type=Path, required=True)
    restore_backup.add_argument("--destination", type=Path, required=True)
    push = sub.add_parser("agent-push", help="collect locally and send one authenticated sample to a central ELSM API")
    push.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    push.add_argument("--endpoint", required=True)
    push.add_argument("--node-id", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--database", type=Path, default=Path("/var/lib/elsm/monitoring.sqlite3"))
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    serve.add_argument("--tls-cert")
    serve.add_argument("--tls-key")
    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            if not 1 <= args.port <= 65535:
                raise ValueError("port must be between 1 and 65535")
            token = _api_token()
            config = load_config(args.config)
            store = MetricsStore(str(args.database))
            server = create_server(args.host, args.port, store, token, args.tls_cert, args.tls_key,
                                   freshness_seconds=config.freshness_seconds, agent_tokens=_agent_tokens(),
                                   thresholds=config.thresholds, cooldown_seconds=config.cooldown_seconds)
            stop = threading.Event()
            webhook_worker = _start_webhook_worker(store, stop)
            availability_worker = _start_availability_worker(
                store, stop, freshness_seconds=config.freshness_seconds)
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, lambda *_: stop.set())
            thread = threading.Thread(target=server.serve_forever, name="elsm-api", daemon=True)
            thread.start()
            stop.wait()
            stop.set()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
            if webhook_worker is not None:
                webhook_worker.join(timeout=5)
            availability_worker.join(timeout=5)
            return 0
        if args.command == "record-backup":
            timestamp = args.timestamp or dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")
            parsed_timestamp = dt.datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            if parsed_timestamp.tzinfo is None:
                raise ValueError("backup timestamp must include a timezone")
            store = MetricsStore(str(args.database))
            store.record_backup(args.host_id, args.state, args.detail, timestamp)
            if args.state == "failed":
                store.record_alert(args.host_id, "backup:failure", "backup_failure", "critical", 1.0, 0.0, timestamp, 3600)
            elif args.state == "success":
                store.resolve_alert(args.host_id, "backup:failure", timestamp)
            print(json.dumps({"host_id": args.host_id, "state": args.state, "timestamp": timestamp}))
            return 0
        if args.command == "backup":
            print(json.dumps(create_sqlite_backup(args.database, args.destination), indent=2, allow_nan=False))
            return 0
        if args.command == "restore":
            print(json.dumps(restore_sqlite_backup(args.archive, args.destination), indent=2, allow_nan=False))
            return 0
        if args.command == "agent-push":
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", args.node_id):
                raise ValueError("node-id must contain 1 to 128 letters, digits, dots, underscores, or hyphens")
            print(json.dumps(_agent_push(args.endpoint, args.node_id, args.config, _agent_token()), allow_nan=False))
            return 0
        config = load_config(args.config)
        database = str(args.database or config.database)
        store = MetricsStore(database)
        engine = MonitoringEngine(config, store)
        if args.command == "collect" or args.once:
            print(json.dumps(engine.collect_once(), indent=2, ensure_ascii=False, allow_nan=False))
            return 0
        stop = threading.Event()
        webhook_worker = _start_webhook_worker(store, stop)
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: stop.set())
        engine.run_forever(stop)
        stop.set()
        if webhook_worker is not None:
            webhook_worker.join(timeout=5)
        return 0
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        parser.exit(2, f"elsm-monitor: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())

