"""Durable webhook delivery tests using an isolated loopback receiver."""
from __future__ import annotations
import json
import os
import threading
import time
import unittest
import tempfile
from pathlib import Path
from unittest import mock
import urllib.error
import urllib.parse
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import elsm.monitoring.webhooks as webhooks
from elsm.monitoring.store import MetricsStore
from elsm.monitoring.webhooks import WebhookDispatcher, validate_destination, _resolve_destination, _PinnedHTTPConnection, _PinnedHTTPSConnection


class Receiver(ThreadingHTTPServer):
    def __init__(self):
        self.events=[]; self.failures=0; self.delay=0
        outer=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): return
            def do_POST(self):
                if outer.delay: time.sleep(outer.delay)
                data=json.loads(self.rfile.read(int(self.headers.get("Content-Length","0"))))
                outer.events.append((data,self.headers.get("Idempotency-Key")))
                self.send_response(503 if outer.failures else 202)
                if outer.failures: outer.failures-=1
                self.end_headers()
        super().__init__(("127.0.0.1",0),Handler)


class DurableWebhookTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=MetricsStore(str(Path(self.temp.name)/"events.sqlite3")); self.receiver=Receiver()
        self.thread=threading.Thread(target=self.receiver.serve_forever,daemon=True); self.thread.start()
        self.url="http://127.0.0.1:%d/notify"%self.receiver.server_address[1]
        self.dispatcher=WebhookDispatcher(self.store,self.url,base_backoff=0.1,bearer_token="local-integration-token")
    def tearDown(self):
        self.receiver.shutdown(); self.receiver.server_close(); self.thread.join(timeout=2); self.temp.cleanup()
    def add_event(self,host="node-a",severity="warning",when=None):
        stamp=(when or datetime.now(timezone.utc)).isoformat()
        self.store.record_sample({"host_id":host,"hostname":host,"platform":"linux","timestamp":stamp,"metrics":{},"services":{},"collector_errors":[]})
        self.store.record_alert(host,"cpu:"+severity,"cpu_percent",severity,90,80,stamp,300)
    def test_firing_recovery_dedup_and_persistent_history(self):
        self.add_event(); self.assertTrue(self.dispatcher.dispatch_once()); self.assertFalse(self.dispatcher.dispatch_once())
        self.store.resolve_alert("node-a","cpu:warning",datetime.now(timezone.utc).isoformat())
        self.assertTrue(self.dispatcher.dispatch_once())
        self.assertEqual([x[0]["event"] for x in self.receiver.events],["firing","recovery"])
        self.assertEqual(len({x[1] for x in self.receiver.events}),2)
        deliveries=self.store.notification_deliveries()
        self.assertTrue(all(x["status"]=="delivered" for x in deliveries))
        elapsed=(datetime.fromisoformat(deliveries[0]["delivered_at"])-datetime.fromisoformat(deliveries[0]["created_at"])).total_seconds()
        self.assertGreaterEqual(elapsed,0)
        self.assertEqual(self.store.incidents(host_id="node-a")[0]["status"],"resolved")
    def test_warning_and_critical_severity_are_delivered(self):
        self.add_event("node-a","warning"); self.add_event("node-b","critical")
        self.dispatcher.dispatch_once(); self.dispatcher.dispatch_once()
        self.assertEqual({x[0]["severity"] for x in self.receiver.events},{"warning","critical"})
    def test_retry_then_success_and_terminal_failure(self):
        self.receiver.failures=1; self.add_event(); now=datetime.now(timezone.utc)
        self.dispatcher.dispatch_once(now); self.assertEqual(self.store.notification_deliveries()[0]["status"],"retry")
        self.assertFalse(self.dispatcher.dispatch_once(now+timedelta(milliseconds=10)))
        self.dispatcher.dispatch_once(now+timedelta(seconds=1))
        self.assertEqual(self.store.notification_deliveries()[0]["status"],"delivered")
        self.receiver.failures=5; self.add_event("node-b","critical",datetime.now(timezone.utc)+timedelta(seconds=5))
        WebhookDispatcher(self.store,self.url,max_attempts=1).dispatch_once()
        self.assertEqual(self.store.notification_deliveries()[0]["status"],"failed")
    def test_pending_delivery_lease_is_reclaimed_after_worker_restart(self):
        self.add_event(); now=datetime.now(timezone.utc)
        pending=self.store.notification_deliveries()[0]
        self.assertEqual(self.store.notification_delivery(pending["id"])["status"],"pending")
        self.store.purge_before("9999-12-31T00:00:00+00:00")
        self.assertEqual(self.store.notification_delivery(pending["id"])["status"],"pending")
        self.store.claim_notification_event(now.isoformat(),(now+timedelta(seconds=1)).isoformat())
        self.assertIsNone(self.store.claim_notification_event((now+timedelta(milliseconds=300)).isoformat(),(now+timedelta(seconds=2)).isoformat()))
        restarted=WebhookDispatcher(self.store,self.url,base_backoff=0.1)
        self.assertTrue(restarted.dispatch_once(now+timedelta(seconds=2)))
        self.assertEqual(self.store.notification_delivery(pending["id"])["status"],"delivered")
        self.assertEqual(len(self.receiver.events),1)
    def test_timeout_is_recorded_as_terminal_failure(self):
        self.receiver.delay=0.25; self.add_event()
        WebhookDispatcher(self.store,self.url,timeout=0.1,max_attempts=1).dispatch_once()
        self.assertEqual(self.store.notification_deliveries()[0]["status"],"failed")
    def test_destination_rechecks_dns_and_pins_the_resolved_ip(self):
        public=[(2,1,6,"",("93.184.216.34",443))]
        private=[(2,1,6,"",("10.0.0.2",443))]
        with mock.patch("elsm.monitoring.webhooks.socket.getaddrinfo",side_effect=[public,private]):
            dispatcher=WebhookDispatcher(self.store,"https://hooks.example.org/path",allowed_hosts=["hooks.example.org"])
            with self.assertRaisesRegex(ValueError,"address scope"):
                dispatcher._send({"id":1,"host_id":"n","alert_key":"k","incident_id":1,"event":"firing","severity":"warning","value":1,"created_at":"now"})
        with mock.patch("elsm.monitoring.webhooks.socket.getaddrinfo",return_value=public):
            dispatcher=WebhookDispatcher(self.store,"https://hooks.example.org/path",allowed_hosts=["hooks.example.org"])
        with mock.patch("elsm.monitoring.webhooks.socket.getaddrinfo",return_value=public), \
                mock.patch.dict(os.environ,{"HTTPS_PROXY":"http://127.0.0.1:9","https_proxy":"http://127.0.0.1:9"}), \
                mock.patch.object(dispatcher,"_post_resolved",return_value=(204,b"")) as post:
            dispatcher._send({"id":2,"host_id":"n","alert_key":"k","incident_id":1,"event":"firing","severity":"warning","value":1,"created_at":"now"})
        self.assertEqual(str(post.call_args.args[3]),"93.184.216.34")
    def test_tls_verification_redirect_deadline_and_lease_constraints(self):
        self.assertTrue(self.dispatcher._tls_context.check_hostname)
        self.assertEqual(self.dispatcher._tls_context.verify_mode,2)
        with mock.patch.object(self.dispatcher,"_post_resolved",return_value=(302,b"")):
            with self.assertRaisesRegex(RuntimeError,"HTTP 302"):
                self.dispatcher._send({"id":1,"host_id":"n","alert_key":"k","incident_id":1,"event":"firing","severity":"warning","value":1,"created_at":"now"})
        for kwargs in ({"lease_seconds":5},{"timeout":float("inf")},{"timeout":True}):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):
                WebhookDispatcher(self.store,self.url,**kwargs)
    def test_destination_rejects_bad_urls_dns_failures_and_non_global_answers(self):
        for url in ("","https://example.org:bad/hook","http://example.org/hook","ftp://localhost/hook","https://user:pw@example.org/hook","https://example.org/hook?x=1","https://example.org:444/hook","http://127.0.0.1:0/hook"):
            with self.subTest(url=url),self.assertRaises(ValueError): validate_destination(url,["example.org"])
        self.assertEqual(validate_destination(self.url),self.url)
        with mock.patch("elsm.monitoring.webhooks.socket.getaddrinfo",side_effect=OSError("DNS unavailable")),self.assertRaises(ValueError):
            validate_destination("https://hooks.example.org/path",["hooks.example.org"])
        with mock.patch("elsm.monitoring.webhooks.socket.getaddrinfo",return_value=[(2,1,6,"",("10.0.0.2",443))]),self.assertRaisesRegex(ValueError,"address scope"):
            validate_destination("https://hooks.example.org/path",["hooks.example.org"])
        with mock.patch("elsm.monitoring.webhooks.socket.getaddrinfo",return_value=[(2,1,6,"",("93.184.216.34",443))]):
            self.assertEqual(validate_destination("https://hooks.example.org/path",["hooks.example.org"]), "https://hooks.example.org/path")
    def test_payload_and_delivery_response_bounds_and_transport_errors(self):
        event={"id":1,"host_id":"x"*5000,"alert_key":"k","incident_id":1,"event":"firing","severity":"warning","value":1,"created_at":"now"}
        with self.assertRaises(ValueError): WebhookDispatcher._payload(event)
        event["host_id"]="n"
        with mock.patch.object(self.dispatcher,"_post_resolved",return_value=(202,b"x"*4097)),self.assertRaisesRegex(RuntimeError,"response exceeds"):
            self.dispatcher._send(event)
        with mock.patch.object(self.dispatcher,"_post_resolved",side_effect=OSError("offline")),self.assertRaisesRegex(OSError,"offline"):
            self.dispatcher._send(event)
    def test_pinned_connection_ip_tls_hostname_and_handshake_failure(self):
        address=webhooks.ipaddress.ip_address("93.184.216.34")
        raw=mock.Mock()
        with mock.patch("elsm.monitoring.webhooks.socket.create_connection",return_value=raw) as connect:
            http=_PinnedHTTPConnection("hooks.example.org",443,address,2)
            http.connect()
            connect.assert_called_with(("93.184.216.34",443),2)
            http.close()
        raw=mock.Mock()
        context=mock.Mock()
        context.wrap_socket.return_value=mock.Mock()
        with mock.patch("elsm.monitoring.webhooks.socket.create_connection",return_value=raw), \
                mock.patch("elsm.monitoring.webhooks.ssl.create_default_context",return_value=context):
            https=_PinnedHTTPSConnection("hooks.example.org",443,address,2,context)
            https.connect()
            context.wrap_socket.assert_called_once_with(raw,server_hostname="hooks.example.org")
            https.close()
        raw=mock.Mock()
        context=mock.Mock()
        context.wrap_socket.side_effect=webhooks.ssl.SSLError("certificate rejected")
        with mock.patch("elsm.monitoring.webhooks.socket.create_connection",return_value=raw):
            broken=_PinnedHTTPSConnection("hooks.example.org",443,address,2,context)
            with self.assertRaises(webhooks.ssl.SSLError):
                broken.connect()
            raw.close.assert_called_once_with()

    def test_pinned_post_deadlines_cover_connect_request_and_response(self):
        parsed=urllib.parse.urlsplit("https://hooks.example.org/notify")
        address=webhooks.ipaddress.ip_address("93.184.216.34")
        with self.assertRaisesRegex(TimeoutError,"deadline"):
            self.dispatcher._post_resolved(parsed,"hooks.example.org",443,address,b"{}",{},0)
        fake=mock.Mock()
        fake.sock=mock.Mock()
        fake.getresponse.return_value.status=204
        fake.getresponse.return_value.read.return_value=b""
        with mock.patch("elsm.monitoring.webhooks._PinnedHTTPSConnection",return_value=fake) as constructor, \
                mock.patch("elsm.monitoring.webhooks.time.monotonic",side_effect=[0,0,0]):
            status,body=self.dispatcher._post_resolved(parsed,"hooks.example.org",443,address,b"{}",{},1)
        self.assertEqual((status,body),(204,b""))
        constructor.assert_called_once_with("hooks.example.org",443,address,1,self.dispatcher._tls_context)
        fake.sock.settimeout.assert_called_once()
        fake.close.assert_called_once_with()
        for ticks in ([0,2],[0,0,2]):
            fake=mock.Mock()
            fake.sock=mock.Mock()
            fake.getresponse.return_value.status=204
            fake.getresponse.return_value.read.return_value=b""
            with mock.patch("elsm.monitoring.webhooks._PinnedHTTPSConnection",return_value=fake), \
                    mock.patch("elsm.monitoring.webhooks.time.monotonic",side_effect=ticks), \
                    self.assertRaisesRegex(TimeoutError,"deadline"):
                self.dispatcher._post_resolved(parsed,"hooks.example.org",443,address,b"{}",{},1)
            fake.close.assert_called_once_with()

    def test_dns_resolution_obeys_absolute_deadline_and_bounds_resolver_workers(self):
        public=[(2,1,6,"",("93.184.216.34",443))]
        with mock.patch("elsm.monitoring.webhooks.socket.getaddrinfo",side_effect=lambda *args,**kwargs:(time.sleep(0.25),public)[1]):
            start=time.monotonic()
            with self.assertRaisesRegex(TimeoutError,"DNS resolution"):
                _resolve_destination("https://hooks.example.org/path",["hooks.example.org"],start+0.05)
            self.assertLess(time.monotonic()-start,0.2)
        original=webhooks._DNS_SLOTS
        limited=webhooks.threading.BoundedSemaphore(1)
        limited.acquire()
        with mock.patch.object(webhooks,"_DNS_SLOTS",limited):
            with self.assertRaisesRegex(TimeoutError,"DNS resolution"):
                _resolve_destination("https://hooks.example.org/path",["hooks.example.org"],time.monotonic()+0.01)
        limited.release()

    def test_dns_resolution_over_deadline_and_worker_internal_error(self):
        parsed=urllib.parse.urlsplit(self.url)
        address=webhooks.ipaddress.ip_address("127.0.0.1")
        short=WebhookDispatcher(self.store,self.url,timeout=0.1)
        with mock.patch("elsm.monitoring.webhooks._resolve_destination",return_value=(parsed,"127.0.0.1",80,[address])), \
                mock.patch("elsm.monitoring.webhooks.time.monotonic",side_effect=[0,1]), \
                self.assertRaisesRegex(TimeoutError,"DNS resolution"):
            short._send({"id":9,"host_id":"n","alert_key":"k","incident_id":1,"event":"firing","severity":"warning","value":1,"created_at":"now"})
        stop=mock.Mock()
        stop.is_set.side_effect=[False,False,True]
        stop.wait.return_value=False
        with mock.patch.object(self.dispatcher,"dispatch_once",side_effect=[RuntimeError("worker recovery"),False]):
            self.dispatcher.run(stop)
        self.assertEqual(stop.wait.call_count,2)

    def test_invalid_bearer_and_unallowlisted_remote_hosts(self):
        for kwargs in ({"bearer_token":"bad\\nsecret"},{"allowed_hosts":["other.example.org"]}):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):
                WebhookDispatcher(self.store,"https://hooks.example.org/notify",**kwargs)
        with self.assertRaisesRegex(ValueError,"invalid"):
            validate_destination("https://bad host/path",["bad host"])
        with self.assertRaisesRegex(ValueError,"loopback"):
            validate_destination("http://93.184.216.34/path")

    def test_worker_waits_and_stops_after_work(self):
        stop=mock.Mock(); stop.is_set.side_effect=[False,False,True]; stop.wait.return_value=False
        with mock.patch.object(self.dispatcher,"dispatch_once",side_effect=[False,True]) as dispatch:
            self.dispatcher.run(stop)
        self.assertEqual(dispatch.call_count,2); self.assertEqual(stop.wait.call_count,1)

if __name__=="__main__": unittest.main()
