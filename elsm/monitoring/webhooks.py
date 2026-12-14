"""Durable outbound webhook delivery with a strict destination policy."""
from __future__ import annotations
import ipaddress
import json
import socket
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any
from .store import MetricsStore

def _utc(value: datetime | None = None) -> str:
    return (value or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="milliseconds")

def validate_destination(url: str, allowed_hosts: set[str] | list[str] | tuple[str, ...] = ()) -> str:
    if not isinstance(url, str) or not url or len(url) > 2048:
        raise ValueError("webhook URL must contain 1 to 2048 characters")
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("webhook URL must be HTTP(S) without user information")
    if parsed.query or parsed.fragment:
        raise ValueError("webhook URL must not contain a query or fragment")
    host = parsed.hostname.rstrip(".").lower()
    try:
        explicit_port = parsed.port
        port = explicit_port if explicit_port is not None else (443 if parsed.scheme == "https" else 80)
    except ValueError as exc:
        raise ValueError("webhook URL port is invalid") from exc
    try:
        address = ipaddress.ip_address(host.strip("[]"))
        local = address.is_loopback
    except ValueError:
        local = host == "localhost"
    if parsed.scheme == "http" and not local:
        raise ValueError("HTTP webhooks are allowed only on loopback")
    if local:
        if not 1 <= port <= 65535:
            raise ValueError("webhook URL port is invalid")
    else:
        allow = {item.rstrip(".").lower() for item in allowed_hosts}
        if parsed.scheme != "https" or port != 443 or host not in allow:
            raise ValueError("remote webhook requires HTTPS on port 443 and an exact allowlisted host")
        try:
            addresses = {ipaddress.ip_address(item[4][0]) for item in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
        except (OSError, ValueError) as exc:
            raise ValueError("allowlisted webhook host did not resolve safely") from exc
        if not addresses or any(not item.is_global for item in addresses):
            raise ValueError("remote webhook host must resolve only to globally routable addresses")
    return url

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None

class WebhookDispatcher:
    def __init__(self, store: MetricsStore, url: str, *, allowed_hosts: set[str] | list[str] | tuple[str, ...] = (), bearer_token: str = "", timeout: float = 5.0, max_attempts: int = 5, base_backoff: float = 1.0, lease_seconds: int = 30, poll_seconds: float = 0.5):
        self.store = store
        self.url = validate_destination(url, allowed_hosts)
        if not isinstance(bearer_token, str) or len(bearer_token) > 4096 or any(ord(ch) < 32 for ch in bearer_token):
            raise ValueError("webhook bearer token is invalid")
        if not 0.1 <= timeout <= 30 or not 1 <= max_attempts <= 10 or not 0.1 <= base_backoff <= 60:
            raise ValueError("webhook timeout, retry count, or backoff is outside the supported bounds")
        if not 1 <= lease_seconds <= 300 or not 0.05 <= poll_seconds <= 60:
            raise ValueError("webhook lease or polling interval is outside the supported bounds")
        self.bearer_token = bearer_token
        self.timeout, self.max_attempts = timeout, max_attempts
        self.base_backoff, self.lease_seconds, self.poll_seconds = base_backoff, lease_seconds, poll_seconds
        self._opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))

    @staticmethod
    def _payload(event: dict[str, Any]) -> bytes:
        keys = ("id", "host_id", "alert_key", "incident_id", "event", "severity", "value", "created_at")
        payload = {key: event[key] for key in keys}
        payload["schema"] = "elsm.notification.v1"
        body = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(body) > 4096:
            raise ValueError("notification payload exceeds 4096 bytes")
        return body

    def _send(self, event: dict[str, Any]) -> None:
        headers = {"Content-Type": "application/json", "Accept": "application/json", "Idempotency-Key": "elsm-event-" + str(event["id"])}
        if self.bearer_token:
            headers["Authorization"] = "Bearer " + self.bearer_token
        request = urllib.request.Request(self.url, data=self._payload(event), headers=headers, method="POST")
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                if not 200 <= response.status < 300:
                    raise RuntimeError("webhook receiver returned HTTP " + str(response.status))
                if len(response.read(4097)) > 4096:
                    raise RuntimeError("webhook response exceeds 4096 bytes")
        except urllib.error.HTTPError as exc:
            raise RuntimeError("webhook receiver returned HTTP " + str(exc.code)) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RuntimeError("webhook delivery failed: " + str(exc)[:160]) from None

    def dispatch_once(self, now: datetime | None = None) -> bool:
        instant = now or datetime.now(timezone.utc)
        event = self.store.claim_notification_event(_utc(instant), _utc(instant + timedelta(seconds=self.lease_seconds)))
        if event is None:
            return False
        try:
            self._send(event)
        except Exception as exc:
            tries = event["attempts"]
            retry = None if tries >= self.max_attempts else _utc(instant + timedelta(seconds=min(60, self.base_backoff * (2 ** (tries - 1)))))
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
