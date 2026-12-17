"""Durable outbound webhook delivery with DNS-pinned destination enforcement."""
from __future__ import annotations
import http.client
import ipaddress
import json
import math
import queue
import socket
import ssl
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any
from .store import MetricsStore

_DNS_SLOTS = threading.BoundedSemaphore(4)


def _utc(value: datetime | None = None) -> str:
    return (value or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="milliseconds")


def _bounded_getaddrinfo(host: str, port: int, timeout: float | None) -> list[tuple[Any, ...]]:
    if timeout is None:
        return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if timeout <= 0 or not _DNS_SLOTS.acquire(timeout=timeout):
        raise TimeoutError("webhook DNS resolution exceeded its delivery deadline")
    result: queue.Queue[tuple[bool, Any]] = queue.Queue(maxsize=1)
    def lookup() -> None:
        try:
            result.put((True, socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))
        except Exception as exc:
            result.put((False, exc))
        finally:
            _DNS_SLOTS.release()
    threading.Thread(target=lookup, name="elsm-webhook-dns", daemon=True).start()
    try:
        succeeded, value = result.get(timeout=timeout)
    except queue.Empty as exc:
        raise TimeoutError("webhook DNS resolution exceeded its delivery deadline") from exc
    if not succeeded:
        raise value
    return value


def _resolve_destination(url: str, allowed_hosts: set[str] | list[str] | tuple[str, ...] = (),
                         deadline: float | None = None):
    if not isinstance(url, str) or not url or len(url) > 2048:
        raise ValueError("webhook URL must contain 1 to 2048 characters")
    try:
        parsed = urllib.parse.urlsplit(url)
        explicit_port = parsed.port
    except ValueError as exc:
        raise ValueError("webhook URL is invalid") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("webhook URL must be HTTP(S) without user information")
    if parsed.query or parsed.fragment:
        raise ValueError("webhook URL must not contain a query or fragment")
    host = parsed.hostname.rstrip(".").lower()
    try:
        address = ipaddress.ip_address(host.strip("[]"))
        local = address.is_loopback
        addresses = [address]
    except ValueError:
        if not host.isascii() or any(not (c.isalnum() or c in ".-") for c in host):
            raise ValueError("webhook host is invalid")
        local = host == "localhost"
        port = explicit_port if explicit_port is not None else (443 if parsed.scheme == "https" else 80)
        allow = {item.rstrip(".").lower() for item in allowed_hosts if isinstance(item, str)}
        if not local and (parsed.scheme != "https" or port != 443 or host not in allow):
            raise ValueError("remote webhook requires HTTPS on port 443 and an exact allowlisted host")
        try:
            remaining = None if deadline is None else deadline - time.monotonic()
            records = _bounded_getaddrinfo(host, port, remaining)
            addresses = list(dict.fromkeys(ipaddress.ip_address(item[4][0]) for item in records))
        except TimeoutError:
            raise
        except (OSError, ValueError, IndexError) as exc:
            raise ValueError("webhook host did not resolve safely") from exc
    port = explicit_port if explicit_port is not None else (443 if parsed.scheme == "https" else 80)
    if not 1 <= port <= 65535:
        raise ValueError("webhook URL port is invalid")
    if parsed.scheme == "http" and not local:
        raise ValueError("HTTP webhooks are allowed only on loopback")
    if not addresses or any((not item.is_loopback if local else not item.is_global) for item in addresses):
        raise ValueError("webhook host resolved outside its permitted address scope")
    return parsed, host, port, addresses


def validate_destination(url: str, allowed_hosts: set[str] | list[str] | tuple[str, ...] = ()) -> str:
    _resolve_destination(url, allowed_hosts)
    return url


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, address: ipaddress.IPv4Address | ipaddress.IPv6Address, timeout: float):
        super().__init__(host, port, timeout=timeout)
        self._address = str(address)

    def connect(self) -> None:
        self.sock = socket.create_connection((self._address, self.port), self.timeout)


