"""Read-only authenticated HTTP API and Prometheus exposition endpoint."""

from __future__ import annotations

import hmac
import ipaddress
import json
import math
import re
import secrets
import ssl
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from typing import Any

from .store import MetricsStore

_HOST_ID = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
_DASHBOARD = Path(__file__).with_name("dashboard") / "index.html"
_FRESHNESS_SECONDS = 180
_OFFLINE_SECONDS = 900
_MAX_JSON_RESPONSE_BYTES = 4_194_304
_MAX_PROMETHEUS_RESPONSE_BYTES = 8_388_608
_OPENAPI = {
    "openapi": "3.0.3", "info": {"title": "ELSM Monitoring API", "version": "1.0.0"},
    "security": [{"bearerAuth": []}],
    "components": {"securitySchemes": {"bearerAuth": {"type": "http", "scheme": "bearer"}}},
    "paths": {"/api/health": {"get": {"summary": "Current monitoring system health"}},
              "/livez": {"get": {"summary": "Process liveness"}},
              "/readyz": {"get": {"summary": "Collector and storage readiness"}},
              "/api/hosts": {"get": {"summary": "Paginated host inventory"}},
              "/api/metrics/current": {"get": {"summary": "Latest metrics sample"}},
              "/api/metrics/history": {"get": {"summary": "Paginated time series"}},
              "/api/alerts": {"get": {"summary": "Firing alert state"}},
              "/api/incidents": {"get": {"summary": "Paginated incident history"}},
              "/api/services": {"get": {"summary": "Latest service state per host"}},
              "/api/backups": {"get": {"summary": "Paginated backup status history"}},
              "/metrics": {"get": {"summary": "Prometheus text exposition"}}},
}


def _prometheus(store: MetricsStore, now: datetime | None = None, freshness_seconds: int = 180) -> bytes:
    def label(value: Any) -> str:
        return re.sub(r"[\x00-\x1f\x7f]", "_", str(value).replace("\\", "_").replace('"', "_"))

    try:
        inventory = store.metric_inventory()
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc
    samples = ["# HELP elsm_up Whether the most recent ELSM sample is fresh.", "# TYPE elsm_up gauge",
               "# HELP elsm_last_seen_timestamp_seconds Unix timestamp of the most recent ELSM sample.",
               "# TYPE elsm_last_seen_timestamp_seconds gauge",
               "# HELP elsm_metrics_age_seconds Age of the most recent ELSM sample in seconds.",
               "# TYPE elsm_metrics_age_seconds gauge"]
    now = now or datetime.now(timezone.utc)
    for host in inventory:
        sample = store.latest(host["host_id"])
        if not sample:
            continue
        host_label = label(host["host_id"])
        try:
            observed = datetime.fromisoformat(sample["timestamp"].replace("Z", "+00:00"))
            if observed.tzinfo is None:
                observed = observed.replace(tzinfo=timezone.utc)
            observed = observed.astimezone(timezone.utc)
            age = (now.astimezone(timezone.utc) - observed).total_seconds()
            last_seen = observed.timestamp()
            valid_age = math.isfinite(age) and age >= 0
        except (KeyError, TypeError, ValueError, OverflowError):
            age, last_seen, valid_age = float("inf"), 0.0, False
        samples.append(f'elsm_up{{host="{host_label}"}} {int(valid_age and age <= freshness_seconds)}')
        samples.append(f'elsm_last_seen_timestamp_seconds{{host="{host_label}"}} {last_seen:.3f}')
        samples.append(f'elsm_metrics_age_seconds{{host="{host_label}"}} {age if math.isfinite(age) else -1}')
        metrics = sample.get("metrics", {})
        for key, name in (("cpu_percent", "elsm_cpu_percent"), ("memory_percent", "elsm_memory_percent"),
                          ("uptime_seconds", "elsm_uptime_seconds"), ("network_rx_bytes_per_second", "elsm_network_rx_bytes_per_second"),
                          ("network_tx_bytes_per_second", "elsm_network_tx_bytes_per_second")):
            value = metrics.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                samples.append(f'{name}{{host="{host_label}"}} {value}')
        for path, disk in metrics.get("disks", {}).items():
            safe_path = label(path)
            if isinstance(disk.get("percent"), (int, float)) and math.isfinite(disk["percent"]):
                samples.append(f'elsm_disk_percent{{host="{host_label}",mount="{safe_path}"}} {disk["percent"]}')
    return ("\n".join(samples) + "\n").encode("utf-8")


