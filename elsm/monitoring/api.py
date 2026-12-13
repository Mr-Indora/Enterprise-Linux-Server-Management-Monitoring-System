"""Read-only authenticated HTTP API and Prometheus exposition endpoint."""

from __future__ import annotations

import hmac
import ipaddress
import json
import re
import secrets
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from typing import Any

from .store import MetricsStore

_HOST_ID = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
_DASHBOARD = Path(__file__).with_name("dashboard") / "index.html"
_OPENAPI = {
    "openapi": "3.0.3", "info": {"title": "ELSM Monitoring API", "version": "1.0.0"},
    "security": [{"bearerAuth": []}],
    "components": {"securitySchemes": {"bearerAuth": {"type": "http", "scheme": "bearer"}}},
    "paths": {"/api/health": {"get": {"summary": "Current monitoring system health"}},
              "/api/hosts": {"get": {"summary": "Paginated host inventory"}},
              "/api/metrics/current": {"get": {"summary": "Latest metrics sample"}},
              "/api/metrics/history": {"get": {"summary": "Paginated time series"}},
              "/api/alerts": {"get": {"summary": "Firing alert state"}},
              "/api/incidents": {"get": {"summary": "Paginated incident history"}},
              "/api/services": {"get": {"summary": "Latest service state per host"}},
              "/api/backups": {"get": {"summary": "Paginated backup status history"}},
              "/metrics": {"get": {"summary": "Prometheus text exposition"}}},
}


def _prometheus(store: MetricsStore) -> bytes:
    def label(value: Any) -> str:
        return re.sub(r"[\x00-\x1f\x7f]", "_", str(value).replace("\\", "_").replace('"', "_"))

    samples = []
    for host in store.hosts(200, 0):
        sample = store.latest(host["host_id"])
        if not sample:
            continue
        host_label = label(host["host_id"])
        metrics = sample.get("metrics", {})
        samples.append(f'elsm_up{{host="{host_label}"}} 1')
        for key, name in (("cpu_percent", "elsm_cpu_percent"), ("memory_percent", "elsm_memory_percent"),
                          ("uptime_seconds", "elsm_uptime_seconds"), ("network_rx_bytes_per_second", "elsm_network_rx_bytes_per_second"),
                          ("network_tx_bytes_per_second", "elsm_network_tx_bytes_per_second")):
            value = metrics.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                samples.append(f'{name}{{host="{host_label}"}} {value}')
        for path, disk in metrics.get("disks", {}).items():
            safe_path = label(path)
            if isinstance(disk.get("percent"), (int, float)):
                samples.append(f'elsm_disk_percent{{host="{host_label}",mount="{safe_path}"}} {disk["percent"]}')
    return ("# HELP elsm_up Whether ELSM has a metrics sample for this host.\n"
            "# TYPE elsm_up gauge\n" + "\n".join(samples) + ("\n" if samples else "" )).encode("utf-8")


def create_server(host: str, port: int, store: MetricsStore, token: str,
                  tls_cert: str | None = None, tls_key: str | None = None) -> ThreadingHTTPServer:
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

    class Handler(BaseHTTPRequestHandler):
        server_version = "ELSM-Monitor/1"
        sys_version = ""

        def log_message(self, fmt: str, *args: Any) -> None:
            # Avoid recording request headers, query data, tokens, or host metrics.
            return

        def _json(self, status: int, data: Any) -> None:
            body = json.dumps(data, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _error(self, status: int, code: str, message: str) -> None:
            self._json(status, {"error": {"code": code, "message": message}})

        def _authorized(self) -> bool:
            header = self.headers.get("Authorization", "")
            expected = "Bearer " + token
            return len(header) == len(expected) and hmac.compare_digest(header, expected)

        def do_POST(self) -> None:
            self._error(405, "method_not_allowed", "This API is read-only")

        def do_GET(self) -> None:
            try:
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
                    self.send_header("Content-Security-Policy", f"default-src 'none'; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if parsed.path == "/openapi.json":
                    self._json(200, _OPENAPI)
                    return
                if parsed.path == "/healthz":
                    state = store.health()
                    self._json(200, {"status": state.get("status", "unavailable")})
                    return
                if not self._authorized():
                    self.send_response(401)
                    self.send_header("WWW-Authenticate", "Bearer")
                    self.end_headers()
                    return
                if parsed.path == "/metrics":
                    body = _prometheus(store)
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
                limit = self._integer(query, "limit", 100, 1, 200)
                offset = self._integer(query, "offset", 0, 0, 1000000)
                if parsed.path == "/api/health":
                    current = store.latest(host_id)
                    health = store.health()
                    self._json(200, {"status": health.get("status", "unavailable"),
                                     "last_collection": health, "current": current})
                elif parsed.path == "/api/hosts":
                    items = store.hosts(limit, offset)
                    for item in items:
                        item["latest_sample"] = item["last_seen"]
                    self._json(200, {"items": items, "limit": limit, "offset": offset})
                elif parsed.path == "/api/metrics/current":
                    current = store.latest(host_id)
                    if current is None:
                        self._error(404, "no_sample", "No metrics sample is available")
                    else:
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
                    self._json(200, store.health())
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

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    if tls_cert and tls_key:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(tls_cert, tls_key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
    return server


def prometheus_payload(store: MetricsStore) -> bytes:
    return _prometheus(store)