class _PinnedHTTPSConnection(_PinnedHTTPConnection):
    def __init__(self, host: str, port: int, address: ipaddress.IPv4Address | ipaddress.IPv6Address,
                 timeout: float, context: ssl.SSLContext):
        super().__init__(host, port, address, timeout)
        self._context = context

    def connect(self) -> None:
        raw = socket.create_connection((self._address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except Exception:
            raw.close()
            raise


class WebhookDispatcher:
    def __init__(self, store: MetricsStore, url: str, *, allowed_hosts: set[str] | list[str] | tuple[str, ...] = (), bearer_token: str = "", timeout: float = 5.0, max_attempts: int = 5, base_backoff: float = 1.0, lease_seconds: int = 30, poll_seconds: float = 0.5):
        self.store = store
        self.allowed_hosts = tuple(allowed_hosts)
        self.url = validate_destination(url, self.allowed_hosts)
        if not isinstance(bearer_token, str) or len(bearer_token) > 4096 or not bearer_token.isascii() or any(ord(ch) < 33 or ord(ch) > 126 for ch in bearer_token):
            raise ValueError("webhook bearer token is invalid")
        if (isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout)
                or not 0.1 <= timeout <= 30 or isinstance(max_attempts, bool) or not isinstance(max_attempts, int)
                or not 1 <= max_attempts <= 10 or isinstance(base_backoff, bool)
                or not isinstance(base_backoff, (int, float)) or not math.isfinite(base_backoff)
                or not 0.1 <= base_backoff <= 60):
            raise ValueError("webhook timeout, retry count, or backoff is outside the supported bounds")
        if (isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int)
                or lease_seconds < math.ceil(timeout) + 10 or lease_seconds > 300
                or isinstance(poll_seconds, bool) or not isinstance(poll_seconds, (int, float))
                or not math.isfinite(poll_seconds) or not 0.05 <= poll_seconds <= 60):
            raise ValueError("webhook lease must exceed the delivery timeout by at least 10 seconds")
        self.bearer_token = bearer_token
        self.timeout, self.max_attempts = float(timeout), max_attempts
        self.base_backoff, self.lease_seconds, self.poll_seconds = float(base_backoff), lease_seconds, float(poll_seconds)
        self._tls_context = ssl.create_default_context()

    @staticmethod
    def _payload(event: dict[str, Any]) -> bytes:
        keys = ("id", "host_id", "alert_key", "incident_id", "event", "severity", "value", "created_at")
        payload = {key: event[key] for key in keys}
        payload["schema"] = "elsm.notification.v1"
        body = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(body) > 4096:
            raise ValueError("notification payload exceeds 4096 bytes")
        return body

    def _post_resolved(self, parsed: Any, host: str, port: int, address: ipaddress.IPv4Address | ipaddress.IPv6Address,
                       body: bytes, headers: dict[str, str], deadline: float) -> tuple[int, bytes]:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("webhook delivery deadline exceeded")
        connection_type = _PinnedHTTPSConnection if parsed.scheme == "https" else _PinnedHTTPConnection
        if parsed.scheme == "https":
            connection = connection_type(host, port, address, remaining, self._tls_context)
        else:
            connection = connection_type(host, port, address, remaining)
        path = urllib.parse.urlunsplit(("", "", parsed.path or "/", "", ""))
        try:
            connection.request("POST", path, body=body, headers=headers)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("webhook delivery deadline exceeded")
            if connection.sock is not None:
                connection.sock.settimeout(remaining)
            response = connection.getresponse()
            response_body = response.read(4097)
            if time.monotonic() > deadline:
                raise TimeoutError("webhook delivery deadline exceeded")
            return response.status, response_body
        finally:
            connection.close()

    def _send(self, event: dict[str, Any]) -> None:
        deadline = time.monotonic() + self.timeout
        parsed, host, port, addresses = _resolve_destination(self.url, self.allowed_hosts, deadline)
        if time.monotonic() >= deadline:
            raise TimeoutError("webhook delivery deadline exceeded during DNS resolution")
        headers = {"Content-Type": "application/json", "Accept": "application/json",
                   "Idempotency-Key": "elsm-event-" + str(event["id"])}
        if self.bearer_token:
            headers["Authorization"] = "Bearer " + self.bearer_token
        status, response_body = self._post_resolved(parsed, host, port, addresses[0],
                                                    self._payload(event), headers, deadline)
        if not 200 <= status < 300:
            raise RuntimeError("webhook receiver returned HTTP " + str(status))
        if len(response_body) > 4096:
            raise RuntimeError("webhook response exceeds 4096 bytes")

    def dispatch_once(self, now: datetime | None = None) -> bool:
        instant = now or datetime.now(timezone.utc)
        event = self.store.claim_notification_event(_utc(instant), _utc(instant + timedelta(seconds=self.lease_seconds)))
        if event is None:
            return False
        try:
            self._send(event)
        except Exception as exc:
            completed = datetime.now(timezone.utc)
            tries = event["attempts"]
            retry = None if tries >= self.max_attempts else _utc(completed + timedelta(seconds=min(60, self.base_backoff * (2 ** (tries - 1)))))
            self.store.mark_notification_failure(event["id"], str(exc), retry, self.max_attempts)
        else:
            self.store.mark_notification_delivered(event["id"], _utc())
        return True

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                did_work = self.dispatch_once()
            except Exception:
                did_work = False
            if not did_work:
                stop.wait(self.poll_seconds)