def _availability(timestamp: str, now: datetime | None = None) -> tuple[str, float | None]:
    now = now or datetime.now(timezone.utc)
    try:
        observed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if observed.tzinfo is None:
            return "stale", None
        age = (now.astimezone(timezone.utc) - observed.astimezone(timezone.utc)).total_seconds()
    except (AttributeError, TypeError, ValueError, OverflowError):
        return "stale", None
    if not math.isfinite(age) or age < 0:
        return "stale", age
    if age <= _FRESHNESS_SECONDS:
        return "online", age
    if age <= _OFFLINE_SECONDS:
        return "stale", age
    return "offline", age


def create_server(host: str, port: int, store: MetricsStore, token: str,
                  tls_cert: str | None = None, tls_key: str | None = None,
                  max_workers: int = 32, request_timeout: float = 5.0) -> ThreadingHTTPServer:
    if not token or len(token) < 24:
        raise ValueError("API bearer token must contain at least 24 characters")
    try:
        is_loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        is_loopback = host.lower() == "localhost"
    if not is_loopback and not (tls_cert and tls_key):
        raise ValueError("non-loopback API binds require TLS certificate and key")
    if bool(tls_cert) != bool(tls_key):
        raise ValueError("TLS certificate and key must be provided together")
    if isinstance(max_workers, bool) or not isinstance(max_workers, int) or not 1 <= max_workers <= 256:
        raise ValueError("max_workers must be an integer from 1 to 256")
    if isinstance(request_timeout, bool) or not isinstance(request_timeout, (int, float)) or not 0.1 <= request_timeout <= 60:
        raise ValueError("request_timeout must be between 0.1 and 60 seconds")

    class Handler(BaseHTTPRequestHandler):
        server_version = "ELSM-Monitor/1"
        sys_version = ""

        def setup(self) -> None:
            self.timeout = request_timeout
            super().setup()

        def log_message(self, fmt: str, *args: Any) -> None:
            # Avoid recording request headers, query data, tokens, or host metrics.
            return

        def _json(self, status: int, data: Any) -> None:
            body = json.dumps(data, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
            if len(body) > _MAX_JSON_RESPONSE_BYTES:
                status = 413
                body = b'{"error":{"code":"response_too_large","message":"Reduce the requested page size."}}'
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _error(self, status: int, code: str, message: str) -> None:
            self._json(status, {"error": {"code": code, "message": message}})

        def _readiness(self) -> None:
            try:
                health = store.health()
                ready = health.get("status") == "ok"
                self._json(200 if ready else 503, {"status": health.get("status", "unavailable")})
            except Exception:
                self._json(503, {"status": "unavailable"})

        def _authorized(self) -> bool:
            header = self.headers.get("Authorization", "")
            expected = "Bearer " + token
            return len(header) == len(expected) and hmac.compare_digest(header, expected)

        def do_POST(self) -> None:
            self.close_connection = True
            self._error(405, "method_not_allowed", "This API is read-only")

        def do_GET(self) -> None:
            try:
                if len(self.path) > 8192:
                    self._error(414, "request_target_too_long", "Request target exceeds 8192 characters")
                    return
                parsed = urlsplit(self.path)
                if parsed.path == "/":
                    nonce = secrets.token_urlsafe(18)
                    page = _DASHBOARD.read_text(encoding="utf-8")
                    page = page.replace("<style>", f'<style nonce="{nonce}">', 1)
                    page = page.replace("<script>", f'<script nonce="{nonce}">', 1)
                    body = page.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Referrer-Policy", "no-referrer")
                    self.send_header("X-Frame-Options", "DENY")
                    self.send_header("Content-Security-Policy", f"default-src 'none'; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if parsed.path == "/openapi.json":
                    self._json(200, _OPENAPI)
                    return
                if parsed.path == "/healthz":
                    self._readiness()
                    return
                if parsed.path == "/livez":
                    self._json(200, {"status": "alive"})
                    return
                if parsed.path == "/readyz":
                    self._readiness()
                    return
                if not self._authorized():
                    self.send_response(401)
                    self.send_header("WWW-Authenticate", "Bearer")
                    self.end_headers()
                    return
                if parsed.path == "/metrics":
                    body = _prometheus(store)
                    if len(body) > _MAX_PROMETHEUS_RESPONSE_BYTES:
                        self._error(503, "inventory_too_large", "Metrics exposition exceeds the configured response limit")
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                query = parse_qs(parsed.query, keep_blank_values=False, max_num_fields=16)
                host_id = self._one(query, "host_id", required=False)
                if host_id is not None and not _HOST_ID.fullmatch(host_id):
                    self._error(400, "invalid_host_id", "host_id has an invalid format")
                    return
                limit = self._integer(query, "limit", 20, 1, 20)
                offset = self._integer(query, "offset", 0, 0, 1000000)
                if parsed.path == "/api/health":
                    current = store.latest(host_id)
                    health = store.health()
                    status = 200 if health.get("status") == "ok" else 503
                    self._json(status, {"status": health.get("status", "unavailable"),
                                        "last_collection": health, "current": current})
                elif parsed.path == "/api/hosts":
                    items = store.hosts(limit, offset)
                    for item in items:
                        item["latest_sample"] = item["last_seen"]
                        item["availability"], item["age_seconds"] = _availability(item["last_seen"])
                    self._json(200, {"items": items, "limit": limit, "offset": offset})
                elif parsed.path == "/api/metrics/current":
                    current = store.latest(host_id)
                    if current is None:
                        self._error(404, "no_sample", "No metrics sample is available")
                    else:
                        current["availability"], current["age_seconds"] = _availability(current.get("timestamp", ""))
                        self._json(200, current)
                elif parsed.path == "/api/metrics/history":
                    if not host_id:
                        self._error(400, "host_id_required", "host_id is required")
                    else:
                        self._json(200, {"items": store.history(host_id, limit, offset), "limit": limit, "offset": offset})
                elif parsed.path == "/api/alerts":
                    self._json(200, {"items": store.alerts(host_id, limit, offset), "limit": limit, "offset": offset})
                elif parsed.path == "/api/incidents":
                    self._json(200, {"items": store.incidents(limit, offset, host_id), "limit": limit, "offset": offset})
                elif parsed.path == "/api/services":
                    items = store.services(host_id, limit, offset)
                    self._json(200, {"items": items, "limit": limit, "offset": offset})
                elif parsed.path == "/api/backups":
                    self._json(200, {"items": store.backups(host_id, limit, offset), "limit": limit, "offset": offset})
                elif parsed.path == "/api/monitoring/health":
                    health = store.health()
                    self._json(200 if health.get("status") == "ok" else 503, health)
                else:
                    self._error(404, "not_found", "Endpoint not found")
            except ValueError as exc:
                self._error(400, "invalid_request", str(exc)[:256])
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception:
                self._error(500, "internal_error", "Request could not be completed")

        def _one(self, query: dict[str, list[str]], name: str, required: bool) -> str | None:
            values = query.get(name, [])
            if len(values) > 1:
                raise ValueError(f"{name} may be specified only once")
            if not values:
                if required:
                    raise ValueError(f"{name} is required")
                return None
            return values[0]

        def _integer(self, query: dict[str, list[str]], name: str, default: int,
                     minimum: int, maximum: int) -> int:
            raw = self._one(query, name, False)
            if raw is None:
                return default
            try:
                result = int(raw)
            except ValueError as exc:
                raise ValueError(f"{name} must be an integer") from exc
            if not minimum <= result <= maximum:
                raise ValueError(f"{name} must be between {minimum} and {maximum}")
            return result

    class BoundedThreadingHTTPServer(ThreadingHTTPServer):
        request_queue_size = 64
        daemon_threads = False
        block_on_close = True

        def __init__(self, *args: Any, **kwargs: Any):
            self._worker_limit = threading.BoundedSemaphore(max_workers)
            self.timeout = request_timeout
            super().__init__(*args, **kwargs)

        def process_request(self, request: Any, client_address: Any) -> None:
            if not self._worker_limit.acquire(blocking=False):
                self.shutdown_request(request)
                return
            try:
                super().process_request(request, client_address)
            except Exception:
                self._worker_limit.release()
                raise

        def process_request_thread(self, request: Any, client_address: Any) -> None:
            try:
                super().process_request_thread(request, client_address)
            finally:
                self._worker_limit.release()

    server = BoundedThreadingHTTPServer((host, port), Handler)
    if tls_cert and tls_key:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(tls_cert, tls_key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
    return server


def prometheus_payload(store: MetricsStore) -> bytes:
    return _prometheus(store)


