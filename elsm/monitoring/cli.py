"""Local collector and read-only management API entry point."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import signal
import sqlite3
import threading
from pathlib import Path

from .api import create_server
from .config import load_config
from .engine import MonitoringEngine
from .store import MetricsStore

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
    serve = sub.add_parser("serve")
    serve.add_argument("--database", type=Path, default=Path("/var/lib/elsm/monitoring.sqlite3"))
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--tls-cert")
    serve.add_argument("--tls-key")
    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            if not 1 <= args.port <= 65535:
                raise ValueError("port must be between 1 and 65535")
            token = _api_token()
            store = MetricsStore(str(args.database))
            server = create_server(args.host, args.port, store, token, args.tls_cert, args.tls_key)
            stop = threading.Event()
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, lambda *_: stop.set())
            thread = threading.Thread(target=server.serve_forever, name="elsm-api", daemon=True)
            thread.start()
            stop.wait()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
            return 0
        if args.command == "record-backup":
            timestamp = args.timestamp or dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")
            parsed_timestamp = dt.datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            if parsed_timestamp.tzinfo is None:
                raise ValueError("backup timestamp must include a timezone")
            store = MetricsStore(str(args.database))
            store.record_backup(args.host_id, args.state, args.detail, timestamp)
            print(json.dumps({"host_id": args.host_id, "state": args.state, "timestamp": timestamp}))
            return 0
        config = load_config(args.config)
        database = str(args.database or config.database)
        store = MetricsStore(database)
        engine = MonitoringEngine(config, store)
        if args.command == "collect" or args.once:
            print(json.dumps(engine.collect_once(), indent=2, ensure_ascii=False, allow_nan=False))
            return 0
        stop = threading.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: stop.set())
        engine.run_forever(stop)
        return 0
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        parser.exit(2, f"elsm-monitor: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())


