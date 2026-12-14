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
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from typing import Any

from .store import MetricsStore
from .alerts import evaluate_alerts
from .config import Threshold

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
              "/api/agent/metrics": {"post": {"summary": "Authenticated per-node metric ingestion"}},
              "/metrics": {"get": {"summary": "Prometheus text exposition"}}},
}


def _prometheus(store: MetricsStore, now: datetime | None = None, freshness_seconds: int = 180) -> bytes:
    if isinstance(freshness_seconds, bool) or not isinstance(freshness_seconds, int) or not 1 <= freshness_seconds <= 86400:
        raise ValueError("freshness_seconds must be an integer from 1 to 86400")
    def label(value: Any) -> str:
        return re.sub(r"[\x00-\x1f\x7f]", "_", str(value).replace("\\", "_").replace('"', "_"))

    try:
        inventory = store.metric_snapshot()
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc
    samples = ["# HELP elsm_up Whether the most recent ELSM sample is fresh.", "# TYPE elsm_up gauge",
               "# HELP elsm_last_seen_timestamp_seconds Unix timestamp of the most recent ELSM sample.",
               "# TYPE elsm_last_seen_timestamp_seconds gauge",
               "# HELP elsm_metrics_age_seconds Age of the most recent ELSM sample in seconds.",
               "# TYPE elsm_metrics_age_seconds gauge"]
    now = now or datetime.now(timezone.utc)
    for host in inventory:
        sample = host["sample"]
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
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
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


def _availability(timestamp: str, now: datetime | None = None,
                  freshness_seconds: int = _FRESHNESS_SECONDS) -> tuple[str, float | None]:
    if isinstance(freshness_seconds, bool) or not isinstance(freshness_seconds, int) or not 1 <= freshness_seconds <= 86400:
        raise ValueError("freshness_seconds must be an integer from 1 to 86400")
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
    if age <= freshness_seconds:
        return "online", age
    if age <= _OFFLINE_SECONDS:
        return "stale", age
    return "offline", age


def create_server(host: str, port: int, store: MetricsStore, token: str,
                  tls_cert: str | None = None, tls_key: str | None = None,
                  max_workers: int = 32, request_timeout: float = 5.0,
                  freshness_seconds: int = _FRESHNESS_SECONDS,
                  agent_tokens: dict[str, str] | None = None,
                  thresholds: dict[str, Threshold] | None = None,
                  cooldown_seconds: int = 300) -> ThreadingHTTPServer:
    if not isinstance(token, str) or len(token) < 24 or not token.isascii() or any(ord(c) < 33 or ord(c) > 126 for c in token):
        raise ValueError("API bearer token must contain at least 24 printable ASCII characters")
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
    if isinstance(freshness_seconds, bool) or not isinstance(freshness_seconds, int) or not 1 <= freshness_seconds <= 86400:
        raise ValueError("freshness_seconds must be an integer from 1 to 86400")
    if agent_tokens is not None and not isinstance(agent_tokens, dict):
        raise ValueError("agent_tokens must be an object mapping node IDs to credentials")
    agent_tokens = dict(agent_tokens or {})
    if len(agent_tokens) > 1000 or any(not isinstance(node, str) or not _HOST_ID.fullmatch(node)
                                       or not isinstance(secret, str) or len(secret) < 32 or not secret.isascii()
                                       or any(ord(c) < 33 or ord(c) > 126 for c in secret)
                                       for node, secret in agent_tokens.items()):
        raise ValueError("agent_tokens must map at most 1000 valid node IDs to tokens of at least 32 characters")
    if len(set(agent_tokens.values())) != len(agent_tokens):
        raise ValueError("each enrolled node must have a unique agent token")
    if isinstance(cooldown_seconds, bool) or not isinstance(cooldown_seconds, int) or not 0 <= cooldown_seconds <= 86400:
        raise ValueError("cooldown_seconds must be an integer from 0 to 86400")
    thresholds = dict(thresholds or {})
    if any(not isinstance(name, str) or not isinstance(value, Threshold) for name, value in thresholds.items()):
        raise ValueError("thresholds must map metric names to validated Threshold values")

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
            return header.isascii() and len(header) == len(expected) and hmac.compare_digest(header, expected)

        def do_POST(self) -> None:
            self.close_connection = True
            parsed = urlsplit(self.path)
            if len(self.path) > 8192:
                self._error(414, "request_target_too_long", "Request target exceeds 8192 characters")
                return
            if parsed.path != "/api/agent/metrics":
                self._error(405, "method_not_allowed", "This API accepts POST only for agent metrics")
                return
            header = self.headers.get("Authorization", "")
            presented = header[7:] if header.startswith("Bearer ") else ""
            matched_node = None
            for node_id, expected in agent_tokens.items():
                if presented.isascii() and len(presented) == len(expected) and hmac.compare_digest(presented, expected):
                    matched_node = node_id
            if matched_node is None:
                self.send_response(401)
                self.send_header("WWW-Authenticate", "Bearer")
                self.end_headers()
                return
            content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                self._error(415, "unsupported_media_type", "Content-Type must be application/json")
                return
            length = self.headers.get("Content-Length", "")
            if not length.isdigit() or len(length) > 10:
                self._error(411, "content_length_required", "A valid Content-Length is required")
                return
            size = int(length)
            if size > 131072:
                self._error(413, "payload_too_large", "Metric payload exceeds 131072 bytes")
                return
            try:
                raw = self.rfile.read(size)
                if len(raw) != size:
                    self._error(400, "invalid_body", "Request body ended before Content-Length")
                    return
                def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
                    result: dict[str, Any] = {}
                    for key, value in pairs:
                        if key in result:
                            raise ValueError("duplicate JSON object key")
                        result[key] = value
                    return result
                sample = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object,
                                    parse_constant=lambda value: (_ for _ in ()).throw(ValueError("non-finite JSON number")))
                if not isinstance(sample, dict) or sample.get("host_id") != matched_node:
                    raise ValueError("sample host_id must match the authenticated node")
                observed_text = sample.get("timestamp")
                observed = datetime.fromisoformat(observed_text.replace("Z", "+00:00"))
                if observed.tzinfo is None:
                    raise ValueError("sample timestamp must include a timezone")
                now = datetime.now(timezone.utc)
                observed = observed.astimezone(timezone.utc)
                if observed > now + timedelta(seconds=60) or observed < now - timedelta(days=1):
                    raise ValueError("sample timestamp must be within the last 24 hours and no more than 60 seconds in the future")
                latest = store.latest(matched_node)
                if latest and observed <= datetime.fromisoformat(latest["timestamp"].replace("Z", "+00:00")):
                    raise ValueError("sample timestamp must be newer than the last accepted sample")
                store.record_sample(sample)
                evaluate_alerts(store, sample, thresholds, cooldown_seconds)
                self._json(202, {"status": "accepted", "host_id": matched_node, "timestamp": observed_text})
            except (UnicodeDecodeError, json.JSONDecodeError, TypeError, AttributeError, OverflowError) as exc:
                self._error(400, "invalid_sample", str(exc)[:256] or "Metric sample is invalid")
            except ValueError as exc:
                self._error(400, "invalid_sample", str(exc)[:256])
            except Exception:
                self._error(500, "internal_error", "Metric sample could not be stored")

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
                    body = _prometheus(store, freshness_seconds=freshness_seconds)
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
                        availability, age = _availability(item["last_seen"], freshness_seconds=freshness_seconds)
                        item["latest_sample"] = item["last_seen"]
                        item["availability"], item["age_seconds"] = availability, age
                    self._json(200, {"items": items, "limit": limit, "offset": offset})
                elif parsed.path == "/api/metrics/current":
                    current = store.latest(host_id)
                    if current is None:
                        self._error(404, "no_sample", "No metrics sample is available")
                    else:
                        current["availability"], current["age_seconds"] = _availability(
                            current.get("timestamp", ""), freshness_seconds=freshness_seconds)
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
                request.close()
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
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(tls_cert, tls_key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
    return server




def reconcile_node_availability(store: MetricsStore, now: datetime | None = None,
                                freshness_seconds: int = _FRESHNESS_SECONDS) -> dict[str, int]:
    """Persist offline/recovery transitions independently of inventory API reads."""
    observed_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    stamp = observed_at.isoformat(timespec="milliseconds")
    opened = resolved = 0
    for item in store.hosts(limit=10000, offset=0):
        availability, age = _availability(item["last_seen"], observed_at, freshness_seconds)
        if availability == "offline":
            store.record_alert(item["host_id"], "node:offline", "node_availability",
                               "critical", float(age or 0.0), float(_OFFLINE_SECONDS),
                               stamp, _OFFLINE_SECONDS)
            opened += 1
        else:
            store.resolve_alert(item["host_id"], "node:offline", stamp)
            resolved += 1
    return {"offline": opened, "online_or_stale": resolved}

def prometheus_payload(store: MetricsStore, freshness_seconds: int = _FRESHNESS_SECONDS,
                       now: datetime | None = None) -> bytes:
    return _prometheus(store, now, freshness_seconds)


